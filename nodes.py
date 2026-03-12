import logging
import os
import random
import base64
import io

from mistralai import Mistral
from torch import Tensor
from PIL import Image

from .utils import images_to_pillow, temporary_env_var


# -----------------------------
# Model configuration
# -----------------------------

AVAILABLE_MODELS = [
    "mistral-small-latest",
    "mistral-medium-latest",
    "mistral-large-latest",
    "pixtral-12b-latest",
]

DEFAULT_MODEL = "mistral-small-latest"
RETRY_MODEL_DEFAULT = "mistral-medium-latest"


# -----------------------------
# Custom exception
# -----------------------------

class MistralAPIError(Exception):
    pass


# -----------------------------
# Utility helpers
# -----------------------------

def pil_to_data_url(img: Image.Image) -> str:
    """Convert PIL image to base64 data URL for Pixtral."""
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    b64 = base64.b64encode(buffer.getvalue()).decode("utf-8")
    return f"data:image/png;base64,{b64}"


# -----------------------------
# ComfyUI Node
# -----------------------------

class MistralNode:
    @classmethod
    def INPUT_TYPES(cls):  # noqa
        seed = random.randint(1, 2**31)

        return {
            "required": {
                "prompt": ("STRING", {"multiline": True}),
                "response_type": (["text", "json"],),
                "model": (
                    AVAILABLE_MODELS,
                    {"default": DEFAULT_MODEL}
                ),
            },
            "optional": {
                "images": ("IMAGE",),
                "api_key": ("STRING", {}),
                "system_instruction": ("STRING", {"multiline": True}),
                "error_fallback_value": ("STRING", {"lazy": True}),
                "seed": ("INT", {"default": seed, "min": 0, "max": 2**31, "step": 1}),
                "temperature": ("FLOAT", {"default": 0.7, "min": 0, "max": 1, "step": 0.05}),
                "retry_model": (
                    AVAILABLE_MODELS,
                    {"default": RETRY_MODEL_DEFAULT}
                ),
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("text",)
    FUNCTION = "ask_mistral"
    CATEGORY = "Mistral"

    def __init__(self):
        self.text_output: str | None = None
        self.logger = logging.getLogger("ComfyUI-Mistral")

    def ask_mistral(self, **kwargs):
        return (kwargs.get("error_fallback_value") if self.text_output is None else self.text_output,)

    def _configure_client(self, api_key: str | None):
        key = api_key or os.environ.get("MISTRAL_API_KEY")
        if not key:
            raise MistralAPIError("MISTRAL_API_KEY not set")
        self._client = Mistral(api_key=key)

    def _prepare_messages(
        self,
        prompt: str,
        system_instruction: str | None,
        response_type: str,
        images: list[str],
    ):
        messages = []

        if response_type == "json":
            messages.append({
                "role": "system",
                "content": "Respond ONLY with valid JSON. No markdown. No explanations."
            })

        if system_instruction:
            messages.append({
                "role": "system",
                "content": system_instruction
            })

        if images:
            user_content = [{"type": "text", "text": prompt}]
            for img in images:
                user_content.append({
                    "type": "image_url",
                    "image_url": img
                })
            messages.append({
                "role": "user",
                "content": user_content
            })
        else:
            messages.append({
                "role": "user",
                "content": prompt
            })

        self._messages = messages

    def _call_mistral_api(
        self,
        model_name: str,
        temperature: float | None,
    ) -> str:
        try:
            # Proxies removed from UI; default environment proxies will be used if set in OS
            response = self._client.chat.complete(
                model=model_name,
                messages=self._messages,
                temperature=temperature if temperature is not None else 0.7,
                # max_tokens (num_predict) removed to allow model full range
            )
            return response.choices[0].message.content
        except Exception as e:
            raise MistralAPIError(f"API call failed for model {model_name}: {e}") from e

    # -------------------------
    # Lazy execution
    # -------------------------

    def check_lazy_status(
        self,
        prompt: str,
        response_type: str,
        model: str,
        images: Tensor | list[Tensor] | None = None,
        api_key: str | None = None,
        system_instruction: str | None = None,
        error_fallback_value: str | None = None,
        temperature: float | None = None,
        retry_model: str | None = None,
        **kwargs,
    ):
        self.text_output = None

        # 1. Prepare images
        processed_images = []
        if images is not None:
            for pil in images_to_pillow(images):
                processed_images.append(pil_to_data_url(pil))

        # 2. Configure client
        self._configure_client(api_key)

        # 3. Model sequence (Simplified to Primary -> Retry)
        model_sequence = [model]
        if retry_model and retry_model != model:
            model_sequence.append(retry_model)

        self.logger.info(f"Attempting model sequence: {model_sequence}")

        # 4. Try models
        for current_model in model_sequence:
            try:
                self._prepare_messages(
                    prompt=prompt,
                    system_instruction=system_instruction,
                    response_type=response_type,
                    images=processed_images,
                )

                self.text_output = self._call_mistral_api(
                    model_name=current_model,
                    temperature=temperature,
                )

                self.logger.info(f"Success with model: {current_model}")
                return []

            except MistralAPIError as e:
                self.logger.warning(f"Model {current_model} failed: {e}")
                continue

            except Exception as e:
                self.logger.error(f"Unexpected error: {e}", exc_info=True)
                break

        if error_fallback_value is not None:
            return []

        return ["error_fallback_value"]


# -----------------------------
# ComfyUI mappings
# -----------------------------

NODE_CLASS_MAPPINGS = {
    "Ask_Mistral": MistralNode,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "Ask_Mistral": "Mistral Caption",
}