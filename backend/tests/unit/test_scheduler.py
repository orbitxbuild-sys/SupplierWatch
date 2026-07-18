import pytest
from unittest.mock import MagicMock, patch
from app.pipeline.scheduler import setup_scheduler, scheduler

def test_setup_scheduler():
    # Clear any existing jobs to start with a clean state
    scheduler.remove_all_jobs()
    
    with patch("app.core.config.settings") as mock_settings:
        mock_settings.PIPELINE_INTERVAL_MINUTES = 15
        
        setup_scheduler()
        
        jobs = scheduler.get_jobs()
        assert len(jobs) == 4
        
        job_ids = [job.id for job in jobs]
        assert "15min_ingestion" in job_ids
        assert "daily_portwatch" in job_ids
        assert "daily_acled" in job_ids
        assert "weekly_opencorporates" in job_ids
        
        # Cleanup
        scheduler.remove_all_jobs()
