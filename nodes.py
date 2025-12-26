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
FALLBACK_MODEL_DEFAULT = "mistral-large-latest"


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
                "api_key": ("STRING", {}),
                "proxy": ("STRING", {}),
                "image_1": ("IMAGE",),
                "image_2": ("IMAGE",),
                "image_3": ("IMAGE",),
                "system_instruction": ("STRING", {}),
                "error_fallback_value": ("STRING", {"lazy": True}),
                "seed": ("INT", {"default": seed, "min": 0, "max": 2**31, "step": 1}),
                "temperature": ("FLOAT", {"default": -0.05, "min": -0.05, "max": 1, "step": 0.05}),
                "num_predict": ("INT", {"default": 0, "min": 0, "max": 1048576, "step": 1}),
                "retry_model": (
                    AVAILABLE_MODELS,
                    {"default": RETRY_MODEL_DEFAULT}
                ),
                "final_fallback_model": (
                    AVAILABLE_MODELS,
                    {"default": FALLBACK_MODEL_DEFAULT}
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

    # -------------------------
    # Public ComfyUI entrypoint
    # -------------------------

    def ask_mistral(self, **kwargs):
        return (kwargs.get("error_fallback_value") if self.text_output is None else self.text_output,)

    # -------------------------
    # Internal helpers
    # -------------------------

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

        # JSON mode is prompt-based in Mistral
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
        num_predict: int | None,
    ) -> str:
        try:
            with temporary_env_var("HTTP_PROXY", self._proxy), temporary_env_var("HTTPS_PROXY", self._proxy):
                response = self._client.chat.complete(
                    model=model_name,
                    messages=self._messages,
                    temperature=temperature if temperature is not None and temperature >= 0 else None,
                    max_tokens=num_predict if num_predict and num_predict > 0 else None,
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
        api_key: str | None = None,
        proxy: str | None = None,
        image_1: Tensor | list[Tensor] | None = None,
        image_2: Tensor | list[Tensor] | None = None,
        image_3: Tensor | list[Tensor] | None = None,
        system_instruction: str | None = None,
        error_fallback_value: str | None = None,
        temperature: float | None = None,
        num_predict: int | None = None,
        retry_model: str | None = None,
        final_fallback_model: str | None = None,
        **kwargs,
    ):
        self.text_output = None
        self._proxy = proxy

        # 1. Prepare images
        images = []
        for image in [image_1, image_2, image_3]:
            if image is not None:
                for pil in images_to_pillow(image):
                    images.append(pil_to_data_url(pil))

        # 2. Configure client
        self._configure_client(api_key)

        # 3. Model sequence
        model_sequence = [model]
        if retry_model and retry_model != model:
            model_sequence.append(retry_model)
        if final_fallback_model and final_fallback_model not in model_sequence:
            model_sequence.append(final_fallback_model)

        self.logger.info(f"Attempting model sequence: {model_sequence}")

        # 4. Try models
        for current_model in model_sequence:
            try:
                self._prepare_messages(
                    prompt=prompt,
                    system_instruction=system_instruction,
                    response_type=response_type,
                    images=images,
                )

                self.text_output = self._call_mistral_api(
                    model_name=current_model,
                    temperature=temperature,
                    num_predict=num_predict,
                )

                self.logger.info(f"Success with model: {current_model}")
                return []

            except MistralAPIError as e:
                self.logger.warning(f"Model {current_model} failed: {e}")
                continue

            except Exception as e:
                self.logger.error(f"Unexpected error: {e}", exc_info=True)
                break

        # 5. Failure handling
        if error_fallback_value is not None:
            self.logger.warning("All models failed, returning fallback value")
            return []

        if error_fallback_value == "":
            raise Exception("All model attempts failed with empty fallback value.")

        return ["error_fallback_value"]


# -----------------------------
# ComfyUI mappings
# -----------------------------

NODE_CLASS_MAPPINGS = {
    "Ask_Mistral": MistralNode,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "Ask_Mistral": "Ask Mistral",
}
