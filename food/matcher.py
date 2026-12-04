"""Match a receipt item to a USDA FoodKeeper product (task B2). Plain Python: no AI.

    match("boneless chicken breast")
    -> {"query": ..., "product": {...}, "score": 0.93, "alternatives": [{"id", "label", "score"}]}
    match("paper towels")
    -> {"query": ..., "product": None, "score": 0.0, "alternatives": []}

Score, from 0 to 1:
  0.65 x coverage   share of the query's words found in the product's name, subtitle or
                    USDA keywords; the main food word (the last word that is not a cut
                    such as "fillet" or "breast") counts double
  0.25 x part fit   how fully the query explains the best-matching part of the USDA
                    name ("Citrus fruit, lemon, lime" has a part that is just "lemon"),
                    so "butter" prefers Butter over Peanut butter
  0.10 x name fit   how much of the whole USDA name the query explains
  - 0.08 per word marking another form of the food ("canned", "cooked", "shredded"...)
    that the query does not mention (at most 0.24), and 0.25 for "homemade"/"leftover"
  - 0.20 when the query names a state ("frozen") and the product a different one ("dried")
  + 0.10 when the whole query is one of the product's names or keywords
On an exact tie the food that spoils fastest wins, so a wrong guess errs on the safe
side. Typos are forgiven word by word with rapidfuzz, and a few common names are mapped
to USDA's words ("parmigiano" -> "parmesan"). Obvious non-foods never match. Below
MIN_SCORE, or when neither the main food word nor half of the query is found, there is
no match and the app says "not in USDA data" instead of guessing.
"""

from __future__ import annotations

import re
from datetime import date
from functools import lru_cache

from rapidfuzz import fuzz, process

from food import expiry, foodkeeper

MIN_SCORE = 0.5
MIN_COVERAGE = 0.5
TYPO_SCORE = 88           # rapidfuzz ratio needed to read one word as another


def _stem(word: str) -> str:
    """Crude singular form, applied the same way to queries and USDA names."""
    if len(word) <= 3:
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"                      # berries -> berry
    if word.endswith("oes"):
        return word[:-2]                            # tomatoes -> tomato
    if word.endswith(("ches", "shes", "xes", "sses")):
        return word[:-2]                            # peaches -> peach
    if word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]                            # eggs -> egg
    return word


def _stems(text: str) -> set[str]:
    return {_stem(word) for word in text.split()}


STOPWORDS = _stems("a an and or of the in with w for to on at by from per as no not such etc")
NOISE = _stems(  # receipt, size and marketing words: removed from queries only
    "organic org frsh natural premium select choice fancy grade extra family value pack pk "
    "pkg package brand store large lg small sm medium med jumbo xl mini big size lb lbs oz "
    "ct ea each kg g gal gallon qt quart pt pint dozen doz fl ml l liter count pc pcs food "
    "foods product products item items variety assorted style bag box jar bottle carton tub "
    "container packet pouch case tray can bunch")
NON_FOOD = _stems(  # a query with any of these is not food
    "towel tissue toilet soap detergent shampoo conditioner foil trash garbage napkin battery "
    "diaper wipe bleach sponge toothpaste toothbrush deodorant lotion razor fee tax coupon "
    "discount subtotal litter charcoal candle")
PETS, PET_GOODS = _stems("dog cat pet puppy kitten"), _stems("food treat chow kibble litter toy")
CUTS = _stems(  # never the main food word
    "fillet filet steak chop loin roast breast thigh wing leg drumstick tenderloin cutlet "
    "rib shank slice strip piece half quarter portion")
VARIANTS = _stems(  # forms that keep differently from the plain food
    "cooked canned frozen dried dehydrated smoked stuffed fried rotisserie deli luncheon salad "
    "pickled cured baked boiled prepared mix powdered powder evaporated condensed substitute "
    "lactose instant shelf stable jerky sauce soup pie juice concentrate pudding "
    "dough breaded nugget patty opened whipped sweetened ground vegan extract shredded grated "
    "processed squeezed ultra")
HOMEMADE = _stems("homemade leftover")
STATES = _stems(  # if the query names one and the product a different one, they conflict
    "frozen canned dried dehydrated dry fresh cooked smoked pickled cured refrigerated "
    "instant concentrate")


SYNONYMS = {  # names shoppers or receipts use -> USDA's word (queries only)
    "parmigiano reggiano": "parmesan", "parmigiano": "parmesan", "fruit spread": "jam",
    "garbanzo beans": "chickpeas", "garbanzo": "chickpeas", "prawns": "shrimp",
    "scallions": "green onions", "scallion": "green onion",
}


def receipt_review(raw: str, product: dict | None) -> str | None:
    """Flag forms whose storage guidance changes materially, using the printed line."""
    tokens = set(re.findall(r"[a-z]+", (raw or "").lower()))
    frozen = bool(tokens & {"frozen", "frzn", "frz", "fz"})
    plain_berries = set(words(raw, query=True)) == {"berry"}
    if plain_berries or (tokens & {"berries", "berry"} and not tokens & {
        "fresh", "frsh", "dried", "jam", "juice", "cereal", "yogurt", "pie", "sauce"
    } and not frozen and (not product or product["category"] in {"Produce", "Food Purchased Frozen"})):
        return "berries"
    if "kabucha" in tokens:
        return "identity"
    if product:
        if product["category"] == "Food Purchased Frozen" and not frozen:
            return "form"
        if frozen and not expiry.has_time(product.get("freezer")):
            return "form"
        if product["id"] == 410 and not tokens & {"tea", "teabags"}:
            return "identity"
        if tokens & {"deli", "sliced"} and tokens & {"ham", "beef", "turkey"} and (
            product["subcategory"] == "Fresh" or "cook-before-eating" in product["label"].lower()
            or "uncooked" in product["label"].lower()
        ):
            return "form"
    return None


def words(text, query: bool = False) -> list[str]:
    """Lowercase letter-only words, singularized, without filler (and, for a query,
    without receipt noise and with SYNONYMS applied)."""
    text = str(text or "").lower()
    if query:
        for phrase, usda_word in SYNONYMS.items():
            text = re.sub(rf"\b{phrase}\b", usda_word, text)
    found = [_stem(word) for word in re.findall(r"[^\W\d_]+", text)]
    return [word for word in found
            if word not in STOPWORDS and not (query and word in NOISE)]


@lru_cache(maxsize=1)
def _index():
    entries, vocabulary = [], set()
    for product in foodkeeper.load_products():
        label = set(words(product["label"]))
        parts = [set(words(part)) for part in re.split(r"[,;()]", product["label"])]
        phrases = {" ".join(words(keyword)) for keyword in product["keywords"]}
        phrases |= {" ".join(words(product["label"])), " ".join(words(product["name"]))}
        phrases.discard("")
        every_word = label | {word for phrase in phrases for word in phrase.split()}
        entries.append((product, label, [part for part in parts if part], every_word, phrases))
        vocabulary |= every_word
    return entries, sorted(vocabulary)


def _known(word: str, vocabulary: list[str], known: set[str]) -> str:
    """The USDA word this one probably means ("yoghurt" -> "yogurt"), else itself."""
    if word in known or len(word) < 4:
        return word
    found = process.extractOne(word, vocabulary, scorer=fuzz.ratio, score_cutoff=TYPO_SCORE)
    return found[0] if found else word


def _is_food(raw: list[str]) -> bool:
    found = set(raw)
    return not (found & NON_FOOD or (found & PETS and found & PET_GOODS))


def _score(query: list[str], entry) -> tuple[bool, float]:
    """(acceptable, score). Acceptable means the main food word was found, or at least
    half the query was: "nonfat vanilla greek yogurt" is still yogurt."""
    _product, label, parts, every_word, phrases = entry
    main = next((word for word in reversed(query) if word not in CUTS), query[-1])
    weights = {word: 1 for word in query}
    weights[main] = 2
    asked = weights.keys()
    coverage = sum(w for word, w in weights.items() if word in every_word) / sum(weights.values())
    acceptable = main in every_word or coverage >= MIN_COVERAGE
    part_fit = max((len(part & asked) / len(part) for part in parts), default=0.0)
    name_fit = len(label & asked) / len(label) if label else 0.0
    penalty = min(0.24, 0.08 * len((label & VARIANTS) - asked))
    penalty += 0.25 * len((label & HOMEMADE) - asked)
    query_states, product_states = asked & STATES, label & STATES
    if query_states and product_states and not query_states & product_states:
        penalty += 0.2                  # "frozen peas" is not "Peas, dried split"
    bonus = 0.1 if " ".join(query) in phrases else 0.0
    return acceptable, 0.65 * coverage + 0.25 * part_fit + 0.1 * name_fit - penalty + bonus


def _days_kept(product: dict) -> int:
    """Days the food keeps in its default place; very large when USDA gives no date."""
    kept = expiry.use_by(product, date(2001, 1, 1))
    return (kept - date(2001, 1, 1)).days if kept else 10**6


def match(name: str, limit: int = 3) -> dict:
    """The best USDA product for a food name, its score, and up to limit-1 runners-up."""
    result = {"query": name, "product": None, "score": 0.0, "alternatives": []}
    if not _is_food(words(name)):
        return result
    entries, vocabulary = _index()
    known = set(vocabulary)
    query = [_known(word, vocabulary, known) for word in words(name, query=True)]
    if not query:
        return result
    scored = []
    for entry in entries:
        acceptable, score = _score(query, entry)
        if acceptable and score >= MIN_SCORE:
            scored.append((score, entry[0]))
    # Best score first (uncapped, so ties at 1.0 still sort). On an exact tie, the food
    # that spoils fastest wins: a wrong guess then errs early, never late.
    scored.sort(key=lambda pair: (-round(pair[0], 3), _days_kept(pair[1]), pair[1]["id"]))
    if scored:
        result["product"], result["score"] = scored[0][1], round(min(1.0, scored[0][0]), 2)
        result["alternatives"] = [{"id": p["id"], "label": p["label"],
                                   "score": round(min(1.0, s), 2)} for s, p in scored[1:limit]]
    return result
