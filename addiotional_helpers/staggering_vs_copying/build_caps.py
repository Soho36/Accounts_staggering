"""Replay RTL / GG with a cap on the signal candle's risk (range x $2 per MNQ).
A capped signal is rejected the way the EA's own filters reject one: any pending order
is cancelled and none is placed (rtl_weekly_engine signal_skips).

Outputs per cap:  single_<RR|GG>_<cap>.csv  one account, all windows, 2020-01 .. 2026-11-13
                  tape_<RR|GG>_<cap>.csv    per entry hour (router input), 2026-05 .. 2026-11-13
Run with the MT5_Redgreen_tester venv.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_tape as bt  # noqa: E402
engine = bt.engine

CAPS = [None, 600, 400, 300, 200, 150]


def frame(bars, tr):
    tr = tr[tr["reason"] != "end_of_data"].copy()
    mae, mfe = bt.excursions(bars, tr)
    return pd.DataFrame({"Entry_time": tr["entry_time"], "Exit_time": tr["exit_time"], "MAE": mae, "MFE": mfe,
                         "PNL": (tr["exit_price"] - tr["fill"]) * 2.0, "Candle_range": tr["fill"] - tr["sl"],
                         "reason": tr["reason"]})


def skips_for(bars, cap):
    if cap is None:
        return None
    slot = bars["day"] * 48 + bars["minute"] // 30
    starts = np.flatnonzero(np.r_[True, slot[1:] != slot[:-1]])
    hi = np.maximum.reduceat(bars["h"], starts)
    lo = np.minimum.reduceat(bars["l"], starts)
    return set(slot[starts][(hi - lo) * 2.0 > cap].tolist())


def main():
    bt.FIRST_DATE = 20191201
    bars = bt.all_bars()
    cutoffs = engine.load_cutoffs()
    recent = {k: v[bars["date"] >= 20260501] for k, v in bars.items()}
    slots = list(range(60, 1440, 30))
    for cap in CAPS:
        tag = "none" if cap is None else str(cap)
        for name, signal in (("RR", "red"), ("GG", "green")):
            tr, _ = engine.simulate_m30_ea(bars, cutoffs=cutoffs, signal=signal, signal_skips=skips_for(bars, cap))
            f = frame(bars, tr)
            f.to_csv(bt.OUT / f"single_{name}_{tag}.csv", index=False)
            sk = skips_for(recent, cap)
            parts = []
            for hour in range(1, 24):
                blocked = tuple(m for m in slots if m not in (hour * 60, hour * 60 + 30))
                tr, _ = engine.simulate_m30_ea(recent, cutoffs=cutoffs, signal=signal, blocked_minutes=blocked,
                                               signal_skips=sk)
                if len(tr):
                    parts.append(frame(recent, tr).assign(window=f"{hour}-{hour + 1}"))
            t = pd.concat(parts, ignore_index=True).sort_values(["Entry_time", "Exit_time"])
            t.to_csv(bt.OUT / f"tape_{name}_{tag}.csv", index=False)
            print(f"cap {tag:>4} {name}: single {len(f):,} trades net ${(f.PNL - 1.05).sum():,.0f}; "
                  f"window tape {len(t):,} offers", flush=True)


if __name__ == "__main__":
    main()
