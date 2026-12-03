"""The Parley client's request and reply handling (A1), with a fake client.

Offline and free: nothing here reaches Parley, and the real secrets file is never read.
"""

from types import SimpleNamespace

import pytest

from agent import llm

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 16
CLAUDE, GPT = "claude-sonnet-5-5", "gpt-5.4-mini"
# tests/conftest.py keeps the real secrets file and environment out of every test.


def fake_client(text=None, tool_calls=(), finish_reason="stop"):
    sent = []

    def create(**request):
        sent.append(request)
        calls = [SimpleNamespace(id=call_id, function=SimpleNamespace(name=name, arguments=args))
                 for call_id, name, args in tool_calls]
        message = SimpleNamespace(content=text, tool_calls=calls or None)
        usage = SimpleNamespace(prompt_tokens=12, completion_tokens=3,
                                prompt_tokens_details=SimpleNamespace(cached_tokens=4))
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason=finish_reason)],
                               usage=usage)

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))), sent


LOOKUP = {"type": "function", "name": "lookup_storage", "description": "USDA times",
          "parameters": {"type": "object", "properties": {}}}


def test_image_data_url_checks_the_format():
    assert llm.image_data_url(PNG).startswith("data:image/png;base64,")
    assert llm.image_data_url(JPEG).startswith("data:image/jpeg;base64,")
    with pytest.raises(ValueError):
        llm.image_data_url(b"definitely not an image")


def test_tool_calls_text_and_usage_come_back():
    client, sent = fake_client(tool_calls=[("c1", "lookup_storage", '{"names": ["chicken"]}')])
    reply = llm.chat([{"role": "system", "content": "Be brief."},
                      {"role": "user", "content": "hi"}], tools=[LOOKUP], model=CLAUDE, client=client)
    call = reply.tool_calls[0]
    assert call.name == "lookup_storage" and call.parsed_arguments() == {"names": ["chicken"]}
    assert reply.items == [{"role": "assistant", "content": None, "tool_calls": [
        {"id": "c1", "type": "function",
         "function": {"name": "lookup_storage", "arguments": '{"names": ["chicken"]}'}}]}]
    assert reply.usage == {"input_tokens": 12, "output_tokens": 3, "cached_input_tokens": 4,
                           "cache_write_tokens": 0}
    request = sent[0]
    assert request["tools"] == [{"type": "function", "function": {
        "name": "lookup_storage", "description": "USDA times",
        "parameters": {"type": "object", "properties": {}}}}]
    assert request["max_tokens"] == llm.DEFAULT_MAX_TOKENS       # Claude needs a limit
    assert "reasoning_effort" not in request


def test_parley_claude_usage_counts_cached_input():
    # Real shape seen from Parley: cached input is left out of prompt_tokens.
    usage = SimpleNamespace(prompt_tokens=4, completion_tokens=20, total_tokens=1651,
                            prompt_tokens_details=SimpleNamespace(
                                cached_tokens=None, cache_read_input_tokens=552,
                                cache_write_input_tokens=1075))
    assert llm._usage(usage) == {"input_tokens": 1631, "output_tokens": 20,
                                 "cached_input_tokens": 552, "cache_write_tokens": 1075}


def test_a_tool_result_goes_back_as_a_tool_message():
    call = llm.ToolCall("c1", "lookup_storage", "{}")
    assert llm.tool_result(call, '{"ok": true}') == {"role": "tool", "tool_call_id": "c1",
                                                     "content": '{"ok": true}'}


def test_image_goes_on_the_last_user_message_without_changing_the_callers_list():
    client, sent = fake_client(text="Red")
    messages = [{"role": "system", "content": "Be brief."},
                {"role": "user", "content": "What color?"}]
    reply = llm.chat(messages, image=PNG, model=CLAUDE, client=client)
    parts = sent[0]["messages"][1]["content"]
    assert parts[0] == {"type": "text", "text": "What color?"}
    assert parts[1]["type"] == "image_url"
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert "detail" not in parts[1]["image_url"]
    assert messages[1]["content"] == "What color?"
    assert reply.text == "Red" and reply.items == [{"role": "assistant", "content": "Red"}]


def test_gpt_models_get_their_own_settings():
    client, sent = fake_client(text="ok")
    llm.chat([{"role": "user", "content": "hi"}], image=PNG, model=GPT, max_output_tokens=500,
             reasoning_effort="low", client=client)
    request = sent[0]
    assert request["max_completion_tokens"] == 500 and "max_tokens" not in request
    assert request["reasoning_effort"] == "low"
    assert request["messages"][0]["content"][1]["image_url"]["detail"] == "high"


def test_a_cut_off_reply_is_flagged():
    client, _ = fake_client(text="half a sent", finish_reason="length")
    assert llm.chat([{"role": "user", "content": "hi"}], model=CLAUDE, client=client).cut_off


def test_bad_tool_arguments_raise_a_clear_error():
    with pytest.raises(ValueError, match="not valid JSON"):
        llm.ToolCall("c1", "lookup_storage", "{names: chicken").parsed_arguments()


def test_settings_come_from_the_environment_first_then_the_file(monkeypatch):
    llm.SECRETS_FILE.write_text('PARLEY_MODEL = "from-file"\n', encoding="utf-8")
    assert llm.get_setting("PARLEY_MODEL") == "from-file"
    monkeypatch.setenv("PARLEY_MODEL", "from-env")
    assert llm.get_setting("PARLEY_MODEL") == "from-env"


def test_missing_key_or_model_gives_a_clear_error():
    with pytest.raises(RuntimeError, match="PARLEY_API_KEY"):
        llm.get_client()
    with pytest.raises(RuntimeError, match="PARLEY_MODEL"):
        llm.model_name()


def test_redact_hides_the_key(monkeypatch):
    monkeypatch.setenv("PARLEY_API_KEY", "sk-test-1234567890abcdef")
    shown = llm.redact("Incorrect API key provided: sk-test-1234567890abcdef")
    assert "1234567890" not in shown and "[key hidden]" in shown
