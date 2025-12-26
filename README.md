# ComfyUI Mistral Caption Node

A private ComfyUI custom node that uses the **Mistral API (Pixtral)** to generate **descriptive captions for images**, with optional text prompts, model retries, and failure-safe fallbacks.

This project was created primarily to **describe images via API** — for tasks such as captioning, analysis, and structured interpretation — rather than for chat or conversational use.

---

## Why this exists

The main goal of this node is **image description / caption generation** using Mistral’s multimodal models (Pixtral).

Typical use cases:
- Generate captions for images inside ComfyUI workflows
- Describe image content programmatically via API
- Extract structured information from images (JSON mode)
- Use vision models **reliably**, without breaking workflows when an API call fails

This node is designed to be:
- **Deterministic** when needed
- **Failure-tolerant**
- **Cost-aware** (small → medium → large model escalation)
- **Safe to leave unattended** inside larger graphs

---

## What this node does (summary)

- Sends text and/or images to **Mistral / Pixtral models**
- Converts ComfyUI image tensors into Pixtral-compatible base64 data URLs
- Supports **up to 3 images per request**
- Retries automatically using stronger models if a call fails
- Optionally forces **JSON-only output**
- Never hard-codes API keys

---

## Supported Models

Text and vision models supported by default:

- `mistral-small-latest`
- `mistral-medium-latest`
- `mistral-large-latest`
- `pixtral-12b-latest` (multimodal / image understanding)

Model escalation order:
1. Primary model
2. Retry model
3. Final fallback model

If one model fails, the next is tried automatically.

---

## How it works (technical overview)

1. **Images**
   - ComfyUI `IMAGE` tensors are converted to PIL
   - PIL images are encoded as base64 `data:image/png` URLs
   - This format is required by Pixtral

2. **Prompt Construction**
   - System instructions are injected first
   - Optional JSON-only enforcement is prompt-based
   - User content can contain:
     - Text only
     - Text + multiple images

3. **API Execution**
   - Calls `client.chat.complete(...)`
   - Supports:
     - Temperature control
     - Token limits
     - Proxy routing
   - Errors are caught and handled gracefully

4. **Lazy Execution**
   - The node executes only when needed
   - Output is cached internally
   - Prevents repeated API calls during graph evaluation

---

## Inputs

### Required
- **prompt**: Text prompt (used to guide image description)
- **response_type**: `text` or `json`
- **model**: Primary Mistral model

### Optional
- **image_1 / image_2 / image_3**: Images to describe
- **system_instruction**: Additional system-level guidance
- **temperature**: Sampling temperature (negative disables it)
- **num_predict**: Maximum tokens (0 = unlimited)
- **retry_model**: Model to try if the first fails
- **final_fallback_model**: Last-resort model
- **proxy**: HTTP/HTTPS proxy
- **error_fallback_value**: Safe output if all models fail

---

## API Key Handling

The node **never stores API keys in code**.

Set the key using an environment variable:

```bash
export MISTRAL_API_KEY=your_api_key_here
