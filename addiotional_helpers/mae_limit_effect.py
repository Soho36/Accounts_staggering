"""PropFirm's 30% negative P&L limit in the routing studies: every study design run on the same
data with the limit (the model from 2026-12-02) and without it (the model before).

The limit: open loss <= 30% of start-of-day profit, or 30% of the trailing drawdown while
that profit is below the Safety Net (account_farming.mae_limit). A routed book offers a
signal only to free seats whose limit covers its stop risk (candle range x $2); a copying
account skips the trade.

Parts (default: all)
  tapes    compare.py on the 2026 simulated tapes: its three routed books and three
           copying approaches, starts 2026-01-01, 2026-06-01, 2026-06-26
  hourly   ratio_routing.py's rolling design, staggering only: a fresh routed book on the
           first of each month for 12 months on the MT5 hourly exports (67 windows), and
           compare.py's copying approaches on the simulator's single-account stream
  router   signal_router.py at R = 1, max_headroom, K = 3 to 8: train, 2023+ holdout and
           the two-year episodes that end by 2023 ($2,500 drawdown, ratchet withdrawals)
  candle   single_vs_staggering.py, every candle: whole period and 12-month windows
  check    how far skipping a trade in the single-account stream is from the EA-level
           risk cap that build_caps.py re-simulated (caps of $400 and $600)

Writes results/mae_limit/*.csv. Usage (Accounts_staggering venv):
    python mae_limit_effect.py
    python mae_limit_effect.py --parts tapes router
"""
import argparse
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for path in (ROOT, HERE, HERE / "staggering_vs_copying", HERE / "single_vs_staggering"):
    sys.path.insert(0, str(path))
import account_farming as af  # noqa: E402
import compare as c  # noqa: E402
import signal_router as sr  # noqa: E402

OUT = ROOT / "results" / "mae_limit"
HIST_END = pd.Timestamp("2026-07-13")       # the MT5 hourly exports end here
GATES = (False, True)


def label(gate):
    return "with 30% limit" if gate else "without"


# ------------------------------------------------------- compare.py model ----
def money(accounts):
    live = [a for a in accounts if a["alive"]]
    paid = sum(a["paid"] for a in accounts)
    fees = c.RULE.cost * len(accounts)
    equity = sum(a["eq"] for a in live)
    return dict(bought=len(accounts), blown=len(accounts) - len(live), payouts=paid, fees=fees,
                cash=paid - fees, equity_live=equity, cash_plus_equity=paid - fees + equity,
                breaches=sum(a["breaches"] for a in accounts))


def routed_books(tape, start, end, replace, payouts):
    """compare.books' three books under staggering: (book, accounts, missed, offered, refused)."""
    months = list(pd.date_range(start + pd.DateOffset(months=1), end, freq=pd.DateOffset(months=1),
                                inclusive="left"))

    def book(name, k, *grow):
        refused = []
        accounts, missed, offered = c.routed(tape[name], name, k, start, end, replace, payouts, *grow,
                                             refused=refused)
        return [accounts, missed, offered, len(refused)]

    yield ("routed, one RTL book of 6", *book("RR", 6))
    yield ("routed, RTL 3 + GG 3", *[x + y for x, y in zip(book("RR", 3), book("GG", 3))])
    yield ("routed, RTL 3 + GG 3, + 1 seat a month",
           *[x + y for x, y in zip(book("RR", 3, months[0::2], 3), book("GG", 3, months[1::2], 3))])


def copying(single, start, end, replace, payouts):
    """compare.scenarios' copying approaches: (approach, accounts)."""
    for name, mix in (("copying, 6 + 1 a month, RTL/GG alternating", ["RR", "GG"]),
                      ("copying, 6 + 1 a month, all RTL", ["RR"])):
        yield name, [a for t0, s in c.monthly_plan(start, end, mix)
                     for a in c.chain(single[s], t0, s, end, replace, payouts)]
    yield ("copying, 6 only, RTL/GG alternating",
           [a for s in ["RR", "GG"] * 3 for a in c.chain(single[s], start, s, end, replace, payouts)])


def evaluate(tape, single, start, end, replace, payouts, extra):
    rows = []
    for gate in GATES:
        c.MAE_LIMIT = gate
        if tape is not None:
            for approach, accounts, missed, offered, refused in routed_books(tape, start, end, replace, payouts):
                rows.append(dict(**extra, approach=approach, mae_limit=gate, replaced=replace,
                                 offered=offered, missed=missed, skipped=refused, **money(accounts)))
        if single is not None:
            for approach, accounts in copying(single, start, end, replace, payouts):
                rows.append(dict(**extra, approach=approach, mae_limit=gate, replaced=replace,
                                 skipped=sum(a["skipped"] for a in accounts), **money(accounts)))
    c.MAE_LIMIT = True
    return rows


def paired(frame, keys, value="cash_plus_equity", by="start"):
    """Per group: the value without and with the limit, and the paired difference."""
    out = []
    for group, part in frame.groupby(keys, sort=False):
        wide = part.pivot_table(index=by, columns="mae_limit", values=value, aggfunc="first")
        d = (wide[True] - wide[False]).dropna()
        on, off = part[part.mae_limit], part[~part.mae_limit]
        out.append(dict(zip(keys, group if isinstance(group, tuple) else (group,)), windows=len(wide),
                        median_without=wide[False].median(), median_with=wide[True].median(),
                        p10_with=wide[True].quantile(0.1), p90_with=wide[True].quantile(0.9),
                        diff_mean=d.mean(), diff_median=d.median(), with_ahead=int((d > 0).sum()),
                        with_behind=int((d < 0).sum()),
                        blown_mean_without=off.blown.mean(), blown_mean_with=on.blown.mean(),
                        skipped_mean_with=on.skipped.mean(), breaches_mean_without=off.breaches.mean()))
    return pd.DataFrame(out)


def part_tapes():
    tape = {n: c.load("tape", n) for n in ("RR", "GG")}
    single = {n: c.load("single", n) for n in ("RR", "GG")}
    rows = []
    for start in map(pd.Timestamp, ("2026-01-01", "2026-06-01", "2026-06-26")):
        for replace in (True, False):
            rows += evaluate(tape, single, start, c.LAST, replace, True, dict(start=start.date()))
    frame = pd.DataFrame(rows)
    frame.to_csv(OUT / "tapes_2026.csv", index=False)
    show = ["start", "approach", "mae_limit", "bought", "blown", "payouts", "cash", "equity_live",
            "cash_plus_equity", "missed", "skipped", "breaches"]
    print(frame[frame.replaced][show].to_string(index=False))


def part_hourly():
    tape = {n: sr.load_offers(ROOT / "1_sweeps" / n, ROOT / "1_sweeps" / f"{n}_stats") for n in ("RR", "GG")}
    single = {n: c.load("single", f"{n}_none") for n in ("RR", "GG")}
    rows, t0 = [], time.time()
    starts = pd.date_range("2020-01-01", HIST_END - pd.DateOffset(months=12), freq="MS")
    for i, start in enumerate(starts):
        end = start + pd.DateOffset(months=12)
        for replace in (True, False):
            rows += evaluate(tape, single, start, end, replace, True, dict(start=start.date()))
        print(f"  window {i + 1}/{len(starts)} {start:%Y-%m} done, {time.time() - t0:,.0f} s", flush=True)
    frame = pd.DataFrame(rows)
    frame.to_csv(OUT / "hourly_rolling_12m.csv", index=False)
    summary = paired(frame, ["approach", "replaced"])
    summary.to_csv(OUT / "hourly_rolling_12m_summary.csv", index=False)
    print(summary.round(1).to_string(index=False))


def part_router():
    rows = []
    rule = af.Rule()
    harvest = af.Harvest("ratchet", chunk=200.0, step=400.0)
    for stream in ("RR", "GG"):
        offers = sr.load_offers(ROOT / "1_sweeps" / stream, ROOT / "1_sweeps" / f"{stream}_stats")
        headline, episodes = sr.periods_for_sample(offers, 2.0)
        for period in headline + [p for p in episodes if p.end <= sr.TEST_START]:
            prepared = sr.prepare_route_tape(offers, period)
            for k in (3, 4, 5, 6, 8):
                for gate in GATES:
                    cfg = sr.RouteCfg(k=k, copies=1, policy="max_headroom", mae_limit=gate)
                    rows.append(dict(stream=stream, **sr.simulate_route(offers, period, cfg, harvest, rule,
                                                                         prepared=prepared)))
            print(f"  {stream} {period.label} done", flush=True)
    frame = pd.DataFrame(rows)
    frame.to_csv(OUT / "router_r1.csv", index=False)
    pd.set_option("display.width", 250)
    for kind, part in frame.groupby("evaluation_kind", sort=False):
        table = part.pivot_table(index=["stream", "k"], columns=["evaluation", "mae_limit"],
                                 values=["cashout_wealth", "deaths", "mae_refused_copies", "mae_breaches"],
                                 aggfunc="median" if kind == "overlapping_2y_episode" else "first")
        print(f"\n{kind}\n{table.round(0).to_string()}")


def part_candle():
    import single_vs_staggering as sv
    t, sv.QUOTES, sv.TMIN, sv.DATES = sv.load()
    full, roll = [], []
    legs, start = sv.window(t, "2020-01-01", "2026-10-01")
    for gate in GATES:
        sv.MAE_LIMIT = gate
        for replace in (True, False):
            for name, accounts, m, n in sv.approaches(legs, start, 1500.0, True, np.inf if replace else None):
                full.append(dict(mae_limit=gate, replaced=replace, **sv.summary(name, accounts, m, n)))
    starts = pd.date_range("2020-01-01", pd.Timestamp("2026-10-01") - pd.DateOffset(months=12), freq="MS")
    t0 = time.time()
    for i, b in enumerate(starts):
        legs, start = sv.window(t, b, b + pd.DateOffset(months=12))
        for gate in GATES:
            sv.MAE_LIMIT = gate
            for budget in (6, 12, 24, np.inf):
                for name, accounts, m, n in sv.approaches(legs, start, 1500.0, True, budget, ks=((3, 3),)):
                    roll.append(dict(start=b.date(), budget=budget, mae_limit=gate, **sv.summary(name, accounts, m, n)))
        print(f"  window {i + 1}/{len(starts)} {b:%Y-%m} done, {time.time() - t0:,.0f} s", flush=True)
    sv.MAE_LIMIT = True
    full, roll = pd.DataFrame(full), pd.DataFrame(roll)
    full.to_csv(OUT / "candle_full_period.csv", index=False)
    roll.to_csv(OUT / "candle_rolling_12m.csv", index=False)
    pd.set_option("display.width", 250)
    print(full[["mae_limit", "replaced", "approach", "bought", "blown", "trades", "missed", "mae_skipped",
                "payouts", "cash", "cash_plus_equity", "max_contracts_one_account"]].round(0).to_string(index=False))
    roll = roll.assign(blown=roll.blown, skipped=roll.mae_skipped, breaches=np.nan)
    summary = paired(roll, ["budget", "approach"])
    summary.to_csv(OUT / "candle_rolling_12m_summary.csv", index=False)
    print(summary.round(1).to_string(index=False))
    for budget, part in roll.groupby("budget"):
        wide = part.pivot_table(index="start", columns=["mae_limit", "approach"], values="cash_plus_equity")
        for gate in GATES:
            ahead = (wide[(gate, sv.ONE)] > wide[(gate, sv.BOOK)]).sum()
            print(f"budget {budget}: {label(gate)}, one account ahead of routed 3 + 3 in {ahead} of {len(wide)} windows")


def part_check():
    """Copying under a fixed cap two ways: the uncapped stream with the capped trades removed
    (how the study skips) and build_caps.py's re-simulation, where the EA itself rejects the
    signal and stays free for the next one."""
    rows = []
    starts = pd.date_range("2020-01-01", c.LAST - pd.DateOffset(months=12), freq="MS")
    for cap in (400, 600):
        none = {n: c.load("single", f"{n}_none") for n in ("RR", "GG")}
        skipped = {n: s[s.Candle_range * c.POINT <= cap] for n, s in none.items()}
        exact = {n: c.load("single", f"{n}_{cap}") for n in ("RR", "GG")}
        for n in ("RR", "GG"):
            print(f"cap ${cap} {n}: trades {len(skipped[n]):,} skipped-stream vs {len(exact[n]):,} re-simulated; "
                  f"net ${skipped[n].net.sum():,.0f} vs ${exact[n].net.sum():,.0f}")
        c.MAE_LIMIT = False
        for start in starts:
            end = start + pd.DateOffset(months=12)
            for how, single in (("skipped", skipped), ("re-simulated", exact)):
                for approach, accounts in copying(single, start, end, True, True):
                    rows.append(dict(cap=cap, how=how, start=start.date(), approach=approach, **money(accounts)))
    c.MAE_LIMIT = True
    frame = pd.DataFrame(rows)
    frame.to_csv(OUT / "check_copying_skip.csv", index=False)
    wide = frame.pivot_table(index=["cap", "approach", "start"], columns="how", values="cash_plus_equity")
    d = wide["skipped"] - wide["re-simulated"]
    print(pd.DataFrame(dict(median_skipped=wide["skipped"].groupby(level=[0, 1]).median(),
                            median_resimulated=wide["re-simulated"].groupby(level=[0, 1]).median(),
                            diff_mean=d.groupby(level=[0, 1]).mean(),
                            diff_median=d.groupby(level=[0, 1]).median())).round(0).to_string())


PARTS = {"tapes": part_tapes, "hourly": part_hourly, "router": part_router, "candle": part_candle,
         "check": part_check}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--parts", nargs="+", choices=list(PARTS), default=list(PARTS))
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    for name in args.parts:
        print(f"\n===== {name} =====", flush=True)
        PARTS[name]()


if __name__ == "__main__":
    main()
