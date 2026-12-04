"""The "Your fridge" picture: every planned food as a small tile on the shelf it is stored on.

Pure functions, no Streamlit and no AI: they turn the plan's rows into one block of HTML.
Every piece of text that comes from a receipt or from USDA is escaped here, because the page
shows this block as HTML. Colors follow the table's "How soon" column: red is today or
tomorrow, orange is within 3 days, green is later, grey has no date, dark is past its date.
"""

from __future__ import annotations

import re
from datetime import date
from html import escape

from food import calendar_file
from web.plan import as_date, day_text

ZONES = (("fridge", "❄️", "Fridge", "#EAF4FB", "#B7D7EA"),
         ("pantry", "🏠", "Pantry", "#FBF3E4", "#E3CFA6"),
         ("freezer", "🧊", "Freezer", "#E3EEFB", "#A9C4EA"))
UNSORTED = ("", "❓", "Not in USDA data", "#F3F5F6", "#CFD8DC")
LOOKS = {"red": ("#C62828", "#FDECEA"), "orange": ("#EF6C00", "#FFF3E0"),
         "green": ("#2E7D32", "#EEF6EC"), "none": ("#78909C", "#F3F5F6"),
         "past": ("#37474F", "#ECEFF1")}
ORDER = {"past": 0, "red": 1, "orange": 2, "green": 3, "none": 4}
MAX_NAME = 22

# First match wins, so the specific words come first.
EMOJI = (
    ("🧀", ("cheese",)), ("🍅", ("tomato",)), ("🍟", ("chips", "chip", "fries")),
    ("🥛", ("milk", "cream", "creamer")), ("🥚", ("egg",)),
    ("🥣", ("yogurt", "yoghurt", "kefir")), ("🧈", ("butter", "margarine")),
    ("🍗", ("chicken", "turkey", "poultry", "rotisserie")),
    ("🥓", ("bacon",)), ("🌭", ("sausage", "salami")), ("🍖", ("ham", "ribs", "rib")),
    ("🥩", ("beef", "steak", "pork", "lamb", "meat", "roast", "veal")),
    ("🍤", ("shrimp", "prawn", "crab", "lobster")),
    ("🐟", ("fish", "salmon", "tuna", "sardine", "mackerel", "cod", "tilapia", "trout")),
    ("🍞", ("bread", "bagel", "toast", "croissant", "bun", "roll")),
    ("🥞", ("pancake", "waffle")), ("🍪", ("cookie", "cracker", "biscuit")),
    ("🍫", ("chocolate", "candy", "kit", "kat")),
    ("🍌", ("banana", "plantain")), ("🍎", ("apple",)), ("🍐", ("pear",)),
    ("🍑", ("peach", "nectarine", "plum", "apricot")), ("🍒", ("cherry", "cherries")),
    ("🫐", ("blueberry", "blueberries", "berry", "berries")),
    ("🍓", ("strawberry", "strawberries", "raspberry")),
    ("🍇", ("grape",)), ("🍉", ("watermelon", "melon")), ("🍋", ("lemon", "lime")),
    ("🍊", ("orange", "tangerine", "clementine", "citrus")), ("🥭", ("mango",)),
    ("🍍", ("pineapple",)), ("🥑", ("avocado",)), ("🥥", ("coconut",)),
    ("🥔", ("potato", "potatoes")), ("🍠", ("yam",)),
    ("🧅", ("onion", "leek", "shallot")), ("🧄", ("garlic",)),
    ("🥕", ("carrot",)), ("🥦", ("broccoli", "cauliflower", "sprout", "brussels")),
    ("🥬", ("lettuce", "greens", "spinach", "kale", "chard", "cabbage", "choy", "endive",
            "arugula", "salad")),
    ("🥒", ("cucumber", "zucchini", "squash")), ("🫑", ("bell",)),
    ("🌶️", ("pepper", "jalapeno", "chili", "habanero", "chile")),
    ("🍄", ("mushroom",)), ("🌽", ("corn",)),
    ("☕", ("coffee",)),                       # before beans: USDA's entry is "Coffee, whole beans"
    ("🫛", ("pea", "peas", "bean", "beans", "edamame")),
    ("🍚", ("rice",)), ("🍝", ("pasta", "noodle", "ramen", "spaghetti")),
    ("🍿", ("popcorn",)),
    ("🍵", ("tea",)), ("🧃", ("juice", "soda", "drink", "beverage")),
    ("🍯", ("honey", "syrup")), ("🫒", ("olive", "oil")), ("🌿", ("rosemary", "basil", "herb",
                                                                   "parsley", "mint", "cilantro")),
    ("🧂", ("salt", "spice", "cumin", "peppercorn")), ("🥫", ("canned", "can", "broth", "soup")),
    ("🌮", ("tortilla", "taco")), ("🥟", ("dumpling",)), ("🫙", ("sauce", "jam", "jar")),
    ("🥜", ("peanut", "almond", "nut", "nuts")), ("🍦", ("ice", "cheesecake", "mochi")),
    ("🧆", ("tofu", "tempeh")),
    # Added after checking which USDA entries fell through to the plate.
    ("🥛", ("buttermilk", "eggnog", "whipped", "topping", "formula")), ("🍮", ("pudding", "custard")),
    ("🌭", ("dog", "dogs")), ("🥩", ("goat", "venison", "jerky", "kabob", "kabobs", "giblets")),
    ("🍗", ("duck", "duckling", "goose", "pheasant", "quail", "capon", "hen", "hens", "turducken")),
    ("🦪", ("clam", "clams", "mussel", "mussels", "oyster", "oysters", "scallop", "scallops")),
    ("🦑", ("squid", "calamari")), ("🐟", ("caviar", "herring", "surimi", "seafood", "shellfish")),
    ("🫘", ("miso", "soy", "lentil", "lentils")), ("🥑", ("guacamole",)), ("🧆", ("hummus", "falafel")),
    ("🍰", ("cake", "cakes", "muffin", "muffins", "pie", "pies", "pastry", "pastries", "danish",
            "eclair", "eclairs", "quiche", "frosting", "icing")),
    ("🍩", ("doughnut", "doughnuts", "donut", "donuts")),
    ("🌾", ("flour", "cornmeal", "cornstarch", "quinoa", "cereal", "oat", "oats", "granola")),
    ("🍬", ("sugar", "gelatin", "marshmallow", "marshmallows", "gummy", "molasses", "pectin")),
    ("🍫", ("cocoa",)), ("🥨", ("pretzel", "pretzels")),
    ("🥝", ("kiwi",)), ("🍈", ("cherimoya", "guava", "kumquat", "kumquats", "tamarind")),
    ("🍒", ("cranberries", "cranberry", "pomegranate")), ("🌴", ("date", "dates")),
    ("🍆", ("eggplant",)), ("🥬", ("celery", "asparagus", "artichoke", "artichokes", "okra", "rhubarb")),
    ("🥕", ("beet", "beets", "radish", "radishes", "turnip", "turnips", "rutabaga", "yuca", "cassava",
            "taro", "ginger")),
    ("🎃", ("pumpkin", "pumpkins")),
    ("🥫", ("gravy", "chutney", "marinade", "marinades", "mayonnaise", "mustard", "pesto",
            "salsa", "applesauce", "horseradish")),
    ("🥒", ("pickle", "pickles")), ("🍶", ("vinegar",)), ("💧", ("water",)),
    ("🥜", ("cashew", "cashews", "pecan", "pecans", "macadamia", "macadamias", "tahini")),
    ("🍲", ("leftover", "leftovers", "casserole", "casseroles", "dinner", "dinners", "entree",
            "entrees", "meal", "meals")),
)

# When no word fits, the USDA category (if the food has an entry) still gives a sensible picture.
CATEGORY_EMOJI = (("dairy", "🥛"), ("meat", "🥩"), ("poultry", "🍗"), ("seafood", "🐟"),
                  ("produce", "🥬"), ("baked", "🍞"), ("condiment", "🫙"), ("beverage", "🥤"),
                  ("frozen", "🧊"), ("shelf", "🥫"), ("baby", "🍼"), ("deli", "🥗"),
                  ("vegetarian", "🫘"), ("grain", "🌾"))


def food_emoji(*texts, category: str | None = None) -> str:
    """A picture for a food from its name and USDA match, else its USDA category, else a plate."""
    words = set()
    for text in texts:
        for word in re.findall(r"[a-z]+", str(text or "").lower()):
            words.add(word)
            if len(word) > 3 and word.endswith("s"):
                words.add(word[:-1])                 # "bananas" -> "banana"
                if word.endswith("es"):
                    words.add(word[:-2])             # "tomatoes" -> "tomato"
    for emoji, keywords in EMOJI:
        if words.intersection(keywords):
            return emoji
    for key, emoji in CATEGORY_EMOJI:
        if key in str(category or "").lower():
            return emoji
    return "🍽️"


def usda_category(row: dict) -> str | None:
    """The USDA category of the row's entry, or None (no entry, or the data cannot be read)."""
    if row.get("usda_id") is None:
        return None
    try:
        from food import foodkeeper
        product = foodkeeper.get_product(row["usda_id"])
        return product.get("category") if product else None
    except Exception:
        return None


def urgency(use_by, today: date) -> str:
    """red, orange, green, none (no date) or past; the same cut-offs as the table."""
    when = as_date(use_by)
    if when is None:
        return "none"
    left = (when - today).days
    if left < 0:
        return "past"
    if left <= 1:
        return "red"
    if left <= calendar_file.SOON_DAYS:
        return "orange"
    return "green"


def left_label(use_by, today: date) -> str:
    when = as_date(use_by)
    if when is None:
        return "no date"
    left = (when - today).days
    if left < 0:
        return "past date"
    if left == 0:
        return "today"
    if left == 1:
        return "tomorrow"
    return f"{left} days"


def short(name: str) -> str:
    name = " ".join(str(name or "").split())
    return name if len(name) <= MAX_NAME else name[:MAX_NAME - 1].rstrip() + "…"


def tile(row: dict, today: date) -> str:
    level = urgency(row.get("use_by"), today)
    border, fill = LOOKS[level]
    when = as_date(row.get("use_by"))
    label = left_label(when, today)
    name = row.get("item") or "item"
    tip = f"{name}: {label}"
    if when:
        tip += f" (use by {day_text(when, today)})"
    if row.get("usda_match"):
        tip += f". USDA entry: {row['usda_match']}"
    if row.get("tips"):
        tip += f". {row['tips']}"
    strike = "text-decoration:line-through;" if level == "past" else ""
    return (f'<div class="fa-tile fa-{level}" title="{escape(tip, quote=True)}" '
            f'style="background:{fill};border:2px solid {border};border-radius:14px;'
            f'padding:8px 6px;text-align:center;min-width:0;">'
            f'<div style="font-size:30px;line-height:1.1;">'
            f'{food_emoji(name, row.get("usda_match"), category=usda_category(row))}</div>'
            f'<div style="font-size:13px;font-weight:650;margin-top:2px;color:#1E2A1F;'
            f'overflow-wrap:anywhere;{strike}">{escape(short(name))}</div>'
            f'<div style="font-size:12px;font-weight:700;color:{border};">'
            f'{escape(label)}</div></div>')


def zone(key: str, icon: str, title: str, fill: str, border: str, rows: list,
         today: date) -> str:
    rows = sorted(rows, key=lambda row: (ORDER[urgency(row.get("use_by"), today)],
                                         as_date(row.get("use_by")) or date.max,
                                         str(row.get("item") or "")))
    count = f"{len(rows)} item" + ("" if len(rows) == 1 else "s")
    body = ("".join(tile(row, today) for row in rows) if rows else
            '<div style="grid-column:1/-1;color:#78909C;font-size:13px;padding:10px 0;">'
            "Nothing here.</div>")
    return (f'<div class="fa-zone fa-zone-{escape(key or "other")}" '
            f'style="background:{fill};border:2px solid {border};border-radius:18px;'
            f'padding:12px 14px 14px;">'
            f'<div style="font-weight:750;font-size:15px;color:#1E2A1F;margin-bottom:10px;'
            f'border-bottom:2px dashed {border};padding-bottom:6px;">'
            f'{icon} {escape(title)} <span style="font-weight:500;color:#5B6B5E;">'
            f"· {count}</span></div>"
            f'<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(104px,1fr));'
            f'gap:8px;">{body}</div></div>')


STYLE = (
    "<style>"
    "@keyframes faPulse{0%,100%{box-shadow:0 0 0 0 rgba(198,40,40,.35)}"
    "50%{box-shadow:0 0 0 7px rgba(198,40,40,0)}}"
    ".fa-tile{transition:transform .15s ease}"
    ".fa-tile:hover{transform:translateY(-3px) scale(1.04)}"
    ".fa-red{animation:faPulse 2.2s ease-in-out infinite}"
    "@media (prefers-reduced-motion:reduce){.fa-red{animation:none}.fa-tile{transition:none}}"
    "</style>")
LEGEND = (
    '<div style="display:flex;flex-wrap:wrap;gap:14px;font-size:12px;color:#5B6B5E;'
    'margin-top:8px;"><span>🔴 today or tomorrow</span><span>🟠 within '
    f"{calendar_file.SOON_DAYS} days</span><span>🟢 later</span><span>⚪ no date yet</span>"
    "<span>⚫ past its date</span></div>")


def fridge_html(rows: list, today: date, soon_only: bool = False) -> str:
    """The three shelves (fridge, pantry, freezer) and, if needed, one for foods USDA lacks.

    With soon_only, only foods that are red, orange or past their date are shown."""
    if soon_only:
        rows = [row for row in rows
                if urgency(row.get("use_by"), today) in ("red", "orange", "past")]
    shelves = []
    for key, icon, title, fill, border in ZONES:
        shelves.append(zone(key, icon, title, fill, border,
                            [row for row in rows if row.get("place") == key], today))
    unsorted = [row for row in rows if row.get("place") not in {z[0] for z in ZONES}]
    if unsorted:
        shelves.append(zone(UNSORTED[0], UNSORTED[1], UNSORTED[2], UNSORTED[3], UNSORTED[4],
                            unsorted, today))
    return (f"{STYLE}"
            '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));'
            f'gap:14px;">{"".join(shelves)}</div>{LEGEND}')
