"""Lazy Gemini API wrapper for structured JSON extraction and concept image generation."""

import io
import json
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from app.brandpipe.config import Settings

T = TypeVar("T", bound=BaseModel)


class GeminiClient:
    """Wrapper around google-genai with lazy initialization and schema repair retries."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or Settings()
        self._genai_client: genai.Client | None = None

    def has_api_key(self) -> bool:
        """Return True when a non-empty Gemini API key is configured."""
        return bool(self.settings.gemini_api_key.strip())

    def _client(self) -> genai.Client:
        """Lazily construct the google-genai client only for live API calls."""
        if not self.has_api_key():
            raise RuntimeError("GEMINI_API_KEY is not configured.")
        if self._genai_client is None:
            self._genai_client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._genai_client

    def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        system_instruction: str | None = None,
        max_retries: int = 1,
    ) -> T:
        """Generate structured JSON validated against a Pydantic v2 schema."""
        current_prompt = prompt
        last_error: Exception | None = None

        for attempt in range(max_retries + 1):
            config = types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=schema,
                system_instruction=system_instruction,
                temperature=0.3,
            )
            response = self._client().models.generate_content(
                model=self.settings.gemini_text_model,
                contents=current_prompt,
                config=config,
            )
            raw_text = (response.text or "").strip()
            try:
                if not raw_text:
                    raise ValueError("Model returned an empty response body.")
                return schema.model_validate_json(raw_text)
            except (ValidationError, json.JSONDecodeError, ValueError) as exc:
                last_error = exc
                if attempt >= max_retries:
                    break
                current_prompt = (
                    f"{prompt}\n\n"
                    f"The previous JSON output failed validation with error:\n{exc}\n"
                    "Repair the JSON so it strictly matches the required schema."
                )

        assert last_error is not None
        raise last_error

    def generate_concept_image(self, prompt: str) -> bytes | None:
        """Generate a 1:1 PNG concept image, returning None cleanly on offline or API failure."""
        if not self.has_api_key():
            return None

        try:
            response = self._client().models.generate_images(
                model=self.settings.gemini_image_model,
                prompt=prompt,
                config=types.GenerateImagesConfig(
                    number_of_images=1,
                    output_mime_type="image/png",
                    aspect_ratio="1:1",
                ),
            )
            generated_images = getattr(response, "generated_images", None) or []
            if not generated_images:
                return None

            image = getattr(generated_images[0], "image", None)
            if image is None:
                return None

            image_bytes = getattr(image, "image_bytes", None)
            if isinstance(image_bytes, (bytes, bytearray)) and len(image_bytes) > 0:
                return bytes(image_bytes)

            if hasattr(image, "save"):
                buffer = io.BytesIO()
                image.save(buffer, format="PNG")
                data = buffer.getvalue()
                return data if data else None

            return None
        except Exception:  # noqa: BLE001 - concept image generation is optional and must never crash the pipeline
            return None
