from pathlib import Path

import pytest
import yaml

from bitbol import Rulebook, decide

DATA = yaml.safe_load((Path(__file__).parent / "cases.yaml").read_text(encoding="utf-8"))
UNITS = {"L": 100_000, "Cr": 10_000_000}


def rupees(v):
    if isinstance(v, str):
        number, unit = v.split()
        return round(float(number) * UNITS[unit])
    return v


def facts_of(case):
    facts = {**(DATA["usual"] if case.get("usual", True) else {}), **case["facts"]}
    if "turnover" in facts:
        facts["turnover"] = {k: rupees(v) if k in ("min", "max") else v for k, v in facts["turnover"].items()}
    return facts


@pytest.mark.parametrize("case", DATA["cases"], ids=lambda c: c["id"])
def test_case(case):
    got = decide(facts_of(case))
    assert got["route"] == case["route"]
    assert got["provisional"] is case.get("provisional", False)
    asked = [q["id"] for q in got["questions"]]
    if "ask" in case:
        assert asked == case["ask"]
    if case["route"] == "unresolved":
        assert asked
        assert len(got["possible_routes"]) > 1 or case["facts"].get("unconfirmed")
    else:
        assert asked == []
        assert got["send_to_rag"] and got["documents"]
    if "possible" in case:
        assert got["possible_routes"] == case["possible"]
    if "check" in case:
        assert got["licence_check"]["result"] == case["check"]
    if "also" in case:
        assert got["also_needed"][0]["route"] == case["also"]
    if "fee" in case:
        assert got["yearly_fee_rs"] == case["fee"]


FACTS = {c["id"]: facts_of(c) for c in DATA["cases"]}


@pytest.mark.parametrize("choice, value, case, route", [
    ("marketplace_sellers", "unresolved", "cloud-kitchen-on-swiggy", "unresolved"),
    ("marketplace_sellers", "central", "cloud-kitchen-on-swiggy", "central"),
    ("social_media_sellers", "normal", "interview-8-instagram-chocolates", "basic"),
    ("event_product_only", "state", "wedding-cake-only", "state"),
    ("event_product_only", "unresolved", "wedding-cake-only", "unresolved"),
    ("no_full_year", "unresolved", "new-shop-estimate", "unresolved"),
])
def test_team_choices_change_the_answer(choice, value, case, route):
    assert Rulebook(**{choice: value}).decide(FACTS[case])["route"] == route


def test_every_rule_points_to_a_listed_source_and_band():
    d = Rulebook().data
    rules = [*d["kinds"].values(), *filter(None, d["places"].values()), *filter(None, d["online"].values()),
             *d["special"].values(), *d["licence_check"].values(), *d["documents"].values()]
    for rule in rules:
        for doc, where in [rule["cite"], *rule.get("also", [])]:
            assert doc in d["sources"] and where
    fields = {"name", "label", "group", "bands", "cite", "also", "status", "note", "street", "central_from_stars",
              "choice", "route", "service", "other", "authority", "text", "items"}
    for rule in rules:   # an unquoted comma in the YAML cuts a name short and leaves a stray field
        assert set(rule) <= fields, rule
    for kind in d["kinds"].values():
        assert kind["bands"] in d["bands"]
        assert kind["status"] in {"official", "our_reading", "team_choice"}


@pytest.mark.parametrize("bad", [
    {"kinds": ["pizza"]}, {"colour": "red"}, {"online": ["fax"]}, {"place": "moon"},
    {"turnover": {"min": -1}}, {"turnover": {"min": 5, "max": 2}}, {"turnover": {"min": 5, "period": "week"}},
    {"unconfirmed": ["typo"]},
])
def test_bad_facts_are_refused(bad):
    with pytest.raises(ValueError):
        decide(bad)
