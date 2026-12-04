"""A fake model, so agent tests run offline and free."""

from agent import llm

def reply(text: str = "", calls=(), usage=(100, 20), cut_off: bool = False) -> llm.Reply:
    """A reply as llm.chat returns it. calls: [(call_id, tool_name, arguments_json)]."""
    tool_calls = [llm.ToolCall(call_id, name, arguments) for call_id, name, arguments in calls]
    item = {"role": "assistant", "content": text or None}
    if tool_calls:
        item["tool_calls"] = [{"id": call.id, "type": "function",
                               "function": {"name": call.name, "arguments": call.arguments}}
                              for call in tool_calls]
    return llm.Reply([item], tool_calls, text,
                     {"input_tokens": usage[0], "output_tokens": usage[1]}, cut_off)


class ScriptedChat:
    """Stands in for llm.chat: plays back replies in order (repeating the last one
    forever) and records every request."""

    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []

    def __call__(self, messages, tools=None, image=None, **options):
        self.requests.append({"messages": list(messages), "tools": tools, "image": image,
                              **options})
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
