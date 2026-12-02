"""Fixed hourly seats versus max-headroom routing, one MNQ per signal at 1R.

Run with the project venv. Periods are disjoint, start flat, and keep completed
trades only. Window IDs are from isolated strategy runs (Chicago time + 8h).
"""
from pathlib import Path
import sys

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "addiotional_helpers"))
import compare
import signal_router

SCHEDULES = {
    "cash_open_futures_close": {16, 22, 23},
    "futures_open_futures_close": {1, 22, 23},
    "cash_open_cash_close": {16, 21, 22},
}
PERIODS = [
    ("2020-2022", "2020-01-01", "2023-01-01"),
    ("2023-2025", "2023-01-01", "2026-01-01"),
    ("2026", "2026-01-01", "2026-11-14"),
]
OUTPUT = ROOT / "results" / "hourly_20"


def activity(stream, dates):
    # The research clock's midnight is the CME maintenance break. Its trading
    # date therefore equals the session-end date, including the evening trades.
    daily = stream.groupby(stream.Exit_time.dt.normalize()).net.sum().reindex(dates, fill_value=0)
    qualifies = daily.round(2).ge(50)
    count = qualifies.rolling(30, min_periods=30).sum().dropna()
    failed = count[count < 2]
    # Each candidate purchase date gets its own initial 30-day grace period.
    # A 90-day cohort has 61 complete rolling checks (days 30 through 90).
    starts = dates[(dates.day == 1) & (dates + pd.Timedelta(days=89) <= dates[-1])]
    cohort_pass = {
        start: bool((count.loc[start + pd.Timedelta(days=29):start + pd.Timedelta(days=89)] >= 2).all())
        for start in starts
    }
    return cohort_pass, {
        "qualifying_days": int(qualifies.sum()),
        "passing_first_30d": bool(count.iloc[0] >= 2),
        "first_activity_failure": failed.index[0].date().isoformat() if len(failed) else "",
        "passing_30d_windows": int((count >= 2).sum()),
        "total_30d_windows": len(count),
    }


def account_result(accounts):
    live = [a for a in accounts if a["alive"]]
    paid = sum(a["paid"] for a in accounts)
    fees = compare.RULE.cost * len(accounts)
    return {
        "end_live": len(live), "blown": len(accounts) - len(live),
        "bought": len(accounts), "payouts": paid, "fees": fees,
        "cash_after_fees": paid - fees, "equity_in_live": round(sum(a["eq"] for a in live), 2),
    }


def study(tape, strategy, period, start, end, totals, detail, cohorts):
    tape = tape.loc[(tape.Entry_time >= start) & (tape.Exit_time < end)].copy()
    tape["hour"] = tape.window.str.split("-").str[0].astype(int)
    # Fix the ordering of simultaneous fills without using their future exit.
    tape.sort_values(["Entry_time", "hour"], kind="stable", inplace=True)
    dates = pd.date_range(start, end - pd.Timedelta(days=1))
    assert set(tape.hour) == set(range(1, 24))
    hours = {}
    chains = {}
    activity_cohorts = {}
    for hour, stream in tape.groupby("hour", sort=True):
        assert not (stream.Entry_time.iloc[1:].to_numpy() < stream.Exit_time.iloc[:-1].to_numpy()).any()
        activity_cohorts[hour], a = activity(stream, dates)
        for replace in [False, True]:
            chains[hour, replace] = compare.chain(stream, start, str(hour), end, replace, True)
        orig = chains[hour, False][0]
        hours[hour] = dict(period=period, strategy=strategy, research_hour=hour,
                           chicago_hour=(hour-8) % 24, trades=len(stream), raw_net=round(stream.net.sum(), 2),
                           original_survives_dd=orig["alive"], original_payouts=orig["paid"], **a)
        detail.append(hours[hour])
    for schedule, excluded in {**SCHEDULES, "all_23": set()}.items():
        stream = tape[~tape.hour.isin(excluded)]
        kept = sorted(set(stream.hour))
        if excluded:
            for purchase in activity_cohorts[kept[0]]:
                cohorts.append(dict(period=period, strategy=strategy, schedule=schedule,
                                    start=purchase.date(), hours_passing_90_days=sum(
                                        activity_cohorts[h][purchase] for h in kept)))
        for variant, slots in ([("dedicated", 20), ("routed", 20), ("routed", 6)]
                               if excluded else [("routed", 6), ("routed", 20)]):
            assert variant != "dedicated" or len(kept) == slots
            for replace in [False, True]:
                row = dict(period=period, strategy=strategy, schedule=schedule, variant=variant,
                           slots=slots, replacements=replace, signals=len(stream),
                           all_window_signals=len(tape), raw_net=round(stream.net.sum(), 2),
                           all_window_raw_net=round(tape.net.sum(), 2))
                if variant == "dedicated":
                    accounts = [a for h in kept for a in chains[h, replace]]
                    end_by_hour = {h: chains[h, False][0]["end"] for h in kept}
                    # Trades the accounts lived through, less those the 30% limit made them skip.
                    skipped = sum(a["skipped"] for a in accounts)
                    fills = sum(len(g) if replace or end_by_hour[h] is None
                                else int((g.Exit_time <= end_by_hour[h]).sum())
                                for h, g in stream.groupby("hour")) - skipped
                    row["activity_pass_first_30d"] = sum(hours[h]["passing_first_30d"] for h in kept)
                    row["activity_pass_whole_period"] = sum(not hours[h]["first_activity_failure"] for h in kept)
                else:
                    refused = []
                    accounts, miss, offered = compare.routed(stream, strategy, slots, start, end,
                                                               replace, True, refused=refused)
                    assert offered == len(stream)
                    fills, skipped = offered - miss, len(refused)
                row.update(account_result(accounts))
                row["originals_surviving"] = sum(a["born"] == start and a["alive"] for a in accounts)
                row["fills"] = fills
                row["mae_skipped"] = skipped
                assert row["end_live"] <= slots and row["bought"] - row["blown"] == row["end_live"]
                if replace and variant == "dedicated":
                    assert fills + skipped == len(stream)
                totals.append(row)


def main():
    totals, detail, cohorts = [], [], []
    for strategy in ["RR", "GG"]:
        root = ROOT / "1_sweeps"
        hist = signal_router.load_offers(root / strategy, root / (strategy + "_stats"))
        recent = compare.load("tape", strategy)
        for period, start, end in PERIODS:
            study(recent if period == "2026" else hist, strategy, period, pd.Timestamp(start),
                  pd.Timestamp(end), totals, detail, cohorts)
    OUTPUT.mkdir(exist_ok=True)
    pd.DataFrame(totals).to_csv(OUTPUT / "comparison.csv", index=False)
    pd.DataFrame(cohorts).to_csv(OUTPUT / "activity_90_days.csv", index=False)
    pd.DataFrame(detail).to_csv(OUTPUT / "by_hour.csv", index=False)


if __name__ == "__main__":
    main()

