"""Run the recommender and write the essay outputs to output/.

  table1.md / table1.csv   Table 1: best-value set per business, cost, coverage, what changes it
  flip_table.md            Spec 7: rows = businesses, columns = changes, cell = 'same' or new set
  flip_tests.csv           Every one-input test, one row each
  details.md               Filter results, cost and score worked out step by step (for the hand check)

Usage:  python run.py            (reads data/, writes output/)
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

from model import (LANGUAGES, Pick, effective_coverage, language_factor, load_inputs, pick,
                   pick_unchecked, relevant_unchecked, run_flips, sanity_checks, tool_cost)

HERE = Path(__file__).parent


def money(x: float, s) -> str:
    return f"{s.currency} {x:,.0f} (≈US${x / s.fx:,.2f})"


def tool_name(t, s) -> str:
    """Tool label; a '?' marks unchecked catalogue values that matter for this business."""
    return t.label + ("?" if relevant_unchecked(t, s) else "")


def set_text(p: Pick) -> str:
    """The set, with tied alternatives shown as 'A / B' where one tool can be swapped for another."""
    if not p.tools:
        return "nothing affordable"
    s = p.scenario
    alts = {t.id: [t] for t in p.tools}
    other = 0
    for tie in p.ties:
        out = [t for t in p.tools if t not in tie]
        new = [t for t in tie if t not in p.tools]
        if len(out) == 1 and len(new) == 1:
            if new[0] not in alts[out[0].id]:
                alts[out[0].id].append(new[0])
        else:
            other += 1
    text = " + ".join(" / ".join(tool_name(a, s) for a in alts[t.id]) for t in p.tools)
    return text + (f" (or {other} other tied set{'s' if other > 1 else ''})" if other else "")


def what_changes(flips) -> str:
    groups: dict[str, list[str]] = {}
    for f in flips:
        if f.flipped:
            groups.setdefault(f.change, []).append(f.value)
    if not groups:
        return "No single change tested alters the set"
    return "; ".join(f"{change} ({', '.join(values)})" for change, values in groups.items())


def cost_working(tool, s) -> str:
    local = tool.local_price.get(s.country)
    if local is not None:
        return (f"{s.currency} {local:,.0f} official local price × {s.vat:.2f} VAT"
                f" = {s.currency} {tool_cost(tool, s):,.0f}")
    if tool.price_usd == 0:
        return "free"
    markup = s.card_fx.get(s.card, 1.0) if tool.pay_route == "card" else 1.0
    return (f"US${tool.price_usd:g} × {s.fx:,.0f} × {s.vat:.2f} VAT × {markup:.2f} card FX"
            f" = {s.currency} {tool_cost(tool, s):,.0f}")


def assumptions_note(settings, flags) -> list[str]:
    g, cs = settings["global"], settings["countries"]
    rates = ", ".join(f"{c['currency']} {float(c['fx_per_usd']):,.0f}/USD" for c in cs.values())
    data = "; ".join(f"{c['name']} {c['currency']} {float(c['data_bundle_per_gb']):,.0f}/GB on bundles"
                     for c in cs.values())
    lines = [
        f"Exchange rates: {rates}.",
        f"VAT case: ×{float(g['vat_case']):.2f} on paid tools (×1.00 tested in the flip table). "
        "Digital services tax not added separately: it is inside the supplier's price.",
        f"Card FX markup on USD prices: ×{float(cs['UG']['virtual_card_fx']):.2f} for a virtual card "
        "(MTN MoMo's stated markup, also used for Tanzania).",
        "Kiswahili factors for general chatbots: Swahili/English ratio on the Artificial Analysis Multilingual "
        "Index for the nearest model it lists (0.90–0.97; the index does not yet cover the Dec 2026 models). "
        f"Luganda {g['chatbot_factor_lg']} for all chatbots (IrokoBench GPT-4o, 2024: no newer per-model figures); "
        f"Runyankore {g['chatbot_factor_nyn']} (inferred from Sunbird's Sunflower scores). "
        "1.00 for a tool built for the language.",
        f"Data: {g['text_mb_per_hour']} MB per hour of text, {g['voice_mb_per_hour']} MB per hour of voice; "
        f"{data}. USSD session charges unpublished: set to 0.",
        "Budget limits spending on tools" + (" and data." if g["budget_includes_data"] == "Y"
                                             else "; data is in the all-in cost but not the budget test."),
        "Coverage marks and language factors are judgements, not measured performance.",
    ]
    lines.append(f"Unchecked ('?') inputs: {len(flags)}. Listed in details.md.")
    return lines


def write_outputs(out: Path, tasks, catalogue, scenarios, settings, flags):
    out.mkdir(exist_ok=True)
    rows = []
    for s in scenarios:
        base = pick(s, catalogue)
        flips = run_flips(base, catalogue, settings["budget_tests_usd"], settings["fx_test_pct"][s.country])
        rows.append((s, base, flips))

    # ---- Table 1
    header = ["Business", "Country", "Best-value set", "All-in monthly cost", "Tasks covered", "What changes the answer"]
    t1 = [[s.label, s.country_name, set_text(b), money(b.cost, s), f"{b.share:.0%}", what_changes(fl)]
          for s, b, fl in rows]
    note = assumptions_note(settings, flags)
    with open(out / "table1.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([header, *t1])
    md = ["# Table 1. Best-value AI setup for four example businesses", "",
          "Starting assumptions, not results: check the '?' items before reporting.", "",
          "| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    md += ["| " + " | ".join(r) + " |" for r in t1]
    md += ["", "**Notes.** " + " ".join(note), "",
           "'Tasks covered' is the set's score as a share of the maximum possible (all weighted tasks fully covered, "
           "in the business's language). 'A / B' means either tool gives the same score and cost. "
           "A '?' after a tool means the result depends on unchecked catalogue values for it."]
    (out / "table1.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    # ---- flip table
    changes = list(dict.fromkeys(f.change for _, _, fl in rows for f in fl))
    md = ["# Flip table: change one input at a time", "",
          "Cell = 'same', or the value that changes the answer and the new best-value set.", "",
          "| Business | Base set | " + " | ".join(changes) + " |", "|" + "---|" * (len(changes) + 2)]
    long = [["business", "country", "change", "value", "flipped", "new_set", "cost_local", "cost_usd", "tasks_covered"]]
    for s, b, fl in rows:
        cells = []
        for ch in changes:
            hits = [f"{f.value}: {set_text(f.pick)}" for f in fl if f.change == ch and f.flipped]
            cells.append("<br>".join(hits) if hits else "same")
        md.append(f"| {s.label}, {s.country_name} | {set_text(b)} | " + " | ".join(cells) + " |")
        long += [[s.label, s.country_name, f.change, f.value, "yes" if f.flipped else "same", set_text(f.pick),
                  f"{f.pick.cost:.0f}", f"{f.pick.cost / f.pick.scenario.fx:.2f}", f"{f.pick.share:.3f}"]
                 for f in fl]
    (out / "flip_table.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    with open(out / "flip_tests.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(long)

    # ---- details
    md = ["# Details: filter, cost and score, step by step", ""]
    for s, b, _ in rows:
        md += [f"## {s.label}, {s.country_name}", "",
               f"{s.description}. Budget {money(s.budget, s)} for tools; {s.phone} phone; card: {s.card}; "
               f"main language {LANGUAGES[s.language]}" + (" (also uses English)" if s.english_fallback else "") +
               f"; {s.usage_hours:g} h {s.usage_type} a month; heavy use: {'yes' if s.heavy_use else 'no'}; "
               f"WhatsApp {'available' if s.whatsapp else 'blocked'}.", "",
               "**Step 1–2. Filter and cost per tool**", "",
               "| # | Tool | Result | Language factor | Monthly cost |", "|---|---|---|---|---|"]
        for t in catalogue:
            why = b.excluded.get(t.id)
            if why:
                md.append(f"| {t.num} | {t.label} | dropped: {why} | | |")
            else:
                factor, how = language_factor(t, s)
                md.append(f"| {t.num} | {t.label} | passes | {factor:.2f} ({how}) | {cost_working(t, s)} |")
        md += ["", f"**Step 3–4. Best-value set: {set_text(b)}**", "",
               "| Task | Weight | Best tool in set | Coverage × language × heavy use | Points |", "|---|---|---|---|---|"]
        for task, v in b.task_scores.items():
            w = s.weights[task]
            if b.tools:
                top = max(b.tools, key=lambda t: effective_coverage(t, task, s))
                factor, _ = language_factor(top, s)
                heavy = s.heavy_use_free_factor if (s.heavy_use and top.free_limits) else 1.0
                calc = f"{top.coverage.get(task, 0):g} × {factor:.2f} × {heavy:g} = {v:.2f}"
                name = top.label if v > 0 else "none"
            else:
                calc, name = "0", "none"
            md.append(f"| {task} {tasks[task]} | {w} | {name} | {calc} | {w * v:.2f} |")
        md += [f"| **Total** | {s.max_score:g} max | | | **{b.score:.2f} ({b.share:.0%})** |", ""]
        cost_lines = [f"- {t.label}: {cost_working(t, s)}" for t in b.tools]
        if b.data_cost:
            gb = s.usage_hours * s.mb_per_hour[s.usage_type] / 1000
            cost_lines.append(f"- Data: {s.usage_hours:g} h × {s.mb_per_hour[s.usage_type]:g} MB = {gb:.3f} GB × "
                              f"{s.currency} {s.data_price[s.data_case]:,.0f}/GB = {s.currency} {b.data_cost:,.0f}")
        if any(t.channel in ("ussd", "sms") for t in b.tools):
            cost_lines.append(f"- USSD/SMS charges: {s.currency} {b.network_cost:,.0f} (unpublished; placeholder)")
        md += ["All-in monthly cost:", "", *cost_lines, f"- **Total: {money(b.cost, s)}**", ""]
        if b.uncovered:
            md += ["Uncovered tasks: " + ", ".join(f"{t} {tasks[t]}" for t in b.uncovered), ""]
        if b.ties:
            md += ["Tied with the same score, cost and number of tools (reported set is the one listed first "
                   "in the catalogue):", ""]
            md += [f"- {' + '.join(t.label for t in tie)}" for tie in b.ties] + [""]
        unchecked = pick_unchecked(b)
        if unchecked:
            md += ["Unchecked inputs behind this result: " + "; ".join(unchecked), ""]
    md += ["## Assumptions", "", *[f"- {x}" for x in assumptions_note(settings, flags)], "",
           "## All unchecked ('?') inputs", "", "| Where | Field | Value | Note |", "|---|---|---|---|"]
    md += [f"| {f.where} | {f.field} | {f.value} | {f.note} |" for f in flags]
    (out / "details.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=HERE / "data")
    ap.add_argument("--out", type=Path, default=HERE / "output")
    args = ap.parse_args()

    tasks, catalogue, scenarios, settings, flags = load_inputs(args.data)
    rows = write_outputs(args.out, tasks, catalogue, scenarios, settings, flags)

    for s, b, fl in rows:
        print(f"{s.label}, {s.country_name}: {set_text(b)} | {money(b.cost, s)} | {b.share:.0%} covered")
        print(f"    changes: {what_changes(fl)}")
    print("\nSanity checks (spec 11):")
    for name, ok, detail in sanity_checks(catalogue, scenarios):
        print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))
    print(f"\n{len(flags)} unchecked '?' inputs. Outputs written to {args.out}")


if __name__ == "__main__":
    main()
