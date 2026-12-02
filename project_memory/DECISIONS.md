# DECISIONS

Newest last within each section. Each entry answers: *could a future agent
reasonably change this back because it does not know why we did it?*

---

## Model and exposure

### 2026-08-16 — Separate R (exposure) from K (containers)

**Decision:** Treat copies-per-signal and seat count as independent controls.
**Reason:** "How many accounts should I have?" is unanswerable without stating
the exposure it carries. Eight seats is generous at R=1, short at R=2, and
drastically short at R=4.
**Consequence:** All comparisons are made *within* the same R, so a cash
difference cannot be explained by trading more.

### 2026-08-16 — Capacity boundary is K ≥ 5R

**Decision:** Size the book from the measured peak simultaneous demand of 5.
**Reason:** Measured on the tape, not chosen. Below it, congestion silently drops
copies and picks *which* signals vanish. Source: `results/signal_routing.md`.
**Consequence:** Six live accounts support R = 1. R = 2 would need ten.
**Reconsider if:** the signal set or timeframe changes, which changes the overlap.

### 2026-08-16 — Live pilot uses the mechanical boundary, not a fitted K

**Decision:** Default to `K = 5R` rather than the K that looked best pre-2023.
**Reason:** The fitted extra-seat count did not survive the holdout.

### 2026-10-15 — K is sized per strategy; GG needs more seats than RTL

**Decision:** Measure the capacity boundary separately for each signal stream
before sizing its book.
**Reason:** Same method (`signal_router.capacity_measure`, every seat always
eligible, 2020 – 2026-07, R=1, R:R 1.0), missed signals:

| Stream | offers | peak overlap | K=2 | K=3 | K=4 | K=5 | K=6 |
|---|---:|---:|---:|---:|---:|---:|---:|
| RTL (RR) | 12,658 | 5 | 4.3% | 0.48% | 0.02% | 0 | 0 |
| GG | 21,563 | 6 | 17.5% | 4.1% | 0.67% | 0.06% | 0 |

GG fires 70% more signals and holds longer (median 1.13 h vs 0.93 h). Overlap
grows with R:R: at 1.5, GG misses 2.1% at K=4 and 0.37% at K=5, while RTL at K=3
stays under 1%.
**Consequence:** RTL baskets of K=3 are defensible (about 9 missed signals a
year). GG needs K=4 at R:R 1.0 and K=5 above it. Every figure assumes all seats
stay eligible; a paused, low-headroom or replaced seat lowers effective K, so a
spare seat matters most at small K.
**Reconsider if:** either strategy's rules, timeframe or R:R change.

---

## Account model

### 2026-08-17 — Peak tracks UNREALISED equity (NetLiquidation)

**Decision:** `floor = min(peak - dd, start + 100)` with `peak` = high-water mark
of NetLiquidation, matching `account_farming.py` (MAE-first, intraday).
**Reason:** The prop firm's trailing threshold ratchets on unrealised highs.
Using closed balance would understate the floor and overstate headroom — the one
error direction that actively hurts.
**Consequence:** A seat's headroom is **not** its P&L. A *winning* trade can cost
headroom if it gives back part of its MFE, because the floor rose and never falls.
Verified to the cent against a NinjaTrader trade export; worked examples in
`nt8/ROUTER_LOGIC.md`.

### 2026-08-19 — Drawdowns are per-seat and non-uniform

**Decision:** Live seats use 1500 / 1500 / 2000 / 2000 / 2000 / 2500, not a
uniform 2500.
**Reason:** The broker statement proves each one: for an unfrozen intraday seat,
`Auto Liquidate Peak Balance − Auto Liquidate Threshold Value` **is** the
drawdown. I originally assumed 2500 for all 50K accounts and misdiagnosed a
"$500 discrepancy" on account -14 as a data problem; the user corrected it.
**Consequence:** `make_peak_file.py` now enforces that identity and refuses to
write on mismatch. Raw-dollar headroom remains the correct cross-tier comparison.

### 2026-08-19 — Seed peak is the broker's Peak Balance column, used unmodified

**Decision:** `peak = "Auto Liquidate Peak Balance"`.
**Alternatives:** `threshold + dd` (used briefly and wrongly).
**Why rejected:** Equivalent only when the configured dd is correct; it hid the
dd error above. The Peak Balance column is the governing high-water mark directly.

### 2026-08-19 — End-of-day accounts are modelled as intraday

**Decision:** Accounts -12 and -13 are EOD at the broker but modelled intraday.
**Reason:** An intraday peak is always ≥ an EOD peak, so the modelled floor sits
at or **above** the real floor and headroom is understated, never overstated.
The script proves that inequality per row and reports the gap (+12.01, +64.83).
**Reconsider if:** PropFirm's EOD freeze threshold turns out to differ from
`start + 100`; only matters once those seats clear about +$2,600.

### 2026-08-18 — A seat with an unverified peak is never selected

**Decision:** `PeakSeeded` gates eligibility; peaks bootstrapped from whatever
equity happened to be present at startup do not count. Only seeded rows are
persisted back.
**Reason:** A peak that is too low puts the floor too low, making a damaged seat
look pristine and attracting the next trade. Fail closed instead.

### 2026-12-02 — Routers and strategies follow PropFirm legacy-account rules

**Decision:** Model the rules of PropFirm legacy PA accounts, including the 30%
negative P&L (MAE) limit. PropFirm 4.0 rules for newly sold accounts are out of scope.
**Reason:** The routed book trades legacy accounts, and PropFirm enforces the 30% rule
on them: the user has received several violation notices. Sources describing
PropFirm 4.0 do not apply. Rule text: PropFirm help centre, "Legacy 30% Negative P&L Rule
(MAE)".
**Consequence:** Static plans are not modelled; PropFirm no longer offers them.

### 2026-12-02 — The routing studies apply the 30% limit by default

**Decision:** `compare.py` (routed books and copying accounts),
`single_vs_staggering.py` and `signal_router.py` apply the 30% negative P&L limit
with the live router's formula (`account_farming.mae_limit`). Start-of-day
profit is the balance when the research-clock date changes (midnight there falls
in the CME break). A routed signal goes only to free seats whose limit covers its
stop risk; a copying account skips the trade; the every-candle single account
counts the stop risk of all its working and open contracts.
**Reason:** The live router enforces the limit (fidelity section, 2026-12-02).
Without it the studies let seats take trades the live book refuses and hide the
breaches behind PropFirm's notices.
**Consequence:** Results written before 2026-12-02 ignore the limit;
`--no-mae-limit`, `MAE_LIMIT = False` or `RouteCfg(mae_limit=False)` reproduce
them, and `results/mae_limit/RESULTS.md` shows what it changes. A copying skip is
approximate: the single-account stream cannot show the trade the EA would have
taken while flat. `dormancy.py` and `compare_caps.py` keep their own engines
without the limit. Not modelled: slippage beyond the stop, the 50% tier,
*Require headroom covers stop*.

---

## Fidelity to the original strategy

The overriding constraint: **nothing may suppress an entry the original strategy
would have taken.** Fill behaviour must match what `signal_router.py` measured.
One deliberate exception: PropFirm's 30% negative P&L limit (2026-12-02 below).

### 2026-08-24 — RealtimeErrorHandling stays `IgnoreAllErrors`

**Decision:** Revert the hardened `StopCancelClose`.
**Reason:** `StopCancelClose` flattens a live position at market on *any*
transient rejection, and the zero-band protective stop-limit is exactly the order
most likely to be rejected. The original chose `IgnoreAllErrors` deliberately.
**Consequence accepted:** errors are logged only; a rejected protective stop
leaves an unprotected position. This trades a platform fail-safe for fidelity.

### 2026-08-24 — Entry is re-priced IN PLACE, not cancelled and resubmitted

**Decision:** Revert to the managed API's in-place modification.
**Reason:** Cancel-then-resubmit opens a window with no working entry order, so a
fast move through the entry price is a missed fill the original would have taken.
That changes fill rate, which is the fidelity axis that matters.
**Consequence accepted:** the original's race returns — if the old price fills
before the modification lands, the fill can carry the newer candle's stop. See
the fill-identification decision below, which mitigates it without changing order
flow.

### 2026-08-24 — No strategy-level end-of-day flatten

**Decision:** Removed the 23:57 cutoff entirely; NinjaTrader's
`IsExitOnSessionCloseStrategy` handles it.
**Reason:** The user does not use it, and on coarse bar series it never reliably
fired anyway while still blocking entries.

### 2026-08-28 — Strategy session close precedes account Auto Close

**Decision:** Use NinjaTrader's built-in strategy session close 120 seconds before
a midnight session (23:58); retain account Auto Close at 23:59 as a backstop.
**Reason:** With the former 30-second lead, account Auto Close fired first,
submitted `External` exits and disabled strategies during lifecycle callbacks.
**Consequence:** End-of-day exit timing changes deliberately. Validate the new
ordering in live logs; do not move Auto Close earlier than the strategy owner.

### 2026-10-21 — A doji is never a signal

**Decision:** The routed strategies fire only on a strictly red (RTL) or strictly
green (GG) candle; a doji (close == open) is a non-signal bar. There is no switch.
**Reason:** Both MT5 EAs behind the study use strict tests (`c1 < o1`,
`c1 > o1`), so every measured figure excludes dojis. Measured separately
(`results/doji_study.md`): 678 dojis in 77,137 M30 bars (0.88%); traded alone,
355 trades netted +$24 after commission over 2020 – 2026-07, $0.07 a trade, with
yearly results alternating sign. An opt-in switch was built and removed on
2026-10-21 as complexity without an edge; a doji in both books would also have
opened RTL and GG at once.
**Reconsider if:** a combined-signal backtest (doji inside RR/GG, including its
re-pricing and run-cap effects) shows an edge.

### 2026-08-24 — No in-session disarming

**Decision:** Removed all runtime `startupBlocked` sites. The only things that may
withhold an entry are the router claim, the one-time startup preflight, and the
book quorum.
**Reason:** Seven separate disarm points suppressed entries the original would
have taken, and made a cash difference unattributable.
**Note:** the preflight flag was renamed `startupInterlocked` so it cannot be
confused with in-session disarming.
**Amended 2026-12-02:** the 30% negative P&L limit also withholds an entry (entry
below). It skips one candle and never disarms the seat.

### 2026-08-24 — Gap-skipped candles keep the working order's own setup

**Decision:** Keep the routed behaviour, which does **not** overwrite the shared
stop/R:R before the gap check.
**Reason:** The original overwrites them, so an old order filling later is
protected with a *newer* candle's stop — often above the fill, giving negative
risk with no guard. That is a defect, not a spec, and it is inconsistent with the
exported data where every trade's stop belongs to its own entry candle.
**This is a deliberate divergence from the original.** Do not "restore" it.

### 2026-12-02 — PropFirm's 30% negative P&L limit withholds entries

**Decision:** Skip a candle whose planned loss (candle range × point value ×
quantity) exceeds the seat's 30% limit, before re-pricing or routing; the router
never selects a seat whose limit is below the planned loss. Limit formula:
`PropRouter.MaeLimit`, explained in `nt8/README.md`.
**Reason:** An PropFirm legacy-account rule (Account model, 2026-12-02); repeated
breaches bring warnings and restrictions. With one contract per seat, skipping is
the only compliant choice short of changing the stop.
**This is a deliberate exception to the fidelity constraint.** Do not remove it
to match `signal_router.py`.
**Consequence:** Live trading diverges from the original strategy on large
candles: the seat skips, or the signal goes to the next seat by headroom, and a
too-large candle cancels the earlier pending entry as a gap or run-cap rejection
does. The routing studies apply the same limit (Account model, 2026-12-02).
PropFirm's 50% tier (profit at double the safety net) is not used. Known gaps are
listed under the README's unresolved limitations.
**Amended 2026-12-03:** the standalone strategies in `RT30_min_nt8_standalone`
(RR, GG and their VWAP variants) apply the same limit, from two new settings:
Account starting balance and Account trailing drawdown. Neither has a default.
Until both are set, every candle is skipped and an alert is raised, because a
wrong default would silently set the wrong limit. The check runs before a candle
overwrites the working entry's stop. A skipped candle therefore never binds an
older order to its own, too distant stop. Details: `MAE_LIMIT.md` in that project.

---

## Routing modes and operation

### 2026-08-18 — Routing modes renamed; none is a dry run

**Decision:** `Off/Shadow/Live` → `Unrouted / UnroutedLogOnly / Routed`, default
`Routed`.
**Reason:** "Shadow" read as "paper trading". It is not — every mode submits real
orders; the mode only controls whether the router may veto. The old default was
the dangerous one; `Routed` fails closed because an unseeded seat trades nothing.
**Consequence:** to trade without real orders, use simulation accounts — one
distinct account per seat.

### 2026-08-18 — There is no live "shadow" step

**Decision:** Abandoned the "run UnroutedLogOnly on the live book first" rollout.
**Reason:** The manifest fingerprint includes all 24 window R:R values, so charts
with different window splits cannot register into one book and produce no
preview. And with identical all-window configs an unrouted mode means six copies
of every signal. There is no configuration where an unrouted mode gives a
meaningful preview on the live book.
**Consequence:** `UnroutedLogOnly` is a Playback/sim diagnostic only. Peak/floor
verification is done offline by `make_peak_file.py --check` instead.

### 2026-08-19 — Book ID namespaces the peak file

**Decision:** `peaks_<BookId>.csv`; Book ID restricted to `[A-Za-z0-9_-]`.
**Reason:** Per-book state keeps a Playback book from writing into the live
book's peaks. The charset restriction makes the filename sanitiser a no-op, so a
Book ID can never silently map to a different filename.

### 2026-10-15 — GG gets its own router, generated from the RTL one

**Decision:** GG runs on `PropRouterGG.cs`, a separate router class, rather than as
another Book ID on `PropRouter`. `PropRouterGG.cs` and the routed GG strategy are
*generated* by `nt8/gg_sync.py` from the RTL sources and never edited by hand.
**Reason:** User decision: leave the working RTL router untouched and isolated
while GG is trialled; pooling across strategies may follow once both are proven.
Generating instead of copying makes every RTL fix reach GG and makes drift
detectable (`python gg_sync.py` exits 1).
**Consequences** (each prevents a defect a plain copy would have had):
- Router types are GG-suffixed (`PropRouterGG`, `SeatStatusGG`,
  `PropRouterModeGG`, ...), not merely namespaced: NinjaTrader serializes
  strategy properties, and two enums sharing a simple name break that.
- State folder `Documents\NinjaTrader 8\PropRouterGG`, so peak files, routing logs
  and blocked-order lists cannot collide with RTL's even under the same Book ID.
- The in-router "one account, one book" check cannot see into another router
  class, so `PropRouterGG.Register` refuses any account listed in an RTL peak file
  and fails closed if those files cannot be read. The guard is GG-side only, so
  RTL stays unchanged; a collision always stops GG and never double-books an
  account. `make_peak_file.py` enforces the same rule across all seat tables.
- The RR→GG strategy transform mirrors **every** Close/Open comparison. The
  standalone transform in `RT30_min_nt8_standalone/verify_stop_timeout.ps1`
  replaces two literal lines; applied to the routed source it would miss two of
  three comparisons (the rejected-signal cancellation and the not-a-signal early
  return), leaving GG cancelling its entries on red candles. `gg_sync.py`
  refuses to run if an `Open[...]` use is not a recognised comparison, and
  self-tests the transform against the standalone RR/GG pair.

### 2026-10-15 — Statement rows outside the selected book are skipped, not rejected

**Decision:** `make_peak_file.py` builds one book from a statement that may list
every account; rows of other books, and accounts in no book, are skipped and
printed.
**Reason:** One PropFirm export covers every account across the RTL and GG books.
Rejecting unknown rows forced hand-editing the statement, which the tool exists
to prevent. Safety is unchanged: every seat of the selected book must still be
present and pass every check, so a typo in a seat table still fails as a missing
seat.

### 2026-08-28 — Live policy remains `max_headroom`, not `protect_frozen`

**Decision:** Keep the NT8 selection key
`(-headroom, trades_taken, instance_id)`, which is the selected
`signal_router.py` `max_headroom` policy. `protect_frozen` remains a research
alternative, not the reference implementation.
**Reason:** The generated R=1/K=6 comparison gave `max_headroom` a holdout
cashout of $17,609.60 versus $9,753.35 for `protect_frozen`, with zero versus
three replacements; the five overlapping selection episodes also favored
`max_headroom` ($960 median versus -$1,600). More importantly, retained profit on
a frozen account is real headroom: if no payout is taken, avoiding that seat can
push trades onto less-capitalized accounts.
**Consequence:** Withdrawals are a separate operational/economic decision. A
payout lowers current equity and therefore naturally lowers that seat's
`max_headroom` priority; do not change the router merely to imitate a payout that
has not occurred.

### 2026-08-28 — Withdrawal policy must be evaluated inside fixed-R routing

**Decision:** Do not apply an `account_farming.py` withdrawal winner directly to
the live routed book. Extend the completed-trade routing simulator so withdrawals,
cash and dynamic seat purchases run around the selected `max_headroom` allocator
while R remains fixed.
**Reason:** The scripts share `Rule`, `Harvest` and `step`, but their book runners
answer different questions. `account_farming.run_book()` copies each trade to
every live seat, so acquiring seats also raises exposure. `signal_router.py`
separates R from K correctly, but starts with a fixed homogeneous K and uses
withdrawals only to replace dead seats. Neither existing runner represents the
current six mixed seats growing through payouts.
**Consequence:** Withdrawal amount, retained cushion and purchase cadence must be
optimized jointly with routed seat selection, current seat states, payout rules
and actual offer availability. Intermittent Legacy offers are valid purchase
opportunities and must be represented as time-varying inventory, not assumed
always available or permanently unavailable.

---

## Failure handling

### 2026-08-25 — Stuck `Pending` and `InPosition` self-heal from broker state

**Decision:** Each bar, if a seat is not `Free`, no submission is in flight, both
`PositionAccount` and `Position` report flat, and a scan of `Account.Orders`
finds no live order of ours, release the seat to `Free` after a grace period and
repair the cached flat flag.
**Reason:** Both were **one-way latches**. `Pending` could be stranded by a null
or throwing submission; `InPosition` was cleared only via a cached bool set by a
single callback. On 2026-08-26 all six seats were latched `InPosition` while every
account was flat — `eligible=0/6` — and the book was silently dead from 15:31.
**Consequence:** status is now derived from authoritative broker state, not
trusted from a latch.

### 2026-08-26 — Fills are identified by the ORDER's limit price

**Decision:** Match the filled order to its candle using
`execution.Order.LimitPrice`, not the fill price.
**Reason:** A buy stop-limit fills at its limit **or better**. A price-improved
fill (observed: order 29262.25, filled 29259) matches no candle and triggered a
false "no candle matches" warning. The order carries the latest re-priced value,
so it identifies the candle exactly — and it also resolves the two genuine
stale-binding cases correctly.
**Related:** an explicit setup always overwrites the order's binding, because
in-place re-pricing means the newest candle's stop must replace the old one.
Sticky binding was correct under the abandoned cancel-and-resubmit design and is
exactly wrong now — it produced one emergency exit and one silently wrong stop.

### 2026-08-26 — Orphaned `Unknown` orders: acknowledge by specific id

**Decision:** `Acknowledged orphan order IDs` takes a `;`-separated list of order
ids. The bypass applies only to state `Unknown`, only when the account is flat,
and only to a listed id.
**Alternatives:** a blanket boolean (tried first).
**Why rejected:** a blanket bypass would silently ignore a *future* orphan that
was genuinely live, letting a seat start and duplicate exposure.
**Also:** the router attempts to write the id to `blocked_orders_<BOOK>.csv` the
moment the interlock fires, because the Output window is volatile. A disk failure
must never weaken the interlock. A failed write returns no path and the startup
message explicitly tells the operator to copy the id; it must never claim the
intended path was saved. **Never delete `db\NinjaTrader.sqlite` to clear one stale
record** — that destroys order and trade history for every account.
**Leave acknowledged ids in place** until startup reports they no longer match;
the record does not clear on restart, so removing one re-blocks the seat.

### 2026-08-28 — Runtime orphan handling must equal startup handling

**Decision:** `HasLiveOrderOnAccount()` ignores an order only under the exact
startup exception: the authoritative position view is flat, state is `Unknown`,
and the specific id is acknowledged.
**Reason:** Counting a known dead record as live defeats `Pending` / `InPosition`
self-heal, but any broader exception can release a seat with real exposure.

### 2026-08-28 — External flatten is reconciled from account truth at termination

**Decision:** During `State.Terminated`, publish `Free` and unregister when
`PositionAccount` is flat, the account order collection contains no active order
of this strategy, and no entry submission is in flight. Do not require the
strategy `Position` cache to have received its final callback.
**Reason:** NinjaTrader account Auto Close can flatten with `External` orders and
disable the strategy in the same event burst. The strategy position can remain
stale even though the account is already flat. Conversely, an in-flight entry
must keep the reservation fail-closed.
**Consequence:** This changes lifecycle cleanup only. It does not submit, cancel
or alter an entry, stop or take-profit order. If account truth is not yet clear,
the reservation remains and the warning requires broker verification plus a full
NinjaTrader restart.

### 2026-11-12 — An outside close must be PROVEN before exits halt

**Decision:** The routed "position closed outside the strategy" check needs the
account connected plus two agreeing reads (`PositionAccount` and
`Account.Positions`) for 3 s, and it runs before the stop-timeout fallback cancels
anything. A missing, failed or conflicting read proceeds with the market exit.
**Reason:** On 2026-11-12 (seat 3, account 15) `PositionAccount` read Flat 0 while
the account was long; the old check ran after the stop was cancelled, halted, and
left the long unprotected ~2 h until a manual stop. Exit-safety events now also go
to NinjaTrader's log (halt = `LogLevel.Alert`), because the Output window alone
left no trace in the log files.
**Consequence accepted:** if the account really is flat but one read is broken,
the fallback sells and can open a short. A naked long was the worse failure.

---

## Corrections worth remembering

Two "discrepancies" I reported were my own reconstruction errors. Both cost time.

### 2026-08-26 — Headroom reconstructed without the peak ratchet

I flagged two exits as not reconciling with their stop or target. They
reconciled exactly once the floor ratchet was included. Do not reconstruct equity
from headroom assuming `floor = start - dd`; that only holds before a seat has
ever been in profit.

### 2026-08-26 — A "stop that did not fill" that filled exactly

I inferred from headroom that a stop had been missed by 25 points, and suggested
it might be the zero-band stop-limit risk materialising. The Control Center log
showed it filled at its exact price for exactly −$40. **Check the Control Center
log and the routing CSV before diagnosing from the Output window.**
