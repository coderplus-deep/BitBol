"""Reads rulebook/rules.yaml and works out the FSSAI route. No AI, no guessing.

Every rule returns the set of routes that are still possible. The highest route
wins, because one premises holds one licence for everything done there. If more
than one route is still possible, the answer is Unresolved, with a question.

Facts are for one premises; check each branch on its own.
A missing fact means "not asked yet".
  kinds          list of keys from `kinds` in the rulebook
  work           the picks from `work_types`, such as [make, own_brand]; optional
  food           the picks from `food_groups`, such as [bakery]; optional
  turnover       {min, max, period, exact, unit_clear}
                 leave max out for one figure; max None means "1 crore plus"
                 period: year | month | part_year | estimate
  online         list of: none, marketplace, own_site, social
  events         none | product_only (drop-off or pickup) | serves_guests (meal, set-up or serving)
  states         number of States with a kitchen, shop or godown
  place          normal | airport_or_seaport | railway_station | central_government_office
  stars          hotel stars, 0 if none
  street_vendor_certificate   True or False
  current        basic | state | central, if this premises already holds one
  unconfirmed    names of facts the owner has not confirmed yet
"""
from functools import lru_cache
from pathlib import Path

import yaml

RULES = Path(__file__).resolve().parent.parent / "rulebook" / "rules.yaml"
ORDER = ["basic", "state", "central"]
PERIODS = {"year", "month", "part_year", "estimate"}
EVENTS = {"none", "product_only", "serves_guests"}
FACTS = {"kinds", "work", "food", "turnover", "online", "events", "states", "place", "stars",
         "street_vendor_certificate", "current", "unconfirmed"}


class _StrictLoader(yaml.SafeLoader):
    """Plain YAML keeps the last of two equal keys. Here that would hide a rule change."""

    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(k, deep=True) for k, _ in node.value]
        twice = {k for k in keys if keys.count(k) > 1}
        if twice:
            raise ValueError(f"Written twice in the rulebook{node.start_mark}: {sorted(twice)}")
        return super().construct_mapping(node, deep)


def _rupees(amount):
    for size, word in ((10_000_000, "crore"), (100_000, "lakh")):
        if amount >= size:
            return f"Rs {amount / size:g} {word}"
    return f"Rs {amount}"


class Rulebook:
    def __init__(self, path=RULES, **choices):
        self.data = yaml.load(Path(path).read_text(encoding="utf-8"), Loader=_StrictLoader)
        unknown = set(choices) - set(self.data["team_choices"])
        if unknown:
            raise ValueError(f"Unknown team choice: {sorted(unknown)}")
        self.data["team_choices"].update(choices)
        for name, value in self.data["team_choices"].items():
            if value not in self.data["team_choice_options"][name]:
                raise ValueError(f"{name} cannot be {value!r}")

    def decide(self, facts):
        return _Decision(self.data, facts).run()


@lru_cache(maxsize=1)
def _default():
    return Rulebook()


def decide(facts):
    return _default().decide(facts)


class _Decision:
    def __init__(self, data, facts):
        self.d, self.f = data, facts
        self.choices = data["team_choices"]
        self.possible = []   # one set of routes per rule that fired
        self.reasons, self.ask = [], []
        self.forced = False  # True: stay Unresolved even if one route is left
        self.provisional = False
        self._validate()

    def _validate(self):
        f, d = self.f, self.d
        checks = [("fact", set(f), FACTS),
                  ("kind", set(f.get("kinds") or []), set(d["kinds"])),
                  ("type of work", set(f.get("work") or []), set(d["work_types"])),
                  ("food", set(f.get("food") or []), set(d["food_groups"])),
                  ("online value", set(f.get("online") or []), set(d["online"])),
                  ("events value", {f.get("events") or "none"}, EVENTS),
                  ("place", {f.get("place") or "normal"}, set(d["places"])),
                  ("current licence", {f.get("current") or "basic"}, set(ORDER)),
                  ("unconfirmed fact", set(f.get("unconfirmed") or []), FACTS)]
        for label, got, allowed in checks:
            if got - allowed:
                raise ValueError(f"Unknown {label}: {sorted(got - allowed)}")
        t = f.get("turnover")
        if t is not None:
            lo, hi = t.get("min"), t.get("max")
            for amount in (lo, hi):
                if amount is not None and (isinstance(amount, bool) or not isinstance(amount, (int, float))):
                    raise ValueError(f"Turnover must be a number, not {amount!r}")
            if lo is None:
                raise ValueError("Turnover needs a min amount")
            for flag in ("exact", "unit_clear"):
                if not isinstance(t.get(flag, True), bool):
                    raise ValueError(f"{flag} must be true or false")
            if not (0 <= lo < float("inf")) or (hi is not None and hi < lo):
                raise ValueError("Turnover must be zero or more, with min below max")
            if t.get("period", "year") not in PERIODS:
                raise ValueError(f"Unknown period: {t['period']}")

    # --- helpers ---
    def add(self, routes, *asks):
        self.possible.append(set(routes))
        if len(set(routes)) > 1:
            self.question(*asks)

    def question(self, *keys):
        self.ask += [k for k in keys if k not in self.ask]

    def because(self, rule_id, rule, text=None):
        if any(r["rule"] == rule_id for r in self.reasons):
            return
        cites = [rule["cite"], *rule.get("also", [])]
        self.reasons.append({
            "rule": rule_id, "text": text or rule.get("note") or rule.get("name"),
            "status": rule.get("status", "official"),
            "cites": [{"doc": c[0], "where": c[1]} for c in cites]})

    def limit(self, value):
        return self.d["limits"].get(value) if value != "none" else float("inf")

    # --- turnover ---
    def bands_routes(self, name):
        """Routes still possible for this band table, the fee, and what to ask."""
        bands = self.d["bands"][name]
        t = self.f.get("turnover")
        every = {b[1] for b in bands} - {"unresolved"}
        if len(bands) == 1:
            return every, []
        if t is None:
            return every | self._above(bands), ["turnover"]
        if not t.get("unit_clear", True):
            return every | self._above(bands), ["unit"]
        period = t.get("period", "year")
        if period == "month":
            return every | self._above(bands), ["period", "turnover"]
        if period == "part_year":
            return every | self._above(bands), ["estimate"]
        if period == "estimate":
            self.because("new_business", self.d["special"]["new_business"])
            if self.choices["no_full_year"] == "unresolved":
                return every | self._above(bands), ["officer"]
            self.provisional = True

        lo = t["min"]
        hi = t.get("max", lo)            # no max given: a single figure
        hi = float("inf") if hi is None else hi
        low, high = lo, hi
        if not (t.get("exact") and lo == hi and period == "year"):
            margin = self.d["limits"]["near_limit_percent"] / 100
            for edge in (self.limit(b[0]) for b in bands[:-1]):
                if any(abs(x - edge) <= edge * margin for x in (lo, hi)):
                    low, high = min(low, edge), max(high, edge + 1)
        routes, start = set(), -1
        for b in bands:
            edge = self.limit(b[0])
            if low <= edge and high > start:
                routes |= self._above(bands) if b[1] == "unresolved" else {b[1]}
            start = edge
        if bands[-1][1] == "unresolved" and lo > self.limit(bands[-2][0]):
            return routes, ["other_kind" if len(bands) == 2 else "officer"]
        if period == "estimate":         # no full year, so there is no exact figure to ask for
            return routes, ["proof"]
        return routes, ["range" if lo != hi else "exact"]

    @staticmethod
    def _above(bands):
        """A band table that stops early leaves both licences open above its limit."""
        return {"state", "central"} if bands[-1][1] == "unresolved" else set()

    # --- rules ---
    def run(self):
        f = self.f
        if f.get("unconfirmed"):
            self.forced = True
            self.question("confirm")
        kinds, open_work = self.work_rule(list(f.get("kinds") or []))
        if f.get("events") == "serves_guests" and not {"caterer", "banquet_hall"} & set(kinds):
            kinds.append("caterer")
            self.because("events", self.d["special"]["events"])
        if not kinds and not open_work:
            self.add(ORDER, "kinds")
        for k in kinds:
            self.kind_rule(k)
        self.events_rule(kinds)
        self.online_rule(kinds)
        if f.get("place") is None:
            self.add(ORDER, "place")
        if len(kinds) > 1:
            self.because("same_premises", self.d["special"]["same_premises"])
        return self.result(kinds)

    def work_rule(self, kinds):
        """Turn the type of work and the food into kinds. Also say if a pick still needs its follow-up."""
        given, work = set(kinds), {k: self.d["work_types"][k] for k in self.f.get("work") or []}
        food = [self.d["food_groups"][k] for k in self.f.get("food") or []]
        makers = {k for k, w in work.items() if "food_kind" in w}
        open_work = False
        for key, w in work.items():
            matched = bool(given & set(w["kinds"]))
            if key in makers and key != "make" and (food or matched):
                kinds.append(w["food_kind"])   # milk repacked or relabelled is still repacked or relabelled
            elif key == "make" and any(not g.get("kind") for g in food):
                kinds.append(w["food_kind"])   # a maker of milk products is a dairy unit instead
            if not matched and not (key in makers and food):
                open_work = True
                self.add(ORDER, "food" if key in makers else f"work.{key}")
        for g in food:
            if g.get("kind") and (not makers or "only" not in g or set(g["only"]) & makers):
                kinds.append(g["kind"])
        if any(g.get("unknown") for g in food):
            # If another fact already needs Central, the answer is Central whatever this food is.
            self.because("food_not_listed", self.d["special"]["food_not_listed"])
            self.add(ORDER, "product")
        return list(dict.fromkeys(kinds)), open_work

    def kind_rule(self, key):
        kind, f = self.d["kinds"][key], self.f
        bands, rule, rule_id = kind["bands"], kind, f"kinds.{key}"
        place = self.d["places"][f.get("place") or "normal"]
        if place and bands not in ("always_central", "exempt"):
            bands = place["service" if kind["group"] == "service" else "other"]
            rule, rule_id = place, f"places.{f['place']}"
        if bands == "exempt":
            self.forced = True
            self.question("officer")
            self.possible.append(set(ORDER))
            return self.because(rule_id, rule)
        stars = kind.get("central_from_stars")
        if stars and not place:
            if f.get("stars") is None:
                self.add(["basic", "central"], "stars")   # turnover adds State if it applies
            elif f["stars"] >= stars:
                self.add(["central"])
                return self.because(rule_id, rule, f"{stars}-star hotels and above need a Central Licence.")
        if f.get("street_vendor_certificate") and kind.get("street") and not place:
            t = f.get("turnover")
            top = 0 if t is None else t.get("max", t["min"])
            if top is not None and top <= self.limit("basic_max"):
                self.add(["basic"])
                return self.because("street_vendor", self.d["special"]["street_vendor"])
        routes, asks = self.bands_routes(bands)
        choice = self.choices[kind["small_choice"]] if kind.get("small_choice") else "basic"
        if choice != "basic" and "basic" in routes:
            # FSSAI's papers say Licence, so the next band's route may apply instead of Basic
            licence = self.d["bands"][bands][1][1]
            asks = [*(asks if len(routes) > 1 else []), *(["officer"] if choice == "unresolved" else [])]
            routes = (routes | {licence}) - (set() if choice == "unresolved" else {"basic"})
        self.add(routes, *asks)
        self.because(rule_id, rule)
        if len(self.d["bands"][bands]) > 1:
            self.because("turnover_bands", self.d["special"]["turnover_bands"],
                         "Turnover limits: Basic up to {basic_max}, State up to {state_max}, Central above that.".format(
                             **{k: _rupees(self.limit(k)) for k in ("basic_max", "state_max")}))

    def events_rule(self, kinds):
        events, cooks = self.f.get("events"), any(self.d["kinds"][k]["group"] != "trade" for k in kinds)
        if events is None and cooks and "caterer" not in kinds:
            self.add(ORDER, "events")
        elif events == "product_only":
            self.because("events", self.d["special"]["events"])
            choice = self.choices["event_product_only"]
            if choice != "normal":
                self.add(["state"] if choice == "state" else ["basic", "state"], "officer")

    def online_rule(self, kinds):
        online = self.f.get("online")
        if online is None:
            return self.add(ORDER, "online")
        for key in online:
            rule = self.d["online"][key]
            if not rule:
                continue
            self.because(f"online.{key}", rule)
            route = self.online_route(key)
            if route == "unresolved":
                self.add(["basic", "central"], "officer")
            elif route != "normal":
                self.add([route])

    def online_route(self, key):
        rule = self.d["online"][key]
        return rule and (rule.get("route") or self.choices[rule["choice"]])

    # --- answer ---
    def combine(self):
        floor = max(min(ORDER.index(r) for r in s) for s in self.possible)
        return [r for r in ORDER if ORDER.index(r) >= floor and any(r in s for s in self.possible)]

    def result(self, kinds):
        f, possible = self.f, self.combine()
        settled = len(possible) == 1 and not self.forced
        unit = possible[0] if settled else "unresolved"
        route, also = unit, []
        states = f.get("states")
        if states is None and route != "central":
            self.question("states")
            possible, route = sorted({*possible, "central"}, key=ORDER.index), "unresolved"
            settled = False
        elif states and states > 1:
            self.because("multi_state", self.d["special"]["multi_state"])
            route = "unresolved" if self.forced else "central"
            also.append({"for": "this premises", "route": unit, "possible": possible})
            possible = sorted({*possible, "central"}, key=ORDER.index)   # the head office
        if settled and not also:
            self.ask = []
        check = self.licence_check(unit)
        return {
            "route": route,
            "route_name": self.d["routes"][route]["name"],
            "provisional": self.provisional and route != "unresolved",
            "possible_routes": possible if route == "unresolved" else [route],
            "likely": self.likely(kinds, route),
            "also_needed": also,
            "yearly_fee_rs": self.fee(kinds, route, also),
            "questions": [self.ask_text(q) for q in self.ask],
            "reasons": self.reasons,
            "send_to_rag": self.passages(kinds, route, check),
            "documents": self.documents(kinds, route),
            "licence_check": check,
            "rulebook_version": self.d["version"],
            "disclaimer": "This is guidance, not an approval. Nothing has been submitted.",
        }

    def likely(self, kinds, route):
        """For an Unresolved answer: the route FSSAI's newest paper points to, if that is the only doubt."""
        if route != "unresolved" or (self.f.get("place") or "normal") != "normal":
            return None
        for k in kinds:
            kind = self.d["kinds"][k]
            hint, choice = kind.get("small_likely"), kind.get("small_choice")
            if hint and self.choices[choice] == "unresolved":
                settled = {**self.d, "team_choices": {**self.choices, choice: hint["route"]}}
                if _Decision(settled, self.f).run()["route"] == hint["route"]:
                    return hint
        return None

    def ask_text(self, q):
        if q.startswith("work."):   # the follow-up for one type of work
            return {"id": q, **self.d["work_types"][q[5:]]["next"]}
        text = {"id": q, **self.d["questions"][q]}
        if q == "kinds":   # the owner picks one or more types of work
            text["options"] = [{"id": k, **w} for k, w in self.d["work_types"].items()]
        if q == "food":
            work = set(self.f.get("work") or [])
            text["options"] = [{"id": k, **g} for k, g in self.d["food_groups"].items()
                               if not g.get("only") or set(g["only"]) & work]
        return text

    def fee(self, kinds, route, also):
        if route == "unresolved":
            return None
        fees = []
        place = self.d["places"][self.f.get("place") or "normal"]
        for k in kinds:
            kind = self.d["kinds"][k]
            name = kind["bands"]
            if place and name != "always_central":
                name = place["service" if kind["group"] == "service" else "other"]
            fees += [b[2] for b in self.d["bands"][name] if b[1] == route]
        online = {self.online_route(k) for k in self.f.get("online") or []}
        if not fees or also or route in online:   # online selling, hotel stars or the head office
            fees.append(next(b[2] for b in self.d["bands"]["standard"] if b[1] == route))
        return max(fees)

    def passages(self, kinds, route, check):
        """Exactly which official passages RAG should fetch to explain this answer."""
        seen, out = set(), []
        cites = [c for r in self.reasons for c in r["cites"]]
        rules = [self.d["documents"][k] for k in self.document_lists(kinds, route)]
        if check:
            rules.append(self.d["licence_check"][check["result"]])
        cites += [{"doc": d, "where": w} for r in rules for d, w in [r["cite"], *r.get("also", [])]]
        for c in cites:
            if (c["doc"], c["where"]) not in seen:
                seen.add((c["doc"], c["where"]))
                src = self.d["sources"][c["doc"]]
                out.append({**c, "title": src["title"], "date": str(src["date"]), "url": src["url"]})
        return out

    def document_lists(self, kinds, route):
        if route == "unresolved":
            return []
        if route == "basic":
            return ["basic"]
        used = {p for k in kinds for p in self.d["kinds"][k].get("papers", [])}
        groups = {self.d["kinds"][k]["group"] for k in kinds if "papers" not in self.d["kinds"][k]}
        if "licence_relabeller" in used and "make" not in (self.f.get("work") or []):
            groups.discard("making")   # here a kind such as dairy only says what the product is
        used |= {f"licence_{g}" for g in groups}
        lists = ["licence_all"] + [p for p in ("licence_making", "licence_repacker", "licence_relabeller", "licence_service") if p in used]
        return lists + (["licence_central_extra"] if route == "central" else [])

    def documents(self, kinds, route):
        items = [i for k in self.document_lists(kinds, route) for i in self.d["documents"][k]["items"]]
        return list(dict.fromkeys(items))

    def licence_check(self, route):
        have = self.f.get("current")
        if not have or route == "unresolved":
            return None
        gap = ORDER.index(route) - ORDER.index(have)
        key = "same" if gap == 0 else "higher" if gap > 0 else "lower"
        return {"result": key, "text": self.d["licence_check"][key]["text"]}
