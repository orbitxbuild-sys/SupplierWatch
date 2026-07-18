import google.generativeai as genai
import google.api_core.exceptions
from typing import Optional, Dict, Any
from tenacity import retry, wait_random_exponential, stop_after_attempt, retry_if_exception_type
from app.core.config import settings
from app.core.logging import get_logger
from app.services.groq import groq_service

logger = get_logger("gemini_service")

@retry(
    wait=wait_random_exponential(min=5, max=60),
    stop=stop_after_attempt(5),
    retry=retry_if_exception_type((google.api_core.exceptions.ResourceExhausted, google.api_core.exceptions.ServiceUnavailable)),
    reraise=True
)
async def _call_gemini_with_retry(model, user_prompt, generation_config):
    logger.info("Sending request to Gemini API (with auto-retry support)...")
    return await model.generate_content_async(
        user_prompt,
        generation_config=generation_config
    )

class GeminiService:
    def __init__(self):
        self.api_key = settings.GEMINI_API_KEY
        self.model_name = settings.GEMINI_MODEL or "gemini-1.5-flash"
        self.initialized = False
        
        if self.api_key:
            try:
                genai.configure(api_key=self.api_key)
                self.initialized = True
                logger.info(f"Gemini service initialized successfully with model {self.model_name}.")
            except Exception as e:
                logger.error(f"Failed to configure Google Generative AI SDK: {e}")
        else:
            logger.warning("GEMINI_API_KEY is not configured. Gemini service calls will fail.")

    async def generate_json(self, system_instruction: str, user_prompt: str) -> Optional[str]:
        """
        Helper method to request a JSON response, using Groq as primary and Gemini as fallback.
        """
        # 1. Try Groq (or Grok) first if configured
        if groq_service.initialized:
            result = await groq_service.generate_json(system_instruction, user_prompt)
            if result is not None:
                return result
            logger.info("Groq API call returned None. Falling back to Gemini...")

        # 2. Fallback to Gemini
        if not self.initialized:
            logger.error("Gemini service is not initialized and Groq failed/is not configured.")
            return None

        try:
            logger.info("Falling back to Gemini API...")
            # Create a model instance specifying the system instructions
            model = genai.GenerativeModel(
                model_name=self.model_name,
                system_instruction=system_instruction
            )
            
            # Configure response mimetype to JSON if supported by the model
            generation_config = genai.types.GenerationConfig(
                response_mime_type="application/json",
                temperature=0.1
            )
            
            response = await _call_gemini_with_retry(model, user_prompt, generation_config)
            return response.text
        except Exception as e:
            logger.error(f"Error calling Gemini API after retry attempts: {e}")
            return None

gemini_service = GeminiService()
