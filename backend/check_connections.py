import asyncio
import sys
import os
from typing import Dict, Tuple

# Enable UTF-8 mode on Windows consoles if available
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

# Add the parent directory to sys.path so we can import the app modules
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from app.core.config import settings
from app.db.neo4j import neo4j_client
from app.db.qdrant import qdrant_db_client
from app.db.postgres import check_postgres_connection, check_supabase_connection
from app.db.redis import redis_client

# ANSI Escape Codes for formatting
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
BOLD = "\033[1m"
RESET = "\033[0m"

async def check_all_connections():
    print(f"\n{BOLD}{CYAN}==================================================")
    print("      SUPPLIERWATCH DATABASE CONNECTION CHECKER   ")
    print(f"=================================================={RESET}\n")

    print(f"{BOLD}Active Configurations:{RESET}")
    print(f"  [-] Neo4j URI:      {settings.NEO4J_URI}")
    print(f"  [-] Qdrant URL:     {settings.QDRANT_URL}")
    print(f"  [-] Supabase URL:   {settings.SUPABASE_URL}")
    print(f"  [-] Postgres URL:   {settings.postgres_url_resolved.split('@')[-1] if '@' in settings.postgres_url_resolved else settings.postgres_url_resolved}")
    print(f"  [-] Redis URL:      {settings.redis_url_resolved.split('@')[-1] if '@' in settings.redis_url_resolved else settings.redis_url_resolved}")
    print("\n--------------------------------------------------\n")

    results: Dict[str, Tuple[bool, str]] = {}

    # 1. Qdrant Connection Check (Sync)
    print(f"[*] Testing {BOLD}Qdrant{RESET} connection... ", end="", flush=True)
    if "your-cluster.qdrant.tech" in settings.QDRANT_URL:
         print(f"{YELLOW}[SKIPPED (Placeholder URL)]{RESET}")
         results["Qdrant"] = (False, "Placeholder credentials configured.")
    else:
        qdrant_ok = qdrant_db_client.check_connection()
        if qdrant_ok:
            print(f"{GREEN}[SUCCESS]{RESET}")
            results["Qdrant"] = (True, "Connected successfully.")
        else:
            print(f"{RED}[FAILED]{RESET}")
            results["Qdrant"] = (False, "Check configuration and network reachability.")

    # 2. Neo4j Connection Check (Sync)
    print(f"[*] Testing {BOLD}Neo4j{RESET} connection... ", end="", flush=True)
    if "your-instance.databases.neo4j.io" in settings.NEO4J_URI:
        print(f"{YELLOW}[SKIPPED (Placeholder URI)]{RESET}")
        results["Neo4j"] = (False, "Placeholder credentials configured.")
    else:
        neo4j_ok = neo4j_client.check_connection()
        if neo4j_ok:
            print(f"{GREEN}[SUCCESS]{RESET}")
            results["Neo4j"] = (True, "Connected successfully.")
        else:
            print(f"{RED}[FAILED]{RESET}")
            results["Neo4j"] = (False, "Check configuration and network reachability.")

    # 3. Supabase REST/Auth API Connection Check (Sync)
    print(f"[*] Testing {BOLD}Supabase API{RESET} connection... ", end="", flush=True)
    if "your-project.supabase.co" in settings.SUPABASE_URL:
        print(f"{YELLOW}[SKIPPED (Placeholder URL)]{RESET}")
        results["Supabase API"] = (False, "Placeholder credentials configured.")
    else:
        supabase_ok = check_supabase_connection()
        if supabase_ok:
            print(f"{GREEN}[SUCCESS]{RESET}")
            results["Supabase API"] = (True, "Connected successfully.")
        else:
            print(f"{RED}[FAILED]{RESET}")
            results["Supabase API"] = (False, "Check API key or URL reachability.")

    # 4. Postgres Connection Check (Async)
    print(f"[*] Testing {BOLD}PostgreSQL{RESET} connection... ", end="", flush=True)
    if "db.your-project.supabase.co" in settings.postgres_url_resolved:
        print(f"{YELLOW}[SKIPPED (Placeholder URL)]{RESET}")
        results["PostgreSQL"] = (False, "Placeholder credentials configured.")
    else:
        postgres_ok = await check_postgres_connection()
        if postgres_ok:
            print(f"{GREEN}[SUCCESS]{RESET}")
            results["PostgreSQL"] = (True, "Connected successfully.")
        else:
            print(f"{RED}[FAILED]{RESET}")
            results["PostgreSQL"] = (False, "Check username, password, or host address.")

    # 5. Redis Connection Check (Async)
    print(f"[*] Testing {BOLD}Redis{RESET} connection... ", end="", flush=True)
    if "your-instance.upstash.io" in settings.redis_url_resolved:
        print(f"{YELLOW}[SKIPPED (Placeholder URL)]{RESET}")
        results["Redis"] = (False, "Placeholder credentials configured.")
    else:
        redis_ok = await redis_client.check_connection()
        if redis_ok:
            print(f"{GREEN}[SUCCESS]{RESET}")
            results["Redis"] = (True, "Connected successfully.")
        else:
            print(f"{RED}[FAILED]{RESET}")
            results["Redis"] = (False, "Check configuration and network reachability.")

    # Neo4j client cleanup
    neo4j_client.close()

    # Redis client cleanup
    if redis_client.redis:
        await redis_client.redis.aclose()

    print(f"\n{BOLD}{CYAN}==================================================")
    print("                  SUMMARY REPORT                  ")
    print(f"=================================================={RESET}\n")

    for db, (status, detail) in results.items():
        status_str = f"{GREEN}SUCCESS{RESET}" if status else f"{RED}FAILED/SKIPPED{RESET}"
        print(f"  [-] {BOLD}{db:<15}{RESET}: {status_str:<25} ({detail})")

    print(f"\n{BOLD}{CYAN}=================================================={RESET}\n")

if __name__ == "__main__":
    asyncio.run(check_all_connections())
