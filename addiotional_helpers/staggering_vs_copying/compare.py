"""Staggering (routed max_headroom) versus copying with one new account a month.

Reads the simulator tapes written by build_tape.py (results/staggering_vs_copying/).

Accounts: $25,000 start, $1,500 trailing drawdown on the unrealised peak, floor frozen at
start + $100, one MNQ, $1.05 round turn, MAE-first (account_farming.step), $200 each.
Six accounts at the start; a blown account is replaced at once unless --no-replace.
Copying adds one account on the same day of each following month.

Payouts are SIMPLIFIED: allowed when the balance is at or above start + $1,600 and the
account has traded on 8 days since activation or its last payout; the payout takes
everything above start + $1,100 in $500 blocks. The consistency rule, the profitable-day
count and the payout split are not modelled. Use the cash figures to compare rows, not as
forecasts; PA_milky_simplified holds the full rulebook.

Routing modes for the routed books (one is used at a time, never both):
    staggering      each signal goes to the free seat with the most headroom
    ratio T         each signal goes to the free seat with the LEAST headroom that is still
                    at least T x the signal's stop risk (candle range x $2), so bigger accounts
                    stay free for bigger trades; if no free seat has that much, to the seat
                    with the most headroom. Every signal is still taken.

Usage (Accounts_staggering venv):
    python compare.py                              # 2026-01-01, 2026-06-01, 2026-06-26
    python compare.py --start 2026-03-01 --end 2026-10-01 --no-replace
    python compare.py --ratio 10 20                # adds the books under ratio routing
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import account_farming as af  # noqa: E402

DATA = ROOT / "results" / "staggering_vs_copying"
RULE = af.Rule(dd=1500.0, frozen_floor=100.0, cost=200.0)
NO_HARVEST = af.Harvest(mode="none")
SAFETY = RULE.safety_net          # profit at which the floor is frozen: +$1,600
COST = 1.05
POINT = 2.0                        # dollars per point, one MNQ
LAST = pd.Timestamp("2026-11-14")  # first day after the data


def load(kind, name):
    f = pd.read_csv(DATA / f"{kind}_{name}.csv", parse_dates=["Entry_time", "Exit_time"])
    f["net"] = f["PNL"] - COST
    return f.sort_values(["Entry_time", "Exit_time"]).reset_index(drop=True)


def fresh(t, label):
    a = af.new_account(0, RULE)
    a.update(born=t, label=label, end=None, row=None, assigned=0, days=set(), paid=0.0, npay=0)
    return a


def settle(a, r, payouts):
    af.step(a, r.net, r.MAE, r.MFE, NO_HARVEST, RULE)
    if not a["alive"]:
        a["end"] = r.Exit_time
        return
    a["days"].add(r.Exit_time.normalize())
    if payouts and a["eq"] >= SAFETY and len(a["days"]) >= 8:
        w = 500.0 * int((a["eq"] - (SAFETY - 500.0)) // 500.0)
        if w >= 500.0:
            a["eq"] -= w
            a["paid"] += w
            a["npay"] += 1
            a["days"] = set()


def room(s):
    return s["eq"] - s["floor"]


def pick(free, copies, risk, ratio=None):
    """The seats one signal goes to; ties go to the fewest trades, then the lowest id.

    ratio None: staggering, the most headroom first.
    ratio T:    the least headroom that is still >= T x risk; seats below that follow,
                most headroom first, so a signal no seat can carry at T goes to the biggest.
    """
    most = sorted(free, key=lambda s: (-room(s), s["assigned"], s["sid"]))
    if ratio is None:
        return most[:copies]
    need = ratio * risk
    fits = sorted((s for s in free if room(s) >= need), key=lambda s: (room(s), s["assigned"], s["sid"]))
    return (fits + [s for s in most if room(s) < need])[:copies]


def routed(tape, name, k, start, end, replace, payouts, adds=(), seats_per_copy=None, ratio=None,
           trace=None):
    """Each signal goes to the free seats chosen by `pick`: the most headroom (staggering) or,
    with `ratio`, the smallest headroom that carries the signal's risk at that ratio.

    R = 1 copy per signal by default. With seats_per_copy, R = live seats // seats_per_copy
    (at least 1), so a book that grows through `adds` (dates on which one more seat joins)
    carries more copies, the way extra groups of three would.

    trace, if a list, receives one (entry time, risk, headrooms of the chosen seats,
    [(risk, headroom at its entry) of every seat already in a trade]) per signal.
    """
    tape = tape[(tape.Entry_time >= start) & (tape.Exit_time < end)]
    seats = [fresh(start, name) for _ in range(k)]
    for i, s in enumerate(seats):
        s["sid"] = i
    nxt, done, missed = k, [], 0
    pending = sorted(adds)

    def close_due(t):
        nonlocal nxt
        for s in sorted([x for x in seats if x["row"] is not None and x["row"].Exit_time <= t],
                        key=lambda x: x["row"].Exit_time):
            r, s["row"] = s["row"], None
            settle(s, r, payouts)
            if not s["alive"]:
                seats.remove(s)
                done.append(s)
                if replace:
                    n = fresh(r.Exit_time, name)
                    n["sid"] = nxt
                    nxt += 1
                    seats.append(n)

    requested = 0
    for row in tape.itertuples(index=False):
        while pending and pending[0] <= row.Entry_time:
            n = fresh(pending.pop(0), name)
            n["sid"] = nxt
            nxt += 1
            seats.append(n)
        close_due(row.Entry_time)
        copies = 1 if seats_per_copy is None else max(1, len(seats) // seats_per_copy)
        requested += copies
        free = [s for s in seats if s["row"] is None]
        risk = row.Candle_range * POINT
        chosen = pick(free, copies, risk, ratio)
        if trace is not None:
            trace.append((row.Entry_time, risk, [room(s) for s in chosen],
                          [(s["risk"], s["room_in"]) for s in seats if s["row"] is not None]))
        for s in chosen:
            s["row"], s["risk"], s["room_in"] = row, risk, room(s)
            s["assigned"] += 1
        missed += copies - min(copies, len(free))
    close_due(end)
    return done + seats, missed, requested


def chain(stream, t0, name, end, replace, payouts):
    """One account slot that takes every trade of the single-account stream from t0."""
    out, a = [], fresh(t0, name)
    for r in stream[(stream.Entry_time >= t0) & (stream.Exit_time < end)].itertuples(index=False):
        settle(a, r, payouts)
        if not a["alive"]:
            out.append(a)
            if not replace:
                return out
            a = fresh(r.Exit_time, name)
    out.append(a)
    return out


def monthly_plan(start, end, mix):
    plan = [(start, mix[i % len(mix)]) for i in range(6)]
    t, i = start + pd.DateOffset(months=1), 6
    while t < end:
        plan.append((t, mix[i % len(mix)]))
        t += pd.DateOffset(months=1)
        i += 1
    return plan


def requestable(a):
    """What the simplified payout rule would let a live account ask for right now."""
    if not a["alive"] or a["eq"] < SAFETY:
        return 0.0
    return 500.0 * int((a["eq"] - (SAFETY - 500.0)) // 500.0)


def row(label, accounts, extra=""):
    live = [a for a in accounts if a["alive"]]
    paid = sum(a["paid"] for a in accounts)
    fees = RULE.cost * len(accounts)
    equity = sum(a["eq"] for a in live)
    print(f"{label:53} bought {len(accounts):3}  blown {len(accounts) - len(live):3}  live {len(live):2}  "
          f"payouts {paid:>7,.0f}  fees {fees:>7,.0f}  cash {paid - fees:>8,.0f}  "
          f"equity in live {equity:>8,.0f}  requestable {sum(map(requestable, live)):>7,.0f}  {extra}")
    return equity


def mode_name(ratio=None):
    return "Staggering" if ratio is None else f"Ratio routing {ratio:g}x"


def books(tape, start, end, replace, payouts, ratio=None):
    """Yield (label, accounts, note) for the three routed books under one routing mode."""
    mode = mode_name(ratio)
    months = list(pd.date_range(start + pd.DateOffset(months=1), end, freq=pd.DateOffset(months=1), inclusive="left"))
    a, miss, n = routed(tape["RR"], "RR", 6, start, end, replace, payouts, ratio=ratio)
    yield f"{mode}, one RTL book of 6", a, f"missed {miss}/{n}"
    a1, m1, n1 = routed(tape["RR"], "RR", 3, start, end, replace, payouts, ratio=ratio)
    a2, m2, n2 = routed(tape["GG"], "GG", 3, start, end, replace, payouts, ratio=ratio)
    yield f"{mode}, RTL 3 + GG 3", a1 + a2, f"missed RTL {m1}/{n1}, GG {m2}/{n2}"
    a1, m1, n1 = routed(tape["RR"], "RR", 3, start, end, replace, payouts, months[0::2], 3, ratio=ratio)
    a2, m2, n2 = routed(tape["GG"], "GG", 3, start, end, replace, payouts, months[1::2], 3, ratio=ratio)
    yield f"{mode}, RTL 3 + GG 3, + 1 seat a month", a1 + a2, f"missed RTL {m1}/{n1}, GG {m2}/{n2}"


def scenarios(tape, single, start, end, replace, payouts, ratios=()):
    """Yield (label, accounts, note) for every approach; `ratios` adds the routed books
    under ratio routing, one set per ratio."""
    for ratio in (None, *ratios):
        yield from books(tape, start, end, replace, payouts, ratio)
    for label, mix in (("Copying, 6 + 1 a month, RTL/GG alternating", ["RR", "GG"]),
                       ("Copying, 6 + 1 a month, all RTL", ["RR"])):
        yield label, [a for t0, name in monthly_plan(start, end, mix)
                      for a in chain(single[name], t0, name, end, replace, payouts)], ""
    yield ("Copying, 6 only, RTL/GG alternating",
           [a for name in ["RR", "GG"] * 3 for a in chain(single[name], start, name, end, replace, payouts)], "")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", nargs="+", default=["2026-01-01", "2026-06-01", "2026-06-26"])
    ap.add_argument("--end", default=str(LAST.date()))
    ap.add_argument("--no-replace", action="store_true")
    ap.add_argument("--no-payouts", action="store_true")
    ap.add_argument("--timeline", action="store_true",
                    help="also print equity in live accounts at each month start")
    ap.add_argument("--ratio", type=float, nargs="+", default=[],
                    help="also run the routed books under ratio routing at these headroom/risk ratios")
    args = ap.parse_args()
    end, replace, payouts = pd.Timestamp(args.end), not args.no_replace, not args.no_payouts
    tape = {n: load("tape", n) for n in ("RR", "GG")}
    single = {n: load("single", n) for n in ("RR", "GG")}

    print("Per contract (one account, all windows), net of commission, by month:")
    for n in ("RR", "GG"):
        s = single[n][(single[n].Entry_time >= min(args.start)) & (single[n].Exit_time < end)]
        m = s.groupby(s.Entry_time.dt.to_period("M")).net.sum().round(0)
        eq = s.net.cumsum()
        print(f"  {n}: " + "  ".join(f"{p.strftime('%b')} {v:+,.0f}" for p, v in m.items())
              + f"  | total {s.net.sum():+,.0f}, max drawdown {(eq.cummax() - eq).max():,.0f}")

    for start in map(pd.Timestamp, args.start):
        print(f"\nStart {start:%Y-%m-%d}, end {end:%Y-%m-%d}; blown accounts "
              f"{'replaced at once' if replace else 'not replaced'}; payouts {'on' if payouts else 'off'}")
        for label, accounts, note in scenarios(tape, single, start, end, replace, payouts, args.ratio):
            row(label, accounts, note)
        if args.timeline:
            cuts = list(pd.date_range(start + pd.DateOffset(months=1), end, freq="MS")) + [end]
            cuts = sorted(set(c for c in cuts if c <= end))
            print("\n  Equity in live accounts / accounts bought so far, at each date:")
            table = {}
            for cut in cuts:
                for label, accounts, _ in scenarios(tape, single, start, cut, replace, payouts, args.ratio):
                    live = [a for a in accounts if a["alive"]]
                    table.setdefault(label, []).append(f"{sum(a['eq'] for a in live):>7,.0f}/{len(accounts):<3}")
            print(f"  {'':53}" + "".join(f"{c:%d %b}".rjust(12) for c in cuts))
            for label, cells in table.items():
                print(f"  {label:53}" + "".join(c.rjust(12) for c in cells))


if __name__ == "__main__":
    main()
