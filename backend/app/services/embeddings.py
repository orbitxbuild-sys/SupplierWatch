from sentence_transformers import SentenceTransformer

# Lazy-loaded embedding model to optimize startup time
_embedding_model = None

def get_embedding_model() -> SentenceTransformer:
    """
    Returns the centralized, shared SentenceTransformer model instance.
    Lazy loads the model on the first invocation to optimize startup latency.
    """
    global _embedding_model
    if _embedding_model is None:
        _embedding_model = SentenceTransformer('all-MiniLM-L6-v2')
    return _embedding_model
