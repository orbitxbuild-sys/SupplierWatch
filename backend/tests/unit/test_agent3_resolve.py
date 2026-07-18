import pytest
from unittest.mock import AsyncMock, patch, MagicMock

from app.agents.agent3_resolve import (
    clean_company_name,
    fuzzy_match_candidates,
    resolve_entity
)
from app.agents.agent2_classify import determine_entity_type

def test_clean_company_name():
    assert clean_company_name("Jiangsu Chemical Co. Ltd") == "jiangsu chemical"
    assert clean_company_name("VN Precision Motors Pte Ltd") == "vn precision motors"
    assert clean_company_name("ACME Corp.") == "acme"
    assert clean_company_name("Shenzhen Circuits, Inc.") == "shenzhen circuits"
    assert clean_company_name("Fujian Polymers Gmbh") == "fujian polymers"
    assert clean_company_name("") == ""

def test_fuzzy_match_candidates():
    candidates = [
        {"node_id": "c1", "canonical_name": "Jiangsu Chemical Group", "aliases": ["JC Group"]},
        {"node_id": "c2", "canonical_name": "ACME Corp", "aliases": ["ACME Co"]},
        {"node_id": "c3", "canonical_name": "VN Precision Motors", "aliases": ["VN Motors"]}
    ]
    
    # Matching VN Precision
    matches = fuzzy_match_candidates("vn precision motors", candidates)
    # The first candidate should be c3 because of the 100% exact cleaned name match
    assert matches[0]["node_id"] == "c3"
    assert matches[0]["score"] == 100.0

    # Matching partial name
    matches_partial = fuzzy_match_candidates("jiangsu chemical", candidates)
    assert matches_partial[0]["node_id"] == "c1"
    # Similarity ratio should be high
    assert matches_partial[0]["score"] > 80.0

@pytest.mark.asyncio
@patch("app.db.neo4j.neo4j_client.find_exact_company_match")
async def test_resolve_entity_exact_match(mock_exact):
    # Layer 1 Exact Match
    mock_exact.return_value = {"node_id": "company_123", "canonical_name": "Jiangsu Chemical"}
    
    node_id, confidence, method, match_type = await resolve_entity("Jiangsu Chemical Co. Ltd")
    
    assert node_id == "company_123"
    assert confidence == 1.0
    assert method == "layer_1"
    assert match_type == "auto_merge"
    mock_exact.assert_called_once_with("jiangsu chemical")

@pytest.mark.asyncio
@patch("app.db.neo4j.neo4j_client.get_all_companies")
@patch("app.db.neo4j.neo4j_client.find_exact_company_match")
async def test_resolve_entity_fuzzy_match(mock_exact, mock_get_all):
    # Layer 1 fails, Layer 2 fuzzy match succeeds
    mock_exact.return_value = None
    mock_get_all.return_value = [
        {"node_id": "comp_abc", "canonical_name": "VN Precision Motors", "aliases": []}
    ]
    
    node_id, confidence, method, match_type = await resolve_entity("VN Precision Motors Pte Ltd")
    
    assert node_id == "comp_abc"
    assert confidence == 1.0
    assert method == "layer_2"
    assert match_type == "auto_merge"

@pytest.mark.asyncio
@patch("app.agents.agent3_resolve.insert_entity_review_queue")
@patch("app.agents.agent3_resolve.gemini_service.generate_json")
@patch("app.db.qdrant.qdrant_db_client.search_company_embeddings")
@patch("app.db.neo4j.neo4j_client.get_all_companies")
@patch("app.db.neo4j.neo4j_client.find_exact_company_match")
async def test_resolve_entity_llm_disambiguation(mock_exact, mock_get_all, mock_search, mock_llm_generate, mock_insert_queue):
    # All database checks return no exact match, fuzzy gives ambiguous score
    mock_exact.return_value = None
    mock_get_all.return_value = [
        {"node_id": "comp_similar", "canonical_name": "Jiangsu Industrial", "aliases": ["JI Group"]}
    ] # Cleaned fuzzy comparison will score between 50-69
    mock_search.return_value = []
    
    # LLM resolves it successfully
    mock_llm_generate.return_value = '{"match_found": true, "matched_node_id": "comp_similar", "confidence": 0.88, "reason": "Alias variant."}'
    
    node_id, confidence, method, match_type = await resolve_entity("Jiangsu Chemical Co. Ltd", country="CN", trace_id="tr123")
    
    assert node_id == "comp_similar"
    assert confidence == 0.88
    assert method == "llm_disambiguation"
    assert match_type == "auto_merge"
    mock_insert_queue.assert_not_called()

@pytest.mark.asyncio
@patch("app.agents.agent3_resolve.get_embedding_model")
@patch("app.agents.agent3_resolve.insert_entity_review_queue")
@patch("app.agents.agent3_resolve.gemini_service.generate_json")
@patch("app.db.qdrant.qdrant_db_client.search_company_embeddings")
@patch("app.db.neo4j.neo4j_client.get_all_companies")
@patch("app.db.neo4j.neo4j_client.find_exact_company_match")
async def test_resolve_entity_human_queue_fallback(mock_exact, mock_get_all, mock_search, mock_llm_generate, mock_insert_queue, mock_get_embed):
    mock_exact.return_value = None
    mock_get_all.return_value = []
    
    # Mock embedding model encode
    mock_model = MagicMock()
    mock_model.encode.return_value.tolist.return_value = [0.1] * 384
    mock_get_embed.return_value = mock_model

    mock_search.return_value = [
        {"node_id": "comp_other", "canonical_name": "Some Other Corp", "score": 0.55}
    ] # Similarity below 0.75 -> routes to LLM
    
    # LLM fails to find a match
    mock_llm_generate.return_value = '{"match_found": false, "matched_node_id": null, "confidence": 0.0, "reason": "No similarity."}'
    
    node_id, confidence, method, match_type = await resolve_entity("Extremely Unique Company Name", country="US", trace_id="tr555")
    
    assert node_id is None
    assert confidence == 0.0
    assert method == "human_queue"
    assert match_type == "unresolved"
    mock_insert_queue.assert_called_once()
