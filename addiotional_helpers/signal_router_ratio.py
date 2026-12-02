"""Ratio routing in the original router study (signal_router.py), one copy per signal.

Re-runs the R = 1 rows of signal_router.py, with its model unchanged ($2,500 trailing
drawdown, ratchet withdrawals of $200 per $400, 90% split, $1,000 replacement reserve, at
most one replacement per exit event), for max_headroom (staggering), round_robin, and ratio
routing at several headroom / stop-risk ratios. The 2026-08-28 decision to keep
max_headroom live rests on these rows.

Periods: train 2020-2022 and the 2023+ holdout, plus the five overlapping two-year
selection episodes that end by 2023. Both RTL (RR) and GG exports.

PropFirm's 30% negative P&L limit applies (RouteCfg.mae_limit); --no-mae-limit reproduces the
2026-12-01 results.

Writes results/ratio_routing/signal_router_r1.csv. Usage (Accounts_staggering venv):
    python signal_router_ratio.py
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
import account_farming as af  # noqa: E402
import signal_router as sr  # noqa: E402

OUT = ROOT / "results" / "ratio_routing"
KS = (3, 4, 5, 6, 8)
POLICIES = ("max_headroom", "round_robin", "ratio_5", "ratio_10", "ratio_20", "ratio_40")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-mae-limit", action="store_true",
                    help="ignore PropFirm's 30%% negative P&L limit (the model before 2026-12-02)")
    gate = not ap.parse_args().no_mae_limit
    rows = []
    rule = af.Rule()
    harvest = af.Harvest("ratchet", chunk=200.0, step=400.0)
    for stream in ("RR", "GG"):
        offers = sr.load_offers(ROOT / "1_sweeps" / stream, ROOT / "1_sweeps" / f"{stream}_stats")
        headline, episodes = sr.periods_for_sample(offers, 2.0)
        for period in headline + [p for p in episodes if p.end <= sr.TEST_START]:
            prepared = sr.prepare_route_tape(offers, period)
            for k in KS:
                for policy in POLICIES:
                    cfg = sr.RouteCfg(k=k, copies=1, policy=policy, mae_limit=gate)
                    rows.append(dict(stream=stream, **sr.simulate_route(offers, period, cfg, harvest, rule,
                                                                         prepared=prepared)))
            print(f"{stream} {period.label} done", flush=True)
    econ = pd.DataFrame(rows)
    OUT.mkdir(parents=True, exist_ok=True)
    econ.to_csv(OUT / "signal_router_r1.csv", index=False)

    pd.set_option("display.width", 250)
    episodes = econ[econ.evaluation_kind == "overlapping_2y_episode"]
    table = (econ[econ.evaluation_kind == "holdout"]
             .pivot_table(index=["stream", "k", "policy"], columns="evaluation",
                          values=["cashout_wealth", "deaths", "net_payouts"], aggfunc="first"))
    table.columns = [f"{a}_{b}" for a, b in table.columns]
    table["episode_cashout_median"] = episodes.groupby(["stream", "k", "policy"]).cashout_wealth.median()
    table["episode_deaths_median"] = episodes.groupby(["stream", "k", "policy"]).deaths.median()
    print(table.round(0).to_string())


if __name__ == "__main__":
    main()
