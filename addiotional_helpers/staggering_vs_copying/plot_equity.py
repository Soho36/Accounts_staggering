"""Equity curves for the staggering-versus-copying comparison: every account on its own,
and all live accounts together.

Default: start 2026-01-01, nothing withdrawn, blown accounts replaced at once with outside
money. Writes PNG files to results/staggering_vs_copying/charts/.

Usage (Accounts_staggering venv):
    python plot_equity.py
    python plot_equity.py --start 2026-06-01 --payouts --no-replace
"""
import argparse
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

import compare as c  # noqa: E402

OUT = c.DATA / "charts"
SURFACE, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3de"
STRATEGY = {"RR": ("RTL account", "#2a78d6"), "GG": ("GG account", "#eb6834")}
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"]   # fixed order, never cycled
MONEY = FuncFormatter(lambda v, _: f"-${abs(v):,.0f}" if v < 0 else f"${v:,.0f}")

_settle = c.settle


def settle(a, r, payouts):
    """compare.settle plus a record of the account's balance after every trade."""
    if "curve" not in a:
        a["curve"] = [(a["born"], 0.0)]
    _settle(a, r, payouts)
    a["curve"].append((r.Exit_time, a["eq"] if a["alive"] else a["floor"]))


c.settle = settle


def portfolio(accounts, end):
    """Step series: profit above start summed over the accounts alive at each moment,
    and the account fees paid up to that moment."""
    events = []
    for i, a in enumerate(accounts):
        a.setdefault("curve", [(a["born"], 0.0)])
        events.append((a["born"], 0, i, "fee"))
        for t, v in a["curve"]:
            events.append((t, 1, i, v))
        if not a["alive"]:
            events.append((a["end"], 2, i, "dead"))
    events.sort(key=lambda e: (e[0], e[1]))
    value, total, fees, rows = {}, 0.0, 0.0, []
    for t, _, i, v in events:
        if v == "fee":
            fees += c.RULE.cost
        elif v == "dead":
            total -= value.pop(i, 0.0)
        else:
            total += v - value.get(i, 0.0)
            value[i] = v
        rows.append((t, total, fees))
    rows.append((end, total, fees))
    return pd.DataFrame(rows, columns=["t", "equity", "fees"]).drop_duplicates("t", keep="last")


def style(ax):
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(colors=INK2, length=0, labelsize=9)
    ax.yaxis.set_major_formatter(MONEY)
    ax.axhline(0, color=INK2, linewidth=0.8)
    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b"))


def slug(label):
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")


def figure_for(label, accounts, start, end, subtitle):
    pf = portfolio(accounts, end)
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(12, 8.4), sharex=True, facecolor=SURFACE,
                                      gridspec_kw={"height_ratios": [3, 2], "hspace": 0.22})
    for a in accounts:
        t, v = zip(*a["curve"])
        color = STRATEGY[a["label"]][1]
        if a["alive"]:
            top.step(t, v, where="post", color=color, linewidth=1.5, alpha=0.95, zorder=3)
        else:
            top.step(t, v, where="post", color=color, linewidth=0.9, alpha=0.45, zorder=2)
            top.plot([t[-1]], [v[-1]], marker="x", markersize=5, markeredgewidth=1.1, color=color, alpha=0.8,
                     linestyle="none", zorder=2)
    style(top)
    top.set_title("Each account: profit above its $25,000 start", loc="left", fontsize=11, color=INK, pad=8)
    used = [k for k in STRATEGY if any(a["label"] == k for a in accounts)]
    handles = [Line2D([], [], color=STRATEGY[k][1], linewidth=2, label=STRATEGY[k][0]) for k in used]
    handles += [Line2D([], [], color=INK2, linewidth=1.5, label="still live at the end"),
                Line2D([], [], color=INK2, linewidth=0.9, alpha=0.5, marker="x", markersize=5, label="blown")]
    top.legend(handles=handles, loc="lower right", bbox_to_anchor=(1.0, 1.0), frameon=False, fontsize=9,
               labelcolor=INK2, ncol=len(handles), borderaxespad=0.2)

    bottom.step(pf.t, pf.equity, where="post", color=INK, linewidth=2, label="Profit in live accounts", zorder=3)
    bottom.step(pf.t, pf.equity - pf.fees, where="post", color=INK2, linewidth=1.3, linestyle=(0, (4, 2)),
                label="After account fees paid so far", zorder=2)
    style(bottom)
    bottom.set_title("All live accounts together", loc="left", fontsize=11, color=INK, pad=8)
    bottom.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), frameon=False, fontsize=9, labelcolor=INK2,
                  ncol=2, borderaxespad=0.2)
    last = pf.iloc[-1]
    bottom.annotate(f"${last.equity:,.0f}", (last.t, last.equity), xytext=(6, 0), textcoords="offset points",
                    va="center", fontsize=9, color=INK)
    bottom.annotate(f"${last.equity - last.fees:,.0f}", (last.t, last.equity - last.fees), xytext=(6, 0),
                    textcoords="offset points", va="center", fontsize=9, color=INK2)
    bottom.set_xlim(start, end + pd.Timedelta(days=16))
    blown = sum(not a["alive"] for a in accounts)
    fig.suptitle(label, x=0.065, y=0.975, ha="left", fontsize=14, color=INK, fontweight="bold")
    fig.text(0.065, 0.935, f"{subtitle}  ·  {len(accounts)} accounts bought, {blown} blown, "
             f"{len(accounts) - blown} live at the end", ha="left", fontsize=10, color=INK2)
    fig.subplots_adjust(left=0.065, right=0.95, top=0.875, bottom=0.05)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"equity_{start:%Y%m%d}_{slug(label)}.png"
    fig.savefig(path, dpi=130, facecolor=SURFACE)
    plt.close(fig)
    return path, pf


def comparison(curves, start, end, subtitle, title="Profit in live accounts, by approach", name="all_approaches"):
    assert len(curves) <= len(SERIES), "one fixed colour per series; never cycle"
    fig, ax = plt.subplots(figsize=(12, 6.6), facecolor=SURFACE)
    ends = []
    for (label, pf), color in zip(curves, SERIES):
        ax.step(pf.t, pf.equity, where="post", color=color, linewidth=2, label=label)
        ends.append([pf.equity.iloc[-1], label, color])
    style(ax)
    ax.legend(loc="upper left", frameon=False, fontsize=9.5, labelcolor=INK2)
    lo, hi = ax.get_ylim()
    gap = (hi - lo) * 0.035                      # keep the end labels from overlapping
    ends.sort()
    y = -np.inf
    for value, label, color in ends:
        y = max(value, y + gap)
        ax.annotate(f"${value:,.0f}", (end, value), xytext=(end + pd.Timedelta(days=3), y),
                    va="center", fontsize=9, color=INK,
                    arrowprops=dict(arrowstyle="-", color=color, linewidth=1.2, shrinkA=0, shrinkB=0))
    ax.set_xlim(start, end + pd.Timedelta(days=22))
    fig.suptitle(title, x=0.065, y=0.97, ha="left", fontsize=14, color=INK, fontweight="bold")
    fig.text(0.065, 0.92, subtitle + "  ·  account fees not deducted", ha="left", fontsize=10, color=INK2)
    fig.subplots_adjust(left=0.065, right=0.95, top=0.86, bottom=0.06)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"equity_{start:%Y%m%d}_{name}.png"
    fig.savefig(path, dpi=130, facecolor=SURFACE)
    plt.close(fig)
    return path


def control(tape, single, start, end):
    """The strategy on its own: cumulative net profit of one MNQ, with no account, no
    drawdown limit and no withdrawals. Solid: one position at a time, all windows (what a
    copying account trades). Dashed: one copy of every signal, overlaps included (what a
    routed book at R = 1 trades)."""
    fig, ax = plt.subplots(figsize=(12, 6.6), facecolor=SURFACE)
    ends, summary = [], []
    for name, (_, color) in STRATEGY.items():
        short = "RTL" if name == "RR" else "GG"
        for frames, dash, width, what in ((single, "-", 2.0, "one position at a time"),
                                          (tape, (0, (4, 2)), 1.4, "one copy of every signal")):
            s = frames[name]
            s = s[(s.Entry_time >= start) & (s.Exit_time < end)].sort_values("Exit_time")
            eq = s.net.cumsum()
            t = [start] + list(s.Exit_time) + [end]
            v = [0.0] + list(eq) + [float(eq.iloc[-1])]
            ax.step(t, v, where="post", color=color, linewidth=width, linestyle=dash, label=f"{short}, {what}")
            ends.append([v[-1], color])
            dd = float((eq.cummax().clip(lower=0) - eq).max())
            summary.append(f"{short}, {what}: {len(s):,} trades, net {v[-1]:+,.0f}, max drawdown {dd:,.0f}, "
                           f"low {eq.min():+,.0f}, high {eq.max():+,.0f}")
    style(ax)
    ax.legend(loc="upper left", frameon=False, fontsize=9.5, labelcolor=INK2)
    lo, hi = ax.get_ylim()
    gap, y = (hi - lo) * 0.04, -np.inf
    for value, color in sorted(ends):
        y = max(value, y + gap)
        ax.annotate(f"-${abs(value):,.0f}" if value < 0 else f"${value:,.0f}", (end, value),
                    xytext=(end + pd.Timedelta(days=3), y), va="center", fontsize=9, color=INK,
                    arrowprops=dict(arrowstyle="-", color=color, linewidth=1.2, shrinkA=0, shrinkB=0))
    ax.set_xlim(start, end + pd.Timedelta(days=22))
    fig.suptitle("Control: the strategy on one contract", x=0.065, y=0.97, ha="left", fontsize=14, color=INK,
                 fontweight="bold")
    fig.text(0.065, 0.92, f"{start:%d %b %Y} to {end - pd.Timedelta(days=1):%d %b %Y}  ·  cumulative profit of one MNQ "
             "after $1.05 commission  ·  no account limits, no blowouts, no withdrawals",
             ha="left", fontsize=10, color=INK2)
    fig.subplots_adjust(left=0.065, right=0.95, top=0.86, bottom=0.06)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"equity_{start:%Y%m%d}_control_one_contract.png"
    fig.savefig(path, dpi=130, facecolor=SURFACE)
    plt.close(fig)
    return path, summary


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", default="2026-01-01")
    ap.add_argument("--end", default=str(c.LAST.date()))
    ap.add_argument("--payouts", action="store_true", help="take payouts (default: nothing withdrawn)")
    ap.add_argument("--no-replace", action="store_true")
    args = ap.parse_args()
    start, end = pd.Timestamp(args.start), pd.Timestamp(args.end)
    tape = {n: c.load("tape", n) for n in ("RR", "GG")}
    single = {n: c.load("single", n) for n in ("RR", "GG")}
    subtitle = (f"{start:%d %b %Y} to {end - pd.Timedelta(days=1):%d %b %Y}  ·  "
                f"{'payouts taken' if args.payouts else 'nothing withdrawn'}  ·  "
                f"blown accounts {'not replaced' if args.no_replace else 'replaced at once'}")
    curves = []
    for label, accounts, _ in c.scenarios(tape, single, start, end, not args.no_replace, args.payouts):
        path, pf = figure_for(label, accounts, start, end, subtitle)
        curves.append((label, pf))
        live = sorted((round(a["eq"]) for a in accounts if a["alive"]), reverse=True)
        after = pf[pf.t >= pf.t[pf.equity.idxmax()]]
        print(f"{label}: peak {pf.equity.max():,.0f} on {pf.t[pf.equity.idxmax()]:%d %b}, "
              f"low after it {after.equity.min():,.0f} on {after.t[after.equity.idxmin()]:%d %b}, "
              f"end {pf.equity.iloc[-1]:,.0f}; live balances {live}")
        print("   ", path)
    print(comparison(curves, start, end, subtitle))
    path, summary = control(tape, single, start, end)
    print(path)
    for line in summary:
        print("   ", line)


if __name__ == "__main__":
    main()
