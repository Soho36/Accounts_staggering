# Staggering versus copying on recent months

Written 2026-11-16. Compares routed staggering (`max_headroom`, R = 1) with copying
(every account takes every signal while flat) on trades simulated up to 2026-11-13,
which is later than the MT5 exports in `1_sweeps/` (they end 2026-07-13).

Tapes are written to `results/staggering_vs_copying/`.

## Run order

Trade tapes need the minute simulator and bar cache of `I:\PycharmProjects\MT5_Redgreen_tester`
and the Databento top-up file, so they run with that project's venv:

```powershell
& I:\PycharmProjects\MT5_Redgreen_tester\venv\Scripts\python.exe build_tape.py   # uncapped, from 2025-12-01
& I:\PycharmProjects\MT5_Redgreen_tester\venv\Scripts\python.exe build_caps.py   # risk caps, about 3 minutes
```

Everything else runs with this project's venv:

```powershell
& ..\..\venv\Scripts\python.exe check_tape.py      # simulator against the MT5 exports
& ..\..\venv\Scripts\python.exe compare.py         # starts 2026-01-01, 2026-06-01, 2026-06-26
& ..\..\venv\Scripts\python.exe compare.py --start 2026-01-01 --no-replace
& ..\..\venv\Scripts\python.exe compare.py --start 2026-01-01 --no-payouts --timeline   # final equity, month by month
& ..\..\venv\Scripts\python.exe plot_equity.py     # equity curves per account and per book, to results\...\charts
& ..\..\venv\Scripts\python.exe compare_caps.py    # caps on risk per trade
& ..\..\venv\Scripts\python.exe dormancy.py        # two +$50 winners a month, routed vs copying
& ..\..\venv\Scripts\python.exe compare.py --ratio 5 10 20 40   # adds the books under ratio routing
& ..\..\venv\Scripts\python.exe ratio_routing.py   # ratio routing vs staggering: 2026 + 2020-2026 windows
& ..\..\venv\Scripts\python.exe ratio_routing.py --charts-only   # its 2026 equity charts
```

**Ratio routing** (added 2026-12-01) is a second routing mode for the same books: a signal
goes to the free seat with the least headroom that is still at least T x its stop risk
(candle range x $2), and to the most headroom when no seat has that much. A book runs one
mode, never both. Findings: [`results/ratio_routing/RESULTS.md`](../../results/ratio_routing/RESULTS.md).

## Files

| File | Contents |
|---|---|
| `tape_<RR\|GG>.csv` | One simulator run per entry hour, uncapped, from 2025-12-01. The router's input. |
| `single_<RR\|GG>.csv` | One account, all windows, one position at a time, from 2025-12-01. What a copying account trades. |
| `tape_<RR\|GG>_<cap>.csv` | Per entry hour with a cap on the signal candle's risk, from 2026-05-01. |
| `single_<RR\|GG>_<cap>.csv` | One account with the same cap, from 2020-01-01. |
| `charts/equity_<start>_<approach>.png` | Each account's profit above its start, and all live accounts together. |
| `charts/equity_<start>_all_approaches.png` | Profit in live accounts for every approach on one axis. |
| `charts/equity_<start>_control_one_contract.png` | Control: cumulative profit of one MNQ with no account limits. Solid is one position at a time (a copying account's trades); dashed is one copy of every signal (a routed book's trades at R = 1). |

Columns match the MT5 exports: MAE, MFE and PNL in dollars per MNQ before the $1.05
commission; `Candle_range` in points. Times are the research clock (Chicago + 8 h).

## What to keep in mind

- **Data.** Bars are the research repo's cache to 2026-10-01 plus
  `F:\DATABENTO\MNQ_16_YEARS\2026-10-01_2026-11-14.csv`, converted with the rules of
  `build_continuous.py`. To extend further, add the next top-up file in `build_tape.py`.
- **Agreement with MT5.** On January and February 2026 the simulator matches the exports
  exactly for RR (328 of 328 trades); GG differs only in two holiday sessions where the
  simulator flattens at the early close. From 2026-03-06 the exports were made from slightly
  different prices, and monthly totals differ by up to about $1,200.
- **Payouts are simplified** (see the docstring of `compare.py`). They are more generous
  than the full PropFirm rulebook, so cash figures compare rows; they are not forecasts.
  `PA_milky_simplified` models the full rulebook.
- **"Replaced at once" is not an operating plan.** From January it buys about 200 accounts
  in ten months for the copying book. `--no-replace` gives the other extreme.
- **Equity in live accounts is not cash.** With `--no-payouts` the result is profit sitting
  in accounts. It can halve within a month, and the real payout caps release it slowly.
- **"+ 1 seat a month" for staggering** adds seats to the RTL and GG books in turn and sets
  copies per signal to live seats // 3, as extra groups of three would.
- **Risk cap = EA filter.** A capped signal cancels the pending order and places none.
- **PropFirm's 30% negative P&L limit applies (from 2026-12-02).** As in the live router, a seat
  takes a signal only if its stop risk is at most 30% of the seat's start-of-day profit, or
  $450 while that profit is below the Safety Net; a copying account skips the trade.
  `--no-mae-limit` (`compare.py`, `ratio_routing.py`) reproduces earlier results. A copying
  skip only removes the trade from the single-account stream, while the live EA would be
  free for the next signal. Against `build_caps.py`'s re-simulated caps of $400 and $600
  that changes copying's 12-month cash + equity by a median of $0 to $1,100 either way.
  With and without, every study: [`results/mae_limit/RESULTS.md`](../../results/mae_limit/RESULTS.md).
