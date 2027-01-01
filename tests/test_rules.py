from pathlib import Path

import pytest
import yaml

from bitbol import Rulebook, decide
from bitbol.engine import RULES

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
    ("social_media_sellers", "unresolved", "interview-8-instagram-chocolates", "unresolved"),
    ("social_media_sellers", "central", "interview-8-instagram-chocolates", "central"),
    ("event_product_only", "state", "wedding-cake-only", "state"),
    ("event_product_only", "unresolved", "wedding-cake-only", "unresolved"),
    ("no_full_year", "unresolved", "new-shop-estimate", "unresolved"),
    ("small_relabeller", "basic", "own-brand-made-by-others", "basic"),
    ("small_relabeller", "state", "own-brand-made-by-others", "state"),
    ("small_relabeller", "state", "own-brand-at-a-station", "central"),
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
              "choice", "small_choice", "small_likely", "papers", "route", "service", "other", "authority", "text", "items"}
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


@pytest.mark.parametrize("turnover", [
    {}, {"max": 5}, {"min": False}, {"min": "40 lakh"}, {"min": 5, "max": True},
    {"min": 5, "exact": "false"}, {"min": 5, "unit_clear": "no"},
])
def test_bad_turnover_is_refused(turnover):
    with pytest.raises(ValueError):
        decide({"kinds": ["restaurant"], "turnover": turnover})


def test_bad_team_choice_is_refused():
    with pytest.raises(ValueError):
        Rulebook(no_full_year="unresovled")
    with pytest.raises(ValueError):
        Rulebook(colour="red")


def test_rule_written_twice_is_refused(tmp_path):
    copy = tmp_path / "rules.yaml"
    copy.write_text(RULES.read_text(encoding="utf-8").replace(
        "  basic_max: 15000000", "  basic_max: 1200000\n  basic_max: 15000000"), encoding="utf-8")
    with pytest.raises(ValueError, match="basic_max"):
        Rulebook(copy)


def test_limit_text_follows_the_rulebook(tmp_path):
    copy = tmp_path / "rules.yaml"
    copy.write_text(RULES.read_text(encoding="utf-8").replace("basic_max: 15000000", "basic_max: 20000000"), encoding="utf-8")
    got = Rulebook(copy).decide(FACTS["restaurant-gives-total"])
    assert any("Basic up to Rs 2 crore" in r["text"] for r in got["reasons"])


def test_station_shop_with_own_website_pays_the_ecommerce_fee():
    got = decide({**FACTS["railway-restaurant-2cr"], "online": ["own_site"]})
    assert (got["route"], got["yearly_fee_rs"]) == ("central", 7500)


def test_two_states_checks_the_licence_of_this_premises():
    got = decide({**FACTS["kitchens-in-two-states"], "current": "basic"})
    assert got["route"] == "central" and got["licence_check"]["result"] == "same"


def test_rag_also_gets_document_and_licence_check_sources():
    got = decide(FACTS["puff-shop-confirms-lakh"])
    docs = {(p["doc"], p["where"]) for p in got["send_to_rag"]}
    assert ("reg_documents", "whole page") in docs and ("faq2026", "Q6, Q7, Q10, Q11") in docs


def test_unconfirmed_two_state_answer_still_shows_central():
    got = decide({**FACTS["kitchens-in-two-states"], "unconfirmed": ["turnover"]})
    assert got["route"] == "unresolved" and "central" in got["possible_routes"]
    assert got["also_needed"][0]["possible"] == ["basic"]


def test_relabeller_gives_the_makers_noc_instead_of_plant_papers():
    own_brand = decide(FACTS["own-brand-3cr"])["documents"]
    repacker = decide(FACTS["repacks-dry-fruit-2cr"])["documents"]
    assert any("NOC (consent letter)" in d for d in own_brand) and "Layout plan with sizes" not in own_brand
    assert any("undertaking" in d for d in repacker) and "Layout plan with sizes" in repacker


@pytest.mark.parametrize("kinds, plant", [
    (["relabeller", "health_supplement"], False), (["relabeller", "dairy"], False),
    (["relabeller", "general_manufacturing"], True), (["relabeller", "repacker"], True), (["dairy"], True),
])
def test_plant_papers_only_when_the_owner_makes_or_packs(kinds, plant):
    got = decide({**FACTS["own-brand-3cr"], "kinds": kinds})["documents"]
    assert ("Layout plan with sizes" in got) is plant


def test_first_question_offers_every_type_of_work():
    asked = decide({})["questions"][0]
    assert asked["id"] == "kinds"
    assert [o["id"] for o in asked["options"]][:3] == ["make", "repack", "own_brand"]
    for o in asked["options"]:
        assert o["en"] and o["hi"] and o["next"]["en"] and o["next"]["hi"]
    offered = {k for o in asked["options"] for k in o["kinds"]}
    assert offered == set(Rulebook().data["kinds"])   # no business type is out of reach


def test_owner_who_makes_and_also_relabels_still_needs_plant_papers():
    facts = {**FACTS["own-brand-3cr"], "kinds": ["relabeller", "dairy"]}
    assert "Layout plan with sizes" in decide({**facts, "work": ["make", "own_brand"]})["documents"]
    assert "Layout plan with sizes" not in decide({**facts, "work": ["own_brand"]})["documents"]
    with pytest.raises(ValueError):
        decide({**facts, "work": ["typo"]})


FULL = {"online": ["none"], "events": "none", "states": 1, "place": "normal"}


def food(work, groups, lakh=40):
    return decide({**FULL, "work": work, "food": groups, "turnover": {"min": lakh * 100_000}})


@pytest.mark.parametrize("work, groups, route", [
    (["make"], ["bakery"], "basic"),
    (["make"], ["dairy"], "basic"),
    (["repack"], ["spices_sauces"], "basic"),
    (["repack"], ["grains"], "basic"),          # packing atta is not milling it
    (["make"], ["milling"], "state"),
    (["make"], ["bakery", "supplement"], "central"),
    (["own_brand"], ["supplement"], "central"),
    (["own_brand"], ["sweets_snacks"], "unresolved"),
    (["make"], ["not_listed"], "unresolved"),
])
def test_type_of_work_and_food_are_enough_to_pick_the_kind(work, groups, route):
    assert food(work, groups)["route"] == route


def test_unlisted_food_is_never_called_basic():
    answer = food(["make"], ["bakery", "not_listed"])
    assert [q["id"] for q in answer["questions"]] == ["product"]
    assert "central" in answer["possible_routes"]


def test_maker_is_asked_for_the_food_with_options():
    def options(work):
        asked = {q["id"]: q for q in decide({"work": work})["questions"]}
        assert "kinds" not in asked
        return [o["id"] for o in asked["food"]["options"]]
    assert "milling" in options(["make"])
    assert "milling" not in options(["repack"])      # a repacker does not mill
    assert options(["make"])[-1] == "not_listed"


def test_seller_is_asked_about_the_shop_and_not_the_food():
    asked = [q["id"] for q in decide({"work": ["sell"]})["questions"]]
    assert "work.sell" in asked and "food" not in asked


def test_no_selected_work_is_dropped():
    facts = {**FULL, "work": ["make", "import_export"], "food": ["bakery"], "turnover": {"min": 4_000_000}}
    answer = decide(facts)
    assert answer["route"] == "unresolved"
    assert [q["id"] for q in answer["questions"]] == ["work.import_export"]
    assert decide({**facts, "kinds": ["importer"]})["route"] == "central"


@pytest.mark.parametrize("work, paper", [("own_brand", "NOC (consent letter)"), ("repack", "undertaking")])
def test_product_kind_gives_the_same_answer_as_the_food(work, paper):
    for crore in (0.4, 3):
        facts = {**FULL, "work": [work], "turnover": {"min": crore * 10_000_000}}
        by_kind, by_food = decide({**facts, "kinds": ["dairy"]}), decide({**facts, "food": ["dairy"]})
        assert by_kind["route"] == by_food["route"]
        assert by_kind["documents"] == by_food["documents"]
    assert any(paper in d for d in by_kind["documents"])


def test_unlisted_food_does_not_hold_back_a_sure_central():
    assert food(["make"], ["supplement", "not_listed"])["route"] == "central"


def test_food_groups_cover_every_category_on_the_sheet():
    data = yaml.safe_load(RULES.read_text(encoding="utf-8"))
    groups = data["food_groups"]
    general = {c for g in groups.values() if "kind" not in g for c in g["codes"]}
    # KoB sheet p.2-3, without 100 and 101, which go to not_listed
    assert general == {"03", "04", "05", "06", "07", "10", "11", "12", "13.1", "13.2", "14", "15", "16", "18"}
    for name, g in groups.items():
        assert g["en"] and g["hi"], name
        assert g.get("kind", "dairy") in data["kinds"], name


def test_small_own_brand_seller_is_unresolved_but_most_likely_basic():
    answer = decide(FACTS["own-brand-made-by-others"])
    assert answer["route"] == "unresolved" and answer["likely"]["route"] == "basic"
    assert {"order", "faq2022"} <= {c["doc"] for c in answer["send_to_rag"]}


@pytest.mark.parametrize("case", ["own-brand-3cr", "own-brand-no-turnover", "own-brand-at-a-station",
                                  "own-brand-protein-powder", "figure-not-confirmed", "new-shop-estimate-near-limit"])
def test_no_likely_route_when_anything_else_is_open_or_it_is_settled(case):
    assert decide(FACTS[case])["likely"] is None
