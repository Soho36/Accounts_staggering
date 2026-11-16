"""Compare the simulator tapes with the MT5 per-window exports on the shared months."""
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(r"I:\PycharmProjects\Accounts_staggering")
sys.path.insert(0, str(ROOT))
import account_farming as af  # noqa: E402

HERE = ROOT / "results" / "staggering_vs_copying"
A, B = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-07-10")

for name in ("RR", "GG"):
    sim = pd.read_csv(HERE / f"tape_{name}.csv", parse_dates=["Entry_time", "Exit_time"])
    frames = []
    for hour in range(1, 24):
        w = f"{hour}-{hour + 1}"
        p = ROOT / "1_sweeps" / name / w / f"{w}_1.00.csv"
        f = af.read_trade_file(p).copy()
        f["window"] = w
        frames.append(f)
    mt5 = pd.concat(frames, ignore_index=True)
    print(f"\n=== {name}: MT5 tape ends {mt5['Exit_time'].max()}")
    s = sim[(sim.Entry_time >= A) & (sim.Entry_time < B)]
    m = mt5[(mt5.Entry_time >= A) & (mt5.Entry_time < B)]
    print(f"trades {A:%Y-%m-%d}..{B:%Y-%m-%d}: sim {len(s):,}  mt5 {len(m):,};  "
          f"gross PNL sim ${s.PNL.sum():,.0f}  mt5 ${m.PNL.sum():,.0f}")
    j = s.merge(m, on=["window", "Entry_time"], how="outer", suffixes=("_s", "_m"), indicator=True)
    print(j["_merge"].value_counts().to_dict())
    both = j[j["_merge"] == "both"]
    print(f"matched {len(both):,}: same exit time {int((both.Exit_time_s == both.Exit_time_m).sum()):,}; "
          f"|PNL diff|<=0.5: {int(((both.PNL_s - both.PNL_m).abs() <= 0.5).sum()):,}; "
          f"|MAE diff|<=0.5: {int(((both.MAE_s - both.MAE_m).abs() <= 0.5).sum()):,}; "
          f"|MFE diff|<=0.5: {int(((both.MFE_s - both.MFE_m).abs() <= 0.5).sum()):,}; "
          f"|range diff|<=0.01: {int(((both.Candle_range_s - both.Candle_range_m).abs() <= 0.01).sum()):,}")
    bad = both[(both.PNL_s - both.PNL_m).abs() > 0.5]
    print("PNL mismatches sample:\n", bad[["window", "Entry_time", "Exit_time_s", "Exit_time_m", "PNL_s", "PNL_m", "MAE_s", "MAE_m", "MFE_s", "MFE_m"]].head(8).to_string())
    only = j[j["_merge"] != "both"].sort_values("Entry_time")
    print("unmatched sample:\n", only[["window", "Entry_time", "_merge", "PNL_s", "PNL_m"]].head(12).to_string())
    # by month
    s2 = s.assign(mon=s.Entry_time.dt.to_period("M")).groupby("mon").agg(n=("PNL", "size"), pnl=("PNL", "sum"))
    m2 = m.assign(mon=m.Entry_time.dt.to_period("M")).groupby("mon").agg(n=("PNL", "size"), pnl=("PNL", "sum"))
    print(s2.join(m2, lsuffix="_sim", rsuffix="_mt5").round(0).to_string())
