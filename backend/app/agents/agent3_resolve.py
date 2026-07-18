import re
import json
import asyncio
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List, Tuple

from app.core.config import settings
from app.core.logging import get_logger
from app.db.redis import redis_client
from app.db.postgres import insert_entity_review_queue
from app.db.neo4j import neo4j_client
from app.db.qdrant import qdrant_db_client
from app.services.gemini import gemini_service
from app.services.embeddings import get_embedding_model
from app.core.utils import safety_parse_json
from app.models.schemas import EntityResolution
from app.prompts.agent3 import PROMPT_3_SYSTEM, PROMPT_3_USER_TEMPLATE

logger = get_logger("agent3_resolve")

def clean_company_name(name: str) -> str:
    """
    Normalizes company name by stripping legal suffixes, lowercase, punctuation, and extra whitespace.
    """
    if not name:
        return ""
    
    cleaned = name.lower().strip()
    
    # Strip legal suffixes
    suffixes_regex = r"\b(co|corp|corporation|inc|incorporated|ltd|limited|llc|gmbh|pvt|pte|plc|co\s+ltd|pte\s+ltd|pvt\s+ltd)\b"
    cleaned = re.sub(suffixes_regex, "", cleaned)
    
    # Remove punctuation
    cleaned = re.sub(r"[^\w\s]", "", cleaned)
    
    # Remove extra spaces
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    
    return cleaned

# =============================================================================
# LAYER 2: FUZZY MATCHING (RAPIDFUZZ)
# =============================================================================

def fuzzy_match_candidates(cleaned_name: str, candidates: List[dict]) -> List[dict]:
    """
    Calculates RapidFuzz similarity ratios between the cleaned name and candidate names/aliases.
    """
    from rapidfuzz import fuzz
    scored_candidates = []
    
    for c in candidates:
        name_score = fuzz.token_sort_ratio(cleaned_name, clean_company_name(c.get("canonical_name", "")))
        
        # Check aliases
        alias_scores = [
            fuzz.token_sort_ratio(cleaned_name, clean_company_name(alias))
            for alias in c.get("aliases", []) if alias
        ]
        
        max_score = max([name_score] + alias_scores)
        scored_candidates.append({**c, "score": max_score})
        
    # Sort descending by score
    scored_candidates.sort(key=lambda x: x["score"], reverse=True)
    return scored_candidates

# =============================================================================
# AGENT TIRED RESOLUTION LOGIC
# =============================================================================

async def resolve_entity(
    original_name: str, 
    country: Optional[str] = None, 
    industry: Optional[str] = None,
    trace_id: Optional[str] = None
) -> Tuple[Optional[str], float, str, str]:
    """
    Tiered Entity Resolution Pipeline.
    Returns: (resolved_node_id, confidence, method, match_type)
    """
    logger.info(f"Resolving entity: '{original_name}' (Country: {country}, Industry: {industry})")
    
    cleaned_name = clean_company_name(original_name)
    if not cleaned_name:
        return None, 0.0, "layer_1", "new_node"

    # -------------------------------------------------------------------------
    # LAYER 1: Exact Match (Neo4j)
    # -------------------------------------------------------------------------
    try:
        exact_match = neo4j_client.find_exact_company_match(cleaned_name)
        if exact_match:
            node_id = exact_match.get("node_id")
            logger.info(f"Layer 1: Exact match found in Neo4j. ID: {node_id}")
            # Bypassed write/insert (Update timestamp/aliases bypassed)
            logger.info(f"[BYPASS] Neo4j node update bypassed for node {node_id}")
            return str(node_id), 1.0, "layer_1", "auto_merge"
    except Exception as e:
        logger.warning(f"Neo4j exact match query error: {e}")

    # -------------------------------------------------------------------------
    # LAYER 2: Fuzzy Matching (RapidFuzz)
    # -------------------------------------------------------------------------
    candidates = []
    try:
        candidates = neo4j_client.get_all_companies()
    except Exception as e:
        logger.warning(f"Failed to fetch fuzzy candidates from Neo4j: {e}")
        
    scored_candidates = fuzzy_match_candidates(cleaned_name, candidates)
    
    # Check top candidate
    if scored_candidates:
        top_candidate = scored_candidates[0]
        score = top_candidate["score"]
        node_id = top_candidate["node_id"]
        
        if score >= 90:
            logger.info(f"Layer 2: High confidence fuzzy match ({score}%). ID: {node_id}")
            logger.info(f"[BYPASS] Neo4j node update bypassed for node {node_id}")
            return str(node_id), float(score / 100.0), "layer_2", "auto_merge"
        elif 70 <= score <= 89:
            logger.info(f"Layer 2: Soft link fuzzy match ({score}%). ID: {node_id}")
            logger.info(f"[BYPASS] Neo4j node update bypassed for node {node_id}")
            return str(node_id), float(score / 100.0), "layer_2", "soft_link"
        elif 50 <= score <= 69:
            # Ambiguous match range -> Proceed to LLM Disambiguation directly
            logger.info(f"Layer 2: Ambiguous fuzzy match ({score}%). Routing directly to LLM disambiguation.")
            return await run_llm_disambiguation(original_name, country, industry, scored_candidates[:5], trace_id, resolution_method="layer_2")

    # -------------------------------------------------------------------------
    # LAYER 3: Vector Embeddings (Qdrant)
    # -------------------------------------------------------------------------
    logger.info("Layer 3: Querying Qdrant vector embeddings...")
    embedding_candidates = []
    try:
        model = get_embedding_model()
        query_text = f"{cleaned_name} {country or ''} {industry or ''}".strip()
        vector = model.encode(query_text).tolist()
        
        # Search collection 'global_supply_chain_buffer'
        embedding_candidates = qdrant_db_client.search_company_embeddings(vector, limit=5)
    except Exception as e:
        logger.warning(f"Qdrant vector search failed: {e}")

    if embedding_candidates:
        top_embed = embedding_candidates[0]
        sim_score = top_embed["score"]
        node_id = top_embed["node_id"]
        
        if sim_score >= 0.85:
            logger.info(f"Layer 3: High similarity embedding match ({sim_score:.2f}). ID: {node_id}")
            logger.info(f"[BYPASS] Neo4j node update bypassed for node {node_id}")
            return str(node_id), float(sim_score), "layer_3", "auto_merge"
        elif 0.75 <= sim_score <= 0.84:
            logger.info(f"Layer 3: Soft link embedding match ({sim_score:.2f}). ID: {node_id}")
            logger.info(f"[BYPASS] Neo4j node update bypassed for node {node_id}")
            return str(node_id), float(sim_score), "layer_3", "soft_link"
        else:
            # Low embedding similarity -> proceed to LLM disambiguation
            logger.info(f"Layer 3: Low embedding similarity ({sim_score:.2f}). Routing to LLM disambiguation.")
            # Map embedding candidates to standard candidates
            return await run_llm_disambiguation(original_name, country, industry, embedding_candidates, trace_id, resolution_method="layer_3")

    # No match anywhere -> Create new node (bypassed)
    logger.info(f"No matches found. Creating new Company node logic triggered for '{cleaned_name}'.")
    logger.info(f"[BYPASS] Neo4j node creation bypassed for brand new node '{cleaned_name}'")
    return None, 0.5, "layer_1", "new_node"

# =============================================================================
# LLM DISAMBIGUATION STEP
# =============================================================================

async def run_llm_disambiguation(
    original_name: str,
    country: Optional[str],
    industry: Optional[str],
    candidates: List[dict],
    trace_id: Optional[str],
    resolution_method: Optional[str] = None
) -> Tuple[Optional[str], float, str, str]:
    """
    Calls Gemini to resolve an ambiguous company identity against a candidates list.
    """
    logger.info("Executing LLM Disambiguation step with Gemini...")
    
    # Format candidates list
    candidates_str = ""
    for idx, c in enumerate(candidates, 1):
        candidates_str += f"{idx}. node_id: {c.get('node_id')}\n"
        candidates_str += f"   canonical_name: {c.get('canonical_name')}\n"
        candidates_str += f"   country: {c.get('country') or 'null'}\n"
        candidates_str += f"   city: {c.get('city') or 'null'}\n"
        candidates_str += f"   industry: {c.get('industry') or 'null'}\n"
        candidates_str += f"   aliases: {c.get('aliases', [])}\n\n"

    user_prompt = PROMPT_3_USER_TEMPLATE.format(
        extracted_name=original_name,
        extracted_country=country or "null",
        extracted_industry=industry or "null",
        candidates_list=candidates_str
    )

    try:
        raw_response = await gemini_service.generate_json(PROMPT_3_SYSTEM, user_prompt)
        parsed = safety_parse_json(raw_response)
        
        resolution = None
        if parsed:
            try:
                resolution = EntityResolution.model_validate(parsed)
            except Exception as val_err:
                logger.error(f"Entity resolution validation failed: {val_err}")
                
        if resolution and resolution.match_found:
            matched_id = resolution.matched_node_id
            confidence = resolution.confidence
            reason = resolution.reason or ""
            
            if matched_id:
                if confidence >= 0.85:
                    logger.info(f"LLM Resolution: High confidence match resolved. ID: {matched_id}. Reason: {reason}")
                    logger.info(f"[BYPASS] Neo4j node update bypassed for node {matched_id}")
                    return str(matched_id), confidence, "llm_disambiguation", "auto_merge"
                elif 0.70 <= confidence <= 0.84:
                    logger.info(f"LLM Resolution: Soft link resolved. ID: {matched_id}. Reason: {reason}")
                    logger.info(f"[BYPASS] Neo4j node update bypassed for node {matched_id}")
                    return str(matched_id), confidence, "llm_disambiguation", "soft_link"
                    
            logger.info(f"LLM matched ID but confidence was too low ({confidence}). Sending to review queue.")
        else:
            logger.info("LLM determined no match found or validation failed. Sending to review queue.")
            
    except Exception as e:
        logger.error(f"Error calling LLM disambiguation: {e}")

    # Fallback: Send to Human Review Queue in PostgreSQL
    logger.info(f"Unresolved company '{original_name}' added to human review queue.")
    
    # Calculate best_match_score from candidates
    best_match_score = None
    if candidates:
        top_score = candidates[0].get("score")
        if top_score is not None:
            try:
                top_score = float(top_score)
                # Normalize fuzzy scores (0-100) to decimal (0.0-1.0)
                if top_score > 1.0:
                    best_match_score = top_score / 100.0
                else:
                    best_match_score = top_score
            except (TypeError, ValueError):
                pass

    try:
        await insert_entity_review_queue(
            original_name=original_name,
            country=country or "",
            industry=industry or "",
            candidates=candidates,
            trace_id=trace_id or "",
            best_match_score=best_match_score,
            resolution_method=resolution_method or "llm_disambiguation"
        )
    except Exception as db_err:
        logger.warning(f"PostgreSQL entity_review_queue insertion failed/skipped: {db_err}")

    return None, 0.0, "human_queue", "unresolved"

# =============================================================================
# CONSUMER WORKER DAEMON LOOP
# =============================================================================

async def start_consumer_worker():
    """
    Connects to Redis streams and processes classified events in a continuous worker loop.
    """
    logger.info("Starting Agent 3 Consumer Worker Daemon...")
    client = redis_client.get_client()
    
    group_name = "agent3_resolve_group"
    consumer_name = "agent3_resolve_consumer"
    stream_name = "queue:classified_events"
    
    # Create the consumer group if it does not exist
    try:
        await client.xgroup_create(stream_name, group_name, id="0", mkstream=True)
        logger.info(f"Created consumer group '{group_name}' for stream '{stream_name}'.")
    except Exception as e:
        if "BUSYGROUP" in str(e):
            logger.info(f"Consumer group '{group_name}' already exists.")
        else:
            logger.error(f"Failed to create consumer group: {e}")
            return

    while True:
        try:
            logger.info("Waiting for new classified events on Redis stream...")
            messages = await client.xreadgroup(
                groupname=group_name,
                consumername=consumer_name,
                streams={stream_name: ">"},
                count=1,
                block=5000
            )
            
            if not messages:
                await asyncio.sleep(1)
                continue
                
            for stream, event_list in messages:
                for msg_id, payload in event_list:
                    article_id = payload.get("article_id")
                    trace_id = payload.get("trace_id", "")
                    affected_entity = payload.get("affected_entity")
                    country = payload.get("country")
                    city = payload.get("city")
                    industry = payload.get("industry", "general_manufacturing")
                    event_type = payload.get("event_type", "unknown")
                    severity = payload.get("severity")
                    summary = payload.get("summary")
                    source = payload.get("source")
                    url = payload.get("url")
                    
                    if not article_id:
                        logger.warning(f"Malformed queue message omitted: {msg_id}")
                        await client.xack(stream_name, group_name, msg_id)
                        continue
                        
                    # Default values for articles without a named company
                    node_id, confidence, method, match_type = None, 1.0, "none", "no_entity"
                    
                    # If an entity was named, run the resolution pipeline
                    if affected_entity and affected_entity != "None" and affected_entity.lower().strip() != "null":
                        node_id, confidence, method, match_type = await resolve_entity(
                            original_name=affected_entity,
                            country=country if country != "None" else None,
                            industry=industry if industry != "None" else None,
                            trace_id=trace_id
                        )
                    
                    # Queue to next stream: queue:resolved_events
                    try:
                        await client.xadd(
                            "queue:resolved_events",
                            {
                                "article_id": article_id,
                                "trace_id": trace_id,
                                "event_type": event_type,
                                "severity": severity or "None",
                                "country": country or "None",
                                "city": city or "None",
                                "affected_entity": affected_entity or "None",
                                "resolved_node_id": node_id or "None",
                                "resolution_confidence": f"{confidence:.2f}",
                                "resolution_method": method,
                                "match_type": match_type,
                                "summary": summary or "None",
                                "source": source or "None",
                                "url": url or "None",
                                "resolved_at": datetime.now(timezone.utc).isoformat()
                            }
                        )
                        logger.info(f"Queued resolved event {article_id} to queue:resolved_events.")
                    except Exception as redis_err:
                        logger.error(f"Failed to queue resolved event {article_id} to Redis: {redis_err}")
                        
                    # Acknowledge completion
                    await client.xack(stream_name, group_name, msg_id)
                    logger.info(f"Acknowledged classified event stream message {msg_id}.")
                    
        except asyncio.CancelledError:
            logger.info("Consumer worker loop cancelled. Exiting...")
            break
        except Exception as loop_err:
            logger.error(f"Error in consumer worker loop: {loop_err}")
            await asyncio.sleep(5)

if __name__ == "__main__":
    try:
        asyncio.run(start_consumer_worker())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Worker stopped manually.")
