"""Report figures (static PNG, light theme).

Colours come from a validated colour-blind-safe palette. Categorical series use the palette's fixed order
(blue, orange); signed changes use the diverging pair (blue up, red down) with neutral grey for totals. One
quantity per axis; every series is named in a legend or a direct label, so no reading depends on colour alone.
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

BLUE, ORANGE, RED = "#2a78d6", "#eb6834", "#e34948"
INK, INK_2, MUTED = "#0b0b0b", "#52514e", "#898781"
GRID, AXIS, SURFACE, NEUTRAL = "#e1e0d9", "#c3c2b7", "#fcfcfb", "#898781"

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "text.color": INK, "axes.labelcolor": INK_2,
    "axes.edgecolor": AXIS, "axes.linewidth": 0.8, "xtick.color": INK_2, "ytick.color": INK_2,
    "xtick.labelsize": 9, "ytick.labelsize": 9, "figure.facecolor": SURFACE, "axes.facecolor": SURFACE,
    "savefig.facecolor": SURFACE, "axes.spines.top": False, "axes.spines.right": False,
    "lines.linewidth": 2, "lines.solid_capstyle": "round",
})


def _save(fig, path: Path, title: str, note: str | None = None):
    """Title top left, note bottom left. tight_layout leaves room for the suptitle itself."""
    fig.suptitle(title, x=0.015, y=1 - 0.1 / fig.get_figheight(), ha="left", va="top", fontsize=12,
                 fontweight="bold", color=INK)
    if note:
        fig.text(0.015, 0.012, note, fontsize=8.5, color=MUTED, ha="left", va="bottom")
    fig.tight_layout(rect=(0, 0.05 if note else 0, 1, 1))
    fig.savefig(path, dpi=200, metadata={"Software": None})
    plt.close(fig)


def _grid(ax, axis="y"):
    ax.grid(axis=axis, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)


def _musd(v, d=0):
    sign = "+" if v > 0 else ("-" if v < 0 else "")
    return f"{sign}{abs(v) / 1e6:,.{d}f}m"


def nav_bridge(b: dict, quarter: str, path: Path):
    """Waterfall of the quarter's NAV change: each movement floats from the running total; the net change bar
    starts at zero."""
    steps = [("Contributions", b["contributions_usd"]), ("Distributions", b["distributions_usd"]),
             ("Valuation change", b["valuation_usd"]), ("FX translation", b["fx_usd"])]
    net = sum(v for _, v in steps)
    fig, ax = plt.subplots(figsize=(8.6, 4.2))
    run = 0.0
    labels = []
    for i, (name, v) in enumerate(steps):
        ax.bar(i, v, bottom=run, width=0.62, color=BLUE if v >= 0 else RED, edgecolor=SURFACE, linewidth=2)
        top = run + max(v, 0)
        bottom = run + min(v, 0)
        y, va = (top, "bottom") if v >= 0 else (bottom, "top")
        ax.annotate(f"USD {_musd(v, 1)}", (i, y), xytext=(0, 3 if v >= 0 else -3), textcoords="offset points",
                    ha="center", va=va, fontsize=9.5, color=INK)
        if i < len(steps):
            ax.plot([i + 0.31, i + 0.69], [run + v, run + v], color=AXIS, linewidth=1)
        run += v
        labels.append(name)
    ax.bar(len(steps), net, width=0.62, color=NEUTRAL, edgecolor=SURFACE, linewidth=2)
    ax.annotate(f"USD {_musd(net, 1)}", (len(steps), min(net, 0) if net < 0 else net),
                xytext=(0, -3 if net < 0 else 3), textcoords="offset points", ha="center",
                va="top" if net < 0 else "bottom", fontsize=9.5, color=INK, fontweight="bold")
    labels.append("Net change")
    ax.axhline(0, color=INK_2, linewidth=0.8)
    ax.set_xticks(range(len(labels)), labels)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v / 1e6:,.0f}"))
    ax.set_ylabel("Change in NAV (USD m)")
    lo = min(0, min(np.cumsum([v for _, v in steps])), net)
    hi = max(0, max(np.cumsum([v for _, v in steps])), net)
    pad = (hi - lo) * 0.18
    ax.set_ylim(lo - pad, hi + pad)
    _grid(ax)
    _save(fig, path, f"{quarter} NAV bridge: USD {b['nav_begin_usd'] / 1e6:,.0f}m to USD {b['nav_end_usd'] / 1e6:,.0f}m",
          "Blue raises NAV, red lowers it. Valuation change is net of fees and carried interest. FX: converting "
          "non-USD fund NAVs at closing rates.")


def nav_history(h, labels: list[str], path: Path):
    """Three small multiples, one quantity each: NAV, quarterly cash flows, multiples."""
    x = np.arange(len(h))
    fig, axes = plt.subplots(1, 3, figsize=(11.5, 3.9))
    ax = axes[0]
    ax.plot(x, h.nav_end_usd / 1e9, color=BLUE, marker="o", markersize=5, markeredgecolor=SURFACE)
    ax.annotate(f"{h.nav_end_usd.iloc[-1] / 1e9:.2f}", (x[-1], h.nav_end_usd.iloc[-1] / 1e9), xytext=(6, 0),
                textcoords="offset points", va="center", fontsize=9, color=INK_2)
    ax.set_ylim(0, h.nav_end_usd.max() / 1e9 * 1.2)
    ax.set_title("NAV (USD bn)", loc="left", fontsize=10, pad=6)

    ax = axes[1]
    w = 0.38
    ax.bar(x - w / 2, h.contributions_usd / 1e6, width=w, color=BLUE, edgecolor=SURFACE, linewidth=1.5,
           label="Capital called")
    ax.bar(x + w / 2, -h.distributions_usd / 1e6, width=w, color=ORANGE, edgecolor=SURFACE, linewidth=1.5,
           label="Distributed")
    ax.legend(frameon=False, fontsize=8.5, loc="upper left")
    ax.set_ylim(0, max(h.contributions_usd.max(), -h.distributions_usd.min()) / 1e6 * 1.25)
    ax.set_title("Cash flows in the quarter (USD m)", loc="left", fontsize=10, pad=6)

    ax = axes[2]
    ax.plot(x, h.tvpi, color=BLUE, marker="o", markersize=5, markeredgecolor=SURFACE, label="TVPI")
    ax.plot(x, h.dpi, color=ORANGE, marker="o", markersize=5, markeredgecolor=SURFACE, label="DPI")
    for col in ("tvpi", "dpi"):
        ax.annotate(f"{h[col].iloc[-1]:.2f}x", (x[-1], h[col].iloc[-1]), xytext=(6, 0), textcoords="offset points",
                    va="center", fontsize=9, color=INK_2)
    ax.set_ylim(0, h.tvpi.max() * 1.2)
    ax.legend(frameon=False, fontsize=8.5, loc="lower left")
    ax.set_title("Multiples since first close (x)", loc="left", fontsize=10, pad=6)
    for ax in axes:
        ax.set_xticks(x[::2], labels[::2])
        ax.set_xlim(-0.6, len(h) - 0.2)
        _grid(ax)
    _save(fig, path, "Eight quarters: NAV, cash flows and multiples", note=(
          "Portfolio of 10 funds, LP share, USD. Multiples use cash from the ledger after removing the duplicate entry."))


def fund_performance(f, path: Path):
    """TVPI split into DPI (realised) and RVPI (unrealised) per fund, with net IRR."""
    f = f.sort_values("tvpi")
    y = np.arange(len(f))
    fig, ax = plt.subplots(figsize=(9.2, 4.8))
    ax.barh(y, f.dpi, color=BLUE, edgecolor=SURFACE, linewidth=2, height=0.62, label="DPI: distributed")
    ax.barh(y, f.rvpi, left=f.dpi, color=ORANGE, edgecolor=SURFACE, linewidth=2, height=0.62,
            label="RVPI: remaining NAV")
    for yi, r in zip(y, f.itertuples()):
        est = "*" if r.nav_basis != "Manager statement" else ""
        ax.annotate(f"{r.tvpi:.2f}x  |  IRR {r.irr:.1%}{est}", (r.tvpi, yi), xytext=(5, 0),
                    textcoords="offset points", va="center", fontsize=9, color=INK)
    ax.set_yticks(y, [f"{i}  {n}" for i, n in zip(f.index, f.fund_name)])
    ax.axvline(1.0, color=INK_2, linewidth=0.8, linestyle=(0, (3, 3)))
    ax.set_xlim(0, f.tvpi.max() * 1.32)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.1f}x"))
    ax.legend(frameon=False, fontsize=8.5, loc="lower right")
    _grid(ax, "x")
    _save(fig, path, "Net multiple (TVPI) and IRR by fund",
          "LP share, USD, since first close. Dashed line: 1.0x, capital returned. "
          "* NAV is a roll-forward estimate (manager report not received).")


def sector_exposure(s, quarter: str, path: Path):
    """Look-through value by sector, and the quarter's constant-currency valuation change."""
    s = s.sort_values("lp_value_usd")
    y = np.arange(len(s))
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 3.7), sharey=True)
    ax = axes[0]
    ax.barh(y, s.lp_value_usd / 1e6, color=BLUE, edgecolor=SURFACE, linewidth=2, height=0.6)
    for yi, r in zip(y, s.itertuples()):
        ax.annotate(f"{r.lp_value_usd / 1e6:,.0f}  ({r.share:.0%})", (r.lp_value_usd / 1e6, yi), xytext=(4, 0),
                    textcoords="offset points", va="center", fontsize=9, color=INK)
    ax.set_xlim(0, s.lp_value_usd.max() / 1e6 * 1.35)
    ax.set_yticks(y, s.index)
    ax.set_title("Look-through value (USD m, share)", loc="left", fontsize=10, pad=6)
    ax = axes[1]
    ch = s.value_change.fillna(0)
    ax.barh(y, ch * 100, color=[BLUE if v >= 0 else RED for v in ch], edgecolor=SURFACE, linewidth=2, height=0.6)
    for yi, v in zip(y, ch):
        ax.annotate(f"{v:+.1%}", (v * 100, yi), xytext=(4 if v >= 0 else -4, 0), textcoords="offset points",
                    va="center", ha="left" if v >= 0 else "right", fontsize=9, color=INK)
    lim = max(abs(ch).max() * 100 * 1.45, 5)
    ax.set_xlim(-lim, lim)
    ax.axvline(0, color=INK_2, linewidth=0.8)
    ax.set_title(f"Valuation change in {quarter}, constant currency", loc="left", fontsize=10, pad=6)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
    for ax in axes:
        _grid(ax, "x")
    _save(fig, path, f"Sector exposure at {quarter}", note=(
          "Unrealised companies, LP share of fair value before carried interest. Change: companies held in both "
          "quarters, local currency."))


def breaks_by_cause(issues, path: Path):
    """Findings by root cause, ranked by LP impact, labelled with the number of breaks and the owner."""
    d = issues.assign(impact=issues.lp_impact_usd.fillna(0) / 1e6).sort_values(["impact", "breaks"])
    y = np.arange(len(d))
    fig, ax = plt.subplots(figsize=(9.6, 4.3))
    ax.barh(y, d.impact, color=BLUE, edgecolor=SURFACE, linewidth=2, height=0.6)
    for yi, r in zip(y, d.itertuples()):
        if np.isnan(r.lp_impact_usd):
            value = "NAV is an estimate"
        elif r.lp_impact_usd < 1:
            value = "nil"
        else:
            value = f"USD {r.impact:,.1f}m"
        n = f"{r.breaks} break{'s' if r.breaks > 1 else ''}"
        ax.annotate(f"{value}  |  {n}  |  {r.owner}", (r.impact, yi), xytext=(5, 0), textcoords="offset points",
                    va="center", fontsize=8.5, color=INK)
    ax.set_yticks(y, [f"{c} ({f})" for c, f in zip(d.category, d.fund_id)])
    ax.set_xlim(0, d.impact.max() * 1.9)
    ax.set_xlabel("Largest effect on the LP's reported figures in one quarter (USD m)")
    _grid(ax, "x")
    _save(fig, path, "Reconciliation findings by root cause",
          "Label: LP impact | breaks across eight quarters | suggested owner. Every break has an explanation.")
