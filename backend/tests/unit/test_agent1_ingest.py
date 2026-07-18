import os
import json
import pytest
import shutil
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone

from app.agents.agent1_ingest import (
    generate_article_id,
    check_minimum_content,
    is_in_boxes,
    normalize_date,
    load_filter_criteria,
    process_and_queue_articles
)

@pytest.fixture(autouse=True)
def cleanup_temp_dir():
    # Make sure we clean up any test output files
    tmp_dir = os.path.abspath("./tmp/raw_articles")
    if os.path.exists(tmp_dir):
        shutil.rmtree(tmp_dir)
    yield
    if os.path.exists(tmp_dir):
        shutil.rmtree(tmp_dir)

def test_article_id_generation():
    url = "https://example.com/news/123"
    pub_date = "2026-06-05T12:00:00Z"
    
    id1 = generate_article_id(url, pub_date)
    id2 = generate_article_id(url, pub_date)
    id3 = generate_article_id("https://example.com/news/456", pub_date)
    
    assert len(id1) == 16
    assert id1 == id2
    assert id1 != id3

def test_minimum_content_check():
    current_time_str = datetime.now(timezone.utc).isoformat()
    valid_art = {
        "title": "Severe disruption reported in local factory",
        "body": "A sudden incident has caused a temporary shutdown of the semiconductor factory in Chennai. Local authorities are investigating the cause and the recovery might take a few weeks.",
        "source_url": "https://reuters.com/article1",
        "published_at": current_time_str
    }
    
    # Valid
    assert check_minimum_content(valid_art) is True
    
    # Too short body
    short_art = valid_art.copy()
    short_art["body"] = "Too short."
    assert check_minimum_content(short_art) is False
    
    # Invalid URL
    bad_url_art = valid_art.copy()
    bad_url_art["source_url"] = "not_a_url"
    assert check_minimum_content(bad_url_art) is False
    
    # Missing date
    missing_date_art = valid_art.copy()
    missing_date_art["published_at"] = ""
    assert check_minimum_content(missing_date_art) is False

    # Older than today (yesterday) should be discarded
    from datetime import timedelta
    yesterday_str = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    old_art = valid_art.copy()
    old_art["published_at"] = yesterday_str
    assert check_minimum_content(old_art) is False

def test_geobox_bounding_box_filter():
    # Inside South Asia (India)
    assert is_in_boxes(13.0827, 80.2707) is True  # Chennai: 13N, 80E
    
    # Inside East Asia (Shanghai)
    assert is_in_boxes(31.2304, 121.4737) is True # Shanghai: 31N, 121E
    
    # Outside boxes (New York)
    assert is_in_boxes(40.7128, -74.0060) is False # NY: 40N, 74W

def test_normalize_date():
    gdelt_style = "20260605123000"
    iso_style = "2026-06-05T12:30:00Z"
    
    assert normalize_date(gdelt_style) == iso_style
    assert normalize_date("") is not None

@pytest.mark.asyncio
@patch("app.db.redis.redis_client.get_active_filters")
async def test_load_filter_criteria(mock_get_filters):
    mock_get_filters.return_value = (["CN", "VN", "IN"], ["electronics", "chemicals"])
    
    countries, industries = await load_filter_criteria()
    
    assert "CN" in countries
    assert "VN" in countries
    assert len(countries) == 3
    assert len(industries) == 2

@pytest.mark.asyncio
@patch("app.db.redis.redis_client.queue_raw_batch")
@patch("app.agents.agent1_ingest.insert_processed_event")
@patch("app.agents.agent1_ingest.check_event_exists")
@patch("app.agents.agent1_ingest.scrape_article_body")
async def test_process_and_queue_articles(mock_scrape, mock_check_exists, mock_insert, mock_queue_batch):
    # Setup Mocks
    mock_scrape.return_value = "This is a scraped body element that satisfies the minimum content length check because it is more than 100 characters long."
    mock_check_exists.return_value = False
    
    # Test Payload
    articles = [
        {
            "source": "test_source",
            "title": "Matched Headline Alert",
            "source_url": "https://reuters.com/news1",
            "published_at": datetime.now(timezone.utc).isoformat(),
            "language": "en"
        }
    ]
    
    # Process
    await process_and_queue_articles("test_source", articles)
    
    # Verify disk serialization
    tmp_dir = os.path.abspath("./tmp/raw_articles")
    batches = os.listdir(tmp_dir)
    assert len(batches) == 1
    
    batch_path = os.path.join(tmp_dir, batches[0])
    files = os.listdir(batch_path)
    assert len(files) == 1
    assert files[0].endswith(".json")
    
    # Verify values inside serialized json
    with open(os.path.join(batch_path, files[0]), "r") as f:
        data = json.load(f)
        assert data["title"] == "Matched Headline Alert"
        assert len(data["body"]) >= 100
        
    # Verify DB helpers called
    mock_check_exists.assert_called_once()
    mock_insert.assert_called_once()
    
    # Verify Redis queue helper called
    mock_queue_batch.assert_called_once()
    args, kwargs = mock_queue_batch.call_args
    assert kwargs["source"] == "test_source"
    assert kwargs["count"] == 1
