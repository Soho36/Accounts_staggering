"""Ratio routing versus staggering on the every-candle trades of single_vs_staggering.py.

Same trades, quote path, account rule, simplified payouts, budgets and windows as that study;
only the routed books are run, once per routing mode (a book uses one mode, never both):

    staggering        an order goes, when it is submitted, to the free seat with the most headroom
    ratio T           to the free seat with the LEAST headroom that is still >= T x the order's
                      stop risk ((entry - stop) x $2); if no free seat has that much, to the most
                      headroom. Every order is still routed, so both modes trade the same contracts.

Every candle is its own order here and is never re-priced, so the risk the router sees is
the risk the contract carries.

Writes results/ratio_routing/every_candle_{full_period,rolling_12m,rolling_12m_summary}.csv,
and with --blowouts every_candle_blowouts{,_summary}.csv: each blown account, what its fatal
order cost, and whether any account of the book had enough headroom to carry that order.
Usage (MT5_Redgreen_tester venv, which has the minute cache):
    python ratio_routing.py
    python ratio_routing.py --blowouts
"""
import argparse
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import single_vs_staggering as sv  # noqa: E402

OUT = HERE.parents[1] / "results" / "ratio_routing"


def mode_label(ratio):
    return "staggering" if ratio is None else f"ratio {ratio:g}x"


def risk_profile(trace):
    """Share of its seat's headroom each order risked; how often an order went to a smaller seat
    while a bigger seat of the same book held a smaller order or contract ("inverted"); and the
    blowouts on such orders. A seat holds one contract, so every blowout belongs to one order."""
    if not trace:
        return {}
    f = np.array([x[1] / x[2] for x in trace])
    bigger = [max([hb for r, hb in x[3] if r < x[1] and hb > x[2]], default=np.nan) for x in trace]
    inverted = ~np.isnan(bigger)
    died = np.array([x[4] for x in trace])
    # How much smaller the receiving seat was than the biggest seat holding a smaller order.
    shrink = np.array([x[2] for x in trace])[inverted] / np.array(bigger)[inverted]
    return dict(risk_pct_median=100 * np.median(f), risk_pct_p90=100 * np.quantile(f, 0.9),
                risk_pct_p99=100 * np.quantile(f, 0.99), risk_pct_max=100 * f.max(),
                over_10pct=(f > 0.10).mean(), over_20pct=(f > 0.20).mean(), over_33pct=(f > 1 / 3).mean(),
                inverted=inverted.mean(),
                inverted_headroom_share=float(np.median(shrink)) if len(shrink) else np.nan,
                blown_on_order=int(died.sum()),
                blown_on_inverted=int((died & inverted).sum()), blown_risk_over_33pct=int((died & (f > 1 / 3)).sum()))


def headroom_used(L, idx):
    """Headroom one contract can take from an account sitting at its peak: the open profit it
    gives back (the floor trails the unrealised peak) plus its loss, over its quote path. An
    upper bound, so an account with more headroom than this survives the contract for sure.
    Also returns the deepest open loss alone, which is all a non-trailing floor would charge."""
    ep, xp = L["ep"][idx], L["xp"][idx]
    path = 2.0 * (sv.QUOTES[ep:xp + 1] - L["entry"][idx])
    path[-1] = L["net"][idx]
    used = float((np.maximum.accumulate(np.maximum(path, 0.0)) - path).max())
    return used, float(max(0.0, -path.min()))


def blowouts(t, args, books=((3, 3), (5, 8))):
    """Every blown account of the whole-period run (payouts on, replaced at once), with what the
    book held at the moment its fatal order was routed."""
    legs, start = sv.window(t, args.begin, args.end)
    L = sv.arrays(legs)
    rows, alls = [], []
    for kr, kg in books:
        for ratio in (None, *args.ratios):
            trace = []
            sv.routed(L, {"RTL": kr, "GG": kg}, start, args.dd, True, np.inf, ratio, trace)
            label = dict(seats=f"RTL {kr} + GG {kg}", mode=mode_label(ratio))
            best = np.array([max([x[2], *x[6], *(h for _, h in x[3])]) for x in trace])
            alls.append(dict(**label, orders=len(trace), risk_median_all=np.median([x[1] for x in trace]),
                             book_best_median_all=np.median(best)))
            for book, risk, room, busy, died, idx, free in trace:
                if not died:
                    continue
                used, loss = headroom_used(L, idx)
                rows.append(dict(**label, book=book, date=int(sv.DATES[L["sp"][idx] // 4]), risk=risk,
                                 headroom=room, used=used, loss=loss, best_free=max(free, default=0.0),
                                 best_busy=max((h for _, h in busy), default=0.0)))
    blown = pd.DataFrame(rows)
    blown["date"] = pd.to_datetime(blown["date"].astype(str), format="%Y%m%d")
    out = []
    for (seats, mode), b in blown.groupby(["seats", "mode"], sort=False):
        free_could = b.best_free > b.used
        busy_could = ~free_could & (b.best_busy > b.used)
        near = []
        for _, g in b.groupby("book"):
            gaps = np.diff(g.date.sort_values().to_numpy()) / np.timedelta64(1, "D")
            close = np.zeros(len(g), bool)
            close[1:] |= gaps <= 7
            close[:-1] |= gaps <= 7
            near.append(close)
        share = b.risk / b.headroom
        out.append(dict(seats=seats, mode=mode, blowouts=len(b),
                        risk_median=b.risk.median(), headroom_median=b.headroom.median(),
                        used_median=b.used.median(), used_over_risk_median=(b.used / b.risk).median(),
                        risk_share_min=share.min(), risk_share_median=share.median(),
                        loss_alone_fit=int((b.loss < b.headroom).sum()),
                        free_could_carry=int(free_could.sum()), busy_could_carry=int(busy_could.sum()),
                        none_could_carry=int((~free_could & ~busy_could).sum()),
                        book_best_median=np.maximum(b.headroom, np.maximum(b.best_free, b.best_busy)).median(),
                        within_7_days_of_another=float(np.concatenate(near).mean())))
    summary = pd.DataFrame(out).merge(pd.DataFrame(alls), on=["seats", "mode"])
    blown.to_csv(OUT / "every_candle_blowouts.csv", index=False)
    summary.to_csv(OUT / "every_candle_blowouts_summary.csv", index=False)
    print(summary.round(3).T.to_string())


def run_modes(legs, start, dd, payouts, budget, books, ratios, extra):
    """budget: accounts that may be bought, np.inf for unlimited, None for no replacements."""
    L = sv.arrays(legs)
    rows = []
    for kr, kg in books:
        cap = kr + kg if budget is None else budget
        for ratio in (None, *ratios):
            trace = []
            accounts, missed, offered = sv.routed(L, {"RTL": kr, "GG": kg}, start, dd, payouts, cap, ratio, trace)
            s = sv.summary(mode_label(ratio), accounts, missed, offered)
            s.pop("approach")
            rows.append(dict(**extra, book=f"RTL {kr} + GG {kg}", mode=mode_label(ratio), ratio=ratio,
                             **s, payouts_taken=sum(len(a.payouts) for a in accounts), **risk_profile(trace)))
    return rows


def paired(frame, key, by):
    out = []
    for keys, part in frame.groupby(by, sort=False):
        base = part[part["mode"] == "staggering"].set_index("start")[key]
        for mode, m in part.groupby("mode", sort=False):
            v = m.set_index("start")[key]
            d = (v - base).dropna()
            out.append(dict(zip(by, keys if isinstance(keys, tuple) else (keys,)), mode=mode, metric=key,
                            windows=len(v), p10=v.quantile(0.1), median=v.median(), p90=v.quantile(0.9),
                            mean=v.mean(), diff_median=d.median(), diff_mean=d.mean(),
                            ahead=int((d > 0).sum()), behind=int((d < 0).sum()), tied=int((d == 0).sum()),
                            bought_median=m["bought"].median(), blown_median=m["blown"].median(),
                            payouts_median=m["payouts"].median(), trades_median=m["trades"].median(),
                            risk_pct_p99_median=m["risk_pct_p99"].median(),
                            over_20pct_mean=m["over_20pct"].mean(), inverted_mean=m["inverted"].mean()))
    return pd.DataFrame(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dd", type=float, default=1500.0)
    ap.add_argument("--begin", default="2020-01-01")
    ap.add_argument("--end", default="2026-10-01")
    ap.add_argument("--months", type=int, default=12)
    ap.add_argument("--ratios", type=float, nargs="+", default=[5, 10, 20, 40])
    ap.add_argument("--full-only", action="store_true", help="whole period only, no rolling windows")
    ap.add_argument("--blowouts", action="store_true", help="only the anatomy of every blown account")
    ap.add_argument("--no-mae-limit", action="store_true",
                    help="ignore PropFirm's 30%% negative P&L limit (the model before 2026-12-02)")
    args = ap.parse_args()
    sv.MAE_LIMIT = not args.no_mae_limit
    t, sv.QUOTES, sv.TMIN, sv.DATES = sv.load()
    OUT.mkdir(parents=True, exist_ok=True)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    if args.blowouts:
        blowouts(t, args)
        return
    t0 = time.time()

    # Whole period, one path.
    legs, start = sv.window(t, args.begin, args.end)
    rows = []
    for payouts in (True, False):
        for replace in (True, False):
            rows += run_modes(legs, start, args.dd, payouts, np.inf if replace else None, ((3, 3), (5, 8)),
                              args.ratios, dict(with_payouts=payouts, replaced=replace))
            print(f"  full period payouts={payouts} replaced={replace}: {time.time() - t0:,.0f} s", flush=True)
    full = pd.DataFrame(rows)
    full.to_csv(OUT / "every_candle_full_period.csv", index=False)
    print(full[["with_payouts", "replaced", "book", "mode", "bought", "blown", "trades", "missed", "payouts",
                "cash", "equity_live", "cash_plus_equity", "trading_result", "risk_pct_p99", "over_20pct",
                "inverted", "inverted_headroom_share", "blown_on_inverted",
                "blown_risk_over_33pct"]].round(3).to_string(index=False))
    if args.full_only:
        return

    # Rolling windows: a fresh 3 + 3 book on the first of each month, with a cap on accounts bought.
    rows = []
    starts = pd.date_range(args.begin, pd.Timestamp(args.end) - pd.DateOffset(months=args.months), freq="MS")
    for i, b in enumerate(starts):
        legs, start = sv.window(t, b, b + pd.DateOffset(months=args.months))
        for budget in (6, 12, 24, np.inf):
            rows += run_modes(legs, start, args.dd, True, budget, ((3, 3),), args.ratios,
                              dict(start=b.date(), budget=budget))
        print(f"  window {i + 1}/{len(starts)} {b:%Y-%m}: {time.time() - t0:,.0f} s", flush=True)
    roll = pd.DataFrame(rows)
    roll.to_csv(OUT / f"every_candle_rolling_{args.months}m.csv", index=False)
    summary = pd.concat([paired(roll, key, ["book", "budget"]) for key in ("cash_plus_equity", "cash")])
    summary.to_csv(OUT / f"every_candle_rolling_{args.months}m_summary.csv", index=False)
    print(summary.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
