import os
import re
import json
import uuid
import httpx
import bleach
import hashlib
from datetime import datetime, timezone
from app.core.config import settings
from app.db.postgres import check_event_exists, insert_processed_event, insert_risk_score
from app.db.redis import redis_client
from app.db.neo4j import neo4j_client
from app.core.logging import get_logger
from app.core.exceptions import DatabaseException, ConnectionException, ValidationException

# Set up Logging
logger = get_logger("agent1_ingest")

# Hardcoded Risk Keywords
RISK_KEYWORDS = {
    "SHUTDOWN": ["shutdown", "closure", "suspended", "halted", "stopped", "closed", "evacuated", "abandoned", "seized"],
    "DISASTER": ["flood", "earthquake", "cyclone", "typhoon", "explosion", "fire", "disaster", "emergency", "damage", "hurricane", "tsunami", "landslide"],
    "TRADE": ["tariff", "ban", "restriction", "sanction", "embargo", "blocked", "impounded", "export ban", "import duty", "trade war"],
    "DISTRESS": ["bankruptcy", "insolvent", "default", "strike", "protest", "shortage", "disruption", "delay", "insolvency", "receivership"],
    "REGULATORY": ["inspection", "violation", "penalty", "suspended license", "recall", "investigation", "enforcement"]
}

FLAT_RISK_KEYWORDS = list(set([kw for sublist in RISK_KEYWORDS.values() for kw in sublist]))

# Default Seeding Criteria Lists
DEFAULT_COUNTRIES = ["CN", "VN", "IN", "TW", "KR", "JP", "SG", "MY", "TH", "BD", "Jiangsu", "Shanghai", "Shenzhen", "Guangdong", "Ho Chi Minh", "Hanoi", "Pune", "Chennai", "Ahmedabad", "Hyderabad", "Kaohsiung", "Penang"]
DEFAULT_INDUSTRIES = ["specialty_chemicals", "resins", "polymers", "printed_circuit_boards", "structural_steel", "industrial_bearings", "hydraulic_components", "rare_earth_elements", "pharmaceutical_apis", "electronic_sensors", "rubber_compounds", "optical_components", "specialty_textiles"]

# Predefined Geoboxes for Natural Disasters
BOXES = [
    {"name": "East Asia", "min_lat": 20.0, "max_lat": 50.0, "min_lon": 100.0, "max_lon": 145.0},
    {"name": "Southeast Asia", "min_lat": 0.0, "max_lat": 25.0, "min_lon": 95.0, "max_lon": 115.0},
    {"name": "South Asia", "min_lat": 5.0, "max_lat": 38.0, "min_lon": 65.0, "max_lon": 95.0}
]

def is_in_boxes(lat: float, lon: float) -> bool:
    for box in BOXES:
        if box["min_lat"] <= lat <= box["max_lat"] and box["min_lon"] <= lon <= box["max_lon"]:
            return True
    return False

# Core tracking keywords (subset of RISK_KEYWORDS to stay within API query limits)
CORE_QUERY_KEYWORDS = ["shutdown", "closure", "suspended", "flood", "earthquake", "tariff", "bankruptcy", "strike", "disruption", "delay"]

def build_api_query(active_countries: list, keywords: list, format_type: str = "AND") -> str:
    """
    Utility to build structured OR/AND queries for GDELT or NewsAPI searches.
    """
    # Restrict to first 15 active countries to avoid query URL length overflow
    c_query = " OR ".join([f'"{c}"' if " " in c else c for c in active_countries[:15]])
    kw_query = " OR ".join([f'"{kw}"' if " " in kw else kw for kw in keywords])
    
    if format_type == "SPACE":
        return f"({kw_query}) ({c_query})"
    return f"({kw_query}) AND ({c_query})"


# Criteria Loader
async def load_filter_criteria():
    try:
        countries, industries = await redis_client.get_active_filters()
    except Exception as e:
        logger.error(f"ConnectionException: Error loading criteria from Redis: {e}")
        countries, industries = [], []
        
    # If Redis is empty, fallback to hardcoded default lists
    if not countries or not industries:
        logger.info("Redis filter criteria empty. Loading hardcoded default lists...")
        if not countries:
            countries = DEFAULT_COUNTRIES
        if not industries:
            industries = DEFAULT_INDUSTRIES
            
        # Synchronize back to Redis so it is stored persistently in Redis!
        try:
            await redis_client.sync_active_filters(countries, industries)
            logger.info(f"Synchronized filters to Redis: {len(countries)} countries, {len(industries)} industries.")
        except Exception as redis_err:
            logger.error(f"Failed to synchronize filter criteria to Redis: {redis_err}")
            
    return countries, industries

# Helper for Web Scraping
async def scrape_article_body(url: str) -> str:
    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        async with httpx.AsyncClient(follow_redirects=True, timeout=10.0) as client:
            response = await client.get(url, headers=headers)
            if response.status_code != 200:
                return ""
            
            html_content = response.text
            # Remove scripts and styles
            html_content = re.sub(r'<script\b[^<]*(?:(?!<\/script>)<[^<]*)*<\/script>', '', html_content, flags=re.IGNORECASE)
            html_content = re.sub(r'<style\b[^<]*(?:(?!<\/style>)<[^<]*)*<\/style>', '', html_content, flags=re.IGNORECASE)
            
            # Extract plain text
            plain_text = bleach.clean(html_content, tags=[], strip=True)
            plain_text = re.sub(r'\s+', ' ', plain_text).strip()
            return plain_text
    except Exception as e:
        logger.warning(f"Error scraping URL {url}: {e}")
        return ""

# Date Normalization
def normalize_date(date_str: str) -> str:
    if not date_str:
         return datetime.now(timezone.utc).isoformat()
    clean_date = re.sub(r'[^0-9]', '', date_str)
    if len(clean_date) >= 14:
        return f"{clean_date[0:4]}-{clean_date[4:6]}-{clean_date[6:8]}T{clean_date[8:10]}:{clean_date[10:12]}:{clean_date[12:14]}Z"
    return date_str

# Helper to parse ISO string to Datetime
def parse_datetime(val) -> datetime:
    if isinstance(val, datetime):
        return val
    if not val:
        return datetime.now(timezone.utc)
    try:
        # Standardize 'Z' to UTC offset for compatible parsing
        clean_val = str(val).strip().replace("Z", "+00:00")
        return datetime.fromisoformat(clean_val)
    except Exception:
        return datetime.now(timezone.utc)

# Idempotency & Validation Helpers
def generate_article_id(url: str, pub_date: str) -> str:
    clean_url = str(url or "").strip()
    clean_date = str(pub_date or "").strip()
    hasher = hashlib.sha256(f"{clean_url}{clean_date}".encode("utf-8"))
    return hasher.hexdigest()[:16]

def check_minimum_content(article: dict) -> bool:
    body = article.get("body") or ""
    url = article.get("source_url") or ""
    pub_date = article.get("published_at") or ""
    
    if len(body) < 100:
        logger.info(f"Discarded (Papertrail): article too short ({len(body)} chars). URL: {url}")
        return False
    if not url.startswith("http"):
        logger.info(f"Discarded (Papertrail): invalid URL schema. URL: {url}")
        return False
    if not pub_date:
        logger.info(f"Discarded (Papertrail): missing publication date. URL: {url}")
        return False
        
    # Time filter: Discard if the article is from yesterday or older (in UTC)
    try:
        pub_dt = parse_datetime(pub_date)
        if pub_dt.tzinfo is None:
            pub_dt = pub_dt.replace(tzinfo=timezone.utc)
        else:
            pub_dt = pub_dt.astimezone(timezone.utc)
            
        now_dt = datetime.now(timezone.utc)
        if pub_dt.date() < now_dt.date():
            logger.info(f"Discarded (Date Filter): article is older than today ({pub_dt.date()} < {now_dt.date()}). URL: {url}")
            return False
    except Exception as date_err:
        logger.warning(f"Failed to check date range for {url}: {date_err}")
        
    return True

# Storage & Queuing Controller
async def process_and_queue_articles(source: str, articles: list):
    if not articles:
        return
        
    batch_id = f"batch_{source}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
    trace_id = str(uuid.uuid4())[:8]
    
    tmp_base = os.path.abspath("./tmp/raw_articles") if os.name == 'nt' else "/tmp/raw_articles"
    batch_dir = os.path.join(tmp_base, batch_id)
    os.makedirs(batch_dir, exist_ok=True)
    
    stored_count = 0
    
    for art in articles:
        url = art.get("source_url")
        pub_date = art.get("published_at")
        article_id = generate_article_id(url, pub_date)
        art["article_id"] = article_id
        art["trace_id"] = trace_id
        
        # Scrape body if missing
        if not art.get("body"):
            art["body"] = await scrape_article_body(url)
            
        # Checks
        if not check_minimum_content(art):
            continue
            
        # Idempotency check in database
        try:
            if await check_event_exists(article_id):
                logger.info(f"Discarded (Duplicate): {article_id}")
                continue
        except Exception as check_err:
            logger.error(f"DatabaseException during select check: {check_err}")
            continue
            
        # STORAGE 1 - Disk JSON
        file_path = os.path.join(batch_dir, f"{article_id}.json")
        try:
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(art, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"Disk write failure for {article_id}: {e}")
            continue
            
        # STORAGE 2 - PostgreSQL status
        try:
            await insert_processed_event(
                article_id=article_id,
                status="ingested",
                source=art["source"],
                title=art.get("title", ""),
                url=url,
                published_at=parse_datetime(pub_date),
                trace_id=trace_id
            )
        except Exception as db_err:
            logger.error(f"DatabaseException during insertion: {db_err}")
            if os.path.exists(file_path):
                os.remove(file_path)
            continue
            
        stored_count += 1
        
    # STORAGE 3 - Redis Stream batch message
    if stored_count > 0:
        try:
            await redis_client.queue_raw_batch(
                batch_id=batch_id,
                trace_id=trace_id,
                source=source,
                count=stored_count,
                file_path=batch_dir,
                fetched_at=datetime.now(timezone.utc).isoformat()
            )
            logger.info(f"Success: Queued batch {batch_id} to Redis queue:raw_batches ({stored_count} items).")
        except Exception as r_err:
            logger.error(f"ConnectionException: Redis queue addition failed for {batch_id}: {r_err}")
    else:
        try:
            os.rmdir(batch_dir)
        except Exception:
            pass

# Source 1: GDELT
async def fetch_gdelt(active_countries: list) -> list:
    logger.info("Fetching GDELT...")
    if not active_countries:
        return []
        
    query = build_api_query(active_countries, CORE_QUERY_KEYWORDS, format_type="SPACE")
    
    params = {
        "query": query,
        "mode": "artlist",
        "format": "json",
        "timespan": "2h",  # GDELT accepts 2h as standard minimum timespan
        "maxrecords": 250
    }
    
    url = f"{settings.GDELT_BASE_URL.rstrip('/')}/doc/doc"
    if "/doc/doc" not in url:
        url = url.replace("/api/v2", "/api/v2/doc/doc") if "api/v2" in url else f"{url}/doc/doc"
        
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(url, params=params)
            if response.status_code != 200:
                logger.error(f"GDELT response error status {response.status_code}: {response.text[:200]}")
                return []
            
            try:
                data = response.json()
            except Exception as json_err:
                logger.error(f"GDELT returned invalid JSON format. Preview: {response.text[:200]}")
                return []
                
            articles = data.get("articles", [])
            
            raw_articles = []
            for art in articles:
                raw_articles.append({
                    "source": "gdelt",
                    "title": art.get("title", ""),
                    "source_url": art.get("url", ""),
                    "published_at": normalize_date(art.get("seendate")),
                    "language": "en"
                })
            return raw_articles
    except Exception as e:
        logger.error(f"GDELT fetch error: {e}")
        return []

# Source 2: NewsAPI
async def fetch_newsapi(active_countries: list) -> list:
    logger.info("Fetching NewsAPI...")
    if not settings.NEWSAPI_KEY:
        logger.warning("Skipping NewsAPI: key not configured.")
        return []
    if not active_countries:
        return []
        
    # Restrict to first 8 keywords to avoid NewsAPI query size limits
    q = build_api_query(active_countries, CORE_QUERY_KEYWORDS[:8], format_type="AND")
    
    params = {
        "q": q,
        "language": "en",
        "sortBy": "publishedAt",
        "pageSize": 100
    }
    headers = {
        "X-Api-Key": settings.NEWSAPI_KEY
    }
    
    url = "https://newsapi.org/v2/everything"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(url, params=params, headers=headers)
            if response.status_code != 200:
                logger.error(f"NewsAPI error status {response.status_code}")
                return []
            data = response.json()
            articles = data.get("articles", [])
            
            raw_articles = []
            for art in articles:
                raw_articles.append({
                    "source": "newsapi",
                    "title": art.get("title", ""),
                    "body": art.get("content", "") or art.get("description", ""),
                    "source_url": art.get("url", ""),
                    "published_at": art.get("publishedAt", ""),
                    "language": "en"
                })
            return raw_articles
    except Exception as e:
        logger.error(f"NewsAPI fetch error: {e}")
        return []

# Source 3: RSS Feeds
DEFAULT_RSS_FEEDS = [
    {"name": "WTO news", "url": "https://www.wto.org/english/news_e/news_e.rss"},
    {"name": "IMF news", "url": "https://www.imf.org/en/News/RSS"}
]

async def fetch_rss_feeds(active_countries: list) -> list:
    logger.info("Fetching RSS Feeds...")
    import xml.etree.ElementTree as ET
    
    raw_articles = []
    for feed in DEFAULT_RSS_FEEDS:
        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                response = await client.get(feed["url"])
                if response.status_code != 200:
                    continue
                root = ET.fromstring(response.content)
                items = root.findall(".//item")
                
                for item in items:
                    title = item.findtext("title") or ""
                    link = item.findtext("link") or ""
                    pub_date = item.findtext("pubDate") or datetime.now(timezone.utc).isoformat()
                    
                    title_lower = title.lower()
                    has_keyword = any(kw.lower() in title_lower for kw in FLAT_RISK_KEYWORDS)
                    has_country = any(c.lower() in title_lower for c in active_countries)
                    
                    if has_keyword and has_country:
                        logger.info(f"RSS matched: {title}")
                        body = await scrape_article_body(link)
                        raw_articles.append({
                            "source": f"rss_{feed['name'].lower().replace(' ', '_')}",
                            "title": title,
                            "body": body,
                            "source_url": link,
                            "published_at": pub_date,
                            "language": "en"
                        })
        except Exception as e:
            logger.warning(f"RSS error for {feed['name']}: {e}")
            
    return raw_articles

# Source 4: PortWatch (IMF)
async def fetch_portwatch() -> list:
    logger.info("Fetching PortWatch daily score stats...")
    port_codes = []
    try:
        driver = neo4j_client.connect()
        with driver.session() as session:
            result = session.run("MATCH (s:Supplier)-[:SHIPS_THROUGH]->(p:Port) RETURN DISTINCT p.port_code AS port_code")
            port_codes = [record["port_code"] for record in result if record["port_code"]]
    except Exception as e:
        logger.error(f"Neo4j Port extraction failure: {e}")
        # Core active hubs as fallback
        port_codes = ["CNSHA", "CNSZX", "VNSGN", "INNSA", "INMAA", "TWKHH", "SGSIN", "KRPUS"]
        
    now_str = datetime.now(timezone.utc).isoformat()
    raw_disruptions = []
    
    for code in port_codes:
        url = f"{settings.PORTWATCH_BASE_URL.rstrip('/')}/query"
        params = {
            "where": f"port_code = '{code}' OR portid = '{code}'",
            "outFields": "*",
            "f": "json"
        }
        
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(url, params=params)
                if response.status_code == 200:
                    data = response.json()
                    features = data.get("features", [])
                else:
                    features = []
                    
                if not features:
                    logger.warning(f"No port congestion features returned from API for port {code}")
                    continue
                    
                for f in features:
                    attrs = f.get("attributes", {})
                    p_code = attrs.get("port_code") or attrs.get("portid") or code
                    congestion_score = int(attrs.get("congestion_score", 0))
                    throughput_pct = int(attrs.get("throughput_pct", 100))
                    waiting_time_hours = int(attrs.get("waiting_time_hours", 0))
                    disruption_flag = bool(attrs.get("disruption_flag", False))
                    measured_at = attrs.get("measured_at") or now_str
                    
                    # Store in TimescaleDB
                    try:
                        await insert_risk_score(
                            entity_id=p_code,
                            entity_type="port",
                            metric="congestion_score",
                            value=float(congestion_score),
                            measured_at=parse_datetime(measured_at),
                            source="portwatch"
                        )
                    except Exception as db_err:
                        logger.error(f"DatabaseException during portwatch insertion: {db_err}")
                        
                    # Update Neo4j Port Node bypassed as requested
                    pass
                        
                    # Score Threshold > 75 Trigger
                    if congestion_score > 75:
                        raw_disruptions.append({
                            "source": "portwatch",
                            "title": f"High Congestion: Port {p_code} disruption alert",
                            "body": f"Port congestion has exceeded critical score threshold. Current Congestion Score: {congestion_score}/100. Throughput drops to {throughput_pct}%. Waiting hours: {waiting_time_hours} hrs.",
                            "source_url": "https://portwatch.imf.org",
                            "published_at": measured_at,
                            "language": "en"
                        })
        except Exception as e:
            logger.error(f"Portwatch daily fetch failure for {code}: {e}")
            
    return raw_disruptions

# Source 5: ACLED
async def fetch_acled(active_countries: list) -> list:
    logger.info("Fetching ACLED daily events...")
    if not settings.ACLED_API_KEY or not settings.ACLED_EMAIL:
        logger.warning("Skipping ACLED: credentials not set.")
        return []
    if not active_countries:
        return []
        
    countries_query = "|".join(active_countries[:15]) # safety query limit
    event_types_query = "Protests|Riots|Strategic developments"
    
    url = "https://api.acleddata.com/acled/read"
    params = {
        "key": settings.ACLED_API_KEY,
        "email": settings.ACLED_EMAIL,
        "country": countries_query,
        "event_type": event_types_query,
        "_format": "json",
        "limit": 100
    }
    
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(url, params=params)
            if response.status_code != 200:
                return []
            data = response.json()
            events = data.get("data", [])
            
            raw_articles = []
            for ev in events:
                raw_articles.append({
                    "source": "acled",
                    "title": f"{ev.get('event_type')}: {ev.get('actor1', 'protesters')} in {ev.get('location', '')}, {ev.get('country')}",
                    "body": ev.get("notes", "") or "No event notes supplied.",
                    "source_url": "https://api.acleddata.com",
                    "published_at": ev.get("event_date", ""),
                    "language": "en"
                })
            return raw_articles
    except Exception as e:
        logger.error(f"ACLED fetch error: {e}")
        return []

# Source 6: NOAA + GDACS
async def fetch_noaa_gdacs() -> list:
    logger.info("Fetching GDACS alerts...")
    import xml.etree.ElementTree as ET
    
    url = "https://www.gdacs.org/xml/rss.xml"
    raw_alerts = []
    
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(url)
            if response.status_code != 200:
                return []
            root = ET.fromstring(response.content)
            
            ns = {
                "gdacs": "http://www.gdacs.org",
                "georss": "http://www.georss.org/georss"
            }
            
            items = root.findall(".//item")
            for item in items:
                title = item.findtext("title") or ""
                description = item.findtext("description") or ""
                link = item.findtext("link") or ""
                pub_date = item.findtext("pubDate") or datetime.now(timezone.utc).isoformat()
                
                alert_level = item.findtext("gdacs:alertlevel", namespaces=ns) or "green"
                event_type = item.findtext("gdacs:eventtype", namespaces=ns) or "disaster"
                severity = item.findtext("gdacs:severity", namespaces=ns) or ""
                
                point = item.findtext("georss:point", namespaces=ns) or ""
                if point:
                    try:
                        lat_str, lon_str = point.strip().split()
                        lat, lon = float(lat_str), float(lon_str)
                        
                        if is_in_boxes(lat, lon):
                            logger.info(f"GDACS Matched Geobox: {title}")
                            raw_alerts.append({
                                "source": "gdacs",
                                "title": f"[{alert_level.upper()}] {event_type.upper()}: {title}",
                                "body": f"{description}\nSeverity: {severity}\nCoordinates: {point}",
                                "source_url": link,
                                "published_at": pub_date,
                                "language": "en"
                            })
                    except Exception:
                        pass
    except Exception as e:
        logger.error(f"GDACS RSS parsing error: {e}")
        
    return raw_alerts

# Source 7: OpenCorporates
async def fetch_opencorporates() -> list:
    logger.info("Fetching OpenCorporates status updates...")
    if not settings.OPENCORPORATES_API_KEY:
        logger.warning("Skipping OpenCorporates: key not configured.")
        return []
        
    suppliers = []
    try:
        driver = neo4j_client.connect()
        with driver.session() as session:
            result = session.run("MATCH (s:Supplier) RETURN s.name AS name, s.opencorporates_id AS opencorporates_id, s.status AS status")
            for r in result:
                if r["opencorporates_id"]:
                    suppliers.append({
                        "name": r["name"],
                        "opencorporates_id": r["opencorporates_id"],
                        "status": r["status"] or "active"
                    })
    except Exception as e:
        logger.error(f"Neo4j query error: {e}")
        return []
        
    now_str = datetime.now(timezone.utc).isoformat()
    raw_distress = []
    
    for sup in suppliers:
        url = f"https://api.opencorporates.com/v0.4{sup['opencorporates_id']}"
        params = {"api_token": settings.OPENCORPORATES_API_KEY}
        
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(url, params=params)
                if response.status_code == 200:
                    data = response.json()
                    company = data.get("results", {}).get("company", {})
                    new_status = company.get("current_status") or company.get("status")
                    
                    if new_status:
                        n_status = new_status.lower().strip()
                        o_status = sup["status"].lower().strip()
                        
                        if "active" in o_status and "active" not in n_status:
                            logger.info(f"Distress! {sup['name']} status changed from {sup['status']} to {new_status}")
                            
                            # Update Neo4j node status bypassed as requested
                            pass
                                
                            raw_distress.append({
                                "source": "opencorporates",
                                "title": f"Supplier Status Alert: {sup['name']} registry status changed to {new_status}",
                                "body": f"Regulatory check indicates supplier {sup['name']} status has shifted from active '{sup['status']}' status to inactive status '{new_status}'. Potential shutdown hazard.",
                                "source_url": f"https://opencorporates.com{sup['opencorporates_id']}",
                                "published_at": now_str,
                                "language": "en"
                            })
        except Exception as e:
            logger.error(f"OpenCorporates request failure for {sup['opencorporates_id']}: {e}")
            
    return raw_distress

# Orchestrators called by the Scheduler

async def run_15min_ingestion_pipeline():
    logger.info("Starting 15-minute ingestion pipeline cycle...")
    
    countries, _ = await load_filter_criteria()
    
    # 1. Fetch
    gdelt_articles = await fetch_gdelt(countries)
    newsapi_articles = await fetch_newsapi(countries)
    rss_articles = await fetch_rss_feeds(countries)
    gdacs_alerts = await fetch_noaa_gdacs()
    
    # 2. Process and Queue
    await process_and_queue_articles("gdelt", gdelt_articles)
    await process_and_queue_articles("newsapi", newsapi_articles)
    await process_and_queue_articles("rss", rss_articles)
    await process_and_queue_articles("gdacs", gdacs_alerts)
    logger.info("Completed 15-minute ingestion pipeline cycle.")

async def run_daily_portwatch_pipeline():
    logger.info("Starting Daily PortWatch pipeline cycle...")
    
    disruptions = await fetch_portwatch()
    if disruptions:
        await process_and_queue_articles("portwatch", disruptions)
    logger.info("Completed Daily PortWatch pipeline cycle.")

async def run_daily_acled_pipeline():
    logger.info("Starting Daily ACLED pipeline cycle...")
    
    countries, _ = await load_filter_criteria()
    acled_events = await fetch_acled(countries)
    if acled_events:
        await process_and_queue_articles("acled", acled_events)
    logger.info("Completed Daily ACLED pipeline cycle.")

async def run_weekly_opencorporates_pipeline():
    logger.info("Starting Weekly OpenCorporates pipeline cycle...")
    
    distress_events = await fetch_opencorporates()
    if distress_events:
        await process_and_queue_articles("opencorporates", distress_events)
    logger.info("Completed Weekly OpenCorporates pipeline cycle.")

if __name__ == "__main__":
    import asyncio
    # For manual testing
    logger.info("Manual Agent 1 run initiated.")
    asyncio.run(run_15min_ingestion_pipeline())
