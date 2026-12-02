# Ratio routing versus staggering

2026-12-01. Two ways for a routed book to choose the account that takes a signal. A book
runs one of them, never both.

> Produced without PropFirm's 30% negative P&L limit, which the studies apply from 2026-12-02.
> `--no-mae-limit` reproduces these figures; what the limit changes is in
> [`../mae_limit/RESULTS.md`](../mae_limit/RESULTS.md).

| Mode | The signal goes to |
|---|---|
| **Staggering** (live today) | the free account with the most headroom |
| **Ratio routing T×** | the free account with the **least** headroom that is still at least T × the signal's stop risk (candle range × $2). If no free account has that much, the free account with the most headroom. |

At 10×, a $50 candle goes to the smallest account with at least $500 of headroom, and a
$250 candle needs $2,500, which usually means the biggest account. Bigger accounts stay
free for bigger trades. T = 10 (risk at most 10% of the account's headroom) was chosen
before looking at results; 5×, 20× and 40× show how much the choice matters. At a very
high T no account qualifies and ratio routing turns into staggering.

Both modes take every signal, so they trade the same contracts and make the same raw
profit (in the router study the delivered P&L is identical to the cent). Only the account
that carries each trade differs, and with it which accounts blow, freeze and pay out.

**Ratio routing does what it promises for risk per account, and it keeps more accounts
active, but it does not make more money.** It cuts the case "a bigger account holds a small
trade while a smaller account gets a big one" by a factor of 2 to 6. Money ties or trails
staggering in both rolling-window tests. In the 2023+ holdout that chose staggering for the
live book, staggering stays ahead in 37 of 40 book sizes and ratios; only the 2020–2022
period of that study favours ratio routing.

## 1. Risk per account

| | Staggering | Ratio 5× | Ratio 10× | Ratio 20× | Ratio 40× |
|---|---:|---:|---:|---:|---:|
| **Bigger trade sent to a smaller account while a bigger account held a smaller trade** | | | | | |
| Every candle, RTL 3 + GG 3, 2020 – Sep 2026 | 12.9% | 5.0% | 6.7% | 9.2% | 11.6% |
| Hourly exports, RTL book of 6 (mean of 67 windows) | 5.0% | 0.8% | 1.3% | 2.8% | 4.3% |
| Hourly exports, RTL 3 + GG 3 | 9.0% | 2.6% | 3.8% | 6.0% | 8.0% |
| **Trades risking more than 20% of their account's headroom** | | | | | |
| Every candle, RTL 3 + GG 3 | 10.1% | 8.3% | 10.0% | 10.1% | 10.0% |
| Hourly exports, RTL book of 6 | 5.6% | 2.8% | 4.5% | 5.2% | 5.5% |
| Hourly exports, RTL 3 + GG 3 | 8.1% | 6.2% | 7.7% | 8.1% | 8.3% |
| **Seat-days failing the activity check** (two +$50 days in the trailing 30) | | | | | |
| Hourly exports, RTL book of 6 | 55% | 44% | 30% | 41% | 54% |
| Hourly exports, RTL 3 + GG 3 | 11% | 4.1% | 4.4% | 6.9% | 10% |

The inversion staggering allows is real but mild. When it happened, the receiving account
had a median 76% of the bigger account's headroom (every candle, 3 + 3). Trades that risk a
large share of headroom change little (at most halved, at 5×), because they happen when
every account is thin for that candle, and routing cannot fix that.

## 2. What blows an account

Every blown account of the every-candle whole-period runs (2020 – Sep 2026, payouts on,
replaced at once), with what its book held when the fatal order was routed. "Enough" means
more headroom than the fatal trade could take from an account at its peak (open profit given
back plus the loss), so that account would have survived it for sure.

| | 3 + 3, staggering | 3 + 3, ratio 10× | 5 + 8, staggering | 5 + 8, ratio 10× |
|---|---:|---:|---:|---:|
| Blown accounts | 176 | 179 | 186 | 177 |
| …on an order whose stop risk was at least all the headroom left | 176 | 172 | 182 | 174 |
| …that a plain stop-out would not have killed (the floor rose on open profit) | 0 | 1 | 1 | 1 |
| Headroom the dying account had left, median (90th percentile) | $64 ($253) | $64 ($258) | $56 ($257) | $52 ($219) |
| Stop risk of the fatal order, median (all orders: $57) | $136 | $132 | $107 | $103 |
| The dying account was the only free account of its strategy | 121 | 118 | 7 | 7 |
| An account busy with another trade had enough | 143 | 148 | 163 | 156 |
| No account of the book had enough | 33 | 31 | 23 | 21 |
| Within 7 days of another blowout of the same strategy | 80% | 75% | 69% | 68% |
| Orders whose stop risk was at least the account's headroom | 268 (0.64%) | 269 (0.64%) | 283 (0.62%) | 280 (0.62%) |
| …share of them that blew the account | 66% | 64% | 64% | 62% |
| …their combined net over the whole period | −$4,151 | +$3,976 | +$129 | +$7,790 |

- **The fatal trade finishes an account that is already empty.** The median dying account
  had $64 of its $1,500 left, and the fatal stop was bigger than everything left in nearly
  every case. Not even the floor rising on open profit mattered. The money was lost earlier,
  over many trades of a losing run, and those trades are the same in both modes.
- **It gets the order because it is the best free account at that moment.** In the 3 + 3
  book it was the only free account of its strategy in 121 of 176 cases: the healthier
  accounts were busy with earlier signals of the same run. In the 13-account book other
  accounts were free but even thinner. Staggering spreads a losing run over every account, so
  they drain together, and the healthier ones are the ones already in trades.
- **A healthy account usually existed, but it was busy.** In 143 of 176 cases an account in
  another trade had enough headroom. Keeping such an account free is what ratio routing
  tries, and it does not work: the small candles still need a home, the healthy accounts fill
  up during the run anyway, and the overflow still lands on the emptiest account.
- **The fatal orders are worth about nothing.** About 40 orders a year go to an account that
  cannot cover their stop. Together they net about zero, and two in three end the account.
  A blowout costs the $200 replacement, which also buys back a fresh $1,500; the dead account
  was nearly worthless already.

So the levers on blowouts are not routing. *Require headroom covers stop* (in the NT8
scripts, off today) refuses exactly these orders: it would skip about 40 orders a year that
net about zero, and the near-empty account would then stay in the book instead of being
replaced. It has not been simulated. Retiring near-empty accounts on purpose, as the
2026-11 regrouping did, removes the account the overflow lands on. Neither changes how much
the trades lose; the 13-account book blew about as many accounts as the 6-account one.

Files: `every_candle_blowouts.csv` (one row per blown account, every ratio) and
`every_candle_blowouts_summary.csv`.

## 3. Money

### Every-candle trades, rolling 12-month windows

The design of [`single_vs_staggering`](../single_vs_staggering/RESULTS.md): a fresh RTL 3 + GG 3
book on the first of each month, 70 starts from 2020-01 to 2025-10, payouts on, a cap on
accounts bought. Cell: median cash + equity, then windows where ratio routing finished
ahead / behind staggering (ties left out).

| Accounts the window may buy | Staggering, median (p10 to p90) | Ratio 5× | Ratio 10× | Ratio 20× | Ratio 40× |
|---:|---:|---:|---:|---:|---:|
| 6 | $5,050 (−$700 to $10,850) | $4,300 · 24/37 | $3,800 · 23/28 | $4,050 · 25/29 | $4,800 · 22/24 |
| 12 | $10,350 ($2,600 to $18,105) | $10,507 · 31/35 | $9,785 · 22/42 | $9,100 · 24/39 | $10,065 · 32/29 |
| 24 | $14,611 ($8,150 to $26,111) | $13,848 · 29/38 | $13,961 · 30/39 | $14,741 · 32/28 | $13,922 · 25/40 |
| Unlimited | $18,550 ($12,676 to $31,626) | $18,201 · 29/41 | $18,204 · 26/44 | $17,928 · 36/34 | $17,954 · 27/43 |

Ratio routing is behind in 13 of 16 cells. The mean difference per window is between −$785
and +$37 and negative in 15 of 16 cells, against medians of $4,000 to $18,500. Small, but
consistently not better.

Whole period, one path (2020 – Sep 2026, payouts on, replaced at once): cash, accounts bought.

| Book | Staggering | Ratio 5× | Ratio 10× | Ratio 20× | Ratio 40× |
|---|---:|---:|---:|---:|---:|
| RTL 3 + GG 3 | $143,100 (182) | $136,900 (188) | $141,000 (185) | $142,700 (184) | $138,300 (191) |
| RTL 5 + GG 8 | $147,200 (199) | $140,600 (202) | $146,000 (190) | $150,100 (192) | $153,300 (201) |

Renumbering replacement seats alone moved the 5 + 8 path by $7,200 in the earlier study,
so these single-path gaps are within noise.

### Hourly exports (the live strategy), rolling 12-month windows

MT5 hourly exports 2020 – July 2026, the `compare.py` account model, a fresh book on the
first of each month (67 starts), replaced at once, payouts on. Same cell format.

| Book | Staggering, median (p10 to p90) | Ratio 5× | Ratio 10× | Ratio 20× | Ratio 40× |
|---|---:|---:|---:|---:|---:|
| RTL book of 6 | $4,434 (−$669 to $11,418) | $4,507 · 33/32 | $4,278 · 28/39 | $4,484 · 29/37 | $4,504 · 35/31 |
| RTL 3 + GG 3 | $15,541 ($8,922 to $23,307) | $14,909 · 24/43 | $14,784 · 25/42 | $15,508 · 31/36 | $15,456 · 29/38 |
| RTL 3 + GG 3, + 1 seat a month | $22,612 ($12,363 to $37,525) | $24,082 · 33/34 | $22,170 · 31/36 | $22,514 · 30/37 | $22,996 · 32/35 |

A tie for the RTL book of 6; the two-strategy book trails by a median $95 to $600.

### The original router study, one copy per signal

`signal_router.py` unchanged ($2,500 drawdown, ratchet withdrawals, 90% split, $1,000
reserve); its 2023+ holdout is where staggering beat `protect_frozen` $17,610 to $9,753.
Holdout cashout:

| Book | Staggering | Ratio 5× | Ratio 10× | Ratio 20× | Ratio 40× |
|---|---:|---:|---:|---:|---:|
| RTL, 3 seats | $19,741 | $16,058 | $18,740 | $19,777 | $18,088 |
| RTL, 4 | $19,500 | $16,371 | $17,903 | $17,388 | $17,891 |
| RTL, 5 | $18,041 | $14,938 | $15,138 | $16,238 | $16,319 |
| RTL, 6 | $17,610 | $14,589 | $14,899 | $14,715 | $17,006 |
| RTL, 8 | $16,634 | $11,692 | $12,546 | $14,749 | $14,911 |
| GG, 3 | $22,579 | $19,805 | $22,998 | $21,594 | $21,911 |
| GG, 4 | $24,111 | $19,022 | $21,562 | $20,618 | $23,527 |
| GG, 5 | $24,761 | $17,506 | $20,779 | $23,181 | $22,750 |
| GG, 6 | $24,536 | $17,397 | $17,859 | $20,452 | $23,881 |
| GG, 8 | $22,958 | $16,649 | $19,086 | $19,997 | $23,403 |

Staggering is ahead in 37 of 40 cells. In the 2020–2022 training period the order flips:
ratio routing is ahead in 28 of 40. So ratio routing is not worse everywhere; it lost in the
later regime, the one the live choice was made on. No ratio wins in every dataset, so none
should be picked from these tables.

### 2026, simulated tapes

`compare.py --ratio 5 10 20 40` prints the full table. Single paths, start 2026-01-01,
replaced at once, payouts on, cash + equity:

| Book | Staggering | Ratio 5× | Ratio 10× | Ratio 20× | Ratio 40× |
|---|---:|---:|---:|---:|---:|
| RTL book of 6 | $5,107 | $1,167 | $2,067 | $1,605 | $3,609 |
| RTL 3 + GG 3 | $14,501 | $17,765 | $13,559 | $12,859 | $14,116 |
| RTL 3 + GG 3, + 1 seat a month | $10,901 | $9,919 | $5,619 | $13,618 | $10,794 |

The June starts and the no-payout and no-replacement variants are in `year_2026.csv`;
they scatter the same way. Charts: `charts/equity_20260101_modes_*.png`.

## 4. Why the money does not follow

**Staggering already gives big trades to the biggest account whenever it is free**, which
is most of the time (72% of RTL and 44% of GG signals arrive with nothing open). The modes
differ mainly in where the small trades go.

**A prop account is not a regular account.** A blown account costs its $200 fee, not the
drawdown money; the cash comes from accounts that reach the payout level. Staggering feeds
whichever account is winning, because a winner keeps the most headroom, so it reaches the
payout level first. A loser drops below the others and stops trading, so losses spread over
the book. Ratio routing sends the small trades to smaller accounts, and their wins pile up
far below the payout level. Payouts came later and smaller:

- First payout, router study holdout, 6 seats: RTL 409 → 586 days, GG 88 → 296 days at 10×.
- Hourly rolling windows, mean per window at 10×: payouts $6,000 → $5,284 (RTL book of 6) and
  $17,306 → $16,440 (3 + 3); balance left in live accounts $413 → $1,108 and $3,096 → $3,456.

**The hazard it removes rarely kills accounts.** The inverted trade usually lands on an
account almost as big (section 1), and blowouts happen on accounts that are already nearly
empty, whichever mode routed the fatal order (section 2).

## 5. What ratio routing is good for

It keeps more accounts active: seat-days failing the activity check fall from 55% to 30%
(RTL book of 6) and from 11% to 4% (3 + 3) at 10×. The money tables charge nothing for an
inactive account. If PropFirm closes or penalises accounts under its inactivity rule, that cost
falls on staggering and the comparison above flatters it. How the rule is enforced on the
live accounts decides whether this matters.

## Live implementation (not done)

Only the Python studies have the mode. In NT8 the strategy already computes the candle's
risk and passes it to `PropRouter.TryClaim` as `requiredHeadroom` when *Require headroom
covers stop* is on, so the selection key would change from `(-headroom, trades, id)` to best
fit with the most-headroom fallback. Re-pricing is the hard
part: a working entry is re-priced in place to the next signal candle without a new routing
decision, so a small account picked for a small candle can end up holding a bigger one.
Re-routing at that point means cancel-and-resubmit, which DECISIONS rejected for missed fills.

## Limits

- Account rule and simplified payouts are `compare.py`'s: no consistency rule, payout caps
  or split. Cash figures compare rows; they are not forecasts.
- Hourly tapes route at the fill, with the fill candle's risk. Live routes at the first
  signal candle's order and re-prices without re-routing, so live ratio routing would
  sometimes act on an earlier candle. The every-candle runs have no re-pricing; their routed
  risk is exact.
- Accounts have a $1,500 drawdown (the router study $2,500); the live seats have $1,500 to
  $2,500, and a mixed book changes which account counts as bigger.
- Rolling windows overlap (consecutive starts share 11 months), so "ahead in 30 of 70" is not
  70 independent trials.
- Activity check as in `staggering_vs_copying/hourly_20.py`: at least two days with +$50 net
  in every trailing 30 days, checked from a seat's 30th day. `project_memory/STATE.md`
  describes the PropFirm rule as two +$50 trades per calendar month.

## Files

Scripts: `addiotional_helpers/staggering_vs_copying/ratio_routing.py` (2026, hourly rolling
windows, charts), `addiotional_helpers/single_vs_staggering/ratio_routing.py` (every
candle), `addiotional_helpers/signal_router_ratio.py` (router study). The mode itself is
`compare.pick`, `single_vs_staggering.routed(ratio=)` and `signal_router` policy `ratio_<T>`.

| File | Contents |
|---|---|
| `year_2026.csv` | 2026, three starts, replaced or not, payouts on or off |
| `rolling_12m.csv`, `rolling_12m_summary.csv` | hourly exports, 67 windows, per book and mode |
| `every_candle_rolling_12m.csv`, `..._summary.csv` | every candle, 70 windows, four budgets |
| `every_candle_full_period.csv` | every candle, whole period, with blowout attribution |
| `every_candle_blowouts.csv`, `..._summary.csv` | every blown account: fatal order, headroom left, what the book held (`--blowouts`) |
| `signal_router_r1.csv` | router study, one copy, 3 to 8 seats, holdout and episodes |
| `charts/` | 2026 equity: all modes per book; each account for staggering and 10× |
