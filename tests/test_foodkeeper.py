"""Loading the real USDA FoodKeeper file (B1). Offline and free.

Product IDs refer to FoodKeeper data version 128, shipped as data/foodkeeper.json.
"""

from datetime import date

from food import expiry, foodkeeper

DEC_2 = date(2026, 12, 2)
PLACE_KEYS = ("pantry", "fridge", "freezer", "pantry_opened", "fridge_opened", "fridge_thawed")


def product(product_id: int) -> dict:
    found = foodkeeper.get_product(product_id)
    assert found is not None, f"product {product_id} missing"
    return found


def test_all_661_products_load_cleanly():
    products = foodkeeper.load_products()
    assert len(products) == 661
    assert foodkeeper.load_problems() == ()
    assert all(p["name"] and p["category"] for p in products)
    units = {r["unit"] for p in products for key in PLACE_KEYS if (r := p[key]) and "unit" in r}
    assert units <= set(expiry.UNITS)


def test_raw_chicken_breast_fridge_1_to_2_days_freezer_in_months():     # the plan's B1 check
    chicken = product(117)
    assert chicken["label"] == "Chicken parts, breast halves, boneless"
    assert chicken["category"] == "Poultry"
    assert chicken["fridge"] == {"min": 1, "max": 2, "unit": "days"}
    assert chicken["freezer"] == {"min": 9, "max": 9, "unit": "months"}
    assert expiry.use_by(chicken, DEC_2) == date(2026, 12, 3)
    assert expiry.use_by(chicken, DEC_2, "freezer") == date(2027, 9, 2)


def test_milk_points_to_the_package_date():
    milk = product(27)
    assert milk["fridge"] == {"package_date": True}
    assert expiry.default_place(milk) == "fridge"
    assert expiry.use_by(milk, DEC_2) is None
    assert expiry.range_text(milk["fridge"]) == "until the package date"


def test_bananas_ripen_first_and_freezing_lettuce_is_not_recommended():
    bananas = product(251)
    assert bananas["pantry"] == {"when_ripe": True}
    assert "ripe fruit" in bananas["tips"]["fridge"]
    lettuce = product(291)
    assert lettuce["freezer"] == {"not_recommended": True}
    assert expiry.storage_places(lettuce) == ["fridge"]


def test_sugar_keeps_indefinitely_until_opened():
    sugar = product(240)
    assert sugar["pantry"] == {"indefinite": True}
    assert sugar["pantry_opened"] == {"min": 18, "max": 24, "unit": "months"}
    assert expiry.use_by(sugar, DEC_2) is None
    assert expiry.use_by(sugar, DEC_2, opened=True) == date(2028, 6, 2)


def test_carton_juice_and_soda_stay_in_the_fridge_and_go_by_the_package():
    juice, soda = product(455), product(407)
    assert expiry.default_place(juice) == "fridge" and expiry.default_place(soda) == "fridge"
    assert expiry.use_by(juice, DEC_2) is None and expiry.use_by(soda, DEC_2) is None
    assert expiry.use_by(juice, DEC_2, package_date=date(2026, 12, 20)) == date(2026, 12, 20)
    assert expiry.use_by(juice, DEC_2, opened=True) == date(2026, 12, 9)    # 7-10 days opened


def test_when_usda_gives_two_times_the_shorter_wins():
    assert product(519)["fridge"] == {"min": 10, "max": 10, "unit": "days"}    # not 80 days


def test_text_in_number_cells_becomes_a_tip():
    bacon = product(431)
    assert "best-by" in bacon["tips"]["fridge"]
    assert bacon["fridge_thawed"] is None


def test_keywords_are_lowercase_and_unique():
    bread = product(195)
    assert bread["keywords"][0] == "commercial bread products"
    assert "bread" in bread["keywords"]
    assert len(bread["keywords"]) == len(set(bread["keywords"]))


def test_a_time_usda_states_only_in_its_tip_is_used_and_quoted():
    by_label = {p["label"]: p for p in foodkeeper.load_products()}
    assert by_label["Tomatoes"]["pantry"] == {"when_ripe": True, "min": 7, "max": 7,
                                              "unit": "days", "tip": "Until Ripe, then 7 days."}
    assert (by_label["Butter"]["pantry"]["min"], by_label["Butter"]["pantry"]["max"]) == (1, 2)
    # USDA's own words stand: sugar never spoils (its "2 years" is quality after opening),
    # carton juice goes by the package date, and the prepared drink's week is not the
    # frozen concentrate's, which stays in the freezer.
    assert by_label["Sugar, granulated"]["pantry"] == {"indefinite": True}
    assert by_label["Orange juice, commercially packaged carton"]["fridge"] is None
    concentrate = by_label["Orange juice, commercially frozen concentrate"]
    assert concentrate["fridge"] is None and expiry.default_place(concentrate) == "freezer"
