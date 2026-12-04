"""The "Your fridge" picture (web/fridge_view.py). Offline and free."""

from datetime import date, timedelta

from web import fridge_view

TODAY = date(2026, 12, 3)


def row(item, place, days=None, match="USDA entry"):
    when = TODAY + timedelta(days=days) if days is not None else None
    return {"item": item, "place": place, "use_by": when, "usda_match": match}


def test_colors_follow_the_how_soon_column():
    assert fridge_view.urgency(TODAY, TODAY) == "red"
    assert fridge_view.urgency(TODAY + timedelta(days=1), TODAY) == "red"
    assert fridge_view.urgency(TODAY + timedelta(days=3), TODAY) == "orange"
    assert fridge_view.urgency(TODAY + timedelta(days=4), TODAY) == "green"
    assert fridge_view.urgency(TODAY - timedelta(days=1), TODAY) == "past"
    assert fridge_view.urgency(None, TODAY) == "none"
    assert fridge_view.urgency("not a date", TODAY) == "none"


def test_every_food_lands_on_its_shelf_and_unplaced_ones_are_kept_apart():
    html = fridge_view.fridge_html([row("milk", "fridge", 5), row("rice", "pantry", 300),
                                    row("peas", "freezer", 200), row("mystery", None)], TODAY)
    for name in ("milk", "rice", "peas", "mystery"):
        assert name in html
    assert html.count("fa-zone-fridge") == 1 and html.count("fa-zone-pantry") == 1
    assert "Not in USDA data" in html
    assert "Not in USDA data" not in fridge_view.fridge_html([row("milk", "fridge", 5)], TODAY)


def test_the_soonest_food_comes_first_on_a_shelf():
    html = fridge_view.fridge_html([row("later", "fridge", 9), row("sooner", "fridge", 1),
                                    row("expired", "fridge", -2)], TODAY)
    assert html.index("expired") < html.index("sooner") < html.index("later")


def test_soon_only_hides_foods_that_are_not_urgent():
    rows = [row("milk", "fridge", 9), row("peas", "fridge", 2), row("old", "fridge", -1)]
    html = fridge_view.fridge_html(rows, TODAY, soon_only=True)
    assert "peas" in html and "old" in html and "milk" not in html


def test_receipt_text_is_escaped_so_it_cannot_add_html():
    evil = '<img src=x onerror=alert(1)>"><script>alert(2)</script>'
    html = fridge_view.fridge_html([row(evil, "fridge", 2, match=evil)], TODAY)
    assert "<img" not in html and "<script" not in html
    assert "&lt;img" in html and "&lt;script" in html and "&quot;&gt;" in html


def test_long_names_are_shortened_and_blank_rows_do_not_crash():
    html = fridge_view.fridge_html([row("x" * 80, "fridge", 2), {"place": "fridge"}, {}], TODAY)
    assert "x" * 30 not in html.replace("x" * 80, "") and "…" in html


def test_pictures_match_common_foods():
    for name, emoji in (("bananas", "🍌"), ("Cherry tomatoes", "🍅"), ("Potato chips", "🍟"),
                        ("Milk, plain or flavored", "🥛"), ("cream cheese", "🧀"),
                        ("Brussels sprouts", "🥦"), ("xyzzy", "🍽️")):
        assert fridge_view.food_emoji(name) == emoji


def test_unmatched_foods_fall_back_to_their_usda_category_then_a_plate():
    assert fridge_view.food_emoji("xyzzy", category="Dairy Products & Eggs") == "🥛"
    assert fridge_view.food_emoji("xyzzy", category="Food Purchased Frozen") == "🧊"
    assert fridge_view.food_emoji("xyzzy", category="unknown") == "🍽️"
    assert fridge_view.food_emoji("Hot dogs") == "🌭" and fridge_view.food_emoji("Quail") == "🍗"
    assert fridge_view.usda_category({"item": "x"}) is None
    assert fridge_view.usda_category({"usda_id": 10**9}) is None


def test_no_usda_food_is_left_with_the_plate_when_its_category_is_known():
    from food import foodkeeper
    plates = [p["name"] for p in foodkeeper.load_products()
              if fridge_view.food_emoji(p["name"], category=p["category"]) == "🍽️"]
    assert plates == []


def test_coffee_is_a_cup_not_a_pea_pod():
    assert fridge_view.food_emoji("coffee", "Coffee, whole beans") == "☕"
    assert fridge_view.food_emoji("green beans") == "🫛"
