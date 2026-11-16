"""How often does a seat meet 'two +$50 trades per calendar month'?
Routed max_headroom (R=1, K seats, dead seats replaced at once) versus
copying (every account takes every signal while flat)."""
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd

ROOT = Path(r"I:\PycharmProjects\Accounts_staggering")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "addiotional_helpers"))
import account_farming as af  # noqa: E402
import signal_router as sr  # noqa: E402

RULE = af.Rule(dd=1500.0, frozen_floor=100.0, cost=200.0)
NOHARVEST = af.Harvest(mode="none")
THRESH = 50.0


def months_between(first, last):
    """Full calendar months strictly inside (first, last)."""
    p = pd.Period(first, "M") + 1
    end = pd.Period(last, "M")
    out = []
    while p < end:
        out.append(p)
        p += 1
    return out


def summarize(label, accounts):
    """accounts: list of dict(born, died_or_end, wins{month:n}, trades{month:n})"""
    seat_months = fails = zero = 0
    wins_all = []
    trades_all = []
    for a in accounts:
        for m in months_between(a["born"], a["end"]):
            w = a["wins"].get(m, 0)
            seat_months += 1
            fails += w < 2
            zero += a["trades"].get(m, 0) == 0
            wins_all.append(w)
            trades_all.append(a["trades"].get(m, 0))
    s = pd.Series(wins_all)
    t = pd.Series(trades_all)
    print(f"{label:34} seat-months {seat_months:5}  <2 winners: {fails:4} "
          f"({fails / seat_months:6.1%})  median winners {s.median():4.0f}  "
          f"p10 {s.quantile(.1):3.0f}  median trades {t.median():4.0f}  "
          f"p10 trades {t.quantile(.1):4.0f}")


def routed(offers, k, policy="max_headroom"):
    tape = offers.sort_values(["Entry_time", "Exit_time", "offer_id"]).itertuples(index=False)
    start = offers["Entry_time"].min()
    end = offers["Exit_time"].max()
    seats = []
    done = []

    def fresh(t):
        a = af.new_account(0, RULE)
        a.update(born=t, busy_until=None, row=None, assigned=0, sid=len(done) + len(seats),
                 wins=defaultdict(int), trades=defaultdict(int))
        return a

    seats = [fresh(start) for _ in range(k)]
    for i, s in enumerate(seats):
        s["sid"] = i
    nxt = k
    missed = total = 0
    for row in tape:
        # settle exits at or before this entry
        for s in sorted([x for x in seats if x["row"] is not None and x["busy_until"] <= row.Entry_time],
                        key=lambda x: x["busy_until"]):
            r = s["row"]
            af.step(s, r.net, r.MAE, r.MFE, NOHARVEST, RULE)
            m = pd.Period(r.Exit_time, "M")
            s["trades"][m] += 1
            if s["alive"] and r.net >= THRESH:
                s["wins"][m] += 1
            s["row"] = None
            if not s["alive"]:
                s["end"] = r.Exit_time
                done.append(s)
                seats.remove(s)
                n = fresh(r.Exit_time)
                n["sid"] = nxt
                nxt += 1
                seats.append(n)
        total += 1
        free = [s for s in seats if s["row"] is None]
        if not free:
            missed += 1
            continue
        if policy == "max_headroom":
            free.sort(key=lambda s: (-(s["eq"] - s["floor"]), s["assigned"], s["sid"]))
        else:
            free.sort(key=lambda s: (s["assigned"], s["sid"]))
        c = free[0]
        c["row"] = row
        c["busy_until"] = row.Exit_time
        c["assigned"] += 1
    for s in seats:
        s["end"] = end
        done.append(s)
    return done, missed / total, nxt


def copying(offers):
    """One immortal-slot account that takes every signal while flat; dead -> fresh."""
    tape = offers.sort_values(["Entry_time", "Exit_time", "offer_id"]).itertuples(index=False)
    start = offers["Entry_time"].min()
    end = offers["Exit_time"].max()
    done = []

    def fresh(t):
        a = af.new_account(0, RULE)
        a.update(born=t, wins=defaultdict(int), trades=defaultdict(int))
        return a

    acc = fresh(start)
    busy_until = start
    for row in tape:
        if row.Entry_time < busy_until:
            continue
        busy_until = row.Exit_time
        af.step(acc, row.net, row.MAE, row.MFE, NOHARVEST, RULE)
        m = pd.Period(row.Exit_time, "M")
        acc["trades"][m] += 1
        if acc["alive"] and row.net >= THRESH:
            acc["wins"][m] += 1
        if not acc["alive"]:
            acc["end"] = row.Exit_time
            done.append(acc)
            acc = fresh(row.Exit_time)
    acc["end"] = end
    done.append(acc)
    return done


for name in ("RR", "GG"):
    offers = sr.load_offers(ROOT / "1_sweeps" / name, ROOT / "1_sweeps" / f"{name}_stats")
    share = (offers["net"] >= THRESH).mean()
    print(f"\n=== {name}: {len(offers):,} signals, {offers['Entry_time'].min():%Y-%m} to "
          f"{offers['Exit_time'].max():%Y-%m}; winners >= $50 net: {share:.1%} of signals; "
          f"winners of any size: {(offers['net'] > 0).mean():.1%}")
    for sub, frame in (("all years", offers), ("2023+", offers[offers["Entry_time"] >= "2023-01-01"])):
        print(f"-- {sub}")
        accs = copying(frame)
        summarize("copying (1 position/account)", accs)
        for k in (3, 5):
            accs, miss, bought = routed(frame, k)
            summarize(f"routed max_headroom K={k}", accs)
            accs, miss, bought = routed(frame, k, "least_trades")
            summarize(f"routed least_trades  K={k}", accs)
