"""Recall check (B4) against a fake openFDA. Offline and free."""

from datetime import date

from food import recalls
from tests.fakes import INGREDIENT_ONLY, SPINACH_RECALL, FakeOpenFDA

TODAY = date(2026, 12, 2)


def test_search_uses_the_last_two_food_words_and_no_query_syntax():
    assert recalls.search_phrase("organic boneless chicken breast") == "chicken breast"
    assert recalls.search_phrase("large eggs") == "eggs"
    phrase = recalls.search_phrase('spinach" OR product_description:*')
    assert '"' not in phrase and ":" not in phrase and "*" not in phrase


def test_query_asks_for_ongoing_recalls_from_the_last_12_months():
    fake = FakeOpenFDA([SPINACH_RECALL])
    recalls.search_recalls("baby spinach", None, TODAY, get=fake)
    search = fake.searches[0]
    assert 'product_description:"baby spinach"' in search and 'status:"Ongoing"' in search
    assert "report_date:[20251202 TO 20261202]" in search


def test_only_recalls_that_name_the_food_are_reported():
    found = recalls.search_recalls("baby spinach", None, TODAY,
                                   get=FakeOpenFDA([SPINACH_RECALL, INGREDIENT_ONLY]))
    assert [recall["recall_number"] for recall in found] == ["F-0001-2027"]
    assert found[0]["reported"] == "2026-11-20" and found[0]["class"] == "Class I"


def test_a_recall_of_another_form_does_not_apply():
    frozen_blend = dict(SPINACH_RECALL, recall_number="F-0003-2027",
                        product_description="Baby spinach and kale blend, FROZEN, 16 oz")
    fake = FakeOpenFDA([frozen_blend])
    assert recalls.search_recalls("baby spinach", None, TODAY, get=fake) == []
    assert recalls.search_recalls("frozen baby spinach", None, TODAY, get=fake)


def test_a_known_brand_must_match():
    fake = FakeOpenFDA([SPINACH_RECALL])
    assert recalls.search_recalls("baby spinach", "Other Brand", TODAY, get=fake) == []
    assert recalls.search_recalls("baby spinach", "Brand X", TODAY, get=fake)


def test_no_match_is_empty_and_failures_are_reported_not_raised():
    assert recalls.search_recalls("kale", None, TODAY, get=FakeOpenFDA()) == []
    result = recalls.check([{"line": 0, "name": "kale"}, {"line": 1, "name": "milk"}], TODAY,
                           get=FakeOpenFDA(status_code=500))
    assert result["results"] == {} and len(result["errors"]) == 2
    assert "FSIS" in result["coverage"]

    def unreachable(*args, **kwargs):
        raise ConnectionError("network down")

    result = recalls.check([{"line": 0, "name": "milk"}], TODAY, get=unreachable)
    assert "unreachable" in result["errors"][0]


def test_checking_stops_at_the_time_limit():
    ticks = iter([0, 0, 30, 30, 30])
    result = recalls.check([{"line": n, "name": "milk"} for n in range(3)], TODAY,
                           get=FakeOpenFDA(), clock=lambda: next(ticks))
    assert "time limit" in result["errors"][0] and "2 lines" in result["errors"][0]
