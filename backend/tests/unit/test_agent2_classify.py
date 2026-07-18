import pytest
from unittest.mock import AsyncMock, patch

from app.core.utils import safety_parse_json
from app.agents.agent2_classify import (
    validate_and_clamp_extraction,
    determine_entity_type,
    process_article
)

def test_safety_parse_json():
    # Simple JSON
    res = safety_parse_json('{"relevant": true}')
    assert res == {"relevant": True}

    # Markdown block code wrapper
    res_markdown = safety_parse_json("""
    ```json
    {"affected_entity": "ABC Inc"}
    ```
    """)
    assert res_markdown == {"affected_entity": "ABC Inc"}

    # Leading / trailing conversational noise
    noise_res = safety_parse_json("""
    Here is the requested output:
    {
      "relevant": false
    }
    Hope this helps!
    """)
    assert noise_res == {"relevant": False}

    # Malformed JSON
    malformed = safety_parse_json('{"relevant": true,}')
    assert malformed is None

def test_validate_and_clamp_extraction():
    title = "Fire breaks out at ACME Corp factory in Chennai"
    body = "A chemical fire caused a complete shutdown at the ACME Corp facility in Chennai, India."

    # Valid payload
    valid = {
        "affected_entity": "ACME Corp",
        "country": "IN",
        "event_type": "factory_shutdown",
        "severity": 8,
        "confidence": 0.9
    }
    res = validate_and_clamp_extraction(valid, title, body)
    assert res["affected_entity"] == "ACME Corp"
    assert res["country"] == "IN"
    assert res["severity"] == 8
    assert res["confidence"] == 0.9

    # Clamping severity too high
    high_sev = {
        "severity": 15
    }
    res = validate_and_clamp_extraction(high_sev, title, body)
    assert res["severity"] == 10

    # Clamping severity too low
    low_sev = {
        "severity": 0
    }
    res = validate_and_clamp_extraction(low_sev, title, body)
    assert res["severity"] == 1

    # Invalid country format (longer than 2 characters)
    bad_country = {
        "country": "INDIA"
    }
    res = validate_and_clamp_extraction(bad_country, title, body)
    assert res["country"] is None

    # Invalid event type (fallback to unknown)
    bad_event = {
        "event_type": "alien_invasion"
    }
    res = validate_and_clamp_extraction(bad_event, title, body)
    assert res["event_type"] == "unknown"

    # Hallucination Guard (verbatim check)
    hallucinated = {
        "affected_entity": "Google Inc",  # Not in text
        "event_type": "factory_shutdown"
    }
    res = validate_and_clamp_extraction(hallucinated, title, body)
    assert res["affected_entity"] is None  # Screened out by hallucination guard

    # Case-insensitive verification
    lowercase_entity = {
        "affected_entity": "acme corp"  # Appears in text as ACME Corp
    }
    res = validate_and_clamp_extraction(lowercase_entity, title, body)
    assert res["affected_entity"] == "acme corp"

def test_determine_entity_type():
    # Ports
    assert determine_entity_type("Shanghai Port", "port_closure") == "port"
    assert determine_entity_type("SGSIN Terminal", "unknown") == "port"
    
    # Companies
    assert determine_entity_type("ACME Chem Ltd", "factory_shutdown") == "company"
    assert determine_entity_type(None, "port_closure") is None

@pytest.mark.asyncio
@patch("app.agents.agent2_classify.gemini_service.generate_json")
async def test_process_article_non_relevant(mock_generate):
    # Mock unified prompt returns not relevant
    mock_generate.return_value = '{"relevant": false, "event_type": "unknown", "industry": "general_manufacturing"}'
    
    article = {
        "title": "New movie release next Friday",
        "body": "A popular movie is hitting theaters next week."
    }
    
    is_relevant, extraction = await process_article(article)
    assert is_relevant is False
    assert extraction is None
    assert mock_generate.call_count == 1

@pytest.mark.asyncio
@patch("app.agents.agent2_classify.gemini_service.generate_json")
async def test_process_article_relevant(mock_generate):
    # Mock unified prompt returns relevant and extracted fields in 1 call
    mock_generate.return_value = '{"relevant": true, "affected_entity": "ACME Corp", "country": "VN", "event_type": "factory_shutdown", "severity": 7, "summary": "Shutdown.", "confidence": 0.85}'
    
    article = {
        "title": "ACME Corp suspends operations in Vietnam",
        "body": "A local factory of ACME Corp in Vietnam suspended manufacturing activities."
    }
    
    is_relevant, extraction = await process_article(article)
    assert is_relevant is True
    assert extraction["affected_entity"] == "ACME Corp"
    assert extraction["country"] == "VN"
    assert extraction["severity"] == 7
    assert extraction["confidence"] == 0.85
    assert mock_generate.call_count == 1
