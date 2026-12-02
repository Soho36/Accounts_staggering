"""Ratio routing versus staggering: the same routed books and the same trades, two ways of
choosing the account. A book uses one mode, never both.

Staggering        each signal goes to the free seat with the most headroom.
Ratio routing T   each signal goes to the free seat with the LEAST headroom that is still at
                  least T x the signal's stop risk (candle range x $2), so bigger accounts stay
                  free for bigger trades; when no free seat has that much, to the seat with the
                  most headroom. Every signal is still taken, so both modes trade the same
                  contracts; only the account that carries each one differs.

Account model and simplified payouts are compare.py's: $1,500 trailing drawdown on the
unrealised peak, floor frozen at start + $100, $200 an account, MAE first, PropFirm's 30%
negative P&L limit (--no-mae-limit reproduces the 2026-12-01 results, which ignored it).

Parts
  1. 2026, simulated tapes: compare.py's three starts and three books, replaced at once or
     not, payouts on or off.
  2. 2020 - 2026-07, MT5 hourly exports: a fresh book on the first of every month, held for
     12 months (67 windows).
  3. Risk per account, from every routing decision: the share of its account's headroom each
     trade risked, and how often a signal went to a smaller account while a bigger account
     was holding a smaller trade (the inversion ratio routing is meant to prevent).
  4. Activity: seat-days whose trailing 30 days hold fewer than two days of +$50.

Writes results/ratio_routing/{year_2026,rolling_12m,rolling_12m_summary}.csv, and with
--charts-only the 2026 equity charts to results/ratio_routing/charts/.
Usage (Accounts_staggering venv):
    python ratio_routing.py
    python ratio_routing.py --ratios 10 --skip-rolling
    python ratio_routing.py --charts-only
"""
import argparse
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "addiotional_helpers"))
import compare as c  # noqa: E402
import signal_router as sr  # noqa: E402

OUT = ROOT / "results" / "ratio_routing"
BOOKS = ("one RTL book of 6", "RTL 3 + GG 3", "RTL 3 + GG 3, + 1 seat a month")
HIST_END = pd.Timestamp("2026-07-13")     # the MT5 hourly exports end here

_settle = c.settle


def settle(a, r, payouts):
    """compare.settle plus a record of every closed trade, for the activity check."""
    _settle(a, r, payouts)
    a.setdefault("log", []).append((r.Exit_time, r.net))


c.settle = settle


def mode_label(ratio):
    return "staggering" if ratio is None else f"ratio {ratio:g}x"


def run_book(tape, book, start, end, replace, payouts, ratio):
    """One routed book, as compare.books builds it. Returns accounts, missed, offered and one
    trace per strategy book (signals are never routed across RTL and GG)."""
    traces = {"RR": [], "GG": []}
    if book == BOOKS[0]:
        a, m, n = c.routed(tape["RR"], "RR", 6, start, end, replace, payouts, ratio=ratio, trace=traces["RR"])
        return a, m, n, traces
    months = list(pd.date_range(start + pd.DateOffset(months=1), end, freq=pd.DateOffset(months=1),
                                inclusive="left"))
    grow = book == BOOKS[2]
    a1, m1, n1 = c.routed(tape["RR"], "RR", 3, start, end, replace, payouts, months[0::2] if grow else (),
                          3 if grow else None, ratio=ratio, trace=traces["RR"])
    a2, m2, n2 = c.routed(tape["GG"], "GG", 3, start, end, replace, payouts, months[1::2] if grow else (),
                          3 if grow else None, ratio=ratio, trace=traces["GG"])
    return a1 + a2, m1 + m2, n1 + n2, traces


def risk_profile(traces):
    """Risk per account from the routing decisions of one run."""
    fracs, inverted, signals = [], 0, 0
    for trace in traces.values():
        for _, risk, rooms, busy in trace:
            if not rooms:
                continue
            signals += 1
            fracs += [risk / h for h in rooms]
            h = min(rooms)
            inverted += any(r < risk and hb > h for r, hb in busy)
    f = np.asarray(fracs)
    if not len(f):
        return {}
    return dict(signals=signals, risk_pct_median=100 * np.median(f), risk_pct_p90=100 * np.quantile(f, 0.9),
                risk_pct_p99=100 * np.quantile(f, 0.99), risk_pct_max=100 * f.max(),
                over_10pct=(f > 0.10).mean(), over_20pct=(f > 0.20).mean(), over_33pct=(f > 1 / 3).mean(),
                inverted=inverted / signals)


def activity(accounts, end):
    """Seat-days checked and failed: fewer than two +$50 days in the trailing 30 days.
    A seat is checked from its 30th day until it is blown or the period ends."""
    checked = failed = 0
    for a in accounts:
        last = (a["end"] if not a["alive"] else end) - pd.Timedelta(seconds=1)
        days = pd.date_range(a["born"].normalize(), last.normalize())
        if len(days) < 30:
            continue
        log = a.get("log", [])
        daily = (pd.Series([n for _, n in log], index=pd.DatetimeIndex([t.normalize() for t, _ in log]),
                           dtype=float).groupby(level=0).sum().reindex(days, fill_value=0.0))
        count = daily.round(2).ge(50).rolling(30, min_periods=30).sum().dropna()
        checked += len(count)
        failed += int((count < 2).sum())
    return checked, failed


def tally(accounts, missed, offered, end):
    live = [a for a in accounts if a["alive"]]
    paid = sum(a["paid"] for a in accounts)
    fees = c.RULE.cost * len(accounts)
    equity = sum(a["eq"] for a in live)
    return dict(bought=len(accounts), blown=len(accounts) - len(live), live=len(live),
                trades=sum(a["assigned"] for a in accounts), offered=offered, missed=missed,
                payouts=paid, fees=fees, cash=paid - fees, equity_live=equity,
                cash_plus_equity=paid - fees + equity, requestable=sum(map(c.requestable, live)),
                payouts_taken=sum(a["npay"] for a in accounts))


def evaluate(tape, start, end, replace, payouts, ratios, extra):
    rows = []
    for book in BOOKS:
        for ratio in (None, *ratios):
            accounts, missed, offered, traces = run_book(tape, book, start, end, replace, payouts, ratio)
            row = dict(**extra, book=book, mode=mode_label(ratio), ratio=ratio, replaced=replace,
                       payouts_on=payouts, **tally(accounts, missed, offered, end), **risk_profile(traces))
            if replace and payouts:
                row["activity_checked"], row["activity_failed"] = activity(accounts, end)
            rows.append(row)
    return rows


def year_2026(ratios):
    tape = {n: c.load("tape", n) for n in ("RR", "GG")}
    rows = []
    for start in map(pd.Timestamp, ("2026-01-01", "2026-06-01", "2026-06-26")):
        for replace in (True, False):
            for payouts in (True, False):
                rows += evaluate(tape, start, c.LAST, replace, payouts, ratios, dict(start=start.date()))
    return pd.DataFrame(rows)


def rolling(ratios, months=12):
    tape = {n: sr.load_offers(ROOT / "1_sweeps" / n, ROOT / "1_sweeps" / f"{n}_stats") for n in ("RR", "GG")}
    rows = []
    starts = pd.date_range("2020-01-01", HIST_END - pd.DateOffset(months=months), freq="MS")
    t0 = time.time()
    for i, start in enumerate(starts):
        end = start + pd.DateOffset(months=months)
        for replace in (True, False):
            rows += evaluate(tape, start, end, replace, True, ratios, dict(start=start.date()))
        print(f"  window {i + 1}/{len(starts)} {start:%Y-%m} done, {time.time() - t0:,.0f} s", flush=True)
    return pd.DataFrame(rows)


def paired(frame, key="cash_plus_equity"):
    """Per book and mode: distribution over windows, and the difference to staggering in the
    same window."""
    out = []
    for (book, replaced), part in frame.groupby(["book", "replaced"], sort=False):
        base = part[part["mode"] == "staggering"].set_index("start")[key]
        for mode, m in part.groupby("mode", sort=False):
            v = m.set_index("start")[key]
            d = (v - base).dropna()
            out.append(dict(book=book, replaced=replaced, mode=mode, windows=len(v),
                            p10=v.quantile(0.1), median=v.median(), p90=v.quantile(0.9), mean=v.mean(),
                            diff_median=d.median(), diff_mean=d.mean(), ahead=int((d > 0).sum()),
                            behind=int((d < 0).sum()), tied=int((d == 0).sum()),
                            blown_median=m["blown"].median(), payouts_median=m["payouts"].median(),
                            risk_pct_p99_median=m["risk_pct_p99"].median(),
                            over_20pct_mean=m["over_20pct"].mean(), inverted_mean=m["inverted"].mean(),
                            activity_failed_share=(m["activity_failed"].sum() / m["activity_checked"].sum()
                                                   if "activity_checked" in m and m["activity_checked"].sum()
                                                   else np.nan)))
    return pd.DataFrame(out)


def charts(ratios, accounts_for=10.0, start="2026-01-01"):
    """2026 equity charts in plot_equity's style, nothing withdrawn, blown accounts replaced at
    once: per book, every routing mode on one axis; per account for staggering and one ratio."""
    import plot_equity as pe              # from here on every settled account records its curve
    pe.OUT = OUT / "charts"
    tape = {n: c.load("tape", n) for n in ("RR", "GG")}
    start, end = pd.Timestamp(start), c.LAST
    subtitle = (f"{start:%d %b %Y} to {end - pd.Timedelta(days=1):%d %b %Y}  ·  nothing withdrawn  ·  "
                "blown accounts replaced at once")
    for book in BOOKS:
        curves = []
        for ratio in (None, *ratios):
            label = f"{c.mode_name(ratio)}, {book}"
            accounts = run_book(tape, book, start, end, True, False, ratio)[0]
            if ratio in (None, accounts_for):
                print(pe.figure_for(label, accounts, start, end, subtitle)[0])
            curves.append((c.mode_name(ratio), pe.portfolio(accounts, end)))
        print(pe.comparison(curves, start, end, subtitle, f"Profit in live accounts, {book}: routing modes",
                            f"modes_{pe.slug(book)}"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ratios", type=float, nargs="+", default=[5, 10, 20, 40])
    ap.add_argument("--skip-rolling", action="store_true")
    ap.add_argument("--charts-only", action="store_true")
    ap.add_argument("--no-mae-limit", action="store_true",
                    help="ignore PropFirm's 30%% negative P&L limit (the model before 2026-12-02)")
    args = ap.parse_args()
    c.MAE_LIMIT = not args.no_mae_limit
    OUT.mkdir(parents=True, exist_ok=True)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    if args.charts_only:
        charts(args.ratios)
        return

    year = year_2026(args.ratios)
    year.to_csv(OUT / "year_2026.csv", index=False)
    show = ["start", "book", "mode", "bought", "blown", "payouts", "cash", "equity_live", "cash_plus_equity",
            "risk_pct_p99", "over_20pct", "inverted"]
    for (replace, payouts), part in year.groupby(["replaced", "payouts_on"], sort=False):
        print(f"\n2026, blown accounts {'replaced at once' if replace else 'not replaced'}, "
              f"payouts {'on' if payouts else 'off'}")
        print(part[show].round(3).to_string(index=False))
    if args.skip_rolling:
        return

    print("\nRolling 12-month windows on the MT5 hourly exports:")
    roll = rolling(args.ratios)
    roll.to_csv(OUT / "rolling_12m.csv", index=False)
    summary = pd.concat([paired(roll, key).assign(metric=key) for key in ("cash_plus_equity", "cash")])
    summary.to_csv(OUT / "rolling_12m_summary.csv", index=False)
    print(summary.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
