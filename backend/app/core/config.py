import os
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

class Settings(BaseSettings):
    # App Settings
    APP_NAME: str = "SupplierWatch"
    APP_ENV: str = "development"
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000
    DEBUG: bool = True
    SECRET_KEY: str = "change-this-in-production"

    # Neo4j Settings
    NEO4J_URI: str = "neo4j+s://your-instance.databases.neo4j.io"
    NEO4J_USERNAME: str = "neo4j"
    NEO4J_PASSWORD: str = "your-neo4j-password"
    NEO4J_DATABASE: str = "neo4j"

    # PostgreSQL / Supabase Postgres
    POSTGRES_URL: str = "postgresql+asyncpg://postgres:password@db.your-project.supabase.co:5432/postgres"
    DATABASE_URL: str = "postgresql://postgres:password@db.your-project.supabase.co:5432/postgres"

    # Supabase API Settings
    SUPABASE_URL: str = "https://your-project.supabase.co"
    SUPABASE_ANON_KEY: str = "your-supabase-anon-key"
    SUPABASE_SERVICE_KEY: str = "your-supabase-service-role-key"

    # Redis Settings
    REDIS_URL: str = "redis://default:password@your-instance.upstash.io:6379"
    REDIS_HOST: Optional[str] = None
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: Optional[str] = None
    UPSTASH_REDIS_REST_TOKEN: Optional[str] = None

    # Qdrant Settings
    QDRANT_URL: str = "https://your-cluster.qdrant.tech"
    QDRANT_API_KEY: str = "your-qdrant-api-key"

    # Gemini Settings
    GEMINI_API_KEY: str = "your-gemini-api-key"
    GEMINI_MODEL: str = "gemini-1.5-flash"

    # Groq / Grok Settings
    GROQ_API_KEY: Optional[str] = None
    GROQ_MODEL: str = "llama-3.3-70b-versatile"
    GROK_API_KEY: Optional[str] = None

    # News & External APIs
    NEWSAPI_KEY: Optional[str] = None
    GDELT_BASE_URL: str = "https://api.gdeltproject.org/api/v2"
    PORTWATCH_BASE_URL: str = "https://portwatch.imf.org/api"
    ACLED_API_KEY: Optional[str] = None
    ACLED_EMAIL: Optional[str] = None
    IMPORTYETI_API_KEY: Optional[str] = None
    VOLZA_API_KEY: Optional[str] = None
    OPENCORPORATES_API_KEY: Optional[str] = None
    UN_COMTRADE_API_KEY: Optional[str] = None

    # Communications
    SENDGRID_API_KEY: Optional[str] = None
    SENDGRID_FROM_EMAIL: str = "alerts@supplierwatch.ai"
    TWILIO_ACCOUNT_SID: Optional[str] = None
    TWILIO_AUTH_TOKEN: Optional[str] = None
    TWILIO_WHATSAPP_FROM: str = "whatsapp:+14155238886"

    # Stripe
    STRIPE_SECRET_KEY: Optional[str] = None
    STRIPE_WEBHOOK_SECRET: Optional[str] = None
    STRIPE_PRICE_STARTER: str = "price_starter_monthly"
    STRIPE_PRICE_GROWTH: str = "price_growth_monthly"
    STRIPE_PRICE_ENTERPRISE: str = "price_enterprise_monthly"

    # Logging
    PAPERTRAIL_HOST: Optional[str] = None
    PAPERTRAIL_PORT: Optional[int] = None
    LOG_LEVEL: str = "INFO"

    # Pipeline Configurations
    PIPELINE_INTERVAL_MINUTES: int = 15
    GEMINI_MAX_PARALLEL: int = 50
    ALERT_THRESHOLD_SCORE: int = 65
    SILENT_LOG_THRESHOLD_SCORE: int = 25
    ALERT_DEDUP_TTL_HOURS: int = 24
    GRAPH_TRAVERSAL_MAX_HOPS: int = 3
    GRAPH_CACHE_TTL_HOURS: int = 6

    @property
    def postgres_url_resolved(self) -> str:
        url = self.POSTGRES_URL
        if "your-project" in url:
            return url
            
        # Standardize prefix to postgresql+asyncpg:// for async engines
        if url.startswith("postgresql://"):
            url = "postgresql+asyncpg://" + url[len("postgresql://"):]
        elif not url.startswith("postgresql+asyncpg://"):
            url = "postgresql+asyncpg://" + url.split("://", 1)[-1]
            
        # Parse and URL-encode the password if it contains special characters like '@', '[', ']'
        try:
            prefix, rest = url.split("://", 1)
            if "@" in rest:
                credentials, host_db = rest.rsplit("@", 1)
                if ":" in credentials:
                    user, password = credentials.split(":", 1)
                    from urllib.parse import unquote, quote
                    unquoted_password = unquote(password)
                    if unquoted_password.startswith("[") and unquoted_password.endswith("]"):
                        unquoted_password = unquoted_password[1:-1]
                    quoted_password = quote(unquoted_password, safe="")
                    url = f"{prefix}://{user}:{quoted_password}@{host_db}"
        except Exception as e:
            print(f"Error parsing database URL: {e}")
            
        return url

    @property
    def redis_url_resolved(self) -> str:
        if self.REDIS_HOST and "your-instance" not in self.REDIS_HOST:
            host = self.REDIS_HOST
            # Strip standard web/redis prefixes if present
            if host.startswith("https://"):
                host = host[len("https://"):]
            elif host.startswith("http://"):
                host = host[len("http://"):]
            elif host.startswith("redis://"):
                host = host[len("redis://"):]
            elif host.startswith("rediss://"):
                host = host[len("rediss://"):]
                
            password = self.UPSTASH_REDIS_REST_TOKEN or self.REDIS_PASSWORD or ""
            # Strip quotes if present (standard in Upstash config copy-pastes)
            if password.startswith('"') and password.endswith('"'):
                password = password[1:-1]
            elif password.startswith("'") and password.endswith("'"):
                password = password[1:-1]
                
            from urllib.parse import quote
            quoted_password = quote(password, safe="")
            # Omit 'default' username as some Redis cloud providers prefer username-free connections
            return f"rediss://:{quoted_password}@{host}:{self.REDIS_PORT}"
            
        return self.REDIS_URL

    # Config source
    model_config = SettingsConfigDict(
        env_file=os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), ".env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )

settings = Settings()
