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

neo4j_client = Neo4jClient()
