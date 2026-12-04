"""Matching receipt names to USDA entries (B2). Offline and free.

The plan's check: 20 common foods match correctly; nonsense like "paper towels" does not.
Labels refer to FoodKeeper data version 128.
"""

from datetime import date

import pytest

from food import expiry, foodkeeper
from food.matcher import match

COMMON_FOODS = {
    "boneless chicken breast": "Chicken parts, breast halves, boneless",
    "whole chicken": "Chicken, whole",
    "ground beef": "Beef, ground",
    "bananas": "Bananas",
    "strawberries": "Strawberries",
    "baby spinach": "Lettuce, leaf, spinach",
    "whole milk": "Milk, plain or flavored",
    "large eggs": "Eggs, in shell",
    "butter": "Butter",
    "cheddar cheese": "Cheese, hard such as cheddar, swiss, block parmesan",
    "greek yogurt": "Yogurt",
    "orange juice": "Orange juice, commercially packaged carton",
    "salmon fillet": "Fatty fish, bluefish, catfish, mackerel, mullet, salmon, tuna, etc.",
    "apples": "Apples",
    "potatoes": "Potatoes",
    "tomatoes": "Tomatoes",
    "bacon": "Bacon",
    "white rice": "Rice, white or wild",
    "spaghetti pasta": "Pasta, dry, without eggs",
    "heavy cream": "Cream, heavy",
    "romaine lettuce": "Lettuce, iceberg, romaine",
    "lactose free milk": "Milk, lactose-free",
    "garlic": "Garlic",
    "yoghurt": "Yogurt",                                     # spelling variant
    # Names the live reader produced for a real Whole Foods receipt:
    "nonfat vanilla greek yogurt": "Yogurt",
    "grated parmigiano reggiano": "Cheese, parmesan; shredded or grated",
    "strawberry fruit spread": "Jams, jellies, and preserves",
    "coconut coffee creamer": "Coffee creamer, liquid refrigerated",
}
STARTS_WITH = {
    "lemons": "Citrus fruit",
    "canned black beans": "Canned goods, low acid",
    "frozen peas": "Beans and peas, green",
    "brocoli": "Broccoli",                                    # typo
}
NOT_FOOD = ["paper towels", "dish soap", "trash bags", "aluminum foil", "dog food", "bag fee",
            "sales tax", "coupon", "", "LARGE 2 LB"]


@pytest.mark.parametrize("name, label", COMMON_FOODS.items())
def test_common_foods_match_the_right_entry(name, label):
    assert match(name)["product"]["label"] == label


@pytest.mark.parametrize("name, start", STARTS_WITH.items())
def test_more_foods_match_the_right_entry(name, start):
    assert match(name)["product"]["label"].startswith(start)


@pytest.mark.parametrize("name", NOT_FOOD)
def test_non_food_never_matches(name):
    result = match(name)
    assert result["product"] is None and result["score"] == 0.0 and result["alternatives"] == []


def test_butter_is_not_peanut_butter():           # the plan's named failure mode
    assert "peanut" not in match("butter")["product"]["label"].lower()


def test_frozen_peas_never_become_dried_peas():   # dried peas keep for a year in the pantry
    assert "dried" not in match("frozen peas")["product"]["label"].lower()


def test_an_exact_tie_picks_the_food_that_spoils_first():
    chosen = match("ham")["product"]
    country = next(p for p in foodkeeper.load_products()
                   if p["label"] == "Ham, country ham (whole or half)")
    today = date(2026, 12, 2)
    assert expiry.use_by(chosen, today) <= (expiry.use_by(country, today) or date.max)


def test_scores_and_alternatives_are_well_formed():
    result = match("bacon")
    assert 0.0 < result["score"] <= 1.0
    assert result["alternatives"]
    assert all(alt["score"] <= result["score"] for alt in result["alternatives"])


def test_risky_receipt_forms_depend_on_the_printed_evidence():
    from food import foodkeeper, matcher
    frozen = foodkeeper.get_product(315)
    assert matcher.receipt_review("KABUCHA", foodkeeper.get_product(410)) == "identity"
    assert matcher.receipt_review("BERRIES", frozen) == "berries"
    assert matcher.receipt_review("FRZN BERRIES", frozen) is None
    assert matcher.receipt_review("SLICED HAM", foodkeeper.get_product(90)) == "form"
    assert matcher.receipt_review("STRAWBERRIES", foodkeeper.get_product(481)) is None
