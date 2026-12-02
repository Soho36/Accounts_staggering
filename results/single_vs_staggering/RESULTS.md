# One account versus routed seats, every candle traded

> Produced without PropFirm's 30% negative P&L limit, which the studies apply from 2026-12-02.
> `--no-mae-limit` reproduces these figures; what the limit changes is in
> [`../mae_limit/RESULTS.md`](../mae_limit/RESULTS.md).

2026-11-26. Every red and every green M30 breakout traded as its own one-contract position.
**One account** takes all of them. The **routed book** gives each signal to a one-contract
seat (3 RTL + 3 GG, most headroom first) and misses signals when all seats of a book are
busy. Model and caveats: [`addiotional_helpers/single_vs_staggering/README.md`](../../addiotional_helpers/single_vs_staggering/README.md).

**With the same number of accounts, the routed book earns more.** In 12-month windows it
finishes ahead in 44 to 54 of 70 starts, at budgets of 6, 12 and 24 accounts. It extracts
about $710–860 per account bought, against $340–570 for the single account. The single
account comes out ahead only when replacements are unlimited and cost just the $200 fee.
It then wins 70 of 70 windows by burning almost twice as many accounts: a median of 42 a
year against 22.

## The trades are the same; the containers differ

With no account rule, one account holding both streams makes the sum of the two
(2020–September 2026):

| Stream | Contracts | Net | Closed-trade DD | DD with open P&L | Most contracts open |
|---|---:|---:|---:|---:|---:|
| RTL every red | 16,020 | $50,507.00 | $8,375.80 | $8,519.40 | 5 |
| GG every green | 29,499 | $72,249.05 | $16,150.80 | $16,442.25 | 8 |
| Both in one account | 45,519 | $122,756.05 | $19,941.85 | $20,796.30 | 10 |

That one account's drawdown is 14 times the $1,500 trailing limit, and it holds up to 10 MNQ.
A routed seat holds one contract, so its floor only meets that seat's own trades. The
router also steers the next signal away from a seat that has just lost.

## Equal number of accounts (rolling 12-month windows, 70 starts, payouts on)

Cash + equity is payouts minus $200 per account bought, plus balance left in live accounts.

| Accounts the window may buy | One account: median (p10 to p90) | Routed 3 + 3: median (p10 to p90) | Routed ahead | Contracts traded, one / routed |
|---:|---:|---:|---:|---:|
| 6 | $2,050 (−$1,200 to $8,300) | $5,050 (−$700 to $10,850) | 44 (5 ties) | 972 / 2,030 |
| 12 | $6,100 (−$400 to $12,650) | $10,350 ($2,600 to $18,105) | 54 (1 tie) | 1,842 / 3,748 |
| 24 | $13,700 ($3,050 to $20,300) | $14,611 ($8,150 to $26,111) | 46 (1 tie) | 3,810 / 6,168 |
| Unlimited | $27,593 ($17,160 to $35,851) | $18,550 ($12,676 to $31,626) | 0 | 6,645 / 6,194 |

With a fixed budget the single account uses its accounts up early and stops trading. It
completed about half as many contracts as the routed book. Unlimited, it bought a median
of 42 accounts a year (30 to 87), against 22 (14 to 49) for the routed book.

## Whole period, one path (2020 – September 2026, replaced at once, payouts on)

| | Accounts bought | Payouts | Fees | Cash | Trading result |
|---|---:|---:|---:|---:|---:|
| One account, every contract | 378 | $267,500 | $75,600 | $191,900 | $79,982 |
| Routed, RTL 3 + GG 3 | 182 | $179,500 | $36,400 | $143,100 | $112,355 |
| Routed, RTL 5 + GG 8 | 199 | $187,000 | $39,800 | $147,200 | $118,755 |

Trading result is payouts plus balance left in live accounts plus balance at liquidation.
The single account's is $43k below its own trade stream. It is liquidated at the bottom of
10-contract drawdowns, and contracts open at that moment are closed there. The fee caps
what each liquidation costs the trader, so $188k of losses stayed inside blown accounts.
That is where its extra cash comes from: it spends accounts like options. It bought 91
accounts in 2025 and 80 in January–September 2026.

A single path is sensitive to tie-breaks. Changing only the order in which replacement
seats are numbered moved the 5 + 8 book's cash from $154,400 to $147,200. Compare windows,
not single totals.

Without payouts the approaches end close to the raw streams. The single account bought 15
accounts and ended with $127,690 in its survivor. The routed 3 + 3 bought 17 and held
$116,509, and 5 + 8 bought 23 and held $130,517. Without replacements, a start on
2020-01-01 lost the single account on 24 February. It lost all six routed 3 + 3 seats between
28 February and 17 March. Only the 13-seat book, without payouts, kept 4 seats alive.

## Seats needed to take every signal

Signals missed by a book whose seats never die (2020 – September 2026). A seat is busy from
its order's submission to its exit, as with the live router.

| Seats | RTL missed | GG missed |
|---:|---:|---:|
| 2 | 7.25% | 29.66% |
| 3 | 1.04% | 11.62% |
| 4 | 0.07% | 3.39% |
| 5 | 0 | 0.70% |
| 6 | 0 | 0.11% |
| 7 | 0 | 0 |

These counts are higher than the 2026-10-15 measurement in `DECISIONS.md`: 0.48% for RTL
and 4.1% for GG at three seats. That measurement used the hourly tapes, which cannot contain
two signals from the same hour (`signal_routing.md`). The every-candle runs contain them.
With three seats, GG missed 3,427 signals worth $9,747 net ($2.84 each, about
$1,400 a year). RTL missed 167 worth −$85.

## Limits

Payouts are the simplified rule of `staggering_vs_copying/compare.py`. Consistency rules,
payout caps, payout split and evaluations are not modelled, and replacement is instant at
$200. All of these favour burning accounts, so they flatter the single account most. Check
the account's contract limit too: the single account needed up to 10 MNQ at once. Trades are
the unfiltered research baselines, with no VWAP gate and no 16–17 exclusion.

Files: `streams.csv`, `capacity.csv`, `full_period.csv`, `full_period_by_year.csv`,
`rolling_12m.csv`, `run_log.txt`.
