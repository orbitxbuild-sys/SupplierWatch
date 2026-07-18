import logging
from logging.handlers import SysLogHandler
from app.core.config import settings

def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    
    log_level_str = (settings.LOG_LEVEL or "INFO").upper()
    log_level = getattr(logging, log_level_str, logging.INFO)
    logger.setLevel(log_level)
    
    # Prevent duplicate handlers if they are already added
    if not logger.handlers:
        formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
        
        # Console Handler
        ch = logging.StreamHandler()
        ch.setLevel(log_level)
        ch.setFormatter(formatter)
        logger.addHandler(ch)
        
        # Papertrail SysLog Handler (if configured)
        if settings.PAPERTRAIL_HOST and settings.PAPERTRAIL_PORT:
            try:
                syslog = SysLogHandler(address=(settings.PAPERTRAIL_HOST, int(settings.PAPERTRAIL_PORT)))
                syslog.setFormatter(formatter)
                logger.addHandler(syslog)
                logger.info(f"Papertrail logging handler initialized for logger '{name}' on {settings.PAPERTRAIL_HOST}:{settings.PAPERTRAIL_PORT}.")
            except Exception as e:
                logger.warning(f"Failed to initialize Papertrail SysLogHandler: {e}")
                
    return logger
