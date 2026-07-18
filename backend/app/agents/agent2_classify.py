import os
import json
import asyncio
from datetime import datetime, timezone
from typing import Optional, Dict, Any, Tuple

from app.core.config import settings
from app.core.logging import get_logger
from app.db.redis import redis_client
from app.db.postgres import update_classified_event
from app.services.gemini import gemini_service
from app.models.schemas import RelevanceClassification, EventExtraction
from app.prompts.agent2 import (
    PROMPT_COMBINED_SYSTEM,
    PROMPT_COMBINED_USER_TEMPLATE
)
from app.core.utils import safety_parse_json

logger = get_logger("agent2_classify")

# =============================================================================
# SAFETY PARSE & HALLUCINATION GUARD WRAPPER
# =============================================================================

def validate_and_clamp_extraction(extracted: Dict[str, Any], title: str, body: str) -> Dict[str, Any]:
    """
    Validates limits and formats, clamping values where necessary,
    and applies the hallucination guard to the affected_entity using Pydantic.
    """
    try:
        validated = EventExtraction.model_validate(extracted)
        res_dict = validated.model_dump()
    except Exception as e:
        logger.error(f"Event extraction validation failed: {e}. Falling back to default-constructed model.")
        res_dict = EventExtraction().model_dump()

    # Apply hallucination guard on affected_entity
    affected_entity = res_dict.get("affected_entity")
    if affected_entity:
        full_text = f"{title} {body}".lower()
        if affected_entity.lower() not in full_text:
            logger.warning(f"Hallucination Guard: affected_entity '{affected_entity}' not present in source text. Resetting to null.")
            res_dict["affected_entity"] = None

    return res_dict

def determine_entity_type(affected_entity: Optional[str], event_type: str) -> Optional[str]:
    """
    Infers the entity type ('port' or 'company') based on simple heuristics.
    """
    if not affected_entity:
        return None
    
    name_lower = affected_entity.lower()
    if "port" in name_lower or "terminal" in name_lower or "harbor" in name_lower or "dock" in name_lower or event_type == "port_closure":
        return "port"
    
    return "company"

# =============================================================================
# AGENT ORCHESTRATION PIPELINE
# =============================================================================

# async def process_article(article: Dict[str, Any]) -> Tuple[bool, Optional[Dict[str, Any]]]:
#     """
#     Runs Prompt 1 (Relevance), and if relevant runs Prompt 2 (Extraction) + Validation.
#     """
#     title = article.get("title", "")
#     body = article.get("body", "")
#     
#     # 1. Relevance check (Prompt 1)
#     prompt1_user = PROMPT_1_USER_TEMPLATE.format(title=title, body=body)
#     raw_response1 = await gemini_service.generate_json(PROMPT_1_SYSTEM, prompt1_user)
#     parsed_response1 = safety_parse_json(raw_response1)
#     
#     is_relevant = False
#     if parsed_response1:
#         try:
#             relevance = RelevanceClassification.model_validate(parsed_response1)
#             is_relevant = relevance.relevant
#         except Exception as e:
#             logger.error(f"Relevance classification validation error: {e}")
#             
#     if not is_relevant:
#         return False, None
#         
#     # 2. Field Extraction (Prompt 2)
#     prompt2_user = PROMPT_2_USER_TEMPLATE.format(title=title, body=body)
#     raw_response2 = await gemini_service.generate_json(PROMPT_2_SYSTEM, prompt2_user)
#     parsed_response2 = safety_parse_json(raw_response2)
#     
#     if not parsed_response2:
#         return True, {}
#         
#     # 3. Validation & Hallucination Guard
#     validated_extraction = validate_and_clamp_extraction(parsed_response2, title, body)
#     return True, validated_extraction

async def process_article(article: Dict[str, Any]) -> Tuple[bool, Optional[Dict[str, Any]]]:
    """
    Option 2: Runs a single unified LLM call for both relevance classification and field extraction.
    """
    title = article.get("title", "")
    body = article.get("body", "")
    
    prompt_user = PROMPT_COMBINED_USER_TEMPLATE.format(title=title, body=body)
    raw_response = await gemini_service.generate_json(PROMPT_COMBINED_SYSTEM, prompt_user)
    parsed_response = safety_parse_json(raw_response)
    
    if not parsed_response:
        return False, None
        
    try:
        # Validate using the updated EventExtraction schema (which includes the 'relevant' field)
        validated_extraction = validate_and_clamp_extraction(parsed_response, title, body)
        is_relevant = validated_extraction.get("relevant", False)
    except Exception as e:
        logger.error(f"Unified event extraction validation failed: {e}")
        return False, None
        
    if not is_relevant:
        return False, None
        
    return True, validated_extraction

async def process_raw_batch(batch_id: str, trace_id: str, file_path: str) -> int:
    """
    Reads all JSON articles in the batch directory, processes them,
    updates PostgreSQL status, and queues matches to the Redis classified stream.
    """
    logger.info(f"Processing raw batch {batch_id} at directory {file_path}")
    if not os.path.exists(file_path):
        logger.error(f"Batch directory not found: {file_path}")
        return 0

    files = [f for f in os.listdir(file_path) if f.endswith(".json")]
    processed_count = 0
    relevant_count = 0
    
    client = redis_client.get_client()

    for file_name in files:
        full_path = os.path.join(file_path, file_name)
        try:
            with open(full_path, "r", encoding="utf-8") as f:
                article = json.load(f)
        except Exception as file_err:
            logger.error(f"Failed to read file {file_name}: {file_err}")
            continue

        article_id = article.get("article_id")
        title = article.get("title", "")
        body = article.get("body", "")
        source = article.get("source", "unknown")
        url = article.get("source_url", "")
        
        if not article_id:
            logger.warning(f"Skipping article without article_id: {file_name}")
            continue
            
        try:
            is_relevant, extraction = await process_article(article)
            
            if is_relevant and extraction is not None:
                # Event is relevant to supply chain disruption
                relevant_count += 1
                entity_type = determine_entity_type(extraction.get("affected_entity"), extraction.get("event_type"))
                
                confidence = extraction.get("confidence")
                
                # Update PostgreSQL status
                await update_classified_event(
                    article_id=article_id,
                    status="classified",
                    event_type=extraction.get("event_type"),
                    severity=extraction.get("severity"),
                    confidence=confidence,
                    location_country=extraction.get("country"),
                    location_city=extraction.get("city"),
                    affected_entity=extraction.get("affected_entity"),
                    entity_type=entity_type,
                    raw_text=body
                )
                
                # Queue to Redis classified event stream
                await client.xadd(
                    "queue:classified_events",
                    {
                        "article_id": article_id,
                        "trace_id": trace_id,
                        "event_type": extraction.get("event_type", "unknown"),
                        "severity": str(extraction.get("severity") or "None"),
                        "confidence": str(confidence) if confidence is not None else "None",
                        "country": extraction.get("country") or "None",
                        "city": extraction.get("city") or "None",
                        "affected_entity": extraction.get("affected_entity") or "None",
                        "entity_type": entity_type or "None",
                        "summary": extraction.get("summary") or "None",
                        "source": source,
                        "url": url,
                        "processed_at": datetime.now(timezone.utc).isoformat()
                    }
                )
                logger.info(f"Classified & Queued relevant article {article_id}: {extraction.get('summary')}")
            else:
                # Not relevant, discard in PostgreSQL
                await update_classified_event(
                    article_id=article_id,
                    status="discarded",
                    raw_text=body
                )
                logger.info(f"Discarded non-relevant article {article_id}.")
                
            processed_count += 1
        except Exception as article_err:
            logger.error(f"Error processing article {article_id} in batch {batch_id}: {article_err}")

    logger.info(f"Batch {batch_id} processing complete: {processed_count} files processed. {relevant_count} relevant events logged.")
    return relevant_count

# =============================================================================
# CONSUMER DAEMON WORKER LOOP
# =============================================================================

async def start_consumer_worker():
    """
    Connects to Redis streams and processes batch messages in a continuous daemon loop.
    """
    logger.info("Starting Agent 2 Consumer Worker Daemon...")
    client = redis_client.get_client()
    
    group_name = "agent2_classify_group"
    consumer_name = "agent2_classify_consumer"
    stream_name = "queue:raw_batches"
    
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
            # Block and read new entries in the stream
            logger.info("Waiting for new raw batches on Redis stream...")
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
                
            for stream, batch_list in messages:
                for msg_id, payload in batch_list:
                    batch_id = payload.get("batch_id")
                    trace_id = payload.get("trace_id", "")
                    file_path = payload.get("file_path")
                    
                    if not batch_id or not file_path:
                        logger.warning(f"Malformed queue message omitted: {msg_id}")
                        await client.xack(stream_name, group_name, msg_id)
                        continue
                        
                    try:
                        await process_raw_batch(batch_id, trace_id, file_path)
                    except Exception as batch_err:
                        logger.error(f"Error processing stream batch {batch_id}: {batch_err}")
                        
                    # Acknowledge completion
                    await client.xack(stream_name, group_name, msg_id)
                    logger.info(f"Acknowledged batch stream message {msg_id}.")
                    
        except asyncio.CancelledError:
            logger.info("Consumer worker loop cancelled. Exiting...")
            break
        except Exception as loop_err:
            logger.error(f"Error in consumer worker loop: {loop_err}")
            await asyncio.sleep(5)

if __name__ == "__main__":
    # Script entry point for standalone execution
    try:
        asyncio.run(start_consumer_worker())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Worker stopped manually.")
