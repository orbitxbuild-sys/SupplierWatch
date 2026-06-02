import httpx
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy import text
from supabase import create_client, Client
from app.core.config import settings

# -----------------------------------------------------------------------------
# PostgreSQL Database Setup (SQLAlchemy Async)
# -----------------------------------------------------------------------------
engine = create_async_engine(settings.postgres_url_resolved, echo=False)
async_session_maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

async def check_postgres_connection() -> bool:
    """
    Checks connectivity to the PostgreSQL database using SQLAlchemy.
    """
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception as e:
        print(f"PostgreSQL Connection Error: {e}")
        return False


# -----------------------------------------------------------------------------
# Supabase Client Setup (API client)
# -----------------------------------------------------------------------------
def get_supabase_client() -> Client:
    """
    Initializes and returns the Supabase client.
    """
    return create_client(settings.SUPABASE_URL, settings.SUPABASE_ANON_KEY)

def check_supabase_connection() -> bool:
    """
    Verifies that the Supabase endpoint is reachable and responsive.
    We do this by verifying the URL and calling a simple request or checking with the auth module.
    """
    try:
        # Check if the URL is a default placeholder
        if "your-project.supabase.co" in settings.SUPABASE_URL:
            raise ValueError("SUPABASE_URL is configured as a placeholder.")
            
        client = get_supabase_client()
        # Verify the URL is reachable by making a quick HEAD or GET request to the health endpoint or API root
        response = httpx.get(f"{settings.SUPABASE_URL}/rest/v1/", headers={
            "apikey": settings.SUPABASE_ANON_KEY,
            "Authorization": f"Bearer {settings.SUPABASE_ANON_KEY}"
        }, timeout=5.0)
        
        # A 200 or 404 (if table schema endpoint structure differs) or similar auth response indicates reachability.
        # A 200/201/204 indicates open reachability. A 401 with "service_role" message also indicates successful auth/routing check.
        if response.status_code in [200, 201, 204] or (response.status_code == 401 and "service_role" in response.text):
            return True
        else:
            print(f"Supabase API returned unexpected status code: {response.status_code}, Body: {response.text}")
            return False
    except Exception as e:
        print(f"Supabase Connection Error: {e}")
        return False
