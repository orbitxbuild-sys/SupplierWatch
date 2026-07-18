from typing import List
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

    def search_company_embeddings(self, vector: List[float], limit: int = 5) -> List[dict]:
        """
        Performs nearest neighbor search in Qdrant collection 'global_supply_chain_buffer'.
        """
        client = self.connect()
        try:
            results = client.search(
                collection_name="global_supply_chain_buffer",
                query_vector=vector,
                limit=limit
            )
            candidates = []
            for res in results:
                payload = res.payload or {}
                candidates.append({
                    "node_id": payload.get("node_id"),
                    "canonical_name": payload.get("canonical_name"),
                    "country": payload.get("country"),
                    "city": payload.get("city"),
                    "industry": payload.get("industry"),
                    "aliases": payload.get("aliases", []),
                    "score": float(res.score)
                })
            return candidates
        except Exception as e:
            print(f"Qdrant search_company_embeddings error: {e}")
            return []

qdrant_db_client = QdrantDBClient()
