# One account versus routed seats, every candle traded

Written 2026-11-26. Asks what happens if every red and every green M30 breakout is traded
as its own one-contract position (own stop at the candle low, own 1R close exit) and all
of them go into **one account**, instead of the routed books (3 RTL seats + 3 GG seats,
one contract per seat, signal to the free seat with the most headroom).

Trades are the verified native MT5 runs of `MT5_Redgreen_tester`:

- `Reports/rtl_every_red_independent_20261126/verified_trades.csv` (doc: `docs/baseline/rtl-retest-scale-in/EVERY_RED.md`)
- `Reports/gg_every_green_independent_20261126/verified_trades.csv` (doc: `docs/baseline/rtl-retest-scale-in/EVERY_GREEN.md`)

Both are the unfiltered research baselines: all windows, no run cap, no VWAP gate.

```powershell
& I:\PycharmProjects\MT5_Redgreen_tester\venv\Scripts\python.exe single_vs_staggering.py
```

It needs the research repo's minute cache (`Reports/rtl_weekly_flatten_20261027/minutes.npz`).
Output goes to `results/single_vs_staggering/`; findings are in its `RESULTS.md`.

`ratio_routing.py` (same venv) re-runs only the routed books, once with staggering and once
per ratio of ratio routing (an order goes to the free seat with the least headroom that is
still at least T x its stop risk, else to the most headroom). Output and findings:
`results/ratio_routing/` and its `RESULTS.md`.

## Model

- **Quote path.** Every contract is replayed on the MT5 1-minute-OHLC quote path (open, low,
  high, close for a rising minute, else open, high, low, close), filled and closed on the quote
  where MT5 did it. An account with several contracts sees their open P&L together, quote by
  quote, so the trailing floor is tested on the combined equity, not trade by trade.
- **Account rule** as in `staggering_vs_copying/compare.py`: $1,500 trailing drawdown on the
  unrealised peak, floor frozen at start + $100, $1.05 per contract at exit, $200 per account,
  simplified payouts (balance >= start + $1,600, 8 closing days, take everything above
  start + $1,100 in $500 blocks, checked when flat).
- **Routing** assigns a signal when its buy stop is submitted, to a free seat (no order, no
  position). One order per book at a time, as with the live router. No free seat = missed.
- **Single account** never misses a signal the 30% limit allows. At a liquidation its open
  contracts are lost and the next fills go to a replacement account.
- **PropFirm's 30% negative P&L limit (from 2026-12-02).** An account takes a contract only if
  its stop risk, plus that of the account's contracts still working or open, is at most 30%
  of its start-of-day profit, or $450 while that profit is below the Safety Net. That
  rarely refuses a routed seat (one contract), but it caps how many contracts the single
  account can hold at once. `--no-mae-limit` reproduces earlier results. With and without:
  [`results/mae_limit/RESULTS.md`](../../results/mae_limit/RESULTS.md).

## What it leaves out

The real payout rulebook (consistency, caps, split), contract limits per account, activation
delays and the live gates (VWAP, 16-17 exclusion) are not modelled. Cash figures compare rows;
they are not forecasts.
