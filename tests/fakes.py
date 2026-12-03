"""A fake model and a fake openFDA, so agent tests run offline and free."""

import re

from agent import llm

SPINACH_RECALL = {
    "product_description": "Baby Spinach, 10 oz clamshell, Brand X",
    "reason_for_recall": "Potential contamination with Listeria monocytogenes.",
    "recalling_firm": "Leafy Farms", "report_date": "20261120", "status": "Ongoing",
    "classification": "Class I", "recall_number": "F-0001-2027"}
INGREDIENT_ONLY = {
    "product_description": "Veggie pouch for toddlers INGREDIENTS: sweet potato, baby spinach",
    "reason_for_recall": "Lead.", "recalling_firm": "Pouch Co", "report_date": "20261001",
    "status": "Ongoing", "classification": "Class II", "recall_number": "F-0002-2027"}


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


class FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code, self._payload = status_code, payload

    def json(self) -> dict:
        return self._payload


class FakeOpenFDA:
    """Stands in for httpx.get on openFDA: answers from a fixed list of recall records."""

    def __init__(self, records=(), status_code: int = 200):
        self.records, self.status_code, self.searches = list(records), status_code, []

    def __call__(self, url, params=None, timeout=None):
        self.searches.append(params["search"])
        if self.status_code != 200:
            return FakeResponse(self.status_code, {"error": {"code": "SERVER_ERROR"}})
        phrase = re.search(r'product_description:"([^"]+)"', params["search"]).group(1)
        hits = [record for record in self.records
                if phrase in record["product_description"].lower()]
        if not hits:
            return FakeResponse(404, {"error": {"code": "NOT_FOUND"}})
        return FakeResponse(200, {"results": hits})
