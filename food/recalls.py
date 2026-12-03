"""Food recall check with the free openFDA API (task B4). No key needed.

FDA enforcement reports cover FDA-regulated foods. Meat, poultry and egg products are
regulated by USDA FSIS and are NOT in this data, so results say so instead of implying
those foods are clear.

    check(items, today) -> {"coverage": ..., "results": {"3": [recall, ...]}, "errors": [...]}

A recall is reported only if it is ongoing, was reported in the last 12 months, and its
product name (the text before any ingredient list) mentions the food -- and the brand,
when the receipt shows one. It is still only a possible match: the user must compare the
brand, size and lot printed on the package.
"""

from __future__ import annotations

import re
import time
from datetime import date, timedelta

from food import matcher

API = "https://api.fda.gov/food/enforcement.json"
COVERAGE = ("FDA recall reports only. Meat, poultry and egg products are regulated by "
            "USDA FSIS and are not checked here.")
MAX_ITEMS = 15
FORMS = ("frozen", "canned", "dried", "dehydrated")   # a recall of another form does not apply
TIMEOUT_SECONDS = 6
DEADLINE_SECONDS = 25


class RecallError(Exception):
    pass


def _clean(text, limit: int = 40) -> str:
    """Letters, digits and spaces only, so receipt text cannot change the query."""
    return " ".join(re.sub(r"[^A-Za-z0-9 ]+", " ", str(text or "")).split())[:limit].strip()


def search_phrase(name: str) -> str:
    """The last two meaningful words of a food name: "organic boneless chicken breast"
    -> "chicken breast". Receipt filler such as "organic" or "large" is dropped."""
    words = [word for word in _clean(name, 80).lower().split()
             if matcher._stem(word) not in matcher.NOISE | matcher.STOPWORDS]
    return " ".join(words[-2:])


def _query(phrase: str, brand: str, today: date) -> str:
    start = today - timedelta(days=365)
    query = (f'product_description:"{phrase}" AND status:"Ongoing" '
             f'AND report_date:[{start:%Y%m%d} TO {today:%Y%m%d}]')
    if brand:
        query += f' AND product_description:"{brand}"'
    return query


def _product_name(description: str) -> str:
    """The product part of a description: the text before any ingredient list."""
    return re.split(r"ingredient", description, maxsplit=1, flags=re.IGNORECASE)[0].lower()


def _iso(yyyymmdd) -> str | None:
    text = str(yyyymmdd or "")
    return f"{text[:4]}-{text[4:6]}-{text[6:8]}" if len(text) == 8 and text.isdigit() else None


def search_recalls(name: str, brand: str | None, today: date, get=None) -> list[dict]:
    """Ongoing FDA recalls from the last 12 months whose product name mentions the food
    (and the brand, if given). Raises RecallError if openFDA cannot be reached."""
    phrase, brand = search_phrase(name), _clean(brand, 30).lower()
    if not phrase:
        return []
    if get is None:
        import httpx
        get = httpx.get
    try:
        response = get(API, params={"search": _query(phrase, brand, today), "limit": 10},
                       timeout=TIMEOUT_SECONDS)
    except Exception as error:      # network trouble must not stop the whole plan
        raise RecallError(f"openFDA unreachable ({type(error).__name__})") from None
    if response.status_code == 404:  # openFDA's way of saying "no matches"
        return []
    if response.status_code != 200:
        raise RecallError(f"openFDA answered HTTP {response.status_code}")
    recalls, bought_as = [], set(_clean(name, 80).lower().split())
    for record in response.json().get("results") or []:
        description = str(record.get("product_description") or "")
        product = _product_name(description)
        if not all(word in product for word in phrase.split()):
            continue                 # the food is only an ingredient of something else
        product_words = set(re.findall(r"[a-z]+", product))
        if any(form in product_words and form not in bought_as for form in FORMS):
            continue                 # a frozen or canned product, but the item was bought fresh
        if brand and brand not in product and brand not in str(record.get("recalling_firm") or "").lower():
            continue
        recalls.append({
            "product": " ".join(description.split())[:160],
            "reason": " ".join(str(record.get("reason_for_recall") or "").split())[:200],
            "firm": str(record.get("recalling_firm") or "")[:80],
            "reported": _iso(record.get("report_date")),
            "class": record.get("classification"),
            "recall_number": record.get("recall_number"),
        })
    return recalls[:3]


def check(items: list[dict], today: date, get=None, clock=time.monotonic) -> dict:
    """Recalls for several receipt lines: items are {"line", "name", "brand"}."""
    started = clock()
    results, errors = {}, []
    for index, item in enumerate(items[:MAX_ITEMS]):
        if clock() - started > DEADLINE_SECONDS:
            errors.append(f"time limit reached: {len(items[:MAX_ITEMS]) - index} lines not checked")
            break
        try:
            results[str(item["line"])] = search_recalls(item.get("name", ""), item.get("brand"),
                                                        today, get)
        except RecallError as error:
            errors.append(f"line {item['line']}: {error}")
    if len(items) > MAX_ITEMS:
        errors.append(f"only the first {MAX_ITEMS} lines were checked")
    return {"coverage": COVERAGE, "results": results, "errors": errors}
