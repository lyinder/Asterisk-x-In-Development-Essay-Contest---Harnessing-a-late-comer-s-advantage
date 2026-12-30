"""Figure 1: share of each business's weighted tasks covered by its best-value set.

Reads the same inputs as run.py and writes output/figure1_task_coverage.png.
Usage:  python make_chart.py
"""
from pathlib import Path as FilePath

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import PathPatch
from matplotlib.path import Path

from model import load_inputs, pick

HERE = FilePath(__file__).parent
COLORS = {"TZ": "#257de0", "UG": "#f47230"}  # categorical slots 1 and 2 (validated default palette)
INK, INK_2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"


def main():
    _, catalogue, scenarios, _, _ = load_inputs(HERE / "data")
    picks = {(s.business, s.country): pick(s, catalogue) for s in scenarios}
    businesses = list(dict.fromkeys(s.business for s in scenarios))
    labels = {s.business: s.label for s in scenarios}
    names = {s.country: s.country_name for s in scenarios}
    countries = list(dict.fromkeys(s.country for s in scenarios))

    plt.rcParams.update({"font.family": ["Segoe UI", "DejaVu Sans"], "font.size": 10})
    fig, ax = plt.subplots(figsize=(6.5, 3.0), dpi=200)
    bar_h, gap = 0.34, 0.04
    rows = []
    for gi, b in enumerate(businesses):
        for ci, c in enumerate(countries):
            y = gi * 1.25 + ci * (bar_h + gap)
            rows.append((y, b, c))

    for gi, b in enumerate(businesses):
        y0 = gi * 1.25 - 0.12
        ax.text(-1.5, y0, labels[b], va="bottom", ha="right", color=INK, fontsize=10, fontweight="bold")

    ax.set_xlim(0, 100)
    ax.set_ylim(len(businesses) * 1.25 - 0.35, -0.55)
    ax.set_yticks([])
    ax.set_xticks(range(0, 101, 25))
    ax.set_xticklabels([f"{t}%" for t in range(0, 101, 25)], color=INK_2, fontsize=9)
    ax.tick_params(axis="x", length=0, pad=4)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.axvline(0, color=AXIS, linewidth=1)
    ax.set_xlabel("Share of weighted tasks covered by the best-value set", color=INK_2, fontsize=9)

    fig.subplots_adjust(left=0.33, right=0.97, top=0.97, bottom=0.17)

    # One shape per bar: square at the baseline, 4 px rounded corners at the data end.
    (x0, y0), (x1, y1) = ax.transData.transform([(0, 0), (1, 1)])
    rx, ry = 4 / abs(x1 - x0), 4 / abs(y1 - y0)
    for y, b, c in rows:
        v = picks[b, c].share * 100
        if v <= 0:
            continue
        r = min(rx, v)
        verts = [(0, y), (v - r, y), (v, y), (v, y + ry), (v, y + bar_h - ry), (v, y + bar_h),
                 (v - r, y + bar_h), (0, y + bar_h), (0, y)]
        codes = [Path.MOVETO, Path.LINETO, Path.CURVE3, Path.CURVE3, Path.LINETO, Path.CURVE3,
                 Path.CURVE3, Path.LINETO, Path.CLOSEPOLY]
        ax.add_patch(PathPatch(Path(verts, codes), facecolor=COLORS[c], edgecolor="none"))
        ax.text(v + 1.2, y + bar_h / 2, f"{v:.0f}%", va="center", ha="left", color=INK, fontsize=9.5)
        ax.text(-1.5, y + bar_h / 2, names[c], va="center", ha="right", color=INK_2, fontsize=9)

    out =HERE / "output" / "figure1_task_coverage.png"
    out.parent.mkdir(exist_ok=True)
    fig.savefig(out, facecolor="white")
    print(out)
    for (b, c), p in picks.items():
        print(f"  {labels[b]}, {names[c]}: {p.share:.1%}")


if __name__ == "__main__":
    main()
