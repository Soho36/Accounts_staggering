"""Extend the minute bars to 2026-11-13 and build per-window RR/GG trade tapes with the
minute simulator from MT5_Redgreen_tester (rtl_weekly_engine.simulate_m30_ea).

Run with the MT5_Redgreen_tester venv. Output in results/staggering_vs_copying/:
tape_<RR|GG>.csv (per entry hour, the router's input) and single_<RR|GG>.csv (one account,
all windows, one position at a time), both from 2025-12-01.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

RG = Path(r"I:\PycharmProjects\MT5_Redgreen_tester")
sys.path.insert(0, str(RG / "python"))
import rtl_weekly_engine as engine  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "results" / "staggering_vs_copying"
CACHE = RG / "Reports/rtl_weekly_flatten_20261027/minutes.npz"
NEW = Path(r"F:\DATABENTO\MNQ_16_YEARS\2026-10-01_2026-11-14.csv")
FIRST_DATE = 20251201      # warm-up start; tapes are cut later
COST = 1.05


def new_bars():
    """Same conventions as build_continuous.py: NQ outrights, Chicago + 8 h, drop 00:xx,
    each session date trades the previous date's volume leader, never rolling back."""
    df = pd.read_csv(NEW, usecols=["ts_event", "instrument_id", "symbol", "open", "high", "low", "close", "volume"],
                     dtype={"symbol": "string"})
    df = df[df["symbol"].str.fullmatch(r"NQ[FGHJKMNQUVXZ]\d{1,2}")]
    ts = pd.to_datetime(df["ts_event"], utc=True).dt.tz_convert("America/Chicago").dt.tz_localize(None) + pd.Timedelta(hours=8)
    df = df.assign(ts=ts)
    df = df[df["ts"].dt.hour != 0]
    df["date"] = df["ts"].dt.normalize()
    vol = df.groupby(["date", "symbol"])["volume"].sum().reset_index()
    leader = vol.sort_values(["date", "volume"], ascending=[True, False]).drop_duplicates("date").set_index("date")["symbol"]
    print("volume leader by date:", leader.value_counts().to_dict())
    assert (leader == "NQZ6").all(), "a roll happened inside the new file; handle it explicitly"
    df = df[df["symbol"] == "NQZ6"].sort_values("ts")
    assert df["ts"].is_unique
    day = df["ts"].dt.normalize().to_numpy().astype("datetime64[D]").astype(np.int64)
    return {"date": df["ts"].dt.strftime("%Y%m%d").astype(np.int64).to_numpy(), "day": day,
            "minute": (df["ts"].dt.hour * 60 + df["ts"].dt.minute).to_numpy(),
            **{k: df[n].to_numpy(np.float64) for k, n in zip("ohlc", ["open", "high", "low", "close"])}}


def all_bars():
    with np.load(CACHE) as z:
        old = {k: z[k] for k in z.files}
    new = new_bars()
    print(f"cache: {old['date'][0]} .. {old['date'][-1]} {old['minute'][-1] // 60:02d}:{old['minute'][-1] % 60:02d}  ({len(old['o']):,} bars)")
    print(f"new  : {new['date'][0]} {new['minute'][0] // 60:02d}:{new['minute'][0] % 60:02d} .. {new['date'][-1]} "
          f"{new['minute'][-1] // 60:02d}:{new['minute'][-1] % 60:02d}  ({len(new['o']):,} bars)")
    t_old = old["day"][-1] * 1440 + old["minute"][-1]
    keep = new["day"] * 1440 + new["minute"] > t_old
    print(f"new bars after the cache end: {int(keep.sum()):,} (dropped {int((~keep).sum())} overlapping)")
    bars = {k: np.concatenate([old[k], new[k][keep]]) for k in old}
    m = bars["date"] >= FIRST_DATE
    bars = {k: v[m] for k, v in bars.items()}
    t = bars["day"] * 1440 + bars["minute"]
    assert (np.diff(t) > 0).all()
    return bars


def excursions(bars, trades):
    """MAE / MFE in dollars per MNQ from the simulator's own tick path."""
    o, h, l, c = bars["o"], bars["h"], bars["l"], bars["c"]
    lf = engine.low_first(o, c)
    ticks = np.where(lf[:, None], np.c_[o, l, h, c], np.c_[o, h, l, c]).ravel()
    t = bars["day"] * 1440 + bars["minute"]
    sec_to_k = {s: k for k, s in enumerate(engine.TICK_SECONDS)}

    def index(stamp):
        s = pd.Timestamp(stamp)
        minute = int(s.value // 60_000_000_000)
        i = int(np.searchsorted(t, minute))
        assert t[i] == minute
        return i * 4 + sec_to_k[s.second]

    mae, mfe = [], []
    for r in trades.itertuples(index=False):
        a, b = index(r.entry_time), index(r.exit_time)
        seg = ticks[a + 1:b]
        lo = min(r.fill, r.exit_price, seg.min() if len(seg) else r.fill)
        hi = max(r.fill, r.exit_price, seg.max() if len(seg) else r.fill)
        mae.append((lo - r.fill) * 2.0)
        mfe.append((hi - r.fill) * 2.0)
    return np.array(mae), np.array(mfe)


def main():
    bars = all_bars()
    cutoffs = engine.load_cutoffs()
    slots = [m for m in range(60, 1440, 30)]
    for name, signal in (("RR", "red"), ("GG", "green")):
        frames = []
        for hour in range(1, 24):
            allowed = {hour * 60, hour * 60 + 30}
            blocked = tuple(m for m in slots if m not in allowed)
            tr, _ = engine.simulate_m30_ea(bars, cutoffs=cutoffs, signal=signal, blocked_minutes=blocked)
            if tr.empty:
                continue
            tr = tr[tr["reason"] != "end_of_data"].copy()
            mae, mfe = excursions(bars, tr)
            frames.append(pd.DataFrame({
                "window": f"{hour}-{hour + 1}", "Entry_time": tr["entry_time"], "Exit_time": tr["exit_time"],
                "MAE": mae, "MFE": mfe, "PNL": (tr["exit_price"] - tr["fill"]) * 2.0,
                "Candle_range": tr["fill"] - tr["sl"], "reason": tr["reason"]}))
        tape = pd.concat(frames, ignore_index=True).sort_values(["Entry_time", "Exit_time"])
        tape.to_csv(OUT / f"tape_{name}.csv", index=False)
        print(f"{name}: {len(tape):,} trades {tape['Entry_time'].min()} .. {tape['Exit_time'].max()}; "
              f"net ${(tape['PNL'] - COST).sum():,.0f}")
    # also the plain all-window, one-position run (what a single copying account trades)
    for name, signal in (("RR", "red"), ("GG", "green")):
        tr, _ = engine.simulate_m30_ea(bars, cutoffs=cutoffs, signal=signal)
        tr = tr[tr["reason"] != "end_of_data"].copy()
        mae, mfe = excursions(bars, tr)
        pd.DataFrame({"Entry_time": tr["entry_time"], "Exit_time": tr["exit_time"], "MAE": mae, "MFE": mfe,
                      "PNL": (tr["exit_price"] - tr["fill"]) * 2.0, "Candle_range": tr["fill"] - tr["sl"],
                      "reason": tr["reason"]}).to_csv(OUT / f"single_{name}.csv", index=False)
        print(f"{name} single account all windows: {len(tr):,} trades")


if __name__ == "__main__":
    main()
