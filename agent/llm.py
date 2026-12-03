"""The one place that talks to MIT Parley (task A1).

Parley is OpenAI-compatible. We use the OpenAI Python SDK's Chat Completions format:
Parley accepts it for both Claude and GPT models (its Responses API, which the course
homework uses with GPT models, rejects Claude). The API key, base URL and model come
from settings: an environment variable first, then .streamlit/secrets.toml, then
Streamlit Cloud's secrets. The key is never printed.

    reply = chat(messages, tools=None, image=None)

    reply.text        the model's message, if it wrote one
    reply.tool_calls  [ToolCall(id, name, arguments)]; arguments is JSON text
    reply.items       the assistant message: append it to messages to continue,
                      then one tool_result(call, output) per tool call
    reply.usage       {"input_tokens", "output_tokens", "cached_input_tokens"}
    reply.cut_off     True if the reply hit the output-token limit
"""

from __future__ import annotations

import base64
import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRETS_FILE = ROOT / ".streamlit" / "secrets.toml"
DEFAULT_BASE_URL = "https://parley.api.mit.edu/v1"    # what the course's Parley client uses
DEFAULT_MAX_TOKENS = 4096    # Claude needs an output limit; GPT models choose their own

_client = None


# --------------------------------------------------------------------------- settings

def get_setting(name: str, default: str | None = None) -> str | None:
    """Environment variable, then .streamlit/secrets.toml, then Streamlit Cloud secrets."""
    value = os.environ.get(name, "").strip()
    if not value and SECRETS_FILE.exists():
        try:
            with SECRETS_FILE.open("rb") as file:
                value = str(tomllib.load(file).get(name) or "").strip()
        except tomllib.TOMLDecodeError as error:
            raise RuntimeError(f"{SECRETS_FILE.name} is not valid TOML ({error}).") from None
    if not value:
        value = _streamlit_secret(name)
    return value or default


def _streamlit_secret(name: str) -> str:
    """On Streamlit Cloud the secrets live in st.secrets; locally the file is enough."""
    try:
        import streamlit as st
        return str(st.secrets.get(name) or "").strip()
    except Exception:          # streamlit not installed, or no secrets configured
        return ""


def base_url() -> str:
    return get_setting("PARLEY_BASE_URL") or DEFAULT_BASE_URL


def model_name(model: str | None = None) -> str:
    name = model or get_setting("PARLEY_MODEL")
    if not name:
        raise RuntimeError("PARLEY_MODEL is not set. Run scripts/check_parley.py to list "
                           "Parley's models, then add one to .streamlit/secrets.toml.")
    return name


def get_client():
    """One OpenAI client pointed at Parley, created on first use."""
    global _client
    if _client is None:
        key = get_setting("PARLEY_API_KEY")
        if not key:
            raise RuntimeError("PARLEY_API_KEY is not set. Add it to .streamlit/secrets.toml "
                               "(see secrets.toml.example) or set it as an environment variable.")
        from openai import OpenAI
        _client = OpenAI(api_key=key, base_url=base_url(), timeout=60, max_retries=1)
    return _client


def redact(text) -> str:
    """Text (such as an error message) with the API key, or anything shaped like one, hidden."""
    text = str(text)
    try:
        key = get_setting("PARLEY_API_KEY")
    except RuntimeError:
        key = None
    if key:
        text = text.replace(key, "[key hidden]")
    return re.sub(r"\b(?:sk|pk|rk)-[\w\-*.]{6,}", "[key hidden]", text)


def _is_openai(model: str) -> bool:
    return model.startswith(("gpt-", "o1", "o3", "o4"))


# --------------------------------------------------------------------------- images

_SIGNATURES = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"),
               (b"GIF87a", "image/gif"), (b"GIF89a", "image/gif"))


def image_data_url(image: bytes) -> str:
    """A photo as a data URL the model can read. JPEG, PNG, GIF or WebP only."""
    if image[:4] == b"RIFF" and image[8:12] == b"WEBP":
        mime = "image/webp"
    else:
        mime = next((kind for signature, kind in _SIGNATURES if image.startswith(signature)), None)
    if mime is None:
        raise ValueError("Unsupported image format: use a JPEG, PNG, GIF or WebP photo.")
    return f"data:{mime};base64,{base64.b64encode(image).decode('ascii')}"


def _attach_image(messages: list, image: bytes, model: str) -> list:
    """A copy of messages with the image added to the last user message."""
    picture = {"url": image_data_url(image)}
    if _is_openai(model):
        picture["detail"] = "high"                  # small receipt print needs full resolution
    part = {"type": "image_url", "image_url": picture}
    messages = list(messages)
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if message.get("role") == "user":
            content = message.get("content") or []
            parts = ([{"type": "text", "text": content}] if isinstance(content, str)
                     else list(content))
            messages[index] = {**message, "content": parts + [part]}
            return messages
    return messages + [{"role": "user", "content": [part]}]


# --------------------------------------------------------------------------- the call

@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str          # JSON text, exactly as the model wrote it

    def parsed_arguments(self) -> dict:
        """The arguments as a dict; ValueError if the model wrote invalid JSON."""
        try:
            value = json.loads(self.arguments or "{}")
        except json.JSONDecodeError as error:
            raise ValueError(f"{self.name}: arguments are not valid JSON ({error.msg})") from None
        if not isinstance(value, dict):
            raise ValueError(f"{self.name}: arguments must be a JSON object")
        return value


@dataclass
class Reply:
    items: list                      # the assistant message; it stays in the conversation
    tool_calls: list                 # the tools it asked for, in order
    text: str = ""                   # its message, if it wrote one
    usage: dict = field(default_factory=dict)
    cut_off: bool = False            # hit the output-token limit


def tool_result(call: ToolCall, output: str) -> dict:
    """The message that returns one tool's output to the model."""
    return {"role": "tool", "tool_call_id": call.id, "content": output}


def _chat_tool(tool: dict) -> dict:
    """Accept {"type": "function", "name", "description", "parameters"} or Chat format."""
    if "function" in tool:
        return tool
    return {"type": "function", "function": {key: tool[key] for key in
                                             ("name", "description", "parameters") if key in tool}}


def chat(messages, tools=None, image=None, *, model=None, max_output_tokens=None,
         reasoning_effort=None, client=None) -> Reply:
    """One model call. messages use Chat Completions format: {"role": "system" | "user" |
    "assistant" | "tool", ...}. image (bytes) is attached to the last user message."""
    name = model_name(model)
    request = {"model": name,
               "messages": _attach_image(messages, image, name) if image else list(messages)}
    if tools:
        request["tools"] = [_chat_tool(tool) for tool in tools]
    limit = max_output_tokens or (None if _is_openai(name) else DEFAULT_MAX_TOKENS)
    if limit:
        request["max_completion_tokens" if _is_openai(name) else "max_tokens"] = limit
    effort = reasoning_effort or get_setting("PARLEY_REASONING_EFFORT")
    if effort and _is_openai(name):
        request["reasoning_effort"] = effort

    response = (client or get_client()).chat.completions.create(**request)
    if not getattr(response, "choices", None):
        raise RuntimeError(f"Model returned no reply: {redact(getattr(response, 'error', '') or '')}")
    choice = response.choices[0]
    message = choice.message
    calls = [ToolCall(call.id, call.function.name, call.function.arguments or "{}")
             for call in (getattr(message, "tool_calls", None) or [])]
    text = message.content or ""
    item = {"role": "assistant", "content": text or None}
    if calls:
        item["tool_calls"] = [{"id": call.id, "type": "function",
                               "function": {"name": call.name, "arguments": call.arguments}}
                              for call in calls]

    return Reply([item], calls, text, _usage(getattr(response, "usage", None)),
                 cut_off=choice.finish_reason == "length")


def _usage(usage) -> dict:
    """Token counts. For Claude, Parley caches prompts and leaves cached input out of
    prompt_tokens (cache reads and writes are listed apart), so input is counted as
    total minus output, which is right for GPT models too."""
    details = getattr(usage, "prompt_tokens_details", None)
    prompt = getattr(usage, "prompt_tokens", 0) or 0
    output = getattr(usage, "completion_tokens", 0) or 0
    total = getattr(usage, "total_tokens", None)
    cache_read = getattr(details, "cache_read_input_tokens", None) or 0
    cache_write = getattr(details, "cache_write_input_tokens", None) or 0
    if isinstance(total, int) and total >= prompt + output:
        input_tokens = total - output
    else:
        input_tokens = prompt + cache_read + cache_write
    return {"input_tokens": input_tokens, "output_tokens": output,
            "cached_input_tokens": cache_read or getattr(details, "cached_tokens", None) or 0,
            "cache_write_tokens": cache_write}
