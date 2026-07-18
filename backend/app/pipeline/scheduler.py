import logging
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from app.core.config import settings

# Import the Agent 1 pipelines
from app.agents.agent1_ingest import (
    run_15min_ingestion_pipeline,
    run_daily_portwatch_pipeline,
    run_daily_acled_pipeline,
    run_weekly_opencorporates_pipeline
)

logger = logging.getLogger("pipeline_scheduler")
logger.setLevel(logging.INFO)

# Initialize Scheduler with Asia/Kolkata (IST) timezone
scheduler = AsyncIOScheduler(timezone="Asia/Kolkata")

def setup_scheduler():
    logger.info("Setting up APScheduler triggers for SupplierWatch Ingestion...")
    
    # 1. 15-Minute Ingestion Pipeline (GDELT, NewsAPI, RSS, NOAA/GDACS)
    interval_minutes = settings.PIPELINE_INTERVAL_MINUTES or 15
    scheduler.add_job(
        run_15min_ingestion_pipeline,
        trigger=IntervalTrigger(minutes=interval_minutes),
        id="15min_ingestion",
        name="15-Minute Ingestion (GDELT, NewsAPI, RSS, GDACS)",
        replace_existing=True
    )
    logger.info(f"Scheduled 15-Minute Ingestion Job (Every {interval_minutes} min).")
    
    # 2. Daily PortWatch Congestion Check (Daily at 06:00 IST)
    scheduler.add_job(
        run_daily_portwatch_pipeline,
        trigger=CronTrigger(hour=6, minute=0),
        id="daily_portwatch",
        name="Daily PortWatch Check (06:00 IST)",
        replace_existing=True
    )
    logger.info("Scheduled Daily PortWatch Ingestion Job (06:00 IST).")
    
    # 3. Daily ACLED Instability Check (Daily at 07:00 IST)
    scheduler.add_job(
        run_daily_acled_pipeline,
        trigger=CronTrigger(hour=7, minute=0),
        id="daily_acled",
        name="Daily ACLED Ingestion (07:00 IST)",
        replace_existing=True
    )
    logger.info("Scheduled Daily ACLED Ingestion Job (07:00 IST).")
    
    # 4. Weekly OpenCorporates Check (Sunday at 03:00 IST)
    scheduler.add_job(
        run_weekly_opencorporates_pipeline,
        trigger=CronTrigger(day_of_week="sun", hour=3, minute=0),
        id="weekly_opencorporates",
        name="Weekly OpenCorporates Check (Sun 03:00 IST)",
        replace_existing=True
    )
    logger.info("Scheduled Weekly OpenCorporates Supplier Check Job (Sun 03:00 IST).")

def start_scheduler():
    if not scheduler.running:
        setup_scheduler()
        scheduler.start()
        logger.info("APScheduler has started successfully in the background.")
    else:
        logger.warning("APScheduler is already running.")

def shutdown_scheduler():
    if scheduler.running:
        scheduler.shutdown()
        logger.info("APScheduler has been shutdown.")

if __name__ == "__main__":
    import asyncio
    # Simple console logger config for direct execution
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    start_scheduler()
    print("Pipeline Scheduler is active. Press Ctrl+C to terminate.")
    try:
        asyncio.get_event_loop().run_forever()
    except (KeyboardInterrupt, SystemExit):
        shutdown_scheduler()
