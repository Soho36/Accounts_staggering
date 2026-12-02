"""One account that takes every RTL and GG contract versus routed books of one-contract seats.

Trades are the verified native MT5 every-red and every-green runs of MT5_Redgreen_tester
(one independent MNQ contract per red / green M30 breakout, own stop at the candle low,
own 1R close exit, session flatten). Both runs are unfiltered: all windows, no run cap,
no VWAP gate.

Every contract is replayed on the tester's own quote path, four quotes per minute
(open, low, high, close for a rising minute, else open, high, low, close), on the quote
where MT5 filled and closed it. So an account holding several contracts sees their open
profit and loss move together, quote by quote.

Account rule as in staggering_vs_copying/compare.py: trailing drawdown on the unrealised
peak, floor frozen at start + $100, $1.05 round turn charged at exit, $200 per account.
Simplified payouts (same as compare.py): when flat with balance >= start + $1,600 and a
close on 8 days since the start or the last payout, take everything above start + $1,100
in $500 blocks. A blown account is replaced at once at the quote it died, unless the
`replaced` column says otherwise.

PropFirm's 30% negative P&L limit (account_farming.mae_limit) applies: an account may take a
contract only if its stop risk, plus the stop risk of the account's contracts still working
or open, is at most 30% of the account's start-of-day profit, or 30% of the drawdown while
that profit is below the Safety Net ($450 at $1,500). No contract spans two trading days.
--no-mae-limit (or MAE_LIMIT = False) reproduces the results from before 2026-12-02.

Approaches
    single   one account takes every contract of both strategies that the 30% limit allows;
             contracts open at a liquidation are lost, later fills go to the new account
    routed   a book per strategy, K seats each; a signal goes at its order submission to
             the free seat with the most headroom (ties: fewest trades, lowest id) among those
             whose 30% limit covers its stop risk; a seat holds one order or contract at a
             time; no such seat = missed

Usage (MT5_Redgreen_tester venv, which has the minute cache):
    python single_vs_staggering.py
"""
import argparse
import functools
import heapq
import sys
from pathlib import Path

import numpy as np
import pandas as pd

RESEARCH = Path(r"I:\PycharmProjects\MT5_Redgreen_tester")
sys.path.insert(0, str(RESEARCH / "python"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import rtl_weekly_engine as e  # noqa: E402
import account_farming as af  # noqa: E402

RUNS = {"RTL": RESEARCH / "Reports/rtl_every_red_independent_20261126/verified_trades.csv",
        "GG": RESEARCH / "Reports/gg_every_green_independent_20261126/verified_trades.csv"}
CACHE = RESEARCH / "Reports/rtl_weekly_flatten_20261027/minutes.npz"
OUT = Path(__file__).resolve().parents[2] / "results" / "single_vs_staggering"
QUOTE = {0: 0, 20: 1, 40: 2, 59: 3}     # usual second of the minute -> quote index (e.TICK_SECONDS)
FROZEN, FEE = 100.0, 200.0
ONE, BOOK = "One account, every contract", "Routed, RTL 3 + GG 3 seats"
QUOTES = TMIN = DATES = None
MAE_LIMIT = True                        # default for single()/routed(): apply the 30% limit


# ------------------------------------------------------------------ data ----
def load():
    bars = e.load_minutes(CACHE)
    tmin = bars["day"] * 1440 + bars["minute"]
    lowfirst = e.low_first(bars["o"], bars["c"])
    o, h, l, c = (bars[k] for k in "ohlc")
    quotes = np.where(lowfirst[:, None], np.c_[o, l, h, c], np.c_[o, h, l, c]).ravel()

    def minute(seconds):
        i = np.searchsorted(tmin, seconds // 60)
        assert (tmin[i] == seconds // 60).all()
        return i

    def first_quote(i, reached, after=None):
        """Position of the first quote of minute i whose price satisfies reached, optionally after a position."""
        pos = i[:, None] * 4 + np.arange(4)
        ok = reached(quotes[pos])
        if after is not None:
            ok &= pos > after[:, None]
        assert ok.any(axis=1).all()
        return pos[np.arange(len(i)), ok.argmax(axis=1)]

    frames = []
    for book, path in RUNS.items():
        t = pd.read_csv(path)
        t["book"] = book
        t["submitted"] = pd.to_datetime(t.submitted)
        t["sp"] = minute(t.submitted.to_numpy("datetime64[s]").astype("int64")) * 4
        # A buy stop fills on the first quote at or above its level, a sell stop on the
        # first later quote at or below; close-based and session exits take the minute's open.
        entry, stop = t.entry.to_numpy(), t.stop.to_numpy()
        t["ep"] = first_quote(minute(t.entry_time.to_numpy()), lambda p: p >= entry[:, None])
        xm = minute(t.exit_time.to_numpy())
        stops = t.reason.eq("s").to_numpy()
        t["xp"] = xm * 4
        t.loc[stops, "xp"] = first_quote(xm[stops], lambda p: p <= stop[stops, None], after=t.ep.to_numpy()[stops])
        # MT5 stamps quotes at seconds 0/20/40/59, except when it drops a repeated price.
        for col, when in (("ep", t.entry_time), ("xp", t.exit_time)):
            k = (when % 60).map(QUOTE)
            known = k.notna()
            agree = (t[col] % 4)[known].eq(k[known]).mean()
            print(f"{book} {col}: quote index agrees with the recorded second on {agree:.2%} of {known.sum():,}")
        frames.append(t)
    t = pd.concat(frames, ignore_index=True)
    stops = t.reason.eq("s")
    # A few contracts fill on the session's last opening quote and are flattened on it.
    same = t.entry_time.eq(t.exit_time) & ~stops
    assert (t.ep >= t.sp).all() and (t.xp > t.ep)[~same].all() and (t.xp == t.ep)[same].all()
    assert (quotes[t.xp[~stops]] == t.exit[~stops]).all()
    t["net"] = t.net_cents / 100
    t["sday"] = bars["date"][t.sp // 4]
    t["xday"] = bars["date"][t.xp // 4]
    assert t.sday.eq(t.xday).all(), "a contract spans two trading days; the 30% limit model assumes none does"
    return t.sort_values(["ep", "xp"]).reset_index(drop=True), quotes, tmin, bars["date"]


def arrays(legs):
    out = {k: legs[k].to_numpy() for k in ("sp", "ep", "xp", "entry", "net", "sday", "xday", "book")}
    out["risk"] = 2.0 * np.abs(legs["entry"] - legs["stop"]).to_numpy()   # stop risk of one MNQ
    return out


# --------------------------------------------------------------- account ----
class Account:
    def __init__(self, born, sid=0):
        self.born, self.sid = born, sid
        self.eq = self.peak = self.paid = 0.0
        self.dead = None
        self.days, self.trades, self.assigned, self.busy, self.max_open = set(), 0, 0, -1, 0
        self.payouts = []                      # (quote position, amount)
        self.sod_day, self.sod = None, 0.0     # start-of-day profit, for the 30% limit
        self.refused = []                      # submission positions of contracts the limit refused

    def headroom(self, dd):
        return self.eq - min(self.peak - dd, FROZEN)

    def limit(self, day, dd):
        """30% negative P&L limit on trading day `day`. The first call on a day records the
        balance, so call it before anything on that day changes the balance."""
        if self.sod_day != day:
            self.sod_day, self.sod = day, self.eq
        return af.mae_limit(rule(dd), self.sod)


@functools.lru_cache(maxsize=None)
def rule(dd):
    return af.Rule(dd=dd, frozen_floor=FROZEN, cost=FEE)


def equity(eq0, ep, xp, entry, net):
    """Balance plus open profit at every quote from the first entry to the last exit of these contracts."""
    a, b = ep.min(), xp.max()
    if len(ep) == 1:
        eq = eq0 + 2.0 * (QUOTES[a:b + 1] - entry[0])
        eq[-1] = eq0 + net[0]
        return a, b, np.r_[np.ones(b - a), 0], eq
    n, cost, realised = (np.zeros(b - a + 2) for _ in range(3))
    np.add.at(n, ep - a, 1)
    np.add.at(n, xp - a, -1)
    np.add.at(cost, ep - a, entry)
    np.add.at(cost, xp - a, -entry)
    np.add.at(realised, xp - a, net)
    n, cost, realised = (np.cumsum(x)[:-1] for x in (n, cost, realised))
    return a, b, n, eq0 + realised + 2.0 * (n * QUOTES[a:b + 1] - cost)


def clusters(ep, xp):
    """Index ranges of contracts that overlap in time; an account is flat between ranges."""
    i = 0
    while i < len(ep):
        j, last = i, xp[i]
        while j + 1 < len(ep) and ep[j + 1] < last:
            j += 1
            last = max(last, xp[j])
        yield i, j + 1
        i = j + 1


def run(acc, L, s, dd, payouts):
    """Advance an account through the contracts in slice s, which overlap only each other.

    Returns the quote position of a liquidation, or None."""
    ep, xp = L["ep"][s], L["xp"][s]
    a, b, n, eq = equity(acc.eq, ep, xp, L["entry"][s], L["net"][s])
    peak = np.maximum(acc.peak, np.maximum.accumulate(eq))
    hit = np.flatnonzero(eq <= np.minimum(peak - dd, FROZEN))
    acc.max_open = max(acc.max_open, int(n.max()))
    if hit.size:
        acc.dead, acc.eq = a + hit[0], eq[hit[0]]
        acc.trades += int((xp <= acc.dead).sum())
        return acc.dead
    acc.eq, acc.peak = eq[-1], peak[-1]
    acc.trades += len(ep)
    acc.days.update(L["xday"][s].tolist())
    if payouts and acc.eq >= dd + FROZEN and len(acc.days) >= 8:
        w = 500.0 * int((acc.eq - (dd + FROZEN - 500.0)) // 500.0)
        acc.eq -= w
        acc.paid += w
        acc.payouts.append((b, w))
        acc.days = set()
    return None


def taken(acc, L, dd):
    """Yield (contracts, slice) for run(): the clusters of the contracts that `acc` takes under
    the 30% limit. A contract is taken if, at its submission, its stop risk plus that of the
    account's contracts still working or open fits the day's limit; refused ones go to
    acc.refused. Each day is decided at its start from the balance the earlier clusters left,
    so run() has to finish every cluster before the next one is requested."""
    day = L["sday"]
    cuts = np.flatnonzero(day[1:] != day[:-1]) + 1
    for lo, hi in zip(np.r_[0, cuts], np.r_[cuts, len(day)]):
        limit = acc.limit(day[lo], dd)
        keep, live, used = [], [], 0.0             # live: heap of (exit, risk) still working or open
        for i in lo + np.argsort(L["sp"][lo:hi], kind="stable"):
            while live and live[0][0] <= L["sp"][i]:
                used -= heapq.heappop(live)[1]
            if used + L["risk"][i] <= limit:
                heapq.heappush(live, (L["xp"][i], L["risk"][i]))
                used += L["risk"][i]
                keep.append(i)
            else:
                acc.refused.append(L["sp"][i])
        if keep:
            part = {k: v[np.sort(keep)] for k, v in L.items()}
            for i, j in clusters(part["ep"], part["xp"]):
                yield part, slice(i, j)


def single(L, start, dd, payouts, budget=np.inf, mae=None):
    """One account takes every contract (with mae, default MAE_LIMIT, every one the 30% limit
    allows); a blown account is replaced at the quote it died while fewer than `budget`
    accounts have been bought."""
    mae = MAE_LIMIT if mae is None else mae
    accounts = [Account(start)]
    first = 0
    while first < len(L["ep"]):
        rest = {k: v[first:] for k, v in L.items()}
        acc, died = accounts[-1], None
        parts = (taken(acc, rest, dd) if mae
                 else ((rest, slice(i, j)) for i, j in clusters(rest["ep"], rest["xp"])))
        for part, s in parts:
            died = run(acc, part, s, dd, payouts)
            if died is not None:
                break
        if died is not None:                     # the dead account refused nothing after it died
            acc.refused = [p for p in acc.refused if p < died]
        if died is None or len(accounts) >= budget:
            break
        # Contracts open at the liquidation are lost; later fills go to the new account.
        accounts.append(Account(died, len(accounts)))
        first += int(np.searchsorted(rest["ep"], died, side="right"))
    return accounts, 0, len(L["ep"])


def routed(L, seats_per_book, start, dd, payouts, budget=np.inf, ratio=None, trace=None, mae=None):
    """Books of one-contract seats; each order goes, when it is submitted, to the free seat of its
    book with the most headroom. A blown seat is replaced at the quote it died while fewer than
    `budget` accounts have been bought across all books.

    mae (default MAE_LIMIT): only free seats whose 30% limit covers the order's stop risk are
    candidates. An order none of them may take is missed and recorded in the refused list of
    the seat that would otherwise have had it.
    ratio T: ratio routing instead. The order goes to the free seat with the LEAST headroom that
    is still >= T x its stop risk; if no free seat has that much, to the most headroom.
    trace, if a list, receives [book, risk, headroom of the chosen seat, [(risk, headroom at
    assignment) of the book's seats holding an order or contract], blown on this order, row
    index, [headroom of the book's other candidate seats]] per routed order."""
    mae = MAE_LIMIT if mae is None else mae
    seats = {b: [Account(start, i) for i in range(k)] for b, k in seats_per_book.items()}
    accounts = [s for book in seats.values() for s in book]
    deaths, missed = [], 0                     # (quote, book) of liquidations not yet replaced
    for idx in np.argsort(L["sp"], kind="stable"):
        t, book = L["sp"][idx], L["book"][idx]
        deaths.sort()
        while deaths and deaths[0][0] <= t:
            died, b = deaths.pop(0)
            if len(accounts) < budget:
                fresh = Account(died, len(accounts))
                fresh.busy = died
                seats[b].append(fresh)
                accounts.append(fresh)
        free = [s for s in seats[book] if s.busy <= t]
        if not free:
            missed += 1
            continue
        if mae:
            allowed = [x for x in free if x.limit(L["sday"][idx], dd) >= L["risk"][idx]]
            if not allowed:
                min(free, key=lambda x: (-x.headroom(dd), x.assigned, x.sid)).refused.append(t)
                missed += 1
                continue
            free = allowed
        s = min(free, key=lambda x: (-x.headroom(dd), x.assigned, x.sid))
        if ratio is not None:
            need = ratio * L["risk"][idx]
            fits = [x for x in free if x.headroom(dd) >= need]
            if fits:
                s = min(fits, key=lambda x: (x.headroom(dd), x.assigned, x.sid))
        if trace is not None:
            trace.append([book, L["risk"][idx], s.headroom(dd),
                          [(x.risk_in, x.room_in) for x in seats[book] if x.busy > t], False,
                          idx, [x.headroom(dd) for x in free if x is not s]])
        s.risk_in, s.room_in = L["risk"][idx], s.headroom(dd)
        s.assigned += 1
        died = run(s, L, slice(idx, idx + 1), dd, payouts)
        if trace is not None:
            trace[-1][4] = died is not None
        s.busy = L["xp"][idx] if died is None else died
        if died is not None:
            seats[book].remove(s)
            deaths.append((died, book))
    return accounts, missed, len(L["ep"])


def capacity(L, k):
    """Signals missed by a book of k seats that never die."""
    busy, missed = [-1] * k, 0
    for idx in np.argsort(L["sp"], kind="stable"):
        free = [i for i, b in enumerate(busy) if b <= L["sp"][idx]]
        if free:
            busy[free[0]] = L["xp"][idx]
        else:
            missed += 1
    return missed


def plain(L):
    """No account rule: net, closed-trade and quote-level drawdown, peak contracts."""
    eq0, peak, worst, most = 0.0, 0.0, 0.0, 0
    for i, j in clusters(L["ep"], L["xp"]):
        s = slice(i, j)
        _, _, n, eq = equity(eq0, L["ep"][s], L["xp"][s], L["entry"][s], L["net"][s])
        running = np.maximum(peak, np.maximum.accumulate(eq))
        worst, peak, eq0 = max(worst, float((running - eq).max())), running[-1], eq[-1]
        most = max(most, int(n.max()))
    closed = np.cumsum(L["net"][np.argsort(L["xp"], kind="stable")])
    return dict(trades=len(L["ep"]), net=L["net"].sum(),
                closed_dd=float((np.maximum.accumulate(np.maximum(closed, 0)) - closed).max()),
                quote_dd=worst, peak_contracts=most)


# ---------------------------------------------------------------- report ----
def summary(label, accounts, missed, offered):
    live = [a for a in accounts if a.dead is None]
    blown = [a for a in accounts if a.dead is not None]
    paid = sum(a.paid for a in accounts)
    fees = FEE * len(accounts)
    equity_live = sum(a.eq for a in live)
    lost = sum(a.eq for a in blown)       # balance at liquidation, after earlier payouts
    return dict(approach=label, bought=len(accounts), blown=len(blown), live=len(live),
                trades=sum(a.trades for a in accounts), offered=offered, missed=missed,
                payouts=paid, fees=fees, cash=paid - fees, equity_live=equity_live,
                cash_plus_equity=paid - fees + equity_live, trading_result=paid + equity_live + lost,
                max_contracts_one_account=max(a.max_open for a in accounts),
                mae_skipped=sum(len(a.refused) for a in accounts))


def approaches(legs, start, dd, payouts, budget, ks=((3, 3), (5, 8))):
    """budget: total accounts that may be bought, np.inf for unlimited, None for no replacements."""
    L = arrays(legs)
    out = [(ONE, *single(L, start, dd, payouts, 1 if budget is None else budget))]
    for kr, kg in ks:
        cap = kr + kg if budget is None else budget
        out.append((f"Routed, RTL {kr} + GG {kg} seats", *routed(L, {"RTL": kr, "GG": kg}, start, dd, payouts, cap)))
    return out


def window(t, begin, end):
    b, e_ = pd.Timestamp(begin), pd.Timestamp(end)
    legs = t[(t.submitted >= b) & (t.submitted < e_)]
    legs = legs[legs.xday < int(e_.strftime("%Y%m%d"))]
    start = int(np.searchsorted(TMIN, b.value // 60_000_000_000)) * 4
    return legs.reset_index(drop=True), start


def year(position):
    return int(str(DATES[position // 4])[:4])


def main():
    global QUOTES, TMIN, DATES
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dd", type=float, default=1500.0)
    ap.add_argument("--begin", default="2020-01-01")
    ap.add_argument("--end", default="2026-10-01")
    ap.add_argument("--months", type=int, default=12, help="length of each rolling window")
    ap.add_argument("--no-mae-limit", action="store_true",
                    help="ignore PropFirm's 30%% negative P&L limit (the model before 2026-12-02)")
    args = ap.parse_args()
    global MAE_LIMIT
    MAE_LIMIT = not args.no_mae_limit
    t, QUOTES, TMIN, DATES = load()
    OUT.mkdir(parents=True, exist_ok=True)
    pd.set_option("display.width", 250)

    # No account rule: the trade streams themselves.
    rows = []
    for era, (b, e_) in {"2016-19": ("2016-01-01", "2020-01-01"), "2020-Sep26": (args.begin, args.end)}.items():
        legs, _ = window(t, b, e_)
        for name, part in (("RTL every red", legs[legs.book.eq("RTL")]), ("GG every green", legs[legs.book.eq("GG")]),
                           ("Both in one account", legs)):
            rows.append(dict(period=era, stream=name, **plain(arrays(part))))
    streams = pd.DataFrame(rows)
    streams.to_csv(OUT / "streams.csv", index=False)
    print(streams.round(2).to_string(index=False))

    # Seats that never die: how many signals each book size misses.
    legs, start = window(t, args.begin, args.end)
    rows = []
    for book in ("RTL", "GG"):
        L = arrays(legs[legs.book.eq(book)])
        rows += [dict(book=book, seats=k, offered=len(L["sp"]), missed=capacity(L, k)) for k in range(1, 9)]
    cap = pd.DataFrame(rows).assign(missed_pct=lambda f: 100 * f.missed / f.offered)
    cap.to_csv(OUT / "capacity.csv", index=False)
    print(cap.pivot(index="seats", columns="book", values="missed_pct").round(2).to_string())

    # Whole period, one path.
    rows, yearly = [], []
    for payouts in (True, False):
        for replace in (True, False):
            for label, accounts, m, n in approaches(legs, start, args.dd, payouts, np.inf if replace else None):
                rows.append(dict(with_payouts=payouts, replaced=replace, **summary(label, accounts, m, n)))
                if payouts and replace:
                    yearly += [dict(approach=label, year=year(p), payouts=w) for x in accounts for p, w in x.payouts]
                    yearly += [dict(approach=label, year=year(x.dead), blown=1) for x in accounts if x.dead is not None]
                    yearly += [dict(approach=label, year=year(x.born), bought=1) for x in accounts]
    full = pd.DataFrame(rows)
    full.to_csv(OUT / "full_period.csv", index=False)
    print(full.round(0).to_string(index=False))
    yearly = pd.DataFrame(yearly).groupby(["approach", "year"]).sum().fillna(0)
    yearly.to_csv(OUT / "full_period_by_year.csv")
    print(yearly.round(0).to_string())

    # Rolling windows: a fresh book started on the first of each month, with a cap on the
    # accounts it may buy in the window (the single account uses them one after another).
    rows = []
    for b in pd.date_range(args.begin, pd.Timestamp(args.end) - pd.DateOffset(months=args.months), freq="MS"):
        legs, start = window(t, b, b + pd.DateOffset(months=args.months))
        for budget in (6, 12, 24, np.inf):
            for label, accounts, m, n in approaches(legs, start, args.dd, True, budget, ks=((3, 3),)):
                rows.append(dict(start=b.date(), budget=budget, **summary(label, accounts, m, n)))
    roll = pd.DataFrame(rows)
    roll.to_csv(OUT / f"rolling_{args.months}m.csv", index=False)
    cols = ["bought", "blown", "trades", "payouts", "cash", "equity_live", "cash_plus_equity"]
    print(f"\nRolling {args.months}-month windows, {roll.start.nunique()} starts, median (p10 to p90):")
    for budget, part in roll.groupby("budget"):
        q = part.groupby("approach")[cols].quantile([0.1, 0.5, 0.9]).unstack().round(0)
        wins = part.pivot(index="start", columns="approach", values="cash_plus_equity")
        print(f"\nAt most {budget} accounts bought; single account ahead on cash + equity in "
              f"{int((wins[ONE] > wins[BOOK]).sum())} of {len(wins)} windows")
        print(q.T.to_string())


if __name__ == "__main__":
    main()
