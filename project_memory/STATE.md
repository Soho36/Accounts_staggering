# STATE

*Describes now. Rewrite it; do not append history.*
Last updated: 2026-08-28

## Current status

The six-seat live book (`Book ID = LIVE`) runs the routed strategy on funded PropFirm
accounts under close observation. The offline study is complete and unchanged.

**Working:**

- Allocation: `max_headroom` with the study's tie-breaks; decisions cached per
  bar so all six instances agree.
- Seeding: `make_peak_file.py` derives and verifies all six peaks from the broker
  statement, reproducing the broker's cushion to the cent for every seat with a
  published threshold.
- Analysis: `routing_report.py` renders a routing log as a self-contained HTML
  session report.
- Router regression suite: 16/16.
- Python regression suite: 24/24.

**Live book seats** (drawdowns are non-uniform):

| Instance | Account | start | dd | broker rule |
|---:|---|---:|---:|---|
| 1 | PA-PROP-XXXXXX-09 | 25000 | 1500 | intraday, frozen |
| 2 | PA-PROP-XXXXXX-10 | 25000 | 1500 | intraday, frozen |
| 3 | PA-PROP-XXXXXX-12 | 50000 | 2000 | end-of-day |
| 4 | PA-PROP-XXXXXX-13 | 50000 | 2000 | end-of-day |
| 5 | PA-PROP-XXXXXX-14 | 50000 | 2000 | intraday |
| 6 | PA-PROP-XXXXXX-15 | 50000 | 2500 | intraday |

Simulation book (`SIM`) mirrors the live drawdown mix on six distinct sim
accounts at 100000 start.

## Current work

The 27 August live session ran smoothly overall and confirmed routing/order flow,
but exposed stale `InPosition` status after exits and an account-level Auto Close
race at 23:59. Current source now:

1. derives flatness live from both `Position` and `PositionAccount` on every
   status derivation instead of trusting the cached callback flag;
2. applies the exact same flat + `Unknown` + exact-id orphan acknowledgement at
   startup and during runtime self-heal;
3. reports blocked-order persistence failure truthfully (empty path plus an
   explicit copy-the-id warning); and
4. reconciles shutdown from account position/order truth when NinjaTrader flattens
   externally, without changing any entry, stop or profit-taking order rule.
5. closes through NinjaTrader's strategy session-close handling 120 seconds before
   midnight (23:58), leaving account Auto Close at 23:59 as the backstop. The user
   has compiled and started this revision; end-of-session logs are pending.

The router suite is green and the user has compiled the current NinjaScript. The
new live session must now confirm the lifecycle changes.

## Known issues

**Blocking**

- *(needs live confirmation)* Whether live flatness derivation clears every stale
  `InPosition` / `Pending` latch. Watch for `⚠️ releasing an unbacked ...
  reservation`; that means a callback latch still formed but was recovered.
- *(needs live confirmation)* Strategy session close is now 23:58 and account
  Auto Close remains 23:59. Confirm the strategy owns cancellation/flattening,
  all six leases release, and Auto Close does not need to intervene.

**Live-release blockers** (also listed in `nt8/README.md`)

- Zero-band protective stop-limit (`stop == limit`) has no tested mitigation for
  a gap through the level. One suspected instance turned out to be a clean fill,
  so this is unproven rather than disproven.
- No independent hard risk governor: the router vetoes new entries but does not
  flatten on a floor breach or cap aggregate open loss.
- Errors are not fail-safe by design (`IgnoreAllErrors`); see `DECISIONS.md`.

**Operational**

- Startup on 27 August reported orphan `id=2870535822` no longer matches any
  order. It can be removed from Instance 1's *Acknowledged orphan order IDs* field.
- `peaks_LIVE.csv` is no longer in the repo folder; the live copy in
  `Documents\NinjaTrader 8\PropRouter\` is authoritative.
- `nt8/Broker_statement.csv` has been re-exported with fresh balances; a stale
  hand-edited test value was removed.
- Physical workspace: `I:\PycharmProjects\Accounts_staggering\`. Windows tools may
  display the compatibility/junction path
  `C:\Users\Liikurserv\PycharmProjects\Accounts_staggering\`; it is not a second
  checkout. The venv itself points to a separate, missing AppData Python 3.9 base
  installation; system Python 3.12 lacks NumPy/Pandas. The recorded 24/24 Python
  result is the last known result, not a rerun from 28 August. The independent C#
  router suite is unaffected.
- Legacy evaluations are observed to become available intermittently despite
  general public retirement language. Future purchase modeling must use the
  offers actually available at each decision time, not a permanent yes/no flag.
- Withdrawal modeling is not yet live-book-valid. `signal_router.py` shares the
  per-seat `account_farming.py` mechanics, but its fixed homogeneous K plus
  replacement-only cash loop omits staggered growth from the current six mixed
  seats. The standalone farming runner couples every added seat to more exposure,
  which violates the routed book's fixed-R premise.

## Next steps

1. Confirm all six seats registered in the new session and a completed trade
   returns its seat to `Free` without the acknowledged orphan blocking runtime
   self-heal.
2. Inspect the new session's end-of-day logs: verify the 23:58 strategy close
   completes before 23:59 account Auto Close and all six leases release.
3. Run a full session and render it with `routing_report.py`; confirm no seat
   latches and no unexplained `⚠️`/`⛔` lines.
4. Extend the completed-trade routed simulator with the current six seat states,
   dynamic K, constrained withdrawals, a cash pot and intermittent product offers;
   then select a payout/replacement rule without changing R.
5. Replay live decisions through `signal_router.py` using its selected
   `max_headroom` policy and confirm the chosen seat matches on every decision.
6. Address the zero-band stop-limit gap before any live-ready claim.
