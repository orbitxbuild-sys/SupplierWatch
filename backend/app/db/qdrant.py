from qdrant_client import QdrantClient
from app.core.config import settings

class QdrantDBClient:
    def __init__(self):
        self.client = None

    def connect(self) -> QdrantClient:
        """
        Initializes and returns the Qdrant client.
        """
        if not self.client:
            self.client = QdrantClient(
                url=settings.QDRANT_URL,
                api_key=settings.QDRANT_API_KEY
            )
        return self.client

    def check_connection(self) -> bool:
        """
        Checks connectivity by attempting to list collections in the Qdrant instance.
        """
        try:
            client = self.connect()
            # Simple operation to verify connectivity and authentication
            client.get_collections()
            return True
        except Exception as e:
            print(f"Qdrant Connection Error: {e}")
            return False

qdrant_db_client = QdrantDBClient()
