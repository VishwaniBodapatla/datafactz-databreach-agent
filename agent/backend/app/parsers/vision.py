"""vision.py — read a page image with a vision LLM, for pages Tesseract struggled with.

This is the ONLY place that talks to vision models. Providers are tried in the order given by
VISION_PROVIDERS in .env, skipping any provider without an API key. If one fails (rate limit,
outage, wrong model name), the next one is tried; only if all fail does the caller keep Tesseract's text.

    provider   key                 model setting            default model                               cost
    groq       GROQ_API_KEY        GROQ_VISION_MODEL        meta-llama/llama-4-scout-17b-16e-instruct   free (rate-limited)
    anthropic  ANTHROPIC_API_KEY   ANTHROPIC_VISION_MODEL   claude-haiku-5-5                            paid
    openai     OPENAI_API_KEY      OPENAI_VISION_MODEL      gpt-4o-mini                                 paid

.env:   VISION_PROVIDERS=groq,anthropic,openai      (free first, paid only as fallbacks)
"""

import base64
import io
import os

from PIL import Image

PROMPT = (
    "Transcribe all text in this scanned document page exactly as written. "
    "Keep the reading order. For tables, write one row per line with cells "
    "separated by ' | ', header row first. Do not add comments, summaries or markdown."
)
MAX_SIDE = 1600          # longest edge sent, in pixels: enough to read text, small enough for every API

PROVIDERS = {            # name -> (key setting, model setting, default model)
    "groq":      ("GROQ_API_KEY",      "GROQ_VISION_MODEL",      "meta-llama/llama-4-scout-17b-16e-instruct"),
    "anthropic": ("ANTHROPIC_API_KEY", "ANTHROPIC_VISION_MODEL", "claude-haiku-5-5"),
    "openai":    ("OPENAI_API_KEY",    "OPENAI_VISION_MODEL",    "gpt-4o-mini"),
}


# ── Which providers can we use? ──────────────────────────────────────────────
def provider_order() -> list[str]:
    """The providers from VISION_PROVIDERS that have an API key, in that order."""
    wanted = os.getenv("VISION_PROVIDERS", "groq,anthropic,openai")
    names = [p.strip().lower() for p in wanted.split(",") if p.strip()]
    return [p for p in names if p in PROVIDERS and os.getenv(PROVIDERS[p][0])]


def vision_available() -> bool:
    return bool(provider_order())


def model_for(provider: str) -> str:
    _, model_setting, default = PROVIDERS[provider]
    return os.getenv(model_setting, default)


def _png_base64(image: Image.Image) -> str:
    """The page as a PNG, at most MAX_SIDE pixels on its longest edge, base64-encoded."""
    image = image.convert("RGB")
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()


# ── One function per API style ───────────────────────────────────────────────
def _ask_anthropic(b64: str) -> str:
    import anthropic
    client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    message = client.messages.create(
        model=model_for("anthropic"), max_tokens=4096,
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
            {"type": "text", "text": PROMPT}]}])
    return "".join(block.text for block in message.content if block.type == "text")


def _ask_openai_compatible(provider: str, b64: str) -> str:
    """OpenAI and Groq share the same API shape (Groq is OpenAI-compatible)."""
    from openai import OpenAI
    if provider == "groq":
        client = OpenAI(api_key=os.getenv("GROQ_API_KEY"), base_url="https://api.groq.com/openai/v1")
    else:
        client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    model = model_for(provider)
    # Qwen models on Groq "think" out loud unless told not to; other models don't need this.
    extra = {"reasoning_effort": "none"} if provider == "groq" and model.startswith("qwen") else {}
    response = client.chat.completions.create(
        model=model, temperature=0, max_tokens=4096, **extra,
        messages=[{"role": "user", "content": [
            {"type": "text", "text": PROMPT},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}]}])
    return response.choices[0].message.content or ""


def ask(provider: str, image: Image.Image) -> str:
    """Read one page with ONE given provider (used by the chain below and by the test script)."""
    b64 = _png_base64(image)
    if provider == "anthropic":
        text = _ask_anthropic(b64)
    elif provider in ("groq", "openai"):
        text = _ask_openai_compatible(provider, b64)
    else:
        raise ValueError(f"unknown vision provider {provider}")
    return text.strip()


# ── The chain ────────────────────────────────────────────────────────────────
def vision_ocr(image: Image.Image) -> tuple[str, str]:
    """Try each available provider in order. Returns (text, provider that read it).
    Raises only if every provider failed (the caller then keeps Tesseract's text)."""
    errors = []
    for provider in provider_order():
        try:
            text = ask(provider, image)
            if text:
                return text, provider
            errors.append(f"{provider}: empty answer")
        except Exception as e:
            errors.append(f"{provider}: {type(e).__name__}: {str(e)[:120]}")
    raise RuntimeError("all vision providers failed — " + " | ".join(errors))


