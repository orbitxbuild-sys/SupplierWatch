import json
from typing import Optional, Dict, Any
from app.core.logging import get_logger

logger = get_logger("core_utils")

def safety_parse_json(text_content: str) -> Optional[Dict[str, Any]]:
    """
    Cleans up any markdown wrappers or surrounding conversational text from LLM responses,
    then attempts to load as valid JSON.
    """
    if not text_content:
        return None
    
    cleaned = text_content.strip()
    
    # Strip markdown block quotes if present
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
        
    # Locate first { and last } to avoid prefix/suffix text
    try:
        first_brace = cleaned.find("{")
        last_brace = cleaned.rfind("}")
        if first_brace != -1 and last_brace != -1:
            cleaned = cleaned[first_brace:last_brace + 1]
    except Exception:
        pass
        
    try:
        return json.loads(cleaned)
    except Exception as e:
        logger.error(f"Safety JSON Parse failed. Error: {e}. Text: {text_content[:200]}")
        return None
