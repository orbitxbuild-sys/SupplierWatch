import httpx
from typing import Optional
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger("groq_service")

class GroqService:
    """
    Service client for interacting with the Groq / Grok LLM Chat Completions API.
    """
    def __init__(self):
        self.api_key = settings.GROQ_API_KEY or settings.GROK_API_KEY
        self.model_name = settings.GROQ_MODEL or "llama-3.3-70b-versatile"
        self.initialized = bool(self.api_key)
        if self.initialized:
            logger.info(f"Groq service initialized successfully with model {self.model_name}.")
        else:
            logger.warning("GROQ_API_KEY is not configured. Groq service calls will fail.")

    async def generate_json(self, system_instruction: str, user_prompt: str) -> Optional[str]:
        """
        Helper method to call the Groq API asynchronously and request a JSON response.
        """
        if not self.initialized:
            logger.error("Groq service is not initialized (missing API key).")
            return None

        try:
            logger.info(f"Attempting to call Groq API with model {self.model_name}...")
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"
            }
            body = {
                "model": self.model_name,
                "messages": [
                    {"role": "system", "content": system_instruction},
                    {"role": "user", "content": user_prompt}
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0.1
            }
            
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers=headers,
                    json=body
                )
            
            if response.status_code == 200:
                result = response.json()["choices"][0]["message"]["content"]
                logger.info("Successfully received response from Groq API.")
                return result
            else:
                logger.warning(
                    f"Groq API returned error status {response.status_code}: {response.text}"
                )
                return None
        except Exception as e:
            logger.error(f"Error calling Groq API: {e}")
            return None

groq_service = GroqService()
