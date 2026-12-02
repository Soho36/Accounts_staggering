# How the router decides — read this before judging a log

The one-line rule is "send the signal to the account with the most headroom".
Everything below is the nuance around that sentence, written so a log that looks
wrong can be checked against what the router is actually supposed to do.

## The rule

```
floor    = min(peak - drawdown, start_balance + 100)
headroom = equity - floor
need     = R - (seats currently holding an unfilled entry order)
winners  = sorted(eligible_free_seats,
                  key = (-headroom, trades_taken, instance_id))[:need]
```

`equity` is NetLiquidation, so an open position moves a seat's headroom tick by
tick. `peak` only ever rises.

## Seat states, and what each means for allocation

| State | Meaning | Counts against R? | Can win a signal? |
|---|---|---|---|
| **Free** | flat, no working entry order | no | **yes** |
| **Pending** | entry order working, not filled | **yes** | no |
| **InPosition** | filled, stop and target live | **no** | no |

Those three rows are the whole design. Two of them surprise people.

### Pending counts against R — so one working order blocks the book

With `R = 1`, a seat holding an unfilled entry order makes `need = 1 - 1 = 0`,
so every other seat is told `winners=[none]`. That is correct: the system wants
one copy of the signal, and a copy is already offered to the market. When a later
red candle arrives, the Pending seat **re-prices its own order in place** and no
new claim is made.

In the log this looks like a run of:

```
[Long1_1] not routed here — not selected; headroom=1500.00; winners=[none]
[Long1_6] Submitted BUY STOP-LIMIT @ 29331 (re-priced working entry)
```

Seat 6 is not "winning again". It is carrying the same offer at a new price.

### InPosition does NOT count against R — so simultaneous positions are normal

A seat that has already filled is busy with an *earlier* signal. It is invisible
to the router, and it does not reserve any part of `R`. So the next signal goes
to a different free seat, and the book ends up holding two positions at once.

This is the entire reason `K > R`. `R` is copies **per signal**; it is not a cap
on open contracts across the book. Overlapping signals are exactly what the extra
seats exist to absorb — the study measured a peak of 5 simultaneous open signals,
which is where `K >= 5R` comes from.

Worked example from the 5-minute Playback log:

```
22:23:16  seat 6 fills          -> seat 6 InPosition
22:35:00  new signal            -> book 6:2077.50(InPosition) 4:2000 5:2000 3:2000(Pending)
          seat 6 is skipped (busy), seat 3 wins on headroom
22:35:59  seat 3 fills          -> seats 3 AND 6 both hold positions
22:40:00  seat 6 reaches 1R and submits its target
```

Two open contracts, `R = 1`, and nothing is wrong. If you ever want a hard cap on
total open contracts, that is a **separate** risk governor — the router does not
provide one, by design, because the study did not model one.

## How long an entry order lives

An entry order stays working until one of these happens:

- **A new valid signal candle** re-prices it in place to that candle's high/low.
  This is a continuation, not a new copy, and does not consume a router slot.
- **A non-signal bar** (for RTL a green or doji candle) leaves it untouched,
  matching the standalone strategy and MT5.
- **A signal candle that is rejected** - run cap exceeded, invalid R:R or candle
  risk, or a gap above the entry - cancels it:
  `⏱ Entry from <time> invalidated by rejected red signal → cancelling pending order`.
- **25 minutes after the price first traded through the entry without a fill**,
  it is cancelled: `Entry timeout after 25 minutes: cancelling ...`. The clock
  starts at the first observed trigger, not at the bar open.
- **The trade window closes.**

The order is never converted to a market buy. Until its cancellation is
confirmed the seat stays `Pending`, and at R=1 a single `Pending` seat blocks the
entire book. GG behaves identically with the colours swapped.

**Why the 25-minute expiry exists.** On 2026-09-03 a 15:00 entry on seat 1 was
jumped over without filling and then sat working at a stale 29174 for nearly
three hours, holding the book `Pending`. A first fix expired every entry after
one bar, but the standalone strategy and MT5 keep a pending entry across
non-signal bars, so it was replaced: the trigger-based 25-minute expiry cancels a
jumped-over entry without that divergence.

**Never cancel a strategy's entry order by hand.** Doing so on 2026-09-03 left
NinjaTrader's managed entry tracking for that signal name unable to accept
another entry: every later submission returned `⛔ entry API returned no Order
object` for the rest of the session. If it happens, restart that one strategy
instance (disable and re-enable the chart) - a peak-file reseed will not help.

## Eligibility — a Free seat can still be skipped

A seat only competes if **all** of these hold:

- the book is ready: every expected seat registered, matching manifest, none stale;
- the seat is `Free`;
- its account is connected;
- its peak came from the seed file (never bootstrapped from current equity);
- `headroom > 0`;
- this candle's planned loss fits the seat's 30% MAE limit (`nt8/README.md`);
- with *Require headroom covers stop* enabled, `headroom >= this candle's stop risk`.

If the book is not ready, **nobody** trades. That is fail-closed and deliberate.

## Tie-breaks

`(-headroom, trades_taken, instance_id)` — highest headroom, then fewest trades
taken, then lowest Instance ID. Identical to `signal_router.py`.

With a fresh book every seat sits at exactly its drawdown, so the ranking is
decided purely by drawdown size and the largest-drawdown seat takes everything
until it loses the difference:

```
6:2500  3,4,5:2000  1,2:1500
```

Seat 6 keeps winning until it is down $500, then seats 3/4/5 take over. That is
concentration, not a fault. The live book behaves the same way.

## Reading a decision line

```
✅ routed here — selected; headroom=2126.00; winners=[6];
   book 6:2126.00(Pending) 4:2000.00 5:2000.00 3:1949.50(InPosition) 1:1500.00 2:1500.00
```

- `headroom=` is this seat's own value.
- `winners=[...]` is the allocation for this bar, cached so all six agree.
- `book ...` is the full ranking, printed once per signal by the winner only.
  A bare number is Free; `(Pending)` and `(InPosition)` are tagged.

The full per-seat record — equity, peak, floor, headroom, frozen, seeded,
trades — is written to `PropRouter\routing_<BOOK>_<yyyymmdd>.csv`, one row per
seat per decision. That file, not the Output window, is the thing to analyse.

Render it rather than reading the CSV by hand:

```bash
python routing_report.py ".../PropRouter/routing_SIM_20260820.csv"
```

That writes one self-contained HTML file: headroom per seat across the session
with routed decisions marked, an equity-against-floor panel per seat that makes
the ratchet visible, the full decision table, and a seat summary carrying the
identity `change in headroom = change in equity - change in floor`.

## Things that look like bugs and are not

| Observation | Why it is correct |
|---|---|
| Two accounts hold positions at once | `InPosition` does not consume `R` |
| `winners=[none]` while a seat has a working order | `need = R - pending = 0` |
| One seat wins many signals in a row | It genuinely has the most headroom |
| A seat is skipped although it is flat | Book not ready, another seat ranks higher, or the candle's planned loss exceeds its 30% MAE limit |
| A busy seat prints no red-candle line | It returns early while in a position |
| `unregister refused while seat status is InPosition` | The seat holds real broker exposure; the reservation is retained on purpose |

## Things that ARE worth investigating

- A fill whose printed `Stop=` does not match the candle identified by the
  execution order's reported limit/stop price.
- Any `⚠️ bound setup was stale` or `⛔ cannot identify the candle` line.
- `⚠️ releasing an unbacked Pending reservation` — normally means a submission
  never reached the broker.
- `⚠️ releasing an unbacked InPosition reservation` — means the cached latch
  disagreed with flat broker/strategy state and needs root-cause investigation.
- `⛔ PEAK NOT SEEDED` on any seat.
- `⛔ STARTUP INTERLOCK` on any seat — it disarms the whole book, not just that seat.

## Why headroom falls by more than the trade lost

This is the single most confusing thing in the log, and it is the mechanic the
whole study is about.

`equity` is NetLiquidation, so it includes **unrealised** profit, and `peak` is a
high-water mark that only ever rises. An open trade that goes into profit
therefore raises the peak, which raises the floor — permanently. Giving that
profit back does not lower the floor again.

    headroom lost  =  realised loss  +  unrealised profit given back

Two worked examples from the 5-minute Playback log, both verified against the
NinjaTrader trade export:

**Seat 3 — a losing trade that cost more headroom than it lost.**

```
entry 29310.50 -> exit 29290.50 (StopLimit_3)   realised -40.00, MFE +50.00
peak ratchets 100000.00 -> 100050.00   (the +50.00 unrealised high)
floor          98000.00 ->  98050.00
equity after the stop-out                        99960.00
headroom = 99960.00 - 98050.00 =                  1910.00   <- matches the log
```

The stop filled exactly at its price for exactly -$40. The extra $50 of headroom
was consumed by the floor ratcheting on profit the trade never kept. NinjaTrader
reports this as ETD (End Trade Drawdown) = $90.00 = MFE $50 + loss $40.

**Seat 4 — a WINNING trade that still cost headroom.**

```
entry 29294 -> target 29305.25                   realised +22.50, MFE +30.50
peak ratchets 100000.00 -> 100030.50
floor          98000.00 ->  98030.50
equity after the win                            100022.50
headroom = 100022.50 - 98030.50 =                 1992.00   <- matches the log
```

Up $22.50 on the trade, down $8.00 of headroom, because the floor rose $30.50 and
$8.00 of that was given back before the exit.

So: **a seat's headroom is not its P&L.** It falls on give-back as well as on
loss, and it only rises when equity makes a genuinely new high above the previous
peak. Reconstructing equity from headroom without accounting for the ratchet will
mislead you — assume `floor = start - dd` and every seat that has ever been in
profit will look worse than it is.

Until a seat's floor freezes (`peak >= start + dd + 100`), maximising MFE
give-back is the fastest way to burn a container without losing a single trade.

## Two routers: RTL and GG

RTL charts register with `PropRouter`; GG charts with `PropRouterGG`. They are
separate registries with separate state folders (`PropRouter\` and
`PropRouterGG\`), so the same Book ID in both would still be two unrelated books.
Everything on this page applies to each router on its own: a GG decision never
looks at an RTL seat, and the reverse.

Both books number their seats from 1, so GG order names and log tags carry a
`GG_` prefix: `[GG_Long1_1]` is GG seat 1, `[Long1_1]` is RTL seat 1. The same
goes for `GG_StopLimit_`, `GG_RR_Limit_`, `GG_StopTimeoutExit_` and
`GG_InvalidStopExit_`.

An account can sit in only one book across both. If a GG seat's account is listed
in any RTL peak file, GG refuses to register it:

```
account 'PA-PROP-...' is an RTL router seat (listed in ...\PropRouter\peaks_LIVE.csv);
one account is one drawdown container and cannot trade in both the RTL and GG routers
```

That GG book then never reaches quorum, while RTL trades normally. Fix the seat
tables in `make_peak_file.py`, which refuses the same overlap, and reinstall. A
stale peak file left in the RTL folder, such as an old `peaks_SIM.csv`, also
counts; move it out if its book is retired.

## Temporarily excluding one account (payout requests)

Set **`Seat paused` = true** on that one chart, then disable and re-enable that
strategy. Nothing else changes.

- No new peak file. Peaks belong to accounts, not to book membership.
- No change to any other chart's settings.
- No change to `Expected seats`, and **no Instance ID renumbering**.

The paused seat stays registered, seeded, fresh and counted toward quorum, so the
other five keep trading normally. It is simply never selected. Decisions report
it:

```
READY R=1 pending=0 need=1 eligible=4/6 blocked=0 PAUSED=1
book 1:3287.56(PAUSED) 2:2694.58 6:2227.41 4:1810.77 5:1542.25 3:296.15
```

Set it back to false and re-enable to resume.

**Do not instead disable the chart.** Quorum requires every Instance ID from
`1..ExpectedSeats` to be registered, so removing one seat stops the *entire*
book, not just that account.

**A paused seat still finishes what it started.** An open position keeps its stop
and target and is managed to completion, and a working entry order it already
owns still counts against `R`. If the balance must not move at all, pause it and
wait until it is flat before submitting the payout request.

## Orphaned orders after a crash

If the machine hangs or NinjaTrader dies with a working entry order, NT8 may keep
a record of that order in state **`Unknown`** - it could not reconcile it. Such a
record can persist across ordinary restarts and cannot be cancelled when the real
order is gone. Re-seeding the peak file does nothing, because this has nothing to
do with peaks:

```
[Long1_1] STARTUP INTERLOCK - existing non-terminal order 'Long1_1' (Unknown)
          id=<order id> qty 1 filled 0 from 26.08.2026 01:03:57 ...
```

**One blocked seat stops the entire book.** The other five register and seed
normally, but quorum needs all six, so nothing trades anywhere.

The router makes a best-effort attempt to save the id when the interlock fires,
to

```
Documents\NinjaTrader 8\PropRouter\blocked_orders_<BOOK>.csv
```

one row per order. If the write fails, the interlock explicitly says that the id
was **not** saved and tells the operator to copy it from the Output window; it no
longer prints an intended path as though the file existed. A saved path is still
worth verifying before closing the window. Without a saved id, recover it from
NinjaTrader/the broker records; never delete `db\NinjaTrader.sqlite`, which
rebuilds the database and destroys order, execution and trade history for every
account.

To clear it:

1. Confirm at the broker that no such order is live and the account is flat.
2. Take the `id=` value from the interlock message, or from
   `blocked_orders_<BOOK>.csv` if the window is gone.
3. Paste it into **`Acknowledged orphan order IDs`** on that one chart. Several
   ids are separated with `;`.
4. Re-enable the strategy. It prints `ACKNOWLEDGED ORPHAN` naming that id, and
   registers.

**Leave the id in place while the record still exists.** The check runs fresh at
every startup, so emptying the field while NinjaTrader still holds the record
re-blocks the seat immediately.

You do not have to guess when it is safe to remove. Once NinjaTrader drops the
record - normally at the next session rollover, or when the broker finally
reports a terminal state - the strategy says so on startup:

```
[Long1_1] ✅ Acknowledged orphan id(s) no longer match any order on PA-PROP-XXXXXX-09:
          <id>. The record has cleared, so you can remove them from
          'Acknowledged orphan order IDs'.
```

Until that line appears, leave it. After it appears, clearing the field is
tidiness rather than safety - a stale id matches nothing and does nothing. Either
way a future orphan has a different id and still blocks correctly.

The same narrow exception is applied by runtime seat self-healing: only
`Unknown` + flat + the exact acknowledged id is ignored. An unacknowledged id, a
different id, a non-`Unknown` active state, or any non-flat position keeps the
seat reserved.

### Two different checks - do not confuse them

| Question | Where to look |
|---|---|
| Is it **safe to acknowledge**? | The **broker's** order book. Nothing of ours may be live. |
| Can I **remove the id** without re-blocking? | NinjaTrader's **Orders** tab / the startup message. |

The order being absent from the broker is exactly the situation that produces
state `Unknown` in the first place - NinjaTrader asked, got nothing that
reconciled, and kept its own record. So a clean broker book authorises the
acknowledgement, but it does **not** mean the block is gone. The blocking record
lives in NinjaTrader, not at the broker.

Remove the id only once NinjaTrader itself no longer lists that order, which the
startup message reports for you.

The bypass is deliberately narrow. It applies only to state `Unknown`, only when
the account position is flat, only to an id you listed, and never to an order in
a genuinely live state such as `Working` or `Accepted`. It is not part of the book
manifest, so setting it on one chart does not force the other five to match.

Current source limitation: this rule is applied by startup validation, but the
runtime self-heal scan still counts the acknowledged `Unknown` record as live.
Until the TODO is fixed, that record can prevent a stranded status from healing.

## Shutting down with open positions

Disabling the strategies while a seat is `InPosition` leaves the position and its
protective stop live at the broker (`CancelExitsOnStrategyDisable=False`), and
the router refuses to release the seat.

The next startup will then **refuse** that seat, because the preflight requires a
flat account with no live orders of ours. Flatten and cancel manually before
restarting, or that seat stays out of the book and the quorum never completes —
which stops the whole book.
