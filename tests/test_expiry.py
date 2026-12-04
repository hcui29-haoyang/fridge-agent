"""Use-by math with exact dates (B3). Offline and free.

The products are illustrative, in the shape food/foodkeeper.py will produce; they are
not quotes from USDA data.
"""

from datetime import date

import pytest

from food import expiry

CHICKEN = {"name": "Chicken, raw", "pantry": None,
           "fridge": {"min": 1, "max": 2, "unit": "days"},
           "freezer": {"min": 9, "max": 12, "unit": "months"}}
CANNED = {"name": "Canned vegetables", "pantry": {"min": 2, "max": 5, "unit": "years"},
          "fridge": None, "fridge_opened": {"min": 3, "max": 4, "unit": "days"}}
MILK = {"name": "Milk", "fridge": {"min": 1, "max": 2, "unit": "weeks"},
        "fridge_opened": {"min": 3, "max": 5, "unit": "days"}}
HONEY = {"name": "Honey", "pantry": {"indefinite": True}}
FROZEN_DINNER = {"name": "Frozen dinner", "freezer": {"min": 3, "max": 4, "unit": "months"}}
DEC_2 = date(2026, 12, 2)


def test_chicken_in_fridge_uses_short_end():          # the plan's own example
    assert expiry.use_by(CHICKEN, DEC_2, "fridge") == date(2026, 12, 3)


def test_default_place_is_fridge_then_pantry_then_freezer():
    assert expiry.default_place(CHICKEN) == "fridge"
    assert expiry.default_place(CANNED) == "pantry"
    assert expiry.default_place(FROZEN_DINNER) == "freezer"
    assert expiry.default_place({"name": "mystery"}) is None
    assert expiry.use_by(CHICKEN, DEC_2) == date(2026, 12, 3)


def test_moving_chicken_to_freezer_moves_date_months_out():
    assert expiry.use_by(CHICKEN, DEC_2, "freezer") == date(2027, 9, 2)


def test_months_and_years_count_like_a_calendar():
    assert expiry.add_time(date(2027, 1, 31), 1, "months") == date(2027, 2, 28)
    assert expiry.add_time(date(2028, 1, 31), 1, "months") == date(2028, 2, 29)
    assert expiry.add_time(date(2028, 2, 29), 1, "years") == date(2029, 2, 28)
    assert expiry.add_time(DEC_2, 2, "years") == date(2028, 12, 2)


def test_short_units_never_round_up():
    assert expiry.add_time(DEC_2, 3, "weeks") == date(2026, 12, 23)
    assert expiry.add_time(DEC_2, 2, "hours") == DEC_2
    assert expiry.add_time(DEC_2, 1.5, "days") == date(2026, 12, 3)
    assert expiry.add_time(DEC_2, 1, "Day") == date(2026, 12, 3)


def test_no_usda_time_means_no_date():
    assert expiry.use_by(CHICKEN, DEC_2, "pantry") is None
    assert expiry.use_by(HONEY, DEC_2) is None                # keeps indefinitely
    assert expiry.use_by({"name": "mystery"}, DEC_2) is None


def test_opened_milk_never_outlives_unopened_milk():
    assert expiry.use_by(MILK, DEC_2, "fridge", opened=True,
                         opened_on=date(2026, 12, 4)) == date(2026, 12, 7)
    assert expiry.use_by(MILK, DEC_2, "fridge", opened=True,
                         opened_on=date(2026, 12, 8)) == date(2026, 12, 9)
    assert expiry.use_by(MILK, DEC_2, "fridge", opened=True) == date(2026, 12, 5)


def test_opened_can_left_in_pantry_gets_no_date():
    assert expiry.use_by(CANNED, DEC_2, "pantry") == date(2028, 12, 2)
    assert expiry.use_by(CANNED, DEC_2, "pantry", opened=True) is None
    assert expiry.use_by(CANNED, DEC_2, "fridge", opened=True) == date(2026, 12, 5)


def test_opening_raw_chicken_changes_nothing():
    assert expiry.use_by(CHICKEN, DEC_2, "fridge", opened=True) == date(2026, 12, 3)


def test_bad_place_or_unit_is_an_error():
    with pytest.raises(ValueError):
        expiry.use_by(CHICKEN, DEC_2, "garage")
    with pytest.raises(ValueError):
        expiry.add_time(DEC_2, 1, "fortnights")


def test_usda_words_never_give_a_date():
    milk = {"fridge": {"package_date": True}, "freezer": {"min": 3, "max": 3, "unit": "months"}}
    bananas = {"pantry": {"when_ripe": True}, "fridge": {"min": 3, "max": 3, "unit": "days"}}
    lettuce = {"fridge": {"min": 3, "max": 7, "unit": "days"}, "freezer": {"not_recommended": True}}
    assert expiry.use_by(milk, DEC_2) is None and expiry.default_place(milk) == "fridge"
    assert expiry.use_by(bananas, DEC_2, "pantry") is None
    assert expiry.storage_places(lettuce) == ["fridge"]
    assert expiry.use_by(lettuce, DEC_2, "freezer") is None
    assert expiry.range_text(milk["fridge"]) == "until the package date"
    assert expiry.range_text(bananas["pantry"]) == "until ripe"
    assert expiry.range_text(lettuce["freezer"]) == "not recommended"


def test_foods_with_only_after_opening_times_go_by_the_package():
    lactose_free_milk = {"fridge_opened": {"min": 1, "max": 1, "unit": "weeks"},
                         "freezer": {"not_recommended": True}}
    assert expiry.default_place(lactose_free_milk) == "fridge"
    assert expiry.use_by(lactose_free_milk, DEC_2) is None               # no printed date yet
    assert (expiry.use_by(lactose_free_milk, DEC_2, package_date=date(2026, 12, 20))
            == date(2026, 12, 20))
    assert expiry.use_by(lactose_free_milk, DEC_2, opened=True) == date(2026, 12, 9)
    assert expiry.use_by(CANNED, DEC_2, "fridge") is None


def test_the_freezer_is_never_the_default_when_fridge_or_pantry_have_guidance():
    carton_juice = {"fridge_opened": {"min": 7, "max": 10, "unit": "days"},
                    "freezer": {"min": 8, "max": 12, "unit": "months"}}
    assert expiry.storage_places(carton_juice) == ["fridge", "freezer"]
    assert expiry.storage_places(CANNED) == ["pantry", "fridge"]


def test_package_date_foods_use_the_printed_date_or_get_no_reminder():
    milk = {"fridge": {"package_date": True}, "fridge_opened": {"min": 7, "max": 7, "unit": "days"}}
    printed, opened_on = date(2026, 12, 10), date(2026, 12, 5)
    assert expiry.use_by(milk, DEC_2) is None                           # no date entered
    assert expiry.use_by(milk, DEC_2, package_date=printed) == printed
    assert expiry.use_by(milk, DEC_2, opened=True, opened_on=opened_on) == date(2026, 12, 12)
    assert expiry.use_by(milk, DEC_2, opened=True, opened_on=opened_on,
                         package_date=printed) == printed               # never past the print
    assert expiry.use_by(CHICKEN, DEC_2, package_date=date(2027, 1, 1)) == date(2026, 12, 3)


def test_an_earlier_printed_date_wins_over_the_usda_time():
    # KLCJ finding: bananas with a USDA fridge time ignored the date typed from the label.
    bananas = {"name": "Bananas", "fridge": {"min": 3, "max": 3, "unit": "days"}}
    printed = date(2026, 12, 4)
    assert expiry.use_by(bananas, DEC_2) == date(2026, 12, 5)
    assert expiry.use_by(bananas, DEC_2, package_date=printed) == printed
    assert expiry.use_by(MILK, DEC_2, package_date=printed) == printed       # USDA says Dec 9
    assert expiry.use_by(MILK, DEC_2, opened=True, package_date=printed) == printed


def test_a_later_printed_date_never_extends_the_usda_time():
    assert expiry.use_by(MILK, DEC_2, package_date=date(2027, 1, 1)) == date(2026, 12, 9)


def test_the_printed_date_does_not_cut_freezer_time():
    assert (expiry.use_by(CHICKEN, DEC_2, place="freezer", package_date=date(2026, 12, 3))
            == expiry.use_by(CHICKEN, DEC_2, place="freezer"))


def test_a_reversed_range_still_uses_the_smaller_number():
    assert expiry.use_by({"fridge": {"min": 5, "max": 3, "unit": "days"}}, DEC_2) == date(2026, 12, 5)


def test_days_left_and_range_text():
    assert expiry.days_left(date(2026, 12, 3), DEC_2) == 1
    assert expiry.days_left(date(2026, 12, 1), DEC_2) == -1
    assert expiry.range_text(CHICKEN["fridge"]) == "1-2 days"
    assert expiry.range_text({"min": 1, "max": 1, "unit": "weeks"}) == "1 week"
    assert expiry.range_text(HONEY["pantry"]) == "indefinitely"
    assert expiry.range_text(None) == "no USDA time"


def test_usda_tips_pick_the_default_place():
    from food import foodkeeper
    by_label = {p["label"]: p for p in foodkeeper.load_products()}
    assert expiry.default_place(by_label["Potatoes"]) == "pantry"     # "recommended storage method"
    assert expiry.default_place(by_label["Taro"]) == "pantry"         # "Refrigeration not recommended"
    assert expiry.default_place(by_label["Broccoli and broccoli raab (rapini)"]) == "fridge"
    assert expiry.storage_places(by_label["Potatoes"])[-1] == "freezer"


def test_tomatoes_get_a_date_from_usdas_tip_counted_from_purchase():
    from food import foodkeeper
    tomatoes = next(p for p in foodkeeper.load_products() if p["label"] == "Tomatoes")
    assert expiry.default_place(tomatoes) == "pantry"               # never the freezer
    assert expiry.use_by(tomatoes, date(2026, 12, 4)) == date(2026, 12, 11)
    assert expiry.range_text(tomatoes["pantry"]) == "until ripe, then 7 days"
    peaches = {"pantry": {"when_ripe": True, "min": 1, "max": 2, "unit": "days",
                          "tip": "Until Ripe, then 1-2 days."}}
    assert expiry.use_by(peaches, date(2026, 12, 4), "pantry") == date(2026, 12, 5)  # short end
    assert expiry.range_text({"min": 1, "max": 2, "unit": "days", "tip": "..."}) == "1-2 days"
