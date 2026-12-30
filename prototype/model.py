"""Affordable-AI recommender: the best-value AI setup per business, Tanzania vs Uganda.

Follows the Prototype Specification:
  1. Filter: can this business use the tool?              (spec 6.1)
  2. All-in monthly cost per tool and per set             (spec 6.2)
  3. Score every combination of up to 3 tools             (spec 6.3)
  4. Pick the best-value set within budget                (spec 6.4)
  5. Change one input at a time and record what flips     (spec 7)
  and the sanity checks of spec 11.

Values ending in '?' in the CSV files are used as given but flagged as unchecked.
Standard library only.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, replace
from itertools import combinations
from pathlib import Path

LANGUAGES = {"sw": "Kiswahili", "lg": "Luganda", "nyn": "Runyankore", "en": "English"}
LANGUAGE_COLUMNS = {"sw": "swahili", "lg": "luganda", "nyn": "runyankore", "en": "english"}
DATA_CHANNELS = {"app", "web", "whatsapp"}  # channels that use mobile data
NETWORK_CHANNELS = {"ussd", "sms"}  # channels with session or message charges instead
PAY_ROUTES = ("none", "card", "mobile_money", "airtime")
EPS = 1e-9


# ------------------------------------------------------------------ data types

@dataclass(frozen=True)
class Tool:
    num: int
    id: str
    label: str
    available: dict[str, bool]  # country -> offered there
    price_usd: float
    local_price: dict[str, float]  # country -> official local price, where one exists
    smartphone: bool
    pay_route: str  # none, card, mobile_money, airtime
    virtual_card_ok: bool  # accepts a mobile-money virtual card
    channel: str  # app, web, whatsapp, ussd, sms
    chatbot: bool  # general chatbot: IrokoBench language factors apply
    free_limits: bool  # free tier whose limits bind under heavy use
    support: dict[str, str]  # language -> Y, partial or N
    swahili_factor: float | None  # this chatbot's own Kiswahili factor; None = global default
    coverage: dict[str, float]  # task -> 0, 0.5 or 1
    unchecked: tuple[str, ...]  # fields marked '?'


@dataclass(frozen=True)
class Scenario:
    business: str
    label: str
    description: str
    country: str
    country_name: str
    currency: str
    fx: float  # local currency per US$
    budget: float  # local currency per month, for tools
    phone: str  # basic or smartphone
    card: str  # none, virtual or bank
    language: str  # main language: sw, lg, nyn or en
    english_fallback: bool  # owner also uses English
    usage_hours: float
    usage_type: str  # text or voice
    heavy_use: bool  # free-tier limits bind
    weights: dict[str, int]  # task -> 0..3
    whatsapp: bool
    vat: float  # 1.18 or 1.00
    card_fx: dict[str, float]  # card type -> markup on USD prices
    data_case: str  # bundle or out_of_bundle
    data_price: dict[str, float]  # data case -> local price per GB
    mb_per_hour: dict[str, float]  # usage type -> MB per hour
    network_charge: float  # local, per USSD tool per month
    budget_includes_data: bool
    chatbot_factor: dict[str, float]
    partial_factor: float
    fallback_factor: float
    heavy_use_free_factor: float
    max_tools: int
    score_tolerance: float  # score points within which sets count as tied
    unchecked: tuple[str, ...]  # '?' inputs specific to this business and country

    @property
    def max_score(self) -> float:
        return float(sum(self.weights.values()))


@dataclass(frozen=True)
class Pick:
    scenario: Scenario
    tools: tuple[Tool, ...]
    tool_costs: tuple[float, ...]  # local, per tool
    data_cost: float
    network_cost: float
    task_scores: dict[str, float]  # weighted task -> best coverage x factors (0..1)
    excluded: dict[str, str]  # tool id -> reason it failed the filter
    ties: tuple[tuple[Tool, ...], ...] = ()  # other sets with equal score, cost and size

    @property
    def cost(self) -> float:
        return sum(self.tool_costs) + self.data_cost + self.network_cost

    @property
    def score(self) -> float:
        return sum(self.scenario.weights[t] * v for t, v in self.task_scores.items())

    @property
    def share(self) -> float:
        return self.score / self.scenario.max_score if self.scenario.max_score else 0.0

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(sorted(t.id for t in self.tools))

    @property
    def uncovered(self) -> list[str]:
        return [t for t, v in self.task_scores.items() if v <= EPS]

    @property
    def names(self) -> str:
        return " + ".join(t.label for t in self.tools) if self.tools else "nothing affordable"


# ------------------------------------------------------------------ steps 1-4

def language_factor(tool: Tool, s: Scenario) -> tuple[float | None, str]:
    """Language factor for this tool and business, or None if it fails the filter.

    General chatbots get their own Kiswahili factor where the catalogue gives one,
    otherwise the global factor for the language (0.89 Kiswahili, 0.60 Luganda);
    other tools get 1.00 when they work in it.
    """
    lang = s.language
    support = tool.support.get(lang, "N")
    if support == "N":
        if s.english_fallback and lang != "en" and tool.support.get("en", "N") != "N":
            factor = chatbot_factor(tool, lang, s) if tool.chatbot else s.fallback_factor
            return factor, "English fallback"
        return None, ""
    factor = chatbot_factor(tool, lang, s) if tool.chatbot else 1.0
    if support == "partial":
        factor *= s.partial_factor
        return factor, f"{LANGUAGES[lang]} (partial)"
    return factor, LANGUAGES[lang]


def chatbot_factor(tool: Tool, lang: str, s: Scenario) -> float:
    if lang == "sw" and tool.swahili_factor is not None:
        return tool.swahili_factor
    return s.chatbot_factor[lang]


def is_paid(tool: Tool, s: Scenario) -> bool:
    return tool.local_price.get(s.country, tool.price_usd) > 0


def filter_reason(tool: Tool, s: Scenario) -> str | None:
    """Spec 6.1. None if the business can use the tool, otherwise why not."""
    if not tool.available.get(s.country, False):
        return f"not available in {s.country_name}"
    if tool.channel == "whatsapp" and not s.whatsapp:
        return "WhatsApp is blocked"
    if tool.smartphone and s.phone != "smartphone":
        return "needs a smartphone"
    if is_paid(tool, s) and tool.pay_route == "card" and s.card == "none":
        return "paid by card; business has no card route"
    if is_paid(tool, s) and tool.pay_route == "card" and s.card == "virtual" and not tool.virtual_card_ok:
        return "refuses virtual cards; business has only a virtual card"
    if language_factor(tool, s)[0] is None:
        return f"no {LANGUAGES[s.language]} and no English fallback"
    return None


def tool_cost(tool: Tool, s: Scenario) -> float:
    """Spec 6.2, subscription part: price_local x VAT x FX markup, in local currency."""
    local = tool.local_price.get(s.country)
    if local is not None:
        base, markup = local, 1.0  # local-currency billing: no FX markup
    else:
        base = tool.price_usd * s.fx
        markup = s.card_fx.get(s.card, 1.0) if tool.pay_route == "card" else 1.0
    return base * s.vat * markup if base > 0 else 0.0


def data_cost(tools: tuple[Tool, ...], s: Scenario) -> float:
    """Spec 6.2, data part: the business's monthly usage, charged once if any tool uses data."""
    if not any(t.channel in DATA_CHANNELS for t in tools):
        return 0.0
    gb = s.usage_hours * s.mb_per_hour[s.usage_type] / 1000
    return gb * s.data_price[s.data_case]


def effective_coverage(tool: Tool, task: str, s: Scenario) -> float:
    """Coverage x language factor x heavy-use factor for one tool and task (spec 6.3)."""
    factor, _ = language_factor(tool, s)
    heavy = s.heavy_use_free_factor if (s.heavy_use and tool.free_limits) else 1.0
    return tool.coverage.get(task, 0.0) * (factor or 0.0) * heavy


def evaluate(tools: tuple[Tool, ...], s: Scenario, excluded: dict[str, str]) -> Pick:
    task_scores = {
        task: max((effective_coverage(t, task, s) for t in tools), default=0.0)
        for task, w in s.weights.items() if w > 0
    }
    network = s.network_charge * sum(1 for t in tools if t.channel in NETWORK_CHANNELS)
    return Pick(s, tools, tuple(tool_cost(t, s) for t in tools), data_cost(tools, s), network,
                task_scores, excluded)


def passing_tools(s: Scenario, catalogue: list[Tool]) -> tuple[list[Tool], dict[str, str]]:
    usable, excluded = [], {}
    for tool in catalogue:
        why = filter_reason(tool, s)
        if why is None and not any(tool.coverage.get(t, 0) > 0 for t, w in s.weights.items() if w > 0):
            why = "covers none of this business's tasks"
        if why is None:
            usable.append(tool)
        else:
            excluded[tool.id] = why
    return usable, excluded


def pick(s: Scenario, catalogue: list[Tool]) -> Pick:
    """Spec 6.4: highest score within budget; ties go to lower cost, then fewer tools.

    Scores within `score_tolerance` of the best count as tied, because the language
    factors are only accurate to about ±0.01 (set it to 0 for the spec's strict rule).
    Among tied sets the cheapest, then smallest, then highest-scoring wins; sets left
    level with it are kept in `ties`, and the one listed first in the catalogue is reported.
    """
    usable, excluded = passing_tools(s, catalogue)
    within = []
    for k in range(1, min(s.max_tools, len(usable)) + 1):
        for combo in combinations(usable, k):
            p = evaluate(combo, s, excluded)
            spend = p.cost if s.budget_includes_data else sum(p.tool_costs)
            if spend <= s.budget + EPS:
                within.append(p)
    if not within:
        return evaluate((), s, excluded)
    top = max(p.score for p in within)
    near = [p for p in within if p.score >= top - s.score_tolerance - EPS]
    level = lambda p: (round(p.cost, 6), len(p.tools))
    best = min(near, key=lambda p: (*level(p), -round(p.score, 9)))
    ties = tuple(p.tools for p in near if p is not best and level(p) == level(best)
                 and p.score >= best.score - s.score_tolerance - EPS)
    return replace(best, ties=ties)


# ------------------------------------------------------------------ step 5

@dataclass(frozen=True)
class Flip:
    change: str
    value: str
    pick: Pick
    flipped: bool


def flip_tests(s: Scenario, budget_tests_usd: tuple[float, ...], fx_test_pct: float) -> list[tuple[str, str, Scenario]]:
    """Every one-input change of spec 7, skipping values equal to the base case."""
    tests: list[tuple[str, str, Scenario]] = []
    for usd in budget_tests_usd:
        tests.append(("Budget", f"${usd:g}", replace(s, budget=usd * s.fx)))
    for card in ("none", "virtual", "bank"):
        if card != s.card:
            tests.append(("Card access", card, replace(s, card=card)))
    for phone in ("basic", "smartphone"):
        if phone != s.phone:
            tests.append(("Phone", phone, replace(s, phone=phone)))
    for lang in LANGUAGES:
        if lang != s.language:
            tests.append(("Language", LANGUAGES[lang], replace(s, language=lang)))
    tests.append(("WhatsApp access", "available" if not s.whatsapp else "blocked",
                  replace(s, whatsapp=not s.whatsapp)))
    for vat in (1.00, 1.18):
        if abs(vat - s.vat) > EPS:
            tests.append(("VAT case", f"x{vat:.2f}", replace(s, vat=vat)))
    for sign in (+1, -1):
        tests.append(("Exchange rate", f"{sign * fx_test_pct:+g}%", replace(s, fx=s.fx * (1 + sign * fx_test_pct / 100))))
    for case in s.data_price:
        if case != s.data_case:
            tests.append(("Data price", case.replace("_", "-"), replace(s, data_case=case)))
    tests.append(("Heavy use", "yes" if not s.heavy_use else "no", replace(s, heavy_use=not s.heavy_use)))
    return tests


def equivalent_ids(p: Pick) -> set[tuple[str, ...]]:
    """The reported set and every set tied with it."""
    return {p.ids} | {tuple(sorted(t.id for t in tie)) for tie in p.ties}


def run_flips(base: Pick, catalogue: list[Tool], budget_tests_usd, fx_test_pct) -> list[Flip]:
    """A change 'flips' the answer only if the new set is not one already tied for best."""
    out = []
    same = equivalent_ids(base)
    for change, value, s2 in flip_tests(base.scenario, budget_tests_usd, fx_test_pct):
        p = pick(s2, catalogue)
        out.append(Flip(change, value, p, p.ids not in same))
    return out


# ------------------------------------------------------------------ unchecked inputs behind a result

def relevant_unchecked(tool: Tool, s: Scenario) -> list[str]:
    """The tool's '?' fields that matter for this business (e.g. not Luganda for a Tanzanian shop)."""
    fields = {s.country.lower(), "price_usd", f"price_{s.currency.lower()}", "pay_route", "smartphone",
              "channel", "chatbot", LANGUAGE_COLUMNS[s.language]}
    if s.card == "virtual":
        fields.add("virtual_card")
    if s.language == "sw":
        fields.add("swahili_factor")
    if s.english_fallback:
        fields.add("english")
    if s.heavy_use:
        fields.add("free_limits")
    fields |= {t for t, w in s.weights.items() if w > 0}
    return [f for f in tool.unchecked if f in fields]


def pick_unchecked(p: Pick) -> list[str]:
    """Every '?' input the reported result depends on."""
    s = p.scenario
    card_paid = any(c > 0 and t.pay_route == "card" for t, c in zip(p.tools, p.tool_costs))
    out = [f"{t.label}: {', '.join(r)}" for t in p.tools if (r := relevant_unchecked(t, s))]
    for item in s.unchecked:
        name = item.split(" = ")[0]
        if name in ("card", "virtual_card_fx", "bank_card_fx") and not card_paid:
            continue
        if name == "network_charge_per_ussd_tool" and not any(t.channel in NETWORK_CHANNELS for t in p.tools):
            continue
        if name == "data_out_of_bundle_per_gb" and s.data_case != "out_of_bundle":
            continue
        out.append(item)
    return out


# ------------------------------------------------------------------ sanity checks (spec 11)

def sanity_checks(catalogue: list[Tool], scenarios: list[Scenario]) -> list[tuple[str, bool, str]]:
    results = []

    bad = []
    for s in scenarios:
        p = pick(replace(s, budget=0, phone="smartphone"), catalogue)
        bad += [f"{s.label} {s.country}: {t.label}" for t, c in zip(p.tools, p.tool_costs) if c > 0]
    results.append(("Zero budget + smartphone gets only free tools", not bad, "; ".join(bad)))

    bad = []
    for s in scenarios:
        p = pick(replace(s, phone="basic"), catalogue)
        bad += [f"{s.label} {s.country}: {t.label}" for t in p.tools if t.smartphone]
    results.append(("A basic phone never gets an app", not bad, "; ".join(bad)))

    bad = []
    for s in scenarios:
        scores = [pick(replace(s, budget=usd * s.fx), catalogue).score for usd in (0, 5, 10, 20, 50, 100)]
        if any(b < a - s.score_tolerance - EPS for a, b in zip(scores, scores[1:])):
            bad.append(f"{s.label} {s.country}: {scores}")
    results.append(("Raising the budget never lowers the score (beyond the tie tolerance)", not bad, "; ".join(bad)))

    flipped = [replace(s, whatsapp=not s.whatsapp) if s.country == "UG" else s for s in scenarios]
    bad = [f"{a.label} {a.country}" for a, b in zip(scenarios, flipped)
           if a.country != "UG" and pick(a, catalogue).ids != pick(b, catalogue).ids]
    results.append(("Changing WhatsApp in Uganda changes only Ugandan results", not bad, "; ".join(bad)))
    return results


# ------------------------------------------------------------------ loading

@dataclass(frozen=True)
class Flag:
    where: str
    field: str
    value: str
    note: str = ""


class Cells:
    """Reads one CSV row; a trailing '?' is stripped and recorded as an unchecked value."""

    def __init__(self, row: dict[str, str], where: str, flags: list[Flag]):
        self.row, self.where, self.flags, self.unchecked = row, where, flags, []

    def __getitem__(self, key: str) -> str:
        raw = self.row.get(key, "").strip()
        if raw.endswith("?"):
            if key not in self.unchecked:  # a cell may be read more than once
                self.flags.append(Flag(self.where, key, raw, self.row.get("notes", "")))
                self.unchecked.append(key)
            return raw[:-1].strip()
        return raw


def read_rows(path: Path) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{k.strip(): (v or "").strip() for k, v in r.items() if k}
                for r in csv.DictReader(f) if any((v or "").strip() for v in r.values())]


def yes(text: str) -> bool:
    t = text.strip().lower()
    if t in ("y", "yes", "true", "1"):
        return True
    if t in ("n", "no", "false", "0", "—", "-", ""):
        return False
    raise ValueError(f"expected Y or N, got {text!r}")


def coverage_value(text: str) -> float:
    t = text.strip()
    if t in ("", "0"):
        return 0.0
    if t in ("½", "0.5", "1/2", ".5"):
        return 0.5
    if t == "1":
        return 1.0
    raise ValueError(f"coverage must be blank, ½ or 1, got {text!r}")


def support_value(text: str) -> str:
    t = text.strip().lower()
    if t in ("y", "yes"):
        return "Y"
    if t in ("n", "no", ""):
        return "N"
    if t == "partial":
        return "partial"
    raise ValueError(f"language support must be Y, N or partial, got {text!r}")


def load_inputs(data_dir: Path):
    """Returns (tasks, catalogue, scenarios, settings, flags)."""
    flags: list[Flag] = []
    tasks = {r["task"]: r["label"] for r in read_rows(data_dir / "tasks.csv")}

    params: dict[str, dict[str, str]] = {}
    for r in read_rows(data_dir / "params.csv"):
        value = r["value"]
        if value.endswith("?"):
            flags.append(Flag(f"params.csv {r['scope']}", r["param"], value, r.get("notes", "")))
            value = value[:-1].strip()
        params.setdefault(r["scope"], {})[r["param"]] = value
    glob = params.pop("ALL")
    countries = list(params)
    country_flags = {k: tuple(f"{f.field} = {f.value}" for f in flags if f.where == f"params.csv {k}")
                     for k in countries}

    catalogue: list[Tool] = []
    for r in read_rows(data_dir / "tools.csv"):
        c = Cells(r, f"tools.csv #{r['num']} {r['label']}", flags)
        local = {}
        for k in countries:
            col = f"price_{params[k]['currency'].lower()}"
            if c[col]:
                local[k] = float(c[col])
        tool = Tool(
            num=int(r["num"]), id=r["tool"], label=r["label"],
            available={k: yes(c[k.lower()]) for k in countries},
            price_usd=float(c["price_usd"] or 0), local_price=local,
            smartphone=yes(c["smartphone"]), pay_route=c["pay_route"] or "none",
            virtual_card_ok=yes(c["virtual_card"] or "Y"), channel=c["channel"], chatbot=yes(c["chatbot"]), free_limits=yes(c["free_limits"]),
            support={lang: support_value(c[col]) for lang, col in LANGUAGE_COLUMNS.items()},
            swahili_factor=float(c["swahili_factor"]) if c["swahili_factor"] else None,
            coverage={t: coverage_value(c[t]) for t in tasks},
            unchecked=tuple(c.unchecked),
        )
        if tool.pay_route not in PAY_ROUTES:
            raise ValueError(f"{c.where}: pay_route must be one of {', '.join(PAY_ROUTES)}")
        if tool.pay_route == "none" and (tool.price_usd > 0 or any(v > 0 for v in local.values())):
            raise ValueError(f"{c.where}: paid tool needs a pay route")
        catalogue.append(tool)

    scenarios: list[Scenario] = []
    for r in read_rows(data_dir / "businesses.csv"):
        k = r["country"]
        c = Cells(r, f"businesses.csv {r['business']} {k}", flags)
        p = params[k]
        s = Scenario(
            business=r["business"], label=r["label"], description=r["description"],
            country=k, country_name=p["name"], currency=p["currency"], fx=float(p["fx_per_usd"]),
            budget=float(c["budget_local"]), phone=c["phone"], card=c["card"],
            language=c["language"], english_fallback=yes(c["english_fallback"]),
            usage_hours=float(c["usage_hours"]), usage_type=c["usage_type"], heavy_use=yes(c["heavy_use"]),
            weights={t: int(c[t] or 0) for t in tasks},
            whatsapp=p["whatsapp"] == "available", vat=float(glob["vat_case"]),
            card_fx={"virtual": float(p["virtual_card_fx"]), "bank": float(p["bank_card_fx"]), "none": 1.0},
            data_case=glob["data_case"],
            data_price={"bundle": float(p["data_bundle_per_gb"]),
                        "out_of_bundle": float(p["data_out_of_bundle_per_gb"])},
            mb_per_hour={"text": float(glob["text_mb_per_hour"]), "voice": float(glob["voice_mb_per_hour"])},
            network_charge=float(p["network_charge_per_ussd_tool"]),
            budget_includes_data=yes(glob["budget_includes_data"]),
            chatbot_factor={lang: float(glob[f"chatbot_factor_{lang}"]) for lang in LANGUAGES},
            partial_factor=float(glob["partial_language_factor"]),
            fallback_factor=float(glob["english_fallback_factor"]),
            heavy_use_free_factor=float(glob["heavy_use_free_factor"]),
            max_tools=int(glob["max_tools"]),
            score_tolerance=float(glob.get("score_tolerance", 0)),
            unchecked=tuple(f"{f} = {r[f]}" for f in c.unchecked) + country_flags[k],
        )
        for field_, allowed in (("phone", ("basic", "smartphone")), ("card", ("none", "virtual", "bank")),
                                ("language", tuple(LANGUAGES)), ("usage_type", ("text", "voice"))):
            if getattr(s, field_) not in allowed:
                raise ValueError(f"{c.where}: {field_} must be one of {', '.join(allowed)}")
        scenarios.append(s)

    settings = {
        "budget_tests_usd": tuple(float(x) for x in glob["budget_tests_usd"].split(";")),
        "fx_test_pct": {k: float(params[k]["fx_test_pct"]) for k in countries},
        "global": glob,
        "countries": params,
    }
    return tasks, catalogue, scenarios, settings, flags
