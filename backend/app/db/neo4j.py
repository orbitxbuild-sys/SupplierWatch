from typing import Optional, List
from neo4j import GraphDatabase
from app.core.config import settings

class Neo4jClient:
    def __init__(self):
        self.driver = None

    def connect(self):
        """
        Initializes and returns the Neo4j driver.
        """
        if not self.driver:
            self.driver = GraphDatabase.driver(
                settings.NEO4J_URI,
                auth=(settings.NEO4J_USERNAME, settings.NEO4J_PASSWORD)
            )
        return self.driver

    def close(self):
        """
        Closes the Neo4j driver connection.
        """
        if self.driver:
            self.driver.close()
            self.driver = None

    def check_connection(self) -> bool:
        """
        Verifies connectivity to the Neo4j database instance.
        """
        try:
            driver = self.connect()
            driver.verify_connectivity()
            return True
        except Exception as e:
            print(f"Neo4j Connection Error: {e}")
            return False

    def find_exact_company_match(self, cleaned_name: str) -> Optional[dict]:
        """
        Searches Neo4j for a Company node matching canonical_name or having cleaned_name in aliases.
        """
        driver = self.connect()
        query = """
        MATCH (c:Company)
        WHERE toLower(c.canonical_name) = toLower($cleaned_name)
           OR any(alias IN c.aliases WHERE toLower(alias) = toLower($cleaned_name))
        RETURN id(c) AS node_id, c.canonical_name AS canonical_name, c.country AS country, c.city AS city, c.industry AS industry, c.aliases AS aliases
        LIMIT 1
        """
        try:
            with driver.session() as session:
                result = session.run(query, {"cleaned_name": cleaned_name})
                record = result.single()
                if record:
                    return dict(record)
                return None
        except Exception as e:
            print(f"Neo4j find_exact_company_match error: {e}")
            return None

    def get_all_companies(self) -> List[dict]:
        """
        Returns a list of all company nodes to serve as fuzzy matching candidates.
        """
        driver = self.connect()
        query = """
        MATCH (c:Company)
        RETURN id(c) AS node_id, c.canonical_name AS canonical_name, c.country AS country, c.city AS city, c.industry AS industry, c.aliases AS aliases
        """
        try:
            with driver.session() as session:
                result = session.run(query)
                return [dict(record) for record in result]
        except Exception as e:
            print(f"Neo4j get_all_companies error: {e}")
            return []

neo4j_client = Neo4jClient()
