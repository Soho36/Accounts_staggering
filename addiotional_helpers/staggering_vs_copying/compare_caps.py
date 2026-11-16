"""Risk caps: staggering vs copying, June-Nov 2026, and a 2020-2026 check per cap.
Same account model and simplified payout rule as compare2.py."""
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(r"I:\PycharmProjects\Accounts_staggering")
sys.path.insert(0, str(ROOT))
import account_farming as af  # noqa: E402

HERE = ROOT / "results" / "staggering_vs_copying"
RULE = af.Rule(dd=1500.0, frozen_floor=100.0, cost=200.0)
NOH = af.Harvest(mode="none")
SAFETY = RULE.safety_net
COST = 1.05
END = pd.Timestamp("2026-11-14")
CAPS = ["none", "600", "400", "300", "200", "150"]
PAYOUTS = True


def load(kind, name, cap):
    f = pd.read_csv(HERE / f"{kind}_{name}_{cap}.csv", parse_dates=["Entry_time", "Exit_time"])
    f["net"] = f["PNL"] - COST
    return f.sort_values(["Entry_time", "Exit_time"]).reset_index(drop=True)


def fresh(t, label):
    a = af.new_account(0, RULE)
    a.update(born=t, label=label, end=None, row=None, assigned=0, days=set(), paid=0.0, npay=0)
    return a


def settle(a, r):
    af.step(a, r.net, r.MAE, r.MFE, NOH, RULE)
    if not a["alive"]:
        a["end"] = r.Exit_time
        return
    a["days"].add(r.Exit_time.normalize())
    if PAYOUTS and a["eq"] >= SAFETY and len(a["days"]) >= 8:
        w = 500.0 * int((a["eq"] - (SAFETY - 500.0)) // 500.0)
        if w >= 500.0:
            a["eq"] -= w
            a["paid"] += w
            a["npay"] += 1
            a["days"] = set()


def routed(tape, name, k, start):
    tape = tape[tape.Entry_time >= start]
    seats = [fresh(start, name) for _ in range(k)]
    for i, s in enumerate(seats):
        s["sid"] = i
    nxt, done = k, []

    def close_due(t):
        nonlocal nxt
        for s in sorted([x for x in seats if x["row"] is not None and x["row"].Exit_time <= t],
                        key=lambda x: x["row"].Exit_time):
            r, s["row"] = s["row"], None
            settle(s, r)
            if not s["alive"]:
                seats.remove(s)
                done.append(s)
                n = fresh(r.Exit_time, name)
                n["sid"] = nxt
                nxt += 1
                seats.append(n)

    for row in tape.itertuples(index=False):
        close_due(row.Entry_time)
        free = [s for s in seats if s["row"] is None]
        if not free:
            continue
        free.sort(key=lambda s: (-(s["eq"] - s["floor"]), s["assigned"], s["sid"]))
        free[0]["row"] = row
        free[0]["assigned"] += 1
    close_due(END)
    return done + seats


def chain(stream, t0, name, replace=True):
    """One account slot copying every trade from t0; a blown account is replaced at once."""
    out, a = [], fresh(t0, name)
    for r in stream[stream.Entry_time >= t0].itertuples(index=False):
        settle(a, r)
        if not a["alive"]:
            out.append(a)
            if not replace:
                return out
            a = fresh(r.Exit_time, name)
    out.append(a)
    return out


def plan(start, mix):
    p = [(start, mix[i % len(mix)]) for i in range(6)]
    t, i = start + pd.DateOffset(months=1), 6
    while t < END:
        p.append((t, mix[i % len(mix)]))
        t += pd.DateOffset(months=1)
        i += 1
    return p


def tally(accounts):
    dead = sum(not a["alive"] for a in accounts)
    paid = sum(a["paid"] for a in accounts)
    fees = RULE.cost * len(accounts)
    return len(accounts), dead, paid, fees, paid - fees


def dd(net):
    eq = net.cumsum()
    return float((eq.cummax() - eq).max()) if len(eq) else 0.0


print("A. June-Nov 2026 per contract (one account, all windows): trades / net / max drawdown / worst trade")
single = {(n, c): load("single", n, c) for n in ("RR", "GG") for c in CAPS}
tape = {(n, c): load("tape", n, c) for n in ("RR", "GG") for c in CAPS}
for c in CAPS:
    line = f"cap {c:>4}"
    for n in ("RR", "GG"):
        s = single[(n, c)]
        s = s[s.Entry_time >= "2026-06-01"]
        line += f" | {n} {len(s):4} trades {s.net.sum():>7,.0f} dd {dd(s.net):>6,.0f} worst {s.net.min():>7,.0f}"
    print(line)

for start in (pd.Timestamp("2026-06-01"), pd.Timestamp("2026-06-26")):
    print(f"\nB. Accounts, start {start:%Y-%m-%d} to 2026-11-13, blown replaced at once: bought / blown / payouts / cash")
    for c in CAPS:
        r1 = tally(routed(tape[("RR", c)], "RR", 6, start))
        r2 = tally(routed(tape[("RR", c)], "RR", 3, start) + routed(tape[("GG", c)], "GG", 3, start))
        c1 = tally([a for t0, n in plan(start, ["RR", "GG"]) for a in chain(single[(n, c)], t0, n)])
        c2 = tally([a for t0, n in plan(start, ["RR"]) for a in chain(single[(n, c)], t0, n)])
        f = lambda x: f"{x[0]:3}/{x[1]:3} pay {x[2]:>6,.0f} cash {x[4]:>7,.0f}"
        print(f"cap {c:>4} | book of 6: {f(r1)} | 3+3: {f(r2)} | copy alt: {f(c1)} | copy RTL: {f(c2)}")

print("\nC. 2020-2026 per contract by cap: net and max closed-trade drawdown per era")
eras = {"2020-22": ("2020-01-01", "2023-01-01"), "2023-24": ("2023-01-01", "2025-01-01"),
        "2025": ("2025-01-01", "2026-01-01"), "2026": ("2026-01-01", "2026-11-14")}
for n in ("RR", "GG"):
    for c in CAPS:
        s = single[(n, c)]
        line = f"{n} cap {c:>4}"
        for e, (a, b) in eras.items():
            m = s[(s.Entry_time >= a) & (s.Entry_time < b)]
            line += f" | {e}: {m.net.sum():>7,.0f} dd {dd(m.net):>5,.0f}"
        line += f" | all: {s[s.Entry_time >= '2020-01-01'].net.sum():>7,.0f}"
        print(line)

print("\nD. One copying account slot from each era start, blown replaced at once: accounts used / payouts / cash")
for n in ("RR", "GG"):
    for c in CAPS:
        s = single[(n, c)]
        line = f"{n} cap {c:>4}"
        for e, (a, b) in eras.items():
            m = s[(s.Entry_time >= a) & (s.Entry_time < b)]
            t = tally(chain(m, pd.Timestamp(a), n))
            line += f" | {e}: {t[0]:3} acc pay {t[2]:>6,.0f} cash {t[4]:>7,.0f}"
        print(line)

print("\nE. Fresh copying account started each month (no payouts): share reaching +$1,600 before blowing")
PAYOUTS = False
for n in ("RR", "GG"):
    for c in CAPS:
        s = single[(n, c)]
        line = f"{n} cap {c:>4}"
        for e, (a, b) in eras.items():
            ok = dead = open_ = 0
            for t0 in pd.date_range(a, b, freq="MS", inclusive="left"):
                acc = fresh(t0, n)
                res = "open"
                for r in s[s.Entry_time >= t0].itertuples(index=False):
                    settle(acc, r)
                    if not acc["alive"]:
                        res = "dead"
                        break
                    if acc["frozen"]:
                        res = "ok"
                        break
                ok += res == "ok"
                dead += res == "dead"
                open_ += res == "open"
            line += f" | {e}: {ok:2} reached, {dead:2} blew, {open_} open"
        print(line)
