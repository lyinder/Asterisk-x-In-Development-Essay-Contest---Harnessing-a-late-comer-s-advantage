# Affordable-AI recommender (prototype)

Implements the *Prototype Specification*: for the same kind of business in Tanzania and
Uganda, which AI setup is best value, and which single input changes the answer?
Python 3, standard library only.

## Run

```
python run.py              # writes output/
python -m unittest         # 21 checks, including the spec's section 11 sanity checks
```

Outputs in `output/`:

| File | What it is |
|---|---|
| `table1.md`, `table1.csv` | Table 1 for the essay, with the note on assumptions |
| `flip_table.md`, `flip_tests.csv` | One-change-at-a-time results (spec 7) |
| `details.md` | Every tool's filter result and cost, and the chosen set's score worked task by task: use it for the hand check |

## Edit the inputs (`data/`)

| File | Holds |
|---|---|
| `tools.csv` | The 18-tool catalogue: availability, prices, pay route, language support, coverage of T1–T9 (`1`, `½` or blank) |
| `businesses.csv` | The four businesses: budget, phone, card, language, usage, task weights (0–3) |
| `params.csv` | Exchange rates, VAT case, card markup, data prices, WhatsApp status, language factors, test values |
| `tasks.csv` | The nine tasks |

**End any value with `?` to mark it unchecked.** It is still used, but it is listed in
`details.md`, and a tool whose result depends on one is shown with `?` in the tables.
Remove the `?` once you have confirmed the value.

## Choices the spec left open

These are my reading of the spec. Change them in `params.csv` or the code if you disagree.

- **Budget covers tools only.** Data is in the all-in cost but not the budget test.
  Otherwise a zero-budget smartphone business could afford nothing, which would break sanity
  check 1. Switch with `budget_includes_data`.
- **Data is charged once per set**, from the business's monthly usage, and only if a tool
  in the set uses data. USSD tools use none. GB = 1,000 MB.
- **Language.** General chatbots get a factor for the business's *main* language, even
  when the owner reaches them through English.
  - **Kiswahili:** each chatbot has its own factor (`swahili_factor` in `tools.csv`). It is
    the chatbot's Swahili/English ratio on one leaderboard, the Artificial Analysis
    Multilingual Index, so the chatbots stay comparable. A blank cell uses the spec's
    0.89 (IrokoBench GPT-4o).
  - **Luganda:** 0.60 for every chatbot (IrokoBench GPT-4o, 2024), because no newer
    model-by-model figures were found.
  - **Other tools** get 1.00 in a supported language, × `partial_language_factor` (0.5?)
    where support is partial, and `english_fallback_factor` (0.6?) when used through English.
- **Tie tolerance (departs from spec 6.4).** Sets within `score_tolerance` (0.1 points)
  of the best score count as tied, and the cheapest, then smallest, wins. Language factors
  computed from whole-number scores are only accurate to about ±0.01. Without the
  tolerance, a paid tier or an extra tool could win on rounding noise. Set it to 0 for
  the spec's strict rule.
- **Heavy use.** Free tiers marked `free_limits` have their coverage multiplied by
  `heavy_use_free_factor` (0.5?). This is how a paid tier can win (spec 5).
- **Ties.** Sets level on cost and size, and within the tolerance on score, are all kept. The first in catalogue order
  is reported, and the others are shown as `A / B`. A flip counts only if the new set was not
  already tied for best.
- **Exchange-rate test** moves the rate; budgets stay fixed in shillings.
- **Uganda's out-of-bundle data price** is not in the brief. The placeholder applies
  Tanzania's ratio (9,350 / 2,100).
- **"Partly" reads as ½** for Claude's T5 (no image generation), and Copilot's
  "voice only" Swahili reads as partial.
