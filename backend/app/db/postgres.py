import httpx
import json
from datetime import datetime
from typing import Optional
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy import text
from supabase import create_client, Client
from app.core.config import settings

# =============================================================================
# DATABASE ENGINE & SESSION SETUP
# =============================================================================

# Centralized SQLAlchemy Async Engine initialization using the resolved postgres URL
engine = create_async_engine(settings.postgres_url_resolved, echo=False)
async_session_maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

# =============================================================================
# CONNECTION & STATUS MONITORING HELPERS
# =============================================================================

async def check_postgres_connection() -> bool:
    """
    Checks connectivity to the PostgreSQL database using SQLAlchemy.
    Used for application startup health checks and status diagnostics.
    """
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception as e:
        print(f"PostgreSQL Connection Error: {e}")
        return False

def get_supabase_client() -> Client:
    """
    Initializes and returns the Supabase GoTrue/API client.
    Used across different modules to interact with Supabase service endpoints.
    """
    return create_client(settings.SUPABASE_URL, settings.SUPABASE_ANON_KEY)

def check_supabase_connection() -> bool:
    """
    Verifies that the Supabase REST API endpoint is responsive.
    Used during startup diagnostics to check API reachability.
    """
    try:
        if "your-project.supabase.co" in settings.SUPABASE_URL:
            raise ValueError("SUPABASE_URL is configured as a placeholder.")
            
        response = httpx.get(f"{settings.SUPABASE_URL}/rest/v1/", headers={
            "apikey": settings.SUPABASE_ANON_KEY,
            "Authorization": f"Bearer {settings.SUPABASE_ANON_KEY}"
        }, timeout=5.0)
        
        if response.status_code in [200, 201, 204] or (response.status_code == 401 and "service_role" in response.text):
            return True
        else:
            print(f"Supabase API returned unexpected status code: {response.status_code}, Body: {response.text}")
            return False
    except Exception as e:
        print(f"Supabase Connection Error: {e}")
        return False

# =============================================================================
# AGENT 1 (INGESTION AGENT) DATABASE HELPERS
# =============================================================================

async def check_event_exists(article_id: str) -> bool:
    """
    Checks if a news article has already been ingested.
    Queries the processed_events table by article_id.
    """
    async with async_session_maker() as session:
        result = await session.execute(
            text("SELECT 1 FROM processed_events WHERE article_id = :article_id"),
            {"article_id": article_id}
        )
        return result.scalar() is not None

async def insert_processed_event(
    article_id: str,
    status: str,
    source: str,
    title: str,
    url: str,
    published_at: datetime,
    trace_id: str = None
) -> None:
    """
    Saves a newly ingested article header record into the processed_events table.
    If the article already exists, it updates the status and trace_id for traceability.
    """
    async with async_session_maker() as session:
        await session.execute(
            text("""
            INSERT INTO processed_events (article_id, status, source, title, url, published_at, trace_id)
            VALUES (:article_id, :status, :source, :title, :url, :published_at, :trace_id)
            ON CONFLICT (article_id) DO UPDATE SET status = EXCLUDED.status, trace_id = EXCLUDED.trace_id
            """),
            {
                "article_id": article_id,
                "status": status,
                "source": source,
                "title": title if title else "",
                "url": url,
                "published_at": published_at,
                "trace_id": trace_id
            }
        )
        await session.commit()

async def insert_risk_score(
    entity_id: str,
    entity_type: str,
    metric: str,
    value: float,
    measured_at: datetime,
    source: str = None,
    trace_id: str = None
) -> None:
    """
    Saves calculated metrics (e.g. congestion_score, risk_score) into risk_scores table.
    This timeseries table stores historical metrics for companies, regions, and ports.
    """
    async with async_session_maker() as session:
        await session.execute(
            text("""
            INSERT INTO risk_scores (time, entity_id, entity_type, metric, value, source, trace_id)
            VALUES (:time, :entity_id, :entity_type, :metric, :value, :source, :trace_id)
            """),
            {
                "time": measured_at,
                "entity_id": entity_id,
                "entity_type": entity_type,
                "metric": metric,
                "value": float(value),
                "source": source,
                "trace_id": trace_id
            }
        )
        await session.commit()

# =============================================================================
# AGENT 2 (CLASSIFICATION & EXTRACTION AGENT) DATABASE HELPERS
# =============================================================================

async def update_classified_event(
    article_id: str,
    status: str,
    event_type: str = None,
    severity: int = None,
    confidence: float = None,
    location_country: str = None,
    location_city: str = None,
    affected_entity: str = None,
    entity_type: str = None,
    raw_text: str = None
) -> None:
    """
    Updates the classified article record with parsed event structured fields.
    Updates event category, severity, confidence, entity names, and location fields.
    """
    async with async_session_maker() as session:
        await session.execute(
            text("""
            UPDATE processed_events
            SET status = :status,
                event_type = :event_type,
                severity = :severity,
                confidence = :confidence,
                location_country = :location_country,
                location_city = :location_city,
                affected_entity = :affected_entity,
                entity_type = :entity_type,
                raw_text = :raw_text,
                processed_at = now()
            WHERE article_id = :article_id
            """),
            {
                "article_id": article_id,
                "status": status,
                "event_type": event_type,
                "severity": severity,
                "confidence": confidence,
                "location_country": location_country[:3] if location_country else None,
                "location_city": location_city[:100] if location_city else None,
                "affected_entity": affected_entity[:200] if affected_entity else None,
                "entity_type": entity_type[:50] if entity_type else None,
                "raw_text": raw_text,
            }
        )
        await session.commit()

# =============================================================================
# AGENT 3 (ENTITY RESOLUTION AGENT) DATABASE HELPERS
# =============================================================================

async def insert_entity_review_queue(
    original_name: str,
    country: str,
    industry: str,
    candidates: list,
    trace_id: str,
    best_match_score: Optional[float] = None,
    resolution_method: Optional[str] = None
) -> None:
    """
    Queues ambiguous/unresolved entities for human review.
    Inserts a record with status 'pending', candidate scores, and best match details to Supabase DB.
    """
    async with async_session_maker() as session:
        await session.execute(
            text("""
            INSERT INTO entity_review_queue (
                original_name, country, industry, candidates, trace_id, status, best_match_score, resolution_method
            )
            VALUES (
                :original_name, :country, :industry, :candidates, :trace_id, 'pending', :best_match_score, :resolution_method
            )
            """),
            {
                "original_name": original_name,
                "country": country[:3] if country else None,
                "industry": industry[:100] if industry else None,
                "candidates": json.dumps(candidates) if candidates else "[]",
                "trace_id": trace_id[:8] if trace_id else None,
                "best_match_score": best_match_score,
                "resolution_method": resolution_method[:50] if resolution_method else None
            }
        )
        await session.commit()
