"""Receipt reader (task A2): one model call with the photo and NO tools.

The model returns JSON; this code then checks every field and caps its length before
anything else sees it. Long digit runs (card, account, loyalty numbers) are masked, and
an item name longer than six words is treated as unreadable, so text printed on a
receipt cannot turn into instructions for the agent.
"""

from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass, field
from datetime import date

from agent import llm
from agent.prompts import READER_PROMPT
from agent.tools import clean_name

MAX_BYTES = 10 * 1024 * 1024     # uploads above 10 MB are refused
MAX_SIDE = 2000                  # pixels: enough for receipt print, keeps requests small
MAX_PIXELS = 50_000_000          # a tiny PNG can hold 100M+ flat pixels and need ~1 GB to decode
MAX_LINES = 80
MAX_WORDS = 6


@dataclass
class ReceiptRead:
    lines: list
    store: str | None = None
    printed_date: date | None = None
    usage: dict = field(default_factory=dict)
    problems: list = field(default_factory=list)


def prepare_image(data: bytes) -> bytes:
    """Any photo Pillow can open -> an upright JPEG at most MAX_SIDE pixels on a side."""
    if len(data) > MAX_BYTES:
        raise ValueError("The photo is larger than 10 MB; please upload a smaller one.")
    from PIL import Image, ImageOps
    unreadable = "This file could not be read as a photo; upload a JPG or PNG."
    try:
        image = Image.open(io.BytesIO(data))     # reads the header only
    except Exception:   # not an image, a damaged file, or an absurdly large one
        raise ValueError(unreadable) from None
    if image.width * image.height > MAX_PIXELS:  # check before decoding, which is what costs memory
        raise ValueError("The photo has too many pixels (over 50 megapixels); "
                         "please upload a smaller one.")
    try:
        image.load()
    except Exception:
        raise ValueError(unreadable) from None
    image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=88)
    return out.getvalue()


def _text(value, limit: int) -> str:
    """Printable text with long digit runs masked, squeezed and capped."""
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or ""))
    text = re.sub(r"\d(?:[ -]?\d){5,}", "[number]", text)
    return " ".join(text.split())[:limit].strip()


def _brand(value) -> str | None:
    text = re.sub(r"[^A-Za-z0-9 &'.-]+", " ", _text(value, 60))
    return " ".join(text.split()[:4])[:30].strip() or None


def _number(value, low: float, high: float):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if low <= value <= high else None


def _date(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def clean_lines(raw_lines) -> tuple[list, list]:
    """Checked lines, and the problems found. Malformed items are dropped, never guessed."""
    if not isinstance(raw_lines, list):
        return [], ["The reader returned no item list."]
    lines, dropped, unreadable = [], 0, 0
    for item in raw_lines[:MAX_LINES]:
        if not isinstance(item, dict):
            dropped += 1
            continue
        name = clean_name(item.get("name_guess"))
        readable = item.get("readable") is not False
        if len(name.split()) > MAX_WORDS:      # not a food name; possibly text giving orders
            readable = False
        if not readable:
            name = ""
        line = {"raw": _text(item.get("raw"), 60), "name_guess": name,
                "brand": _brand(item.get("brand")),
                "qty": _number(item.get("qty"), 0.01, 100) or 1,
                "price": _number(item.get("price"), -10_000, 10_000),
                "is_food": item.get("is_food") is True, "readable": readable}
        if not line["raw"] and not line["name_guess"]:
            dropped += 1
            continue
        unreadable += not readable
        lines.append(line)
    problems = []
    if len(raw_lines) > MAX_LINES:
        problems.append(f"Only the first {MAX_LINES} lines were read.")
    if dropped:
        problems.append(f"{dropped} malformed line(s) were dropped.")
    if unreadable:
        problems.append(f"{unreadable} line(s) could not be read clearly; check them in the table.")
    return lines, problems


def _json_object(text: str) -> dict:
    """The JSON object in the model's reply, even if wrapped in ``` fences."""
    text = (text or "").strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in the reply")
    data = json.loads(text[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("the reply is not a JSON object")
    return data


def read_receipt(photo: bytes, *, model=None, chat=llm.chat) -> ReceiptRead:
    """Photo bytes -> checked receipt lines. Raises ValueError for unusable files."""
    image = prepare_image(photo)
    reply = chat([{"role": "system", "content": READER_PROMPT},
                  {"role": "user", "content": "Read this receipt. Return the JSON only."}],
                 image=image, model=model or llm.get_setting("PARLEY_READER_MODEL"),
                 max_output_tokens=6000)
    try:
        data = _json_object(reply.text)
    except ValueError:
        return ReceiptRead([], usage=reply.usage, problems=[
            "The reader could not list the items; try a clearer, flatter photo in good light."])
    lines, problems = clean_lines(data.get("lines"))
    if reply.cut_off:
        problems.append("The receipt was too long to read in one go; some lines may be missing.")
    return ReceiptRead(lines, _text(data.get("store"), 40) or None,
                       _date(data.get("printed_date")), reply.usage, problems)
