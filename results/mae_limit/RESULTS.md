# PropFirm's 30% negative P&L limit in the routing studies

2026-12-02. The live router now refuses an order whose stop risk is above the seat's 30%
negative P&L limit (commit `9c39c03`). The routing studies do the same by default
(`account_farming.mae_limit`), and `--no-mae-limit` gives the old model. This page runs
every study design both ways on the same data:
`addiotional_helpers/mae_limit_effect.py`.

The limit: open loss at most 30% of start-of-day profit, or 30% of the trailing drawdown
while that profit is below the Safety Net (drawdown + $100). That is $450 for the $1,500
seats of `compare.py` and the every-candle study, and $750 for the $2,500 seats of
`signal_router.py`.

- **Without the limit the books break the rule every year.** Routed RTL 3 + GG 3 averages
  6.5 such trades per 12-month window, and copying 6 + 1 a month 19 to 21. In 2026 alone
  (start in January) the counts are 19 and 109 to 114. With the limit there are none.
- **It costs money when blown accounts are replaced at once, and none when they are not.**
  Replaced at once: a mean of −$1,361 to −$1,662 per 12-month window for the two-strategy
  routed books and −$2,350 to −$4,430 for copying, which is 6% to 9% of their medians. Not
  replaced: +$120 to +$1,264 on average, with medians unchanged or higher.
- **Staggering versus copying ranks the same.** Copying stays far ahead when accounts are
  replaced at once.
- **It removes the one-account approach's only win.** In the every-candle study, one
  account taking every contract beat the routed book in 70 of 70 windows with unlimited
  replacements. With the limit it wins 37 of 70.
- **For a 25K seat it is in practice a 225-point candle filter.** From 2020 to July 2026,
  none of the 31 RTL signals over $450 and only 4 of the 97 GG ones (5 with six seats)
  found a routed seat above the Safety Net.

## 1. How often the limit binds

| Data | Signals | Over $450 | Over $750 |
|---|---:|---:|---:|
| MT5 hourly exports, RTL, 2020 – July 2026 | 12,658 | 31 (0.24%) | 2 |
| MT5 hourly exports, GG | 21,563 | 97 (0.45%) | 14 |
| 2026 simulated tapes, RTL (Dec 2025 – Nov 2026) | 1,894 | 17 (0.9%) | 3 |
| 2026 simulated tapes, GG | 3,140 | 51 (1.6%) | 9 |
| Every M30 candle, RTL (2016 – 2026) | 38,877 | 48 | 3 |
| Every M30 candle, GG | 66,472 | 136 | 16 |

Large candles are recent. Hourly RTL signals over $450 by year were 2, 1, 7, 0 and 0 from
2020 to 2024, then 11 in 2025 and 10 in the first half of 2026; GG's were 8, 0, 14, 3, 4,
then 38 and 30. At NQ's current price level a 225-point hour is an ordinary volatile hour.

They are not where the edge is. The 31 RTL signals over $450 netted −$1,074 and the 97 GG
ones −$249 (2020 – July 2026), against about +$2.5 per signal overall.

## 2. Breaches the old model hid

A breach here is a completed trade whose open loss went past its account's limit at
entry. With the limit no run has one, because simulated trades never lose more than their
stop risk. Live slippage still can.

| Without the limit | One RTL book of 6 | RTL 3 + GG 3 | 3 + 3, + 1 seat a month | Copying, 6 + 1 a month, alternating | Copying, all RTL | Copying, 6 only |
|---|---:|---:|---:|---:|---:|---:|
| Hourly exports, mean per 12-month window | 1.6 | 6.5 | 10.0 | 21.0 | 18.6 | 10.7 |
| 2026 tapes, start 2026-01-01 | 4 | 19 | 33 | 109 | 114 | 54 |

A copying account takes every trade, so one large candle is a breach on every live
account at once. The router study's $750 limit was breached once per period, by GG only.

## 3. Money

### Hourly exports, rolling 12-month windows

`ratio_routing.py`'s design under staggering: a fresh book on the first of each month for
12 months, 67 starts from 2020-01 to 2025-07, payouts on. Copying uses the simulator's
single-account stream over the same windows. Cash + equity; "ahead / behind" counts the
windows where the run with the limit finished ahead of or behind the run without it.

| Approach | Replaced | Median without | Median with | Mean difference | Ahead / behind | Blown per window, without → with | Signals skipped per window |
|---|---|---:|---:|---:|---:|---:|---:|
| Routed, one RTL book of 6 | at once | $4,434 | $4,475 | +$7 | 22 / 28 | 2.3 → 1.9 | 3.6 |
| Routed, RTL 3 + GG 3 | at once | $15,541 | $14,282 | −$1,361 | 22 / 45 | 15.9 → 15.1 | 14.4 |
| Routed, 3 + 3, + 1 seat a month | at once | $22,612 | $21,949 | −$1,662 | 19 / 48 | 23.9 → 22.5 | 23.1 |
| Copying, 6 + 1 a month, alternating | at once | $63,376 | $57,242 | −$4,430 | 26 / 41 | 67.4 → 65.0 | 55.0 |
| Copying, 6 + 1 a month, all RTL | at once | $62,501 | $62,828 | −$3,918 | 27 / 31 | 62.9 → 57.1 | 49.0 |
| Copying, 6 only, alternating | at once | $31,933 | $29,975 | −$2,350 | 23 / 43 | 34.9 → 33.8 | 27.9 |
| Routed, one RTL book of 6 | no | $3,262 | $3,300 | +$120 | 15 / 25 | 2.7 → 2.4 | 2.3 |
| Routed, RTL 3 + GG 3 | no | $4,301 | $5,131 | +$452 | 19 / 12 | 5.8 → 5.8 | 2.2 |
| Routed, 3 + 3, + 1 seat a month | no | $11,056 | $11,706 | +$172 | 28 / 31 | 11.3 → 11.3 | 6.2 |
| Copying, 6 + 1 a month, alternating | no | $11,284 | $11,740 | +$1,264 | 23 / 14 | 15.1 → 15.0 | 5.1 |
| Copying, 6 + 1 a month, all RTL | no | $12,303 | $12,600 | +$541 | 21 / 22 | 14.9 → 14.6 | 5.1 |
| Copying, 6 only, alternating | no | $3,300 | $3,300 | +$726 | 7 / 3 | 6.0 → 6.0 | 1.7 |

The skipped trades net about zero, so the limit takes variance out of each account, not
profit out of the stream. When a blown account is replaced at once for $200, variance
pays: a large win carries an account to a payout, and a large loss mostly costs the fee.
That is consistent with the losses in the replaced rows. When it is not replaced, a $450
loss is 30% of an account that cannot be bought back, and skipping it helps slightly.

### Every candle, one account versus routed seats

`single_vs_staggering.py`'s design. The single account may hold several contracts. Under
the limit it takes a contract only if that contract's stop risk, plus that of its
contracts still working or open, fits $450, or more once its start-of-day profit passes
the Safety Net.

Whole period, 2020 – September 2026, replaced at once, payouts on:

| | Bought, without → with | Cash, without → with | Contracts skipped |
|---|---:|---:|---:|
| One account, every contract | 378 → 248 | $191,900 → $139,400 | 4,317 |
| Routed, RTL 3 + GG 3 | 182 → 168 | $143,100 → $137,900 | 174 |
| Routed, RTL 5 + GG 8 | 199 → 182 | $147,200 → $135,600 | 170 |

Rolling 12-month windows, 70 starts, cash + equity medians:

| Accounts the window may buy | One account, without → with | Routed 3 + 3, without → with | One account ahead, without → with |
|---:|---:|---:|---:|
| 6 | $2,050 → $2,300 | $5,050 → $4,300 | 21 → 23 of 70 |
| 12 | $6,100 → $6,100 | $10,350 → $11,350 | 15 → 16 |
| 24 | $13,700 → $11,950 | $14,611 → $14,085 | 23 → 21 |
| Unlimited | $27,593 → $18,045 | $18,550 → $17,779 | 70 → 37 |

The single account's unlimited-budget lead came from being liquidated at the bottom of
multi-contract drawdowns while each liquidation cost only the fee: the open losses the
30% rule forbids. With the limit it skips about 590 contracts a year, blows 35 accounts a
year instead of 52, and ties the routed book. At a fixed budget the routed book's lead is
unchanged.

### The router study, $2,500 drawdown

`signal_router.py` at R = 1, max_headroom, K = 3 to 8, ratchet withdrawals. The $750 limit
hardly binds: the withdrawals keep frozen seats above the Safety Net, where the limit
starts at $780. RTL results are identical in every period. GG had 4 to 6 copies refused in
the 2023+ holdout and 1 in training:

| GG, cashout | K = 3 | 4 | 5 | 6 | 8 |
|---|---:|---:|---:|---:|---:|
| Holdout 2023+, without | $22,579 | $24,111 | $24,761 | $24,536 | $22,958 |
| Holdout 2023+, with | $22,723 | $21,995 | $23,992 | $22,914 | $19,957 |
| Train 2020 – 2022, without | $9,817 | $10,732 | $9,496 | $10,612 | $9,815 |
| Train 2020 – 2022, with | $11,813 | $9,487 | $11,206 | $10,255 | $11,304 |

Deaths in the holdout fell from 1 to 5 to 0 to 3. Swings of a few thousand dollars from a
handful of skipped offers are single-path noise; renumbering replacement seats alone once
moved a path by $7,200.

### 2026 simulated tapes, single paths

`compare.py`, start 2026-01-01, replaced at once, payouts on, cash + equity: one RTL book of
6 $5,107 → $238, RTL 3 + GG 3 $14,501 → $14,698, + 1 seat a month $10,901 → $13,833;
copying alternating $91,314 → $96,675, all RTL $125,554 → $119,519, 6 only $54,619 → $58,721.
The June starts scatter the same way (`tapes_2026.csv`).

## 4. Model

- **Start-of-day profit** is the balance when the research-clock date changes. That clock
  is Chicago + 8 h, so midnight falls in the CME maintenance break. A payout taken during
  a day counts from the next day.
- **Planned loss** is candle range × $2, one MNQ, without commission, as live.
- **Routed books** offer a signal to the best free seat among those whose limit covers it.
  When none does, the copy is missed and counted as skipped.
- **Copying accounts** skip the trade. This is approximate: the single-account stream
  cannot show the trade the EA would have taken while flat. Against `build_caps.py`'s
  re-simulated fixed caps of $400 and $600, removing trades from the stream keeps trade
  counts within about 1%. It moves 12-month cash + equity by a median of $0 to $1,100 either way
  (`check_copying_skip.csv`).
- **Not modelled:** slippage beyond the stop, NinjaTrader's `SodCashValue` reading 0 on
  Rithmic (`nt8/README.md`, known limitations), PropFirm's 50% tier, *Require headroom covers
  stop*, and any penalty for a breach. The "without" rows charge nothing for one.

## Files

| File | Contents |
|---|---|
| `tapes_2026.csv` | 2026 tapes: three starts, replaced or not, every approach, with and without |
| `hourly_rolling_12m.csv`, `..._summary.csv` | hourly exports, 67 windows, routed books and copying |
| `router_r1.csv` | router study, R = 1, max_headroom, K = 3 to 8, holdout, training and episodes |
| `candle_full_period.csv` | every candle, whole period, replaced or not |
| `candle_rolling_12m.csv`, `..._summary.csv` | every candle, 70 windows, four budgets |
| `check_copying_skip.csv` | copying with trades removed from the stream versus the re-simulated cap |
