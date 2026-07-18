import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from datetime import datetime, timezone

from app.agents.agent6_graph_builder import (
    calculate_confidence_score,
    determine_frequency,
    is_generic_description,
    is_suspicious_trading_company,
    query_trade_sources,
    build_supplier_map
)

def test_calculate_confidence_score():
    # March 10, 2026 shipment (delta to June 6, 2026 is 88 days -> recency = 0.90)
    # 2 sources -> source_factor = 1.00
    # Base = 0.90
    # Expected: 0.90 * 0.90 * 1.00 = 0.81
    score = calculate_confidence_score(0.90, "2026-03-10", 2)
    assert score == 0.81

    # May 15, 2026 shipment (delta to June 6, 2026 is 22 days -> recency = 1.00)
    # 1 source -> source_factor = 0.90
    # Base = 0.90
    # Expected: 0.90 * 1.00 * 0.90 = 0.81
    score_rec = calculate_confidence_score(0.90, "2026-05-15", 1)
    assert score_rec == 0.81

    # April 10, 2025 shipment (delta is 422 days -> recency = 0.50)
    # 1 source -> source_factor = 0.90
    # Expected: 0.90 * 0.50 * 0.90 = 0.405
    score_old = calculate_confidence_score(0.90, "2025-04-10", 1)
    assert score_old == 0.405

def test_determine_frequency():
    assert determine_frequency(1) == "ad_hoc"
    assert determine_frequency(2) == "ad_hoc"
    assert determine_frequency(3) == "quarterly"
    assert determine_frequency(5) == "quarterly"
    assert determine_frequency(6) == "monthly"
    assert determine_frequency(25) == "monthly"

def test_is_generic_description():
    assert is_generic_description("PLASTIC") is True
    assert is_generic_description("STEEL") is True
    assert is_generic_description("POLYETHYLENE RESIN GRANULES") is False
    assert is_generic_description("STRUCTURAL STEEL BEAM") is False

def test_is_suspicious_trading_company():
    assert is_suspicious_trading_company("Jiangsu Province Import Export Trading Co. Ltd") is True
    assert is_suspicious_trading_company("VietPlastics Co.") is False
    assert is_suspicious_trading_company("Tamil Nadu Steel Ltd") is False

@pytest.mark.asyncio
async def test_query_trade_sources():
    results = await query_trade_sources("VietPlastics Co.")
    assert len(results) > 0
    assert results[0]["shipper_name"] == "Jiangsu Chemical Co."

@pytest.mark.asyncio
@patch("app.agents.agent6_graph_builder.gemini_service.generate_json")
@patch("app.agents.agent6_graph_builder.resolve_entity")
@patch("app.agents.agent6_graph_builder.neo4j_client.connect")
@patch("app.agents.agent6_graph_builder.qdrant_db_client.connect")
@patch("app.agents.agent6_graph_builder.redis_client.get_client")
@patch("app.agents.agent6_graph_builder.async_session_maker")
async def test_build_supplier_map(
    mock_session_maker, mock_redis, mock_qdrant, mock_neo4j, mock_resolve, mock_llm
):
    # Mock PostgreSQL Session
    mock_session = AsyncMock()
    mock_session.__aenter__.return_value = mock_session
    mock_session_maker.return_value = mock_session
    
    # Mock Customer name select query
    mock_result = MagicMock()
    mock_result.fetchone.side_effect = [
        ("Pune Automotive Group",), # for Customer name SELECT
        ("customer@puneauto.com",)   # for Customer email SELECT
    ]
    mock_session.execute.return_value = mock_result
    
    # Mock Neo4j driver
    mock_driver = MagicMock()
    mock_neo4j.return_value = mock_driver
    mock_neo4j_session = MagicMock()
    mock_driver.session.return_value = mock_neo4j_session

    # Mock Qdrant Client
    mock_qdrant_client = MagicMock()
    mock_qdrant.return_value = mock_qdrant_client
    
    # Mock Redis client
    mock_redis_client = AsyncMock()
    mock_redis.return_value = mock_redis_client

    # Mock Entity Resolution (Agent 3) returning new node IDs
    mock_resolve.side_effect = [
        ("t1_node_vietplastics", 1.0, "layer_1", "auto_merge"),
        ("t2_node_jiangsu", 0.90, "layer_1", "auto_merge"),
        ("t3_node_innermongolia", 0.81, "layer_1", "auto_merge"),
        ("t3_node_shenzhen", 0.81, "layer_1", "auto_merge"),
        ("t2_node_taiwan", 0.81, "layer_1", "auto_merge"),
        ("t3_node_formosa", 0.81, "layer_1", "auto_merge"),
        ("t2_node_singapore", 0.405, "layer_1", "auto_merge"),
        ("t3_node_pcs", 0.405, "layer_1", "auto_merge"),
        ("t2_node_hochiminh", 0.81, "layer_1", "auto_merge"),
    ]

    # Mock LLM calls (e.g. classifying product descriptions and company types)
    mock_llm.side_effect = [
        # Industry classification for Taiwan Resin Corp ("PLASTIC MATERIAL")
        '{"industry": "resins_and_polymers", "confidence": 0.95}',
        # Company type classification for Jiangsu Province Import Export Trading Co. Ltd
        '{"company_type": "trading_company", "confidence": 0.92, "reason": "Trading company."}',
    ]

    # Input payload
    confirmed_tier1 = [
        {
            "name": "VietPlastics Co.",
            "country": "VN",
            "material_category": "specialty_resins",
            "is_primary": True
        }
    ]

    # Trigger Map Building
    res = await build_supplier_map(
        customer_id="pune_auto_001",
        confirmed_tier1=confirmed_tier1,
        trace_id="trc12345"
    )

    assert res["status"] == "complete"
    assert res["tier1_count"] == 1
    assert res["tier2_count"] == 4
    assert res["tier3_count"] == 4
    assert res["coverage_score"] > 0
    assert mock_session.commit.call_count > 0
