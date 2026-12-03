"""Check MIT Parley with YOUR key (task A1). You run this; Claude Code does not.

    cd hackathon\\fridge-agent
    .venv\\Scripts\\python.exe scripts\\check_parley.py                  # model from secrets.toml
    .venv\\Scripts\\python.exe scripts\\check_parley.py --model NAME     # try another model

1. Lists the models Parley offers (free: no tokens).
2. "Say hi" in three API formats: OpenAI Chat Completions (what our client uses),
   OpenAI Responses (what the course homework uses) and Anthropic Messages.
3. A tool call with a system prompt, through our client: does the model call
   lookup_storage with a list of foods?
4. An image, through our client: can the model see a red square?
Steps 2-4 are tiny paid calls (a few hundred tokens in all). Your key is never printed,
so the output is safe to paste into the chat.
"""

from __future__ import annotations

import argparse
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent import llm  # noqa: E402

HI = "Say hi in five words or fewer."
OURS = "OpenAI Chat Completions (our client)"
LOOKUP_TOOL = {
    "type": "function",
    "name": "lookup_storage",
    "description": "Look up USDA FoodKeeper storage times for several foods at once.",
    "parameters": {
        "type": "object",
        "properties": {"names": {"type": "array", "items": {"type": "string"},
                                 "description": "Plain food names, e.g. 'chicken breast'."}},
        "required": ["names"],
        "additionalProperties": False,
    },
}


def red_square_png(size: int = 64) -> bytes:
    """A small solid-red PNG built with the standard library (no Pillow needed)."""
    row = b"\x00" + bytes((220, 30, 30)) * size              # filter byte + RGB pixels

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)   # 8-bit RGB
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(row * size)) + chunk(b"IEND", b""))


# --------------------------------------------------------------------------- probes
# Each returns (worked, what happened, token usage).

def hi_chat_completions(model):
    reply = llm.chat([{"role": "user", "content": HI}], model=model)
    return bool(reply.text.strip()), f"reply {reply.text.strip()!r}", reply.usage


def hi_responses(model):
    response = llm.get_client().responses.create(model=model,
                                                 input=[{"role": "user", "content": HI}])
    text = response.output_text or ""
    usage = getattr(response, "usage", None)
    return bool(text.strip()), f"reply {text.strip()!r}", {
        "input_tokens": getattr(usage, "input_tokens", 0) or 0,
        "output_tokens": getattr(usage, "output_tokens", 0) or 0}


def hi_anthropic(model):
    import httpx
    key = llm.get_setting("PARLEY_API_KEY")
    root = (llm.get_setting("PARLEY_ANTHROPIC_BASE_URL")
            or llm.base_url().rstrip("/").removesuffix("/v1"))
    response = httpx.post(
        f"{root}/v1/messages", timeout=60,
        headers={"x-api-key": key, "authorization": f"Bearer {key}",
                 "anthropic-version": "2023-06-01"},
        json={"model": model, "max_tokens": 50, "messages": [{"role": "user", "content": HI}]})
    if response.status_code != 200:
        return False, f"HTTP {response.status_code} from {root}/v1/messages: {response.text[:160]}", {}
    data = response.json()
    text = "".join(block.get("text", "") for block in data.get("content") or []
                   if block.get("type") == "text")
    usage = data.get("usage") or {}
    return bool(text.strip()), f"reply {text.strip()!r}", {
        "input_tokens": usage.get("input_tokens", 0), "output_tokens": usage.get("output_tokens", 0)}


def tool_call(model):
    reply = llm.chat([{"role": "system", "content": "You help people store groceries. "
                                                    "Get storage facts only from tools."},
                      {"role": "user", "content": "Where should I store chicken breast and "
                                                  "spinach? Use the lookup_storage tool."}],
                     tools=[LOOKUP_TOOL], model=model)
    if not reply.tool_calls:
        return False, f"no tool call; reply {reply.text.strip()[:120]!r}", reply.usage
    call = reply.tool_calls[0]
    names = call.parsed_arguments().get("names")
    return (call.name == "lookup_storage" and isinstance(names, list),
            f"called {call.name}({call.arguments})", reply.usage)


def image(model):
    reply = llm.chat([{"role": "user", "content": "What color is this square? One word."}],
                     image=red_square_png(), model=model)
    return "red" in reply.text.lower(), f"reply {reply.text.strip()!r}", reply.usage


def run(title, probe, model, totals):
    try:
        worked, detail, usage = probe(model)
    except Exception as error:      # report and keep going: each probe answers its own question
        worked, detail, usage = False, f"{type(error).__name__}: {error}", {}
    for name in totals:
        totals[name] += usage.get(name) or 0
    tokens = (f"  [{usage.get('input_tokens', 0)} in / {usage.get('output_tokens', 0)} out]"
              if usage else "")
    print(f"   {'PASS' if worked else 'FAIL'}  {title}: {llm.redact(detail)}{tokens}")
    return worked


def main() -> int:
    sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="Check MIT Parley with your key.")
    parser.add_argument("--model", help="model to test (default: PARLEY_MODEL in secrets.toml)")
    args = parser.parse_args()

    print(f"Parley base URL: {llm.base_url()}")
    try:
        client = llm.get_client()
    except RuntimeError as error:
        print(f"Cannot start: {error}")
        return 1

    print("\n1. Models Parley offers (free: no tokens)")
    try:
        names = sorted(model.id for model in client.models.list())
        for name in names:
            print(f"   {name}")
        claude = [name for name in names if "claude" in name.lower()]
        print(f"   -> Claude models: {', '.join(claude) if claude else 'none listed'}")
    except Exception as error:
        print(f"   could not list models: {type(error).__name__}: {llm.redact(error)}")

    model = args.model or llm.get_setting("PARLEY_MODEL")
    if not model:
        print("\nNext: choose a model above, put it in .streamlit/secrets.toml as PARLEY_MODEL "
              "(or pass --model NAME), and run this again.")
        return 1

    totals = {"input_tokens": 0, "output_tokens": 0}
    print(f"\n2. 'Say hi' with {model} in three API formats")
    formats = {OURS: hi_chat_completions,
               "OpenAI Responses (course homework style)": hi_responses,
               "Anthropic Messages": hi_anthropic}
    working = {title: run(title, probe, model, totals) for title, probe in formats.items()}

    if working[OURS]:
        print("\n3-4. Tools and images through our client (Chat Completions)")
        results = [run("tool call with a system prompt", tool_call, model, totals),
                   run("image", image, model, totals)]
    else:
        print("\n3-4. Skipped: our client's format failed for this model.")
        results = [False]

    print(f"\nTokens used: {totals['input_tokens']} in / {totals['output_tokens']} out.")
    if all(results):
        print("Everything our agent needs works with this model.")
        return 0
    print("Something failed: paste this whole output into the chat (it never shows your key).")
    return 1


if __name__ == "__main__":
    sys.exit(main())
