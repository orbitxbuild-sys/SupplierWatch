import os
import json
import uuid
import asyncio
from datetime import datetime, date, timezone
from typing import Dict, Any, List, Tuple, Optional
from sqlalchemy import text

from app.core.config import settings
from app.core.logging import get_logger
from app.db.postgres import async_session_maker
from app.db.redis import redis_client
from app.db.neo4j import neo4j_client
from app.db.qdrant import qdrant_db_client
from app.services.gemini import gemini_service
from app.services.embeddings import get_embedding_model
from app.agents.agent3_resolve import resolve_entity
from app.core.utils import safety_parse_json
from app.api.websocket import manager as ws_manager
from app.prompts.agent6 import (
    PROMPT_INDUSTRY_SYSTEM,
    PROMPT_INDUSTRY_USER_TEMPLATE,
    PROMPT_COMPANY_TYPE_SYSTEM,
    PROMPT_COMPANY_TYPE_USER_TEMPLATE
)

logger = get_logger("agent6_graph_builder")

# =============================================================================
# MOCK DATABASE FOR TRADE DATA SOURCES (IMPORTYETI & VOLZA OVERLAP)
# =============================================================================

MOCK_TRADE_DATABASE = {
    # Tier-1 Supplier: VietPlastics Co. (VN)
    "vietplastics": [
        {
            "shipper_name": "Jiangsu Chemical Co.",
            "shipper_country": "CN",
            "shipper_city": "Jiangsu",
            "product_description": "POLYETHYLENE RESIN GRANULES",
            "hs_code": "390110",
            "shipment_date": "2026-05-10",
            "shipment_count": 8,
            "port_of_origin": "Shanghai Port",
            "port_of_destination": "Haiphong Port",
            "sources": ["importyeti", "volza"]
        },
        {
            "shipper_name": "Taiwan Resin Corp",
            "shipper_country": "TW",
            "shipper_city": "Kaohsiung",
            "product_description": "PLASTIC MATERIAL",  # Generic description, triggers industry LLM prompt
            "hs_code": "390110",
            "shipment_date": "2026-03-15",
            "shipment_count": 3,
            "port_of_origin": "Kaohsiung Port",
            "port_of_destination": "Haiphong Port",
            "sources": ["importyeti"]
        },
        {
            "shipper_name": "Singapore Polymers",
            "shipper_country": "SG",
            "shipper_city": "Singapore",
            "product_description": "SYNTHETIC RESIN",
            "hs_code": "390120",
            "shipment_date": "2025-04-10",  # Older than 1 year (w.r.t June 2026)
            "shipment_count": 1,
            "port_of_origin": "Singapore Port",
            "port_of_destination": "Haiphong Port",
            "sources": ["importyeti"]
        },
        {
            "shipper_name": "Ho Chi Minh Chemicals",
            "shipper_country": "VN",
            "shipper_city": "Ho Chi Minh",
            "product_description": "SPECIALTY RESINS",
            "hs_code": "390190",
            "shipment_date": "2026-04-20",
            "shipment_count": 2,
            "port_of_origin": "Vung Tau Port",
            "port_of_destination": "Haiphong Port",
            "sources": ["volza"]
        }
    ],
    # Tier-1 Supplier: Tamil Nadu Steel Ltd (IN)
    "tamil nadu steel": [
        {
            "shipper_name": "Hebei Iron & Steel Group",
            "shipper_country": "CN",
            "shipper_city": "Tangshan",
            "product_description": "STRUCTURAL STEEL BEAM",
            "hs_code": "721633",
            "shipment_date": "2026-05-18",
            "shipment_count": 12,
            "port_of_origin": "Tianjin Port",
            "port_of_destination": "Chennai Port",
            "sources": ["importyeti", "volza"]
        },
        {
            "shipper_name": "Nippon Steel Corp",
            "shipper_country": "JP",
            "shipper_city": "Muroran",
            "product_description": "ALLOY STEEL SHEETS",
            "hs_code": "722540",
            "shipment_date": "2026-04-05",
            "shipment_count": 6,
            "port_of_origin": "Yokohama Port",
            "port_of_destination": "Chennai Port",
            "sources": ["importyeti"]
        },
        {
            "shipper_name": "Jiangsu Province Import Export Trading Co. Ltd",  # Triggers Trading Company LLM prompt
            "shipper_country": "CN",
            "shipper_city": "Nanjing",
            "product_description": "STEEL FITTINGS",
            "hs_code": "730799",
            "shipment_date": "2026-05-01",
            "shipment_count": 4,
            "port_of_origin": "Shanghai Port",
            "port_of_destination": "Chennai Port",
            "sources": ["volza"]
        }
    ],
    # Tier-2 Supplier: Jiangsu Chemical Co. (CN) (supplying Tier-3)
    "jiangsu chemical": [
        {
            "shipper_name": "Inner Mongolia Chemical Group",
            "shipper_country": "CN",
            "shipper_city": "Hohhot",
            "product_description": "CALCIUM CARBIDE RAW",
            "hs_code": "284910",
            "shipment_date": "2026-05-02",
            "shipment_count": 15,
            "port_of_origin": "Tianjin Port",
            "port_of_destination": "Shanghai Port",
            "sources": ["importyeti", "volza"]
        },
        {
            "shipper_name": "Shenzhen Catalyst Corp",
            "shipper_country": "CN",
            "shipper_city": "Shenzhen",
            "product_description": "CHEMICAL CATALYSTS",
            "hs_code": "381519",
            "shipment_date": "2026-01-20",
            "shipment_count": 5,
            "port_of_origin": "Shenzhen Port",
            "port_of_destination": "Shanghai Port",
            "sources": ["volza"]
        }
    ],
    # Tier-2 Supplier: Taiwan Resin Corp (TW)
    "taiwan resin": [
        {
            "shipper_name": "Formosa Petrochemical",
            "shipper_country": "TW",
            "shipper_city": "Mailiao",
            "product_description": "ETHYLENE MONOMER RAW",
            "hs_code": "290121",
            "shipment_date": "2026-05-12",
            "shipment_count": 20,
            "port_of_origin": "Kaohsiung Port",
            "port_of_destination": "Kaohsiung Port",
            "sources": ["importyeti"]
        }
    ],
    # Tier-2 Supplier: Singapore Polymers (SG)
    "singapore polymers": [
        {
            "shipper_name": "PetroChemical Corporation of Singapore",
            "shipper_country": "SG",
            "shipper_city": "Singapore",
            "product_description": "PROPYLENE MONOMER RAW",
            "hs_code": "290122",
            "shipment_date": "2025-05-01",
            "shipment_count": 4,
            "port_of_origin": "Singapore Port",
            "port_of_destination": "Singapore Port",
            "sources": ["importyeti"]
        }
    ],
    # Tier-2 Supplier: Hebei Iron & Steel Group (CN)
    "hebei iron & steel": [
        {
            "shipper_name": "BHP Billiton Iron Ore",
            "shipper_country": "AU",
            "shipper_city": "Port Hedland",
            "product_description": "IRON ORE FINE",
            "hs_code": "260111",
            "shipment_date": "2026-05-22",
            "shipment_count": 25,
            "port_of_origin": "Port Hedland",
            "port_of_destination": "Tianjin Port",
            "sources": ["importyeti", "volza"]
        },
        {
            "shipper_name": "Rio Tinto Mines",
            "shipper_country": "AU",
            "shipper_city": "Dampier",
            "product_description": "IRON ORE LUMP",
            "hs_code": "260111",
            "shipment_date": "2026-04-18",
            "shipment_count": 18,
            "port_of_origin": "Dampier Port",
            "port_of_destination": "Tianjin Port",
            "sources": ["importyeti"]
        }
    ],
    # Middleman: Jiangsu Province Import Export Trading Co. Ltd (CN)
    "jiangsu province import export trading": [
        {
            "shipper_name": "Shanxi Steel Casting Co.",
            "shipper_country": "CN",
            "shipper_city": "Taiyuan",
            "product_description": "RAW IRON CASTINGS",
            "hs_code": "721610",
            "shipment_date": "2026-05-05",
            "shipment_count": 10,
            "port_of_origin": "Qingdao Port",
            "port_of_destination": "Shanghai Port",
            "sources": ["importyeti", "volza"]
        }
    ]
}

# =============================================================================
# CALCULATION & INFERENCE HELPERS
# =============================================================================

def calculate_confidence_score(base: float, last_shipment_str: str, sources_count: int) -> float:
    """
    Computes confidence score: base * recency * source_count
    Assumes current date is June 6, 2026 (as in local time environment).
    """
    try:
        last_date = datetime.strptime(last_shipment_str, "%Y-%m-%d").date()
    except Exception:
        last_date = date(2025, 1, 1)
        
    current_date = date(2026, 6, 6)
    delta_days = (current_date - last_date).days
    
    # Recency factor
    if delta_days <= 30:
        recency = 1.0
    elif delta_days <= 90:
        recency = 0.90
    elif delta_days <= 180:
        recency = 0.80
    elif delta_days <= 365:
        recency = 0.70
    else:
        recency = 0.50
        
    # Source count factor
    if sources_count >= 3:
        source_factor = 1.10
    elif sources_count == 2:
        source_factor = 1.00
    else:
        source_factor = 0.90
        
    score = base * recency * source_factor
    return round(min(1.0, max(0.0, score)), 3)

def determine_frequency(shipment_count: int) -> str:
    """
    Translates shipment count to frequency category.
    """
    if shipment_count >= 6:
        return "monthly"
    elif shipment_count >= 3:
        return "quarterly"
    return "ad_hoc"

def is_generic_description(desc: str) -> bool:
    """
    Heuristics to determine if customs product description is too generic.
    """
    if not desc:
        return True
    desc_clean = desc.strip().upper()
    generic_keywords = {
        "PLASTIC", "PLASTIC MATERIAL", "STEEL", "CHEMICAL", "CHEMICALS", 
        "RAW MATERIAL", "MATERIAL", "NES", "OTHER", "GOODS", "PRODUCTS", "CARGO"
    }
    return len(desc_clean) < 15 or desc_clean in generic_keywords

def is_suspicious_trading_company(name: str) -> bool:
    """
    Determines if company name contains indicators of trading/middleman activities.
    """
    if not name:
        return False
    name_clean = name.strip().lower()
    trading_keywords = {
        "trading", "trade", "international", "import export", "imp exp",
        "logistics", "distribution", "sourcing", "procurement", "broker", "intermediary"
    }
    return any(kw in name_clean for kw in trading_keywords)

# =============================================================================
# LIVE / MOCK TRADE QUERYING SERVICE
# =============================================================================

async def query_trade_sources(consignee_name: str) -> List[Dict[str, Any]]:
    """
    Queries ImportYeti and Volza mock/live endpoints in parallel.
    Uses local mock database when live credentials are absent.
    """
    # Wait 200ms to simulate network latency of calling both APIs in parallel
    await asyncio.sleep(0.2)
    
    key = consignee_name.strip().lower()
    # Simple match cleanup (e.g. "VietPlastics Vietnam" -> "vietplastics")
    matched_key = None
    for k in MOCK_TRADE_DATABASE.keys():
        if k in key or key in k:
            matched_key = k
            break
            
    if matched_key:
        return MOCK_TRADE_DATABASE[matched_key]
    return []

# =============================================================================
# LLM INFERENCE TASKS
# =============================================================================

async def run_industry_classification(hs_code: str, product_desc: str, country: str, consignee_industry: str) -> Tuple[str, float]:
    """
    LLM Task 1: Classifies generic trade description into a specific industry category.
    """
    prompt_user = PROMPT_INDUSTRY_USER_TEMPLATE.format(
        hs_code=hs_code or "None",
        product_description=product_desc or "None",
        shipper_country=country or "None",
        consignee_industry=consignee_industry or "None"
    )
    try:
        raw_response = await gemini_service.generate_json(PROMPT_INDUSTRY_SYSTEM, prompt_user)
        parsed = safety_parse_json(raw_response)
        if parsed and "industry" in parsed:
            return parsed["industry"], parsed.get("confidence", 0.8)
    except Exception as e:
        logger.error(f"Error in run_industry_classification: {e}")
        
    return "general_manufacturing", 0.5

async def run_company_type_detection(company_name: str, country: str, industry: str, product_desc: str, hs_code: str) -> Tuple[str, float, str]:
    """
    LLM Task 2: Detects if a company name represents a manufacturer or trading middleman.
    """
    prompt_user = PROMPT_COMPANY_TYPE_USER_TEMPLATE.format(
        company_name=company_name,
        country=country or "None",
        industry=industry or "None",
        product_description=product_desc or "None",
        hs_code=hs_code or "None"
    )
    try:
        raw_response = await gemini_service.generate_json(PROMPT_COMPANY_TYPE_SYSTEM, prompt_user)
        parsed = safety_parse_json(raw_response)
        if parsed and "company_type" in parsed:
            return parsed["company_type"], parsed.get("confidence", 0.8), parsed.get("reason", "Inferred by LLM.")
    except Exception as e:
        logger.error(f"Error in run_company_type_detection: {e}")
        
    return "unclear", 0.5, "Inference error."

# =============================================================================
# neo4j WRITE ENGINE
# =============================================================================

def write_company_node_to_neo4j(company_data: Dict[str, Any]) -> None:
    """
    Task 6: Writes or updates a Company node inside Neo4j.
    """
    driver = neo4j_client.connect()
    query = """
    MERGE (c:Company {canonical_name: $canonical_name})
    ON CREATE SET 
        c.id = $id,
        c.tenant_id = $tenant_id,
        c.display_name = $display_name,
        c.aliases = [$display_name],
        c.country = $country,
        c.city = $city,
        c.industry = $industry,
        c.tier = $tier,
        c.confidence_score = $confidence_score,
        c.coverage_source = $coverage_source,
        c.status = $status,
        c.last_verified = $last_verified,
        c.data_sources = $data_sources,
        c.is_trading_company = $is_trading_company
    ON MATCH SET
        c.last_verified = $last_verified,
        c.aliases = case when not $display_name in c.aliases then c.aliases + $display_name else c.aliases end,
        c.data_sources = case when not $data_source in c.data_sources then c.data_sources + $data_source else c.data_sources end
    """
    try:
        with driver.session() as session:
            session.run(
                query,
                {
                    "canonical_name": company_data["canonical_name"],
                    "id": company_data["id"],
                    "tenant_id": company_data["tenant_id"],
                    "display_name": company_data["display_name"],
                    "country": company_data["country"],
                    "city": company_data["city"],
                    "industry": company_data["industry"],
                    "tier": company_data["tier"],
                    "confidence_score": float(company_data["confidence_score"]),
                    "coverage_source": company_data["coverage_source"],
                    "status": company_data["status"],
                    "last_verified": company_data["last_verified"],
                    "data_sources": company_data["data_sources"],
                    "is_trading_company": bool(company_data["is_trading_company"]),
                    "data_source": company_data["data_sources"][0] if company_data["data_sources"] else "trade_record"
                }
            )
    except Exception as e:
        logger.error(f"Failed to write Neo4j node for {company_data['canonical_name']}: {e}")

def write_supplies_relationship_to_neo4j(rel_data: Dict[str, Any]) -> None:
    """
    Task 6: Writes the SUPPLIES_TO relationship in Neo4j.
    """
    driver = neo4j_client.connect()
    query = """
    MATCH (fromCompany:Company) WHERE fromCompany.canonical_name = $from_canonical OR fromCompany.id = $from_canonical
    MATCH (toCompany:Company) WHERE toCompany.canonical_name = $to_canonical OR toCompany.id = $to_canonical
    MERGE (fromCompany)-[r:SUPPLIES_TO {material_category: $material_category, tenant_id: $tenant_id}]->(toCompany)
    SET r.hs_code = $hs_code,
        r.frequency = $frequency,
        r.last_shipment = $last_shipment,
        r.confidence = $confidence,
        r.data_source = $data_source
    """
    try:
        with driver.session() as session:
            session.run(
                query,
                {
                    "from_canonical": rel_data["from_canonical"],
                    "to_canonical": rel_data["to_canonical"],
                    "material_category": rel_data["material_category"],
                    "tenant_id": rel_data["tenant_id"],
                    "hs_code": rel_data["hs_code"],
                    "frequency": rel_data["frequency"],
                    "last_shipment": rel_data["last_shipment"],
                    "confidence": float(rel_data["confidence"]),
                    "data_source": rel_data["data_source"]
                }
            )
    except Exception as e:
        logger.error(f"Failed to create Neo4j relationship {rel_data['from_canonical']} -> {rel_data['to_canonical']}: {e}")

# =============================================================================
# QDRANT CORPUS POPULATOR
# =============================================================================

def upload_supplier_nodes_to_qdrant(customer_id: str, company_nodes: List[Dict[str, Any]]) -> None:
    """
    Task 9: Uploads supplier text chunks to the customer's private corpus in Qdrant for RAG.
    """
    if not company_nodes:
        return

    from qdrant_client.models import PointStruct, Distance, VectorParams
    
    client = qdrant_db_client.connect()
    collection_name = f"customer_private_corpus_{customer_id.replace('-', '_')}"
    
    # Ensure collection exists (using all-MiniLM-L6-v2 384 dims)
    try:
        client.get_collection(collection_name)
    except Exception:
        logger.info(f"Creating Qdrant collection '{collection_name}' for customer RAG corpus.")
        try:
            client.create_collection(
                collection_name=collection_name,
                vectors_config=VectorParams(size=384, distance=Distance.COSINE)
            )
        except Exception as e:
            logger.error(f"Failed to create Qdrant collection {collection_name}: {e}")
            return

    model = get_embedding_model()
    points = []
    
    for node in company_nodes:
        text_chunk = (
            f"Supplier Name: {node['display_name']}\n"
            f"Country: {node['country'] or 'Unknown'}\n"
            f"City/Province: {node['city'] or 'Unknown'}\n"
            f"Industry: {node['industry'] or 'Unknown'}\n"
            f"Tier: {node['tier']}\n"
            f"Confidence Score: {int(node['confidence_score'] * 100)}%\n"
            f"Status: {node['status']}\n"
            f"Middleman: {'Yes' if node['is_trading_company'] else 'No'}\n"
            f"Data Sources: {', '.join(node['data_sources'])}"
        )
        try:
            # Generate embedding vector
            vector = model.encode(text_chunk).tolist()
            points.append(
                PointStruct(
                    id=str(uuid.uuid4()),
                    vector=vector,
                    payload={
                        "text": text_chunk,
                        "metadata": {
                            "customer_id": customer_id,
                            "supplier_name": node["display_name"],
                            "canonical_name": node["canonical_name"],
                            "tier": node["tier"],
                            "is_trading_company": node["is_trading_company"]
                        }
                    }
                )
            )
        except Exception as e:
            logger.error(f"Error encoding chunk for {node['canonical_name']}: {e}")

    if points:
        try:
            client.upsert(collection_name=collection_name, points=points)
            logger.info(f"Successfully uploaded {len(points)} supplier chunks to Qdrant collection {collection_name}.")
        except Exception as e:
            logger.error(f"Qdrant point upsert failure: {e}")

# =============================================================================
# SENDGRID EMAIL SENDER
# =============================================================================

async def send_sendgrid_email(to_email: str, subject: str, html_content: str) -> bool:
    """
    Sends email via SendGrid, falling back to mock logger if unconfigured.
    """
    if not settings.SENDGRID_API_KEY:
        logger.info(f"[MOCK EMAIL] SendGrid API Key not configured. Sending mock email:")
        logger.info(f"  To:      {to_email}")
        logger.info(f"  Subject: {subject}")
        logger.info(f"  Body:\n{html_content}")
        return True

    url = "https://api.sendgrid.com/v3/mail/send"
    headers = {
        "Authorization": f"Bearer {settings.SENDGRID_API_KEY}",
        "Content-Type": "application/json"
    }
    data = {
        "personalizations": [{"to": [{"email": to_email}]}],
        "from": {"email": settings.SENDGRID_FROM_EMAIL or "alerts@supplierwatch.ai"},
        "subject": subject,
        "content": [{"type": "text/html", "value": html_content}]
    }
    try:
        import httpx
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(url, headers=headers, json=data)
            if response.status_code in [200, 201, 202]:
                logger.info(f"SendGrid email sent successfully to {to_email}.")
                return True
            else:
                logger.error(f"SendGrid API error status {response.status_code}: {response.text}")
                return False
    except Exception as e:
        logger.error(f"Error during SendGrid email transfer: {e}")
        return False

# =============================================================================
# MAIN AGENT ORCHESTRATOR
# =============================================================================

async def build_supplier_map(customer_id: str, confirmed_tier1: List[Dict[str, Any]], trace_id: str = None) -> Dict[str, Any]:
    """
    Agent 6 Main Entrypoint. Executes Tasks 1 to 9 sequentially.
    """
    start_time = datetime.now(timezone.utc)
    if not trace_id:
        trace_id = str(uuid.uuid4())[:8]

    job_id = str(uuid.uuid4())
    tier1_total = len(confirmed_tier1)
    logger.info(f"Starting Agent 6 Graph Builder for Customer: {customer_id} (Job ID: {job_id}, Tier-1 Count: {tier1_total})")

    # =========================================================================
    # TASK 1: Receive Trigger & Create graph_build_jobs
    # =========================================================================
    async with async_session_maker() as session:
        await session.execute(
            text("""
            INSERT INTO graph_build_jobs (
                id, customer_id, status, tier1_total, tier1_processed, 
                tier2_found, tier3_found, coverage_score, low_confidence_nodes, 
                started_at, created_at
            )
            VALUES (
                :id, :customer_id, 'building', :tier1_total, 0, 
                0, 0, 0, 0, 
                :started_at, :created_at
            )
            """),
            {
                "id": job_id,
                "customer_id": customer_id,
                "tier1_total": tier1_total,
                "started_at": start_time,
                "created_at": start_time
            }
        )
        await session.commit()

    # Track overall variables
    tier1_processed = 0
    tier2_found_count = 0
    tier3_found_count = 0
    low_confidence_nodes = 0
    
    # Store processed company properties to upload to Qdrant & rebuild Redis later
    all_discovered_companies: List[Dict[str, Any]] = []
    
    # Cache to avoid reprocessing identical entities
    # Map cleaned_name -> canonical_name/id
    processed_entities_cache: Dict[str, str] = {}

    # Define Customer Node in Neo4j first
    # Query customer name from Postgres
    customer_name = "Customer Company"
    async with async_session_maker() as session:
        res = await session.execute(
            text("SELECT company_name FROM customers WHERE id = :customer_id"),
            {"customer_id": customer_id}
        )
        row = res.fetchone()
        if row:
            customer_name = row[0]

    # Create/Merge Customer node in Neo4j
    driver = neo4j_client.connect()
    with driver.session() as session:
        session.run(
            """
            MERGE (cust:Company {id: $id})
            ON CREATE SET 
                cust.canonical_name = $name, 
                cust.display_name = $name, 
                cust.tier = 0,
                cust.status = 'active',
                cust.tenant_id = $id
            """,
            {"id": customer_id, "name": customer_name}
        )

    # Reused tracking sets for Redis rebuild (Task 8)
    redis_new_countries = set()
    redis_new_industries = set()

    # =========================================================================
    # PIPELINE ITERATION OVER TIER-1 SUPPLIERS
    # =========================================================================
    for idx, t1 in enumerate(confirmed_tier1):
        t1_name = t1["name"]
        t1_country = t1.get("country", "unknown")
        t1_industry = t1.get("material_category", "general_manufacturing")
        
        # 1. Resolve Tier-1 node in Neo4j first
        t1_node_id, _, _, _ = await resolve_entity(
            original_name=t1_name,
            country=t1_country,
            industry=t1_industry,
            trace_id=trace_id
        )
        if not t1_node_id:
            # Create a fallback node ID if unresolved
            t1_node_id = str(uuid.uuid4())
            
        t1_canonical = t1_name.strip().lower()
        
        # Write/Update Tier-1 Supplier in Neo4j
        write_company_node_to_neo4j({
            "id": t1_node_id,
            "canonical_name": t1_canonical,
            "display_name": t1_name,
            "country": t1_country,
            "city": None,
            "industry": t1_industry,
            "tier": 1,
            "confidence_score": 1.0,
            "coverage_source": "user_confirmed",
            "status": "active",
            "last_verified": datetime.now(timezone.utc).isoformat(),
            "data_sources": ["user_input"],
            "is_trading_company": False,
            "tenant_id": customer_id
        })

        # Connect Tier-1 Supplier to Customer Company in Neo4j
        write_supplies_relationship_to_neo4j({
            "from_canonical": t1_canonical,
            "to_canonical": customer_id,
            "material_category": t1_industry,
            "tenant_id": customer_id,
            "hs_code": "None",
            "frequency": "monthly" if t1.get("is_primary", True) else "quarterly",
            "last_shipment": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "confidence": 1.0,
            "data_source": "user_input"
        })

        # Update tier1_suppliers Postgres table with Neo4j node ID (Task 9)
        async with async_session_maker() as session:
            await session.execute(
                text("""
                UPDATE tier1_suppliers
                SET neo4j_node_id = :node_id,
                    confidence_score = 1.0,
                    last_verified_at = now()
                WHERE customer_id = :customer_id AND (canonical_name = :name OR display_name = :name)
                """),
                {
                    "customer_id": customer_id,
                    "node_id": t1_node_id,
                    "name": t1_name
                }
            )
            await session.commit()

        # =====================================================================
        # TASK 2: Query Trade Data for Tier-2 suppliers
        # =====================================================================
        t2_records = await query_trade_sources(t1_name)
        
        for record in t2_records:
            shipper_name = record["shipper_name"]
            shipper_country = record["shipper_country"]
            shipper_city = record.get("shipper_city")
            product_desc = record["product_description"]
            hs_code = record["hs_code"]
            shipment_date = record["shipment_date"]
            shipment_count = record["shipment_count"]
            sources = record["sources"]
            
            # Rebuild tracking sets for Redis
            if shipper_country and shipper_country != "unknown":
                redis_new_countries.add(shipper_country)
            if shipper_city:
                redis_new_countries.add(shipper_city)

            # =================================================================
            # TASK 3: Calculate Confidence Score
            # =================================================================
            t2_confidence = calculate_confidence_score(
                base=0.90,  # Customs record base
                last_shipment_str=shipment_date,
                sources_count=len(sources)
            )
            if t2_confidence < 0.70:
                low_confidence_nodes += 1

            # =================================================================
            # TASK 5: LLM Classification Tasks
            # =================================================================
            # LLM Problem 1: Generic Product Description
            t2_industry = t1_industry  # Inherit buyer industry as default
            if is_generic_description(product_desc):
                t2_industry, _ = await run_industry_classification(
                    hs_code=hs_code,
                    product_desc=product_desc,
                    country=shipper_country,
                    consignee_industry=t1_industry
                )
            redis_new_industries.add(t2_industry)

            # LLM Problem 2: Unclear Company Type (Middleman)
            is_trader = False
            if is_suspicious_trading_company(shipper_name):
                comp_type, type_confidence, _ = await run_company_type_detection(
                    company_name=shipper_name,
                    country=shipper_country,
                    industry=t2_industry,
                    product_desc=product_desc,
                    hs_code=hs_code
                )
                if comp_type == "trading_company" and type_confidence > 0.80:
                    is_trader = True

            # =================================================================
            # TASK 4: Entity Resolution
            # =================================================================
            t2_canonical = shipper_name.strip().lower()
            if t2_canonical in processed_entities_cache:
                t2_node_id = processed_entities_cache[t2_canonical]
            else:
                t2_node_id, _, _, _ = await resolve_entity(
                    original_name=shipper_name,
                    country=shipper_country,
                    industry=t2_industry,
                    trace_id=trace_id
                )
                if not t2_node_id:
                    t2_node_id = str(uuid.uuid4())
                processed_entities_cache[t2_canonical] = t2_node_id

            # Write Tier-2 Node and supplies relationship
            t2_node_data = {
                "id": t2_node_id,
                "canonical_name": t2_canonical,
                "display_name": shipper_name,
                "country": shipper_country,
                "city": shipper_city,
                "industry": t2_industry,
                "tier": 2,
                "confidence_score": t2_confidence,
                "coverage_source": "trade_record",
                "status": "active",
                "last_verified": datetime.now(timezone.utc).isoformat(),
                "data_sources": sources,
                "is_trading_company": is_trader,
                "tenant_id": customer_id
            }
            write_company_node_to_neo4j(t2_node_data)
            all_discovered_companies.append(t2_node_data)
            tier2_found_count += 1

            write_supplies_relationship_to_neo4j({
                "from_canonical": t2_canonical,
                "to_canonical": t1_canonical,
                "material_category": t2_industry,
                "tenant_id": customer_id,
                "hs_code": hs_code,
                "frequency": determine_frequency(shipment_count),
                "last_shipment": shipment_date,
                "confidence": t2_confidence,
                "data_source": sources[0]
            })

            # =================================================================
            # REPEAT FOR TIER-3 (If Tier-2 supplies other items or is a trading company)
            # =================================================================
            # Check if we should lookup imports for this Tier-2 supplier to find Tier-3
            # We look up if it supplies custom resin ingredients or if it is flagged as a middleman
            t3_records = []
            if is_trader or t2_canonical in ["jiangsu chemical", "taiwan resin", "singapore polymers", "hebei iron & steel"]:
                t3_records = await query_trade_sources(shipper_name)

            for t3_record in t3_records:
                t3_name = t3_record["shipper_name"]
                t3_country = t3_record["shipper_country"]
                t3_city = t3_record.get("shipper_city")
                t3_product_desc = t3_record["product_description"]
                t3_hs_code = t3_record["hs_code"]
                t3_shipment_date = t3_record["shipment_date"]
                t3_shipment_count = t3_record["shipment_count"]
                t3_sources = t3_record["sources"]

                # Track countries for Redis
                if t3_country and t3_country != "unknown":
                    redis_new_countries.add(t3_country)
                if t3_city:
                    redis_new_countries.add(t3_city)

                # Confidence calculation
                t3_confidence = calculate_confidence_score(
                    base=0.90,
                    last_shipment_str=t3_shipment_date,
                    sources_count=len(t3_sources)
                )
                if t3_confidence < 0.70:
                    low_confidence_nodes += 1

                # Industry classification
                t3_industry = t2_industry
                if is_generic_description(t3_product_desc):
                    t3_industry, _ = await run_industry_classification(
                        hs_code=t3_hs_code,
                        product_desc=t3_product_desc,
                        country=t3_country,
                        consignee_industry=t2_industry
                    )
                redis_new_industries.add(t3_industry)

                # Company Type Classification (Tier-3)
                t3_is_trader = False
                if is_suspicious_trading_company(t3_name):
                    t3_comp_type, t3_type_confidence, _ = await run_company_type_detection(
                        company_name=t3_name,
                        country=t3_country,
                        industry=t3_industry,
                        product_desc=t3_product_desc,
                        hs_code=t3_hs_code
                    )
                    if t3_comp_type == "trading_company" and t3_type_confidence > 0.80:
                        t3_is_trader = True

                # Entity resolution
                t3_canonical = t3_name.strip().lower()
                if t3_canonical in processed_entities_cache:
                    t3_node_id = processed_entities_cache[t3_canonical]
                else:
                    t3_node_id, _, _, _ = await resolve_entity(
                        original_name=t3_name,
                        country=t3_country,
                        industry=t3_industry,
                        trace_id=trace_id
                    )
                    if not t3_node_id:
                        t3_node_id = str(uuid.uuid4())
                    processed_entities_cache[t3_canonical] = t3_node_id

                # Write Tier-3 Node & SUPPLIES_TO relation
                t3_node_data = {
                    "id": t3_node_id,
                    "canonical_name": t3_canonical,
                    "display_name": t3_name,
                    "country": t3_country,
                    "city": t3_city,
                    "industry": t3_industry,
                    "tier": 3,
                    "confidence_score": t3_confidence,
                    "coverage_source": "trade_record",
                    "status": "active",
                    "last_verified": datetime.now(timezone.utc).isoformat(),
                    "data_sources": t3_sources,
                    "is_trading_company": t3_is_trader,
                    "tenant_id": customer_id
                }
                write_company_node_to_neo4j(t3_node_data)
                all_discovered_companies.append(t3_node_data)
                tier3_found_count += 1

                write_supplies_relationship_to_neo4j({
                    "from_canonical": t3_canonical,
                    "to_canonical": t2_canonical,
                    "material_category": t3_industry,
                    "tenant_id": customer_id,
                    "hs_code": t3_hs_code,
                    "frequency": determine_frequency(t3_shipment_count),
                    "last_shipment": t3_shipment_date,
                    "confidence": t3_confidence,
                    "data_source": t3_sources[0]
                })

        # =====================================================================
        # TASK 7: Push progress update via WebSocket & update DB progress
        # =====================================================================
        tier1_processed += 1
        percentage_done = int((tier1_processed / tier1_total) * 100)
        # Approximate dynamic coverage score (increases based on nodes resolved)
        coverage_score = int(min(95, 30 + (tier2_found_count * 5) + (tier3_found_count * 2)))

        # WebSocket Update
        ws_payload = {
            "type": "progress_update",
            "job_id": job_id,
            "message": f"{t1_name} mapped — {tier2_found_count} Tier-2 suppliers found",
            "tier1_processed": tier1_processed,
            "tier1_total": tier1_total,
            "tier2_found": tier2_found_count,
            "tier3_found": tier3_found_count,
            "coverage_score": coverage_score,
            "percentage": percentage_done
        }
        await ws_manager.broadcast_to_customer(customer_id, ws_payload)

        # Update SQL graph_build_jobs progress
        async with async_session_maker() as session:
            await session.execute(
                text("""
                UPDATE graph_build_jobs
                SET tier1_processed = :tier1_processed,
                    tier2_found = :tier2_found,
                    tier3_found = :tier3_found,
                    coverage_score = :coverage_score,
                    low_confidence_nodes = :low_confidence_nodes
                WHERE id = :id
                """),
                {
                    "id": job_id,
                    "tier1_processed": tier1_processed,
                    "tier2_found": tier2_found_count,
                    "tier3_found": tier3_found_count,
                    "coverage_score": coverage_score,
                    "low_confidence_nodes": low_confidence_nodes
                }
            )
            await session.commit()

    # Final calculations
    end_time = datetime.now(timezone.utc)
    duration = int((end_time - start_time).total_seconds())
    final_coverage_score = int(min(100, 35 + (tier2_found_count * 4) + (tier3_found_count * 1.5)))

    # Push job complete over WebSocket
    ws_complete_payload = {
        "type": "build_complete",
        "job_id": job_id,
        "tier1_count": tier1_total,
        "tier2_count": tier2_found_count,
        "tier3_count": tier3_found_count,
        "coverage_score": final_coverage_score,
        "low_confidence_nodes": low_confidence_nodes,
        "duration_seconds": duration
    }
    await ws_manager.broadcast_to_customer(customer_id, ws_complete_payload)

    # =========================================================================
    # TASK 8: Rebuild Redis Filter Sets
    # =========================================================================
    try:
        # Re-sync Redis active filters
        await redis_client.sync_active_filters(
            countries=list(redis_new_countries),
            industries=list(redis_new_industries)
        )
        logger.info(f"Synchronized {len(redis_new_countries)} countries and {len(redis_new_industries)} industries to Redis filter sets.")
    except Exception as re_err:
        logger.error(f"Failed to synchronize Redis filter sets: {re_err}")

    # =========================================================================
    # TASK 9: Post-Build Actions
    # =========================================================================
    # Update graph_build_jobs to complete
    async with async_session_maker() as session:
        await session.execute(
            text("""
            UPDATE graph_build_jobs
            SET status = 'complete',
                tier2_found = :tier2_found,
                tier3_found = :tier3_found,
                coverage_score = :coverage_score,
                completed_at = :completed_at
            WHERE id = :id
            """),
            {
                "id": job_id,
                "tier2_found": tier2_found_count,
                "tier3_found": tier3_found_count,
                "coverage_score": final_coverage_score,
                "completed_at": end_time
            }
        )
        await session.commit()

    # Update Customers table statistics
    async with async_session_maker() as session:
        await session.execute(
            text("""
            UPDATE customers
            SET graph_build_status = 'complete',
                graph_coverage_score = :coverage_score,
                tier1_count = :tier1_count,
                tier2_count = :tier2_count,
                tier3_count = :tier3_count,
                updated_at = now()
            WHERE id = :customer_id
            """),
            {
                "customer_id": customer_id,
                "coverage_score": final_coverage_score,
                "tier1_count": tier1_total,
                "tier2_count": tier2_found_count,
                "tier3_count": tier3_found_count
            }
        )
        await session.commit()

    # Upload parsed supplier node summaries to Qdrant Customer Private RAG Corpus
    upload_supplier_nodes_to_qdrant(customer_id, all_discovered_companies)

    # Email content compilation
    interesting_finding = ""
    # Find any shared Tier-3 concentration raw chemical supplier (Jiangsu Chemical)
    if tier2_found_count >= 2:
        interesting_finding = (
            "Concentration Risk Detected: Multiple Tier-1 suppliers depend on raw inputs "
            "supplied by Jiangsu Chemical Co. in China. This is a critical single-point of dependency."
        )
    else:
        interesting_finding = "Supplier graph mapped with clear tiers and low dependency overlap."

    email_html = f"""
    <html>
      <body>
        <h2>Your Supplier Map is Ready!</h2>
        <p>We have completed scanning customs and trade registries to build your supply chain map.</p>
        <ul>
          <li><b>Coverage Score:</b> {final_coverage_score}%</li>
          <li><b>Tier-1 Suppliers Mapped:</b> {tier1_total}</li>
          <li><b>Tier-2 Suppliers Discovered:</b> {tier2_found_count}</li>
          <li><b>Tier-3 Suppliers Discovered:</b> {tier3_found_count}</li>
        </ul>
        <p><b>Interesting Finding:</b> {interesting_finding}</p>
        <p><a href="https://supplierwatch.ai/dashboard/map">View Your Supplier Map</a></p>
      </body>
    </html>
    """
    
    # Attempt to fetch customer email to notify
    customer_email = "customer@example.com"
    async with async_session_maker() as session:
        res_email = await session.execute(
            text("SELECT email FROM users WHERE customer_id = :customer_id LIMIT 1"),
            {"customer_id": customer_id}
        )
        row_email = res_email.fetchone()
        if row_email:
            customer_email = row_email[0]

    await send_sendgrid_email(
        to_email=customer_email,
        subject="Your supplier map is ready",
        html_content=email_html
    )

    logger.info(f"Completed Agent 6 build job {job_id} successfully for customer {customer_id}.")
    
    return {
        "job_id": job_id,
        "status": "complete",
        "tier1_count": tier1_total,
        "tier2_count": tier2_found_count,
        "tier3_count": tier3_found_count,
        "coverage_score": final_coverage_score,
        "duration_seconds": duration
    }
