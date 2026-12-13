"""llm_router.py — ONE door to every LLM in the project, with two generic tiers:

    cheap    version 1: the cheapest model, used first for everything
    strong   version 2: the stronger model, used when the cheap one is not confident

.env decides the provider and the two model versions (change them between runs to compare providers):
    LLM_PROVIDER=openai              openai | anthropic | groq | deepseek
    LLM_CHEAP_MODEL=gpt-4o-mini
    LLM_STRONG_MODEL=gpt-4o
    LLM_CONFIG=openai                optional label saved with every call (default: the provider name)
    LLM_STRONG_PROVIDER=anthropic    optional: take one tier from another provider
API keys keep their usual names: OPENAI_API_KEY, ANTHROPIC_API_KEY, GROQ_API_KEY, DEEPSEEK_API_KEY.

In any file:
    from app.llm_router import cheap, strong
    reply = cheap.chat(messages, tools=TOOLS, tool_choice="required", purpose="...", subject="...")
    result, reply = cheap.structured(prompt, SomePydanticModel, purpose="...")
    reply = cheap.read_image(pil_image, prompt, purpose="vision_ocr")

Messages use ONE simple format everywhere; the router translates it for each provider:
    {"role": "system" | "user", "content": "..."}                    (+ "image_png_b64" for a picture)
    {"role": "assistant", "content": "...", "tool_calls": [ToolCall, ...]}
    {"role": "tool", "tool_call_id": "...", "content": "..."}

Every call, ok or failed, is logged in breach_llm_calls: when it started and finished, which run and step,
tier, provider, model (+ exact version), input and output tokens, milliseconds, status.
The table is created automatically on the first call. Prompt text is NOT stored (it can contain PII).
"""

import base64
import copy
import io
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import psycopg
from dotenv import load_dotenv
from pydantic import BaseModel

load_dotenv()

DB_URL = (os.getenv("DATABASE_URL_DIRECT") or os.environ["DATABASE_URL"]).replace(
    "postgresql+psycopg://", "postgresql://")

PROVIDERS = {   # name -> API key setting, address, API style
    "openai":    {"key": "OPENAI_API_KEY",    "base_url": None,                             "style": "openai"},
    "groq":      {"key": "GROQ_API_KEY",      "base_url": "https://api.groq.com/openai/v1", "style": "openai"},
    "deepseek":  {"key": "DEEPSEEK_API_KEY",  "base_url": "https://api.deepseek.com",       "style": "openai"},
    "anthropic": {"key": "ANTHROPIC_API_KEY", "base_url": None,                             "style": "anthropic"},
}
DEFAULT_MODELS = {   # provider -> (cheap, strong); only used when .env leaves a model empty
    "openai":    ("gpt-4o-mini", "gpt-4o"),
    "anthropic": ("claude-haiku-5-5", "claude-sonnet-5-5"),
    "groq":      ("openai/gpt-oss-20b", "openai/gpt-oss-120b"),
    "deepseek":  ("deepseek-chat", "deepseek-chat"),
}
MAX_TOKENS = 4096
MAX_IMAGE_SIDE = 1600


# ═════════════════════════════ 1. The shared shapes ════════════════════════════
@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class Reply:
    text: str
    tool_calls: list
    provider: str
    model: str                       # the model we asked for
    model_version: str | None        # the exact model that answered, as the provider reports it
    input_tokens: int | None
    output_tokens: int | None

    @property
    def label(self):
        return f"{self.provider}:{self.model}"


class Tool:
    """A tool the model may call: a Pydantic model (its fields = the arguments) + a name."""
    def __init__(self, model: type[BaseModel], name: str):
        self.model, self.name = model, name
        self.description = (model.__doc__ or name).strip()
        self.schema = _inline_refs(model.model_json_schema())


def assistant_message(reply: Reply) -> dict:
    """Add the model's own answer to the conversation (so it remembers its tool calls)."""
    return {"role": "assistant", "content": reply.text, "tool_calls": reply.tool_calls}


def tool_message(call_id: str, content) -> dict:
    return {"role": "tool", "tool_call_id": call_id,
            "content": content if isinstance(content, str) else json.dumps(content)}


def _inline_refs(schema):
    """Pydantic puts nested models under $defs and points to them with $ref; inline them,
    so every provider gets one plain, self-contained JSON schema."""
    defs = schema.get("$defs", {})

    def resolve(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return resolve(copy.deepcopy(defs[node["$ref"].split("/")[-1]]))
            return {k: resolve(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node
    return resolve(schema)


_clients = {}


def _client(provider):
    if provider not in _clients:
        info = PROVIDERS[provider]
        if info["style"] == "anthropic":
            import anthropic
            _clients[provider] = anthropic.Anthropic(api_key=os.getenv(info["key"]))
        else:
            from openai import OpenAI
            _clients[provider] = OpenAI(api_key=os.getenv(info["key"]), base_url=info["base_url"])
    return _clients[provider]


# ═════════════════════════════ 2. Usage log (tokens, time) ═════════════════════
CREATE_USAGE = """
CREATE TABLE IF NOT EXISTS breach_llm_calls (
    id               BIGSERIAL PRIMARY KEY,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),   -- when the call finished
    started_at       TIMESTAMPTZ,                          -- when the call was sent
    config           TEXT,                                 -- LLM_CONFIG label of the run
    run_id           BIGINT,                               -- orchestrator run (NULL when run by hand)
    step             TEXT,                                 -- parse / detect / er_agent / qa_agent
    tier             TEXT NOT NULL,                        -- cheap / strong
    purpose          TEXT,                                 -- owner_assignment / er_adjudication / qa_link / vision_ocr
    conversation_id  TEXT,                                 -- groups the requests of one agent conversation
    provider         TEXT NOT NULL,                        -- openai / anthropic / groq / deepseek
    model            TEXT NOT NULL,                        -- the model we asked for
    model_version    TEXT,                                 -- the exact model that answered
    input_tokens     INTEGER,                              -- tokens sent (prompt + history + tools + images)
    output_tokens    INTEGER,                              -- tokens the model wrote back
    latency_ms       INTEGER,
    status           TEXT NOT NULL,                        -- ok / error
    error            TEXT,
    subject          TEXT                                  -- what the call was about: 'document HR/x.pdf'
);
CREATE INDEX IF NOT EXISTS breach_llm_calls_run_idx ON breach_llm_calls(run_id);
"""
_usage_ready = False


def _log(tier, purpose, subject, conversation_id, provider, model, reply, started, status, error=None):
    """One row per call, on its own short connection (kept even if the caller's transaction rolls back).
    Logging must never break the pipeline: a logging error is only printed."""
    global _usage_ready
    run_id = os.getenv("BREACH_RUN_ID")
    try:
        with psycopg.connect(DB_URL, autocommit=True) as conn:
            if not _usage_ready:
                conn.execute(CREATE_USAGE)
                _usage_ready = True
            conn.execute(
                """INSERT INTO breach_llm_calls (started_at, config, run_id, step, tier, purpose, conversation_id,
                                                 provider, model, model_version, input_tokens, output_tokens,
                                                 latency_ms, status, error, subject)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (datetime.fromtimestamp(started, tz=timezone.utc),
                 os.getenv("LLM_CONFIG") or os.getenv("LLM_PROVIDER", "openai"),
                 int(run_id) if run_id else None, os.getenv("BREACH_STEP"), tier, purpose, conversation_id,
                 provider, model, reply.model_version if reply else None,
                 reply.input_tokens if reply else None, reply.output_tokens if reply else None,
                 int((time.time() - started) * 1000), status, error, subject))
    except Exception as e:
        print(f"   (llm call not logged: {type(e).__name__}: {e})")


# ═════════════════════════════ 3. OpenAI-style providers (openai, groq, deepseek) ══
def _openai_messages(messages):
    out = []
    for m in messages:
        if m["role"] == "assistant":
            msg = {"role": "assistant", "content": m.get("content") or ""}
            if m.get("tool_calls"):
                msg["tool_calls"] = [{"id": c.id, "type": "function",
                                      "function": {"name": c.name, "arguments": json.dumps(c.args)}}
                                     for c in m["tool_calls"]]
            out.append(msg)
        elif m["role"] == "tool":
            out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": m["content"]})
        elif m.get("image_png_b64"):
            out.append({"role": "user", "content": [
                {"type": "text", "text": m["content"]},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{m['image_png_b64']}"}}]})
        else:
            out.append({"role": m["role"], "content": m["content"]})
    return out


def _openai_tools(tools, provider):
    if provider == "openai":                                    # OpenAI: strict schemas (exact arguments)
        from openai import pydantic_function_tool
        return [pydantic_function_tool(t.model, name=t.name) for t in tools]
    return [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.schema}}
            for t in tools]


def _call_openai_style(provider, model, messages, tools, tool_choice):
    kwargs = {"model": model, "messages": _openai_messages(messages), "temperature": 0, "max_tokens": MAX_TOKENS}
    if tools:
        kwargs["tools"] = _openai_tools(tools, provider)
        if tool_choice in ("required", "auto"):
            kwargs["tool_choice"] = tool_choice
        elif tool_choice:
            kwargs["tool_choice"] = {"type": "function", "function": {"name": tool_choice}}
    if provider == "groq" and model.startswith("qwen"):
        kwargs["reasoning_effort"] = "none"                     # Qwen on Groq: answer directly, no "thinking"
    for _ in range(3):                                          # some models refuse a parameter: drop / rename it
        try:
            response = _client(provider).chat.completions.create(**kwargs)
            break
        except Exception as e:
            text = str(e).lower()
            if "temperature" in text and "temperature" in kwargs:
                kwargs.pop("temperature")
            elif "max_tokens" in text and "max_tokens" in kwargs:
                kwargs["max_completion_tokens"] = kwargs.pop("max_tokens")
            else:
                raise
    message = response.choices[0].message
    calls = [ToolCall(c.id, c.function.name, json.loads(c.function.arguments or "{}"))
             for c in (message.tool_calls or [])]
    text = re.sub(r"<think>.*?</think>", "", message.content or "", flags=re.S).strip()
    usage = response.usage
    return Reply(text, calls, provider, model, getattr(response, "model", None),
                 getattr(usage, "prompt_tokens", None), getattr(usage, "completion_tokens", None))


# ═════════════════════════════ 4. Anthropic ════════════════════════════════════
def _anthropic_messages(messages):
    """Anthropic: system prompt apart; tool results go in a USER turn; roles must alternate,
    so consecutive turns of the same role are joined."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    out = []

    def add(role, blocks):
        if out and out[-1]["role"] == role:
            out[-1]["content"].extend(blocks)
        else:
            out.append({"role": role, "content": list(blocks)})

    for m in messages:
        if m["role"] == "system":
            continue
        if m["role"] == "user":
            blocks = []
            if m.get("image_png_b64"):
                blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                           "data": m["image_png_b64"]}})
            blocks.append({"type": "text", "text": m["content"]})
            add("user", blocks)
        elif m["role"] == "assistant":
            blocks = [{"type": "text", "text": m["content"]}] if m.get("content") else []
            blocks += [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.args}
                       for c in m.get("tool_calls") or []]
            add("assistant", blocks or [{"type": "text", "text": "(no text)"}])
        elif m["role"] == "tool":
            add("user", [{"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}])
    return system, out


def _call_anthropic(model, messages, tools, tool_choice):
    system, converted = _anthropic_messages(messages)
    kwargs = {"model": model, "max_tokens": MAX_TOKENS, "messages": converted}
    if system:
        kwargs["system"] = system
    if tools:
        kwargs["tools"] = [{"name": t.name, "description": t.description, "input_schema": t.schema} for t in tools]
        if tool_choice == "required":
            kwargs["tool_choice"] = {"type": "any"}
        elif tool_choice == "auto":
            kwargs["tool_choice"] = {"type": "auto"}
        elif tool_choice:
            kwargs["tool_choice"] = {"type": "tool", "name": tool_choice}
    response = _client("anthropic").messages.create(**kwargs)
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    calls = [ToolCall(b.id, b.name, dict(b.input)) for b in response.content if b.type == "tool_use"]
    return Reply(text, calls, "anthropic", model, getattr(response, "model", None),
                 response.usage.input_tokens, response.usage.output_tokens)


# ═════════════════════════════ 5. The two tiers ════════════════════════════════
class LLM:
    """One tier: 'cheap' (version 1) or 'strong' (version 2). Provider and model come from .env."""

    def __init__(self, tier: str):
        self.tier = tier
        index = 0 if tier == "cheap" else 1
        self.provider = (os.getenv(f"LLM_{tier.upper()}_PROVIDER") or os.getenv("LLM_PROVIDER", "openai")).strip().lower()
        if self.provider not in PROVIDERS:
            raise ValueError(f"unknown LLM provider '{self.provider}': use one of {', '.join(PROVIDERS)}")
        self.model = (os.getenv(f"LLM_{tier.upper()}_MODEL") or DEFAULT_MODELS[self.provider][index]).strip()

    @property
    def label(self):
        return f"{self.provider}:{self.model}"

    def available(self) -> bool:
        return bool(os.getenv(PROVIDERS[self.provider]["key"]))

    def chat(self, messages, tools=None, tool_choice=None, purpose=None, subject=None,
             conversation_id=None) -> Reply:
        """Send the conversation; returns a Reply. Logged either way; errors are raised to the caller."""
        started = time.time()
        try:
            if PROVIDERS[self.provider]["style"] == "anthropic":
                reply = _call_anthropic(self.model, messages, tools or [], tool_choice)
            else:
                reply = _call_openai_style(self.provider, self.model, messages, tools or [], tool_choice)
        except Exception as e:
            _log(self.tier, purpose, subject, conversation_id, self.provider, self.model, None, started, "error",
                 f"{type(e).__name__}: {str(e)[:300]}")
            raise
        _log(self.tier, purpose, subject, conversation_id, self.provider, self.model, reply, started, "ok")
        return reply

    def structured(self, prompt, schema: type[BaseModel], purpose=None, subject=None, system=None,
                   conversation_id=None):
        """Answer in the shape of a Pydantic model, with any provider: the model is made to call one
        'submit_result' tool whose arguments ARE the answer. Returns (schema instance, Reply)."""
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        reply = self.chat(messages, tools=[Tool(schema, "submit_result")], tool_choice="submit_result",
                          purpose=purpose, subject=subject, conversation_id=conversation_id)
        if not reply.tool_calls:
            raise ValueError(f"{self.label} did not return the structured answer")
        return schema.model_validate(reply.tool_calls[0].args), reply

    def read_image(self, image, prompt, purpose="vision_ocr", subject=None) -> Reply:
        """Send one picture (a PIL image) with a prompt; reply.text is what the model read."""
        image = image.convert("RGB")
        image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        b64 = base64.b64encode(buffer.getvalue()).decode()
        return self.chat([{"role": "user", "content": prompt, "image_png_b64": b64}],
                         purpose=purpose, subject=subject)


cheap = LLM("cheap")
strong = LLM("strong")