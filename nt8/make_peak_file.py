#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Build peaks_<BOOK>.csv for PropRouter from an PropFirm broker statement.

The router reconstructs each seat's liquidation floor from the seeded high-water
mark:

    floor = min(peak - drawdown, start_balance + frozen_offset)

so the seed peak is simply the broker's governing high-water mark:

    peak = "Auto Liquidate Peak Balance"

The broker statement is not self-describing, and the drawdown differs per
account. For an intraday seat that has not yet frozen, the statement proves its
own drawdown:

    Auto Liquidate Peak Balance - Auto Liquidate Threshold Value = drawdown

This script uses that identity as a cross-check against the configured value and
refuses to write anything on a mismatch. For a frozen seat the identity does not
hold (the floor is pinned at start + frozen_offset, not at peak - drawdown), so
the frozen level is verified instead.

Accounts 12 and 13 are end-of-day trailing accounts: their threshold column is
blank and "Auto Liquidate EOD Value" carries the floor instead. Per the project
decision they are still modelled as intraday, which is the conservative
direction - an intraday peak is always at or above an end-of-day peak, so the
modelled floor sits at or above the broker's real floor and headroom is
understated, never overstated. The script proves that inequality per row and
reports the size of the gap.

Every Book ID has its own seat table in BOOKS below. --book picks the table,
which also decides the router folder --install writes to (RTL books go to
PropRouter, GG books to PropRouterGG) and whether a broker statement is needed.

Usage:
    python make_peak_file.py Broker_statement.csv --book LIVE               ---> RTL live book, write locally
    python make_peak_file.py Broker_statement.csv --book LIVE --install     ---> RTL live book, write into NinjaTrader
    python make_peak_file.py Broker_statement.csv --book GG --install       ---> GG live book (PropRouterGG folder)
    python make_peak_file.py --book SIM --install                           ---> Simulation book, no statement
    python make_peak_file.py Broker_statement.csv --book LIVE --check "<NT8 dir>\PropRouter\peaks_LIVE.csv"
    python make_peak_file.py --book SIM --check peaks_SIM.csv               ---> Verify a simulation file
    python make_peak_file.py --list-books                                   ---> Show every book and its router
    python make_peak_file.py ... --allow-peak-reset                         ---> Deliberate reset only

One broker statement covers every book: rows for other books' accounts, and
accounts in no book, are skipped and listed. Every seat of the selected book
must be present in the statement.
"""

from __future__ import print_function

import argparse
import csv
import io
import os
import re
import sys
import tempfile
from datetime import datetime
from decimal import Decimal, InvalidOperation

# ---------------------------------------------------------------------------
# One seat table per Book ID. --book picks the table; the table decides which
# router folder --install writes to and where the seeds come from.
#
#   "router"  "RTL" -> Documents\NinjaTrader 8\PropRouter    (PropRouter.cs)
#             "GG"  -> Documents\NinjaTrader 8\PropRouterGG  (PropRouterGG.cs)
#   "source"  "statement" -> needs a broker statement; every number is verified
#             "untraded"  -> peak = start from this table alone; correct ONLY for
#                            accounts that have never traded (fresh sim accounts)
#   "seats"   start / dd MUST equal the "Seat starting balance" and "Seat trailing
#             drawdown" properties on the matching chart. The router compares the
#             CSV values with the chart values using an exact != test and refuses
#             the seat on any mismatch. These are per-seat: differing drawdowns
#             across a book are expected and fine. Instance IDs run 1..N within
#             each book, independently of every other book.
#
#             "kind" is how the BROKER runs the account, not how the router models
#             it. The router models every seat as intraday.
#
# One account belongs to at most ONE book across BOTH routers: one account is one
# drawdown container. Every run checks that across all tables, not just --book.
# A book with no seats yet is allowed here, but cannot be built until filled in.
# ---------------------------------------------------------------------------
BOOKS = {
    "LIVE": {
        "router": "RTL",
        "source": "statement",
        "seats": {
            "PA-PROP-XXXXXX-23": {"instance": 1, "start": "25000", "dd": "1500", "kind": "intraday"},
            "PA-PROP-XXXXXX-09": {"instance": 2, "start": "25000", "dd": "1500", "kind": "intraday"},
            "PA-PROP-XXXXXX-15": {"instance": 3, "start": "50000", "dd": "2500", "kind": "intraday"},
        },
    },

    # Simulation book. The drawdowns mirror the live mix (1500/1500/2000/2000/2000/2500)
    # so Playback exercises the same max_headroom ranking dynamics as the real book.
    #
    # "start" must equal the SIM account's actual starting balance in NinjaTrader, not
    # the live tier - the router measures headroom against real account equity. The
    # start balance does not affect the dynamics anyway: a seat freezes once its peak
    # reaches start + dd + frozen_offset, so the distance to freeze is dd + 100
    # regardless of where the account starts.
    #
    # Every seat is "intraday" here: the router models all seats that way, and a
    # simulation account has no end-of-day broker rule to reproduce.
    "SIM": {
        "router": "RTL",
        "source": "untraded",
        "seats": {
            "SIM101": {"instance": 1, "start": "100000", "dd": "1500", "kind": "intraday"},
            "SIM102": {"instance": 2, "start": "100000", "dd": "1500", "kind": "intraday"},
            "SIM103": {"instance": 3, "start": "100000", "dd": "2000", "kind": "intraday"},
            "SIM104": {"instance": 4, "start": "100000", "dd": "2000", "kind": "intraday"},
            "SIM105": {"instance": 5, "start": "100000", "dd": "2000", "kind": "intraday"},
            "SIM106": {"instance": 6, "start": "100000", "dd": "2500", "kind": "intraday"},
        },
    },

    # GG live book, routed by PropRouterGG. Add each account exactly as it appears
    # in the broker statement, with Instance IDs 1..N for this book alone.
    "GG": {
        "router": "GG",
        "source": "statement",
        "seats": {
            "PA-PROP-XXXXXX-27": {"instance": 1, "start": "25000", "dd": "1500", "kind": "intraday"},
            "PA-PROP-XXXXXX-28": {"instance": 2, "start": "25000", "dd": "1500", "kind": "intraday"},
            "PA-PROP-XXXXXX-29": {"instance": 3, "start": "25000", "dd": "1500", "kind": "intraday"},
        },
    },

    # GG simulation book for Playback testing. It needs its OWN simulation accounts:
    # SIM101-SIM106 already belong to the RTL "SIM" book, and the GG router refuses
    # any account listed in an RTL peak file.
    "GG_SIM": {
        "router": "GG",
        "source": "untraded",
        "seats": {
        },
    },
}

# The real account-number prefix is kept out of Git. Put it (e.g. "PA-PROP-123456")
# on one line in account_prefix.local next to this script; that file is gitignored.
# Without it, seat names stay as the "PA-PROP-XXXXXX" placeholder.
ACCOUNT_PLACEHOLDER = "PA-PROP-XXXXXX"
_prefix_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "account_prefix.local")
if os.path.exists(_prefix_file):
    with io.open(_prefix_file, encoding="utf-8") as _f:
        _prefix = _f.read().strip()
    if _prefix:
        for _book in BOOKS.values():
            _book["seats"] = {k.replace(ACCOUNT_PLACEHOLDER, _prefix): v
                              for k, v in _book["seats"].items()}

# Router -> its state folder under Documents\NinjaTrader 8.
ROUTER_FOLDERS = {"RTL": "PropRouter", "GG": "PropRouterGG"}
SOURCES = ("statement", "untraded")

# Retired --seats values, kept so existing commands keep working.
LEGACY_SEATS = {"live": "LIVE", "sim": "SIM"}

# Must be identical on every chart: it is part of the book manifest fingerprint.
FROZEN_OFFSET = Decimal("100")
HEADER = "account,start_balance,drawdown,peak,updated_utc"
TOL = Decimal("0.005")          # half a cent
BOOK_RE = re.compile(r"^[A-Za-z0-9_-]+$")


REQUIRED_COLUMNS = (
    "Account",
    "Account Balance",
    "Auto Liquidate Threshold Value",
    "Auto Liquidate EOD Value",
    "Auto Liquidate Peak Balance",
)
# "Status" is checked whenever the export carries it. The shorter export some
# portal views produce omits it; every seat is then still refused if its balance
# is at or below its liquidation threshold (see build_seed).
OPTIONAL_COLUMNS = ("Status",)

# Header spellings seen in PropFirm exports -> the name used here.
COLUMN_ALIASES = {"Auto Liquidate EOD": "Auto Liquidate EOD Value"}


class SeedError(Exception):
    pass


def normalize_account(name):
    """Match PropRouter's account-key normalization."""
    text = (name or "").strip()
    return text.split("!", 1)[0].strip().lower()


def validate_book_id(book):
    if not book or not BOOK_RE.match(book):
        raise SeedError("Book ID %r is invalid; use only letters, digits, '-' or '_'"
                        % book)


def validate_seat_config(cfg, label):
    """Catch config mistakes that would otherwise surface as unregisterable charts."""
    if not cfg:
        raise SeedError("the seat table for book %r is empty" % label)

    instances = {}
    normalized_accounts = {}
    for account, c in sorted(cfg.items()):
        normalized = normalize_account(account)
        if not normalized or any(ch in account for ch in (",", "\r", "\n")):
            raise SeedError("%s seat account %r cannot be represented in the strict CSV schema"
                            % (label, account))
        if normalized in normalized_accounts:
            raise SeedError(
                "%s seats %s and %s collide after router account normalization"
                % (label, normalized_accounts[normalized], account))
        normalized_accounts[normalized] = account

        for key in ("instance", "start", "dd", "kind"):
            if key not in c:
                raise SeedError("%s seat %s is missing %r" % (label, account, key))
        if c["kind"] not in ("intraday", "eod"):
            raise SeedError("%s seat %s has kind %r; expected 'intraday' or 'eod'"
                            % (label, account, c["kind"]))
        try:
            start = Decimal(c["start"])
            dd = Decimal(c["dd"])
        except InvalidOperation:
            raise SeedError("%s seat %s has a non-numeric start or dd" % (label, account))
        if not start.is_finite() or not dd.is_finite() or start <= 0 or dd <= 0:
            raise SeedError("%s seat %s needs start and dd greater than zero" % (label, account))

        inst = c["instance"]
        if inst in instances:
            raise SeedError(
                "%s seats %s and %s both use Instance ID %d. Each chart in a book needs "
                "its own ID, and the router requires every ID from 1 to the seat count "
                "exactly once." % (label, instances[inst], account, inst))
        instances[inst] = account

    expected = set(range(1, len(cfg) + 1))
    if set(instances) != expected:
        raise SeedError(
            "%s Instance IDs are %s; with %d seats they must be exactly %s"
            % (label, sorted(instances), len(cfg), sorted(expected)))


def validate_books(books):
    """Validate every seat table, and that no account sits in two books.

    Checked for all books on every run: a second book that reuses an account is a
    config error even while working on a different book.
    """
    owners = {}
    book_keys = {}
    for book, spec in sorted(books.items()):
        validate_book_id(book)
        if book.lower() in book_keys:
            raise SeedError("Book IDs %r and %r differ only by case; NinjaTrader treats "
                            "them as one book" % (book_keys[book.lower()], book))
        book_keys[book.lower()] = book

        if spec.get("router") not in ROUTER_FOLDERS:
            raise SeedError("book %s has router %r; expected one of %s"
                            % (book, spec.get("router"), ", ".join(sorted(ROUTER_FOLDERS))))
        if spec.get("source") not in SOURCES:
            raise SeedError("book %s has source %r; expected one of %s"
                            % (book, spec.get("source"), ", ".join(SOURCES)))
        seats = spec.get("seats")
        if not isinstance(seats, dict):
            raise SeedError("book %s has no 'seats' table" % book)
        if seats:
            validate_seat_config(seats, book)

        for account in seats:
            key = normalize_account(account)
            if key in owners:
                other_book, other_account = owners[key]
                raise SeedError(
                    "account %s is in book %s (%s router) and book %s (%s router). One "
                    "account is one drawdown container: it can trade in only one book "
                    "across both routers." % (account, other_book,
                                              books[other_book]["router"], book,
                                              spec["router"]))
            owners[key] = (book, account)


def resolve_book(requested, books):
    """Return the canonical Book ID for a case-insensitive --book value."""
    for book in books:
        if book.lower() == (requested or "").lower():
            return book
    raise SeedError("book %r is not in the BOOKS table. Known books: %s"
                    % (requested, ", ".join(sorted(books))))


def split_statement_rows(rows, seat_config, books, book):
    """Pick this book's rows; return (mine, [(account, other book or None)])."""
    owner = {}
    for other, spec in books.items():
        for account in spec["seats"]:
            owner[account] = other
    mine, skipped = [], []
    for row in rows:
        account = row.get("Account", "")
        if account in seat_config:
            mine.append(row)
        else:
            skipped.append((account, owner.get(account)))
    return mine, skipped


def disagreement(account, pairs, explain):
    """Format a statement-vs-config conflict without asserting which side is wrong."""
    width = max(len(k) for k, _ in pairs)
    out = ["", "account %s: STATEMENT AND CONFIG DISAGREE" % account, ""]
    for key, value in pairs:
        out.append("    %-*s  %s" % (width, key, value))
    out.append("")
    out.append("  " + explain)
    out.append("  Either the statement is stale, edited or misread, or the seat table is")
    out.append("  wrong - and the seat table must also match the chart's Signal Routing")
    out.append("  properties. Check the statement against the broker portal first.")
    out.append("  No peak file was written or verified.")
    return "\n".join(out)


def nt8_state_dir(router="RTL"):
    """Best-effort location of a router's NinjaTrader 8 state directory."""
    home = os.path.expanduser("~")
    for parent in (os.path.join(home, "Documents", "NinjaTrader 8"),
                   os.path.join(home, "OneDrive", "Documents", "NinjaTrader 8")):
        if os.path.isdir(parent):
            return os.path.join(parent, ROUTER_FOLDERS[router])
    return None


def dec(raw):
    """Parse a broker cell into a Decimal, or None when blank."""
    if raw is None:
        return None
    text = raw.strip().replace(",", "")
    if not text:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        raise SeedError("cannot parse number %r" % raw)


def model_floor(peak, dd, start, frozen_offset=FROZEN_OFFSET):
    """The router's floor formula, verbatim."""
    return min(peak - dd, start + frozen_offset)


def read_statement(path):
    # The PropFirm portal exports comma-delimited in some contexts and tab-delimited in
    # others; both carry the identical column set. Try each and keep the one that
    # actually yields every required column, rather than guessing from the content.
    # Nothing else is relaxed: a decimal comma inside a tab-delimited field still
    # fails at Decimal() below, which is the check that matters.
    with io.open(path, "r", encoding="utf-8-sig", newline="") as fh:
        text = fh.read()

    fields, rows, delimiter = [], [], None
    for candidate in (",", "\t"):
        reader = csv.DictReader(io.StringIO(text), delimiter=candidate)
        reader.fieldnames = [COLUMN_ALIASES.get((f or "").strip(), (f or "").strip())
                             for f in (reader.fieldnames or [])]
        got = list(reader.fieldnames)
        if not [c for c in REQUIRED_COLUMNS if c not in got]:
            fields, rows, delimiter = got, list(reader), candidate
            break
        if delimiter is None:
            fields = got          # keep the first attempt's columns for the error text

    absent = [c for c in REQUIRED_COLUMNS if c not in fields]
    if absent:
        raise SeedError(
            "%s is not a recognised broker statement.\n"
            "  missing columns: %s\n"
            "  columns found  : %s\n"
            "  Re-export the account statement from the broker portal without "
            "reformatting it." % (path, ", ".join(absent), ", ".join(fields) or "(none)"))

    if not rows:
        raise SeedError("%s has the right columns but no data rows" % path)

    cleaned = [dict(((k or "").strip(), (v or "").strip()) for k, v in row.items())
               for row in rows]

    seen = {}
    for i, row in enumerate(cleaned, start=2):
        name = row.get("Account", "")
        if name in seen:
            raise SeedError("%s lists account %s twice (rows %d and %d); one row "
                            "per account is required" % (path, name, seen[name], i))
        seen[name] = i
    return cleaned


def build_seed(row, seat_config):
    account = row.get("Account", "")
    if account not in seat_config:
        raise SeedError(
            "the statement contains account %r, which is not in this book's seat table.\n"
            "  configured seats: %s\n"
            "  Add it with the exact start balance and drawdown set on its chart, "
            "or remove it from the statement." % (account, ", ".join(sorted(seat_config))))

    status = row.get("Status")
    if status is not None and status.lower() != "active":
        raise SeedError("account %s has status %r, not Active" % (account, status))

    cfg = seat_config[account]
    start = Decimal(cfg["start"])
    dd = Decimal(cfg["dd"])
    kind = cfg["kind"]

    balance = dec(row.get("Account Balance"))
    threshold = dec(row.get("Auto Liquidate Threshold Value"))
    eod_value = dec(row.get("Auto Liquidate EOD Value"))
    peak = dec(row.get("Auto Liquidate Peak Balance"))

    if balance is None:
        raise SeedError("account %s has no Account Balance" % account)

    # A balance at or below the broker's own liquidation level means the account
    # is liquidated (PropFirm leaves the row in the export). Seeding it would put a
    # dead account into a book. Observed 2026-10-26: accounts 17 and 18.
    liquidation = threshold if threshold is not None else eod_value
    if liquidation is not None and balance <= liquidation:
        raise SeedError(
            "account %s balance %s is at or below its liquidation threshold %s: the "
            "account is liquidated. Remove it from the seat table."
            % (account, balance, liquidation))
    derived_note = ""
    if peak is None:
        # A brand-new account has no high-water mark cell yet, and re-exporting will
        # not create one. The peak is still PROVED rather than guessed: the broker's
        # threshold IS peak - dd, so peak = threshold + dd. That is the same identity
        # this script verifies for every traded row, used in the other direction.
        #
        # It yields the correct FLOOR in both regimes, which is all the router
        # consumes: unfrozen, it recovers the true peak exactly; frozen, it recovers
        # the smallest peak consistent with the threshold, and floor is capped at
        # start + frozen offset either way. Note that it does make the intraday
        # peak-minus-threshold check tautological for this row - the row's own
        # drawdown is no longer independently proved, so the start/dd in the seat table
        # must be confirmed against the broker by eye for a newly added seat.
        if threshold is None:
            raise SeedError("account %s has an empty Auto Liquidate Peak Balance cell "
                            "AND an empty Auto Liquidate Threshold Value. The governing "
                            "high-water mark cannot be derived, so the seat cannot be "
                            "seeded. Re-export the statement." % account)
        peak = threshold + dd
        if peak < start - TOL:
            raise SeedError(disagreement(account, [
                ("Auto Liquidate Threshold Value", threshold),
                ("seat table drawdown", dd),
                ("derived peak (threshold + drawdown)", peak),
                ("seat table start balance", start),
            ], "No high-water mark was reported, so the peak was derived from the "
               "threshold - but a peak below the starting balance is impossible. "
               "The configured start balance or drawdown is wrong."))
        derived_note = "peak derived from threshold + dd (no high-water mark reported)"

    frozen_level = start + FROZEN_OFFSET
    floor = model_floor(peak, dd, start)
    frozen = (peak - dd) >= frozen_level
    note = derived_note

    if kind == "intraday":
        if threshold is None:
            raise SeedError("account %s is configured intraday but has no "
                            "Auto Liquidate Threshold Value" % account)

        if frozen:
            # peak - dd is meaningless once the cap binds; verify the cap instead.
            if abs(threshold - frozen_level) > TOL:
                raise SeedError(disagreement(account, [
                    ("Auto Liquidate Threshold Value", threshold),
                    ("start balance + frozen offset", frozen_level),
                    ("seat table start balance", start),
                    ("frozen floor offset", FROZEN_OFFSET),
                ], "This seat's floor has frozen, so the threshold must equal "
                   "start + frozen offset exactly."))
        else:
            # The statement proves its own drawdown. This is the check that
            # catches a wrong seat-table drawdown before it reaches the router.
            implied_dd = peak - threshold
            if abs(implied_dd - dd) > TOL:
                raise SeedError(disagreement(account, [
                    ("Auto Liquidate Peak Balance", peak),
                    ("Auto Liquidate Threshold Value", threshold),
                    ("implied drawdown (peak - threshold)", implied_dd),
                    ("seat table drawdown", dd),
                ], "For an intraday seat that has not frozen, peak minus threshold "
                   "IS the drawdown, so these must match exactly."))

        if abs(floor - threshold) > TOL:
            raise SeedError("account %s: reconstructed floor %s does not match the "
                            "broker threshold %s" % (account, floor, threshold))
        broker_floor = threshold

    else:  # end-of-day account, modelled as intraday
        if eod_value is None:
            raise SeedError("account %s is configured end-of-day but has no "
                            "Auto Liquidate EOD Value" % account)

        # The intraday peak is at or above the EOD peak, so peak - eod_value is
        # at or above the true drawdown. A value below it means dd is too large.
        implied_min_dd = peak - eod_value
        if implied_min_dd + TOL < dd:
            raise SeedError(disagreement(account, [
                ("Auto Liquidate Peak Balance", peak),
                ("Auto Liquidate EOD Value", eod_value),
                ("implied maximum drawdown", implied_min_dd),
                ("seat table drawdown", dd),
            ], "The intraday peak is at or above the end-of-day peak, so peak minus "
               "the EOD floor cannot be smaller than the drawdown."))

        if floor + TOL < eod_value:
            raise SeedError(
                "account %s: modelled floor %s is BELOW the broker's EOD floor %s. "
                "That overstates headroom and must never ship."
                % (account, floor, eod_value))

        note = "+%.2f vs EOD floor" % (floor - eod_value)
        broker_floor = eod_value

    if peak < start:
        raise SeedError("account %s: seed peak %s is below start balance %s; the "
                        "router's strict CSV validation rejects peak < start"
                        % (account, peak, start))

    return {
        "account": account,
        "instance": cfg["instance"],
        "start": start,
        "dd": dd,
        "kind": kind,
        "peak": peak,
        "balance": balance,
        "floor": floor,
        "broker_floor": broker_floor,
        "headroom": balance - floor,
        "frozen": frozen,
        "freeze_at": frozen_level + dd,     # peak needed for the floor to lock
        "note": note,
    }


def build_untraded_seeds(seat_config):
    """Seed brand-new accounts that have no trading history and so no statement.

    An account that has never traded has no high-water mark above its starting
    balance, so peak = start, floor = start - dd, and the full drawdown is
    available. This is ONLY correct before the account trades: once it has, the
    real peak may be higher and seeding at start would put the floor too low and
    overstate headroom. Reset the simulation accounts rather than guessing.
    """
    seeds = []
    for account, cfg in seat_config.items():
        start = Decimal(cfg["start"])
        dd = Decimal(cfg["dd"])
        peak = start
        floor = model_floor(peak, dd, start)
        seeds.append({
            "account": account,
            "instance": cfg["instance"],
            "start": start,
            "dd": dd,
            "kind": cfg["kind"],
            "peak": peak,
            "balance": start,
            "floor": floor,
            "broker_floor": floor,
            "headroom": start - floor,
            "frozen": False,
            "freeze_at": start + FROZEN_OFFSET + dd,
            "note": "untraded",
        })
    return seeds


def read_peak_file(path):
    """Parse the exact schema PropRouter accepts, including normalized duplicates."""
    with io.open(path, "r", encoding="utf-8-sig", newline="") as fh:
        text = fh.read().replace("\r\n", "\n")

    lines = text.rstrip("\n").split("\n")
    if not lines or lines[0] != HEADER:
        raise SeedError("%s has a bad header; expected exactly '%s'" % (path, HEADER))
    if len(lines) == 1:
        raise SeedError("%s contains no peak rows" % path)

    records = {}
    for n, line in enumerate(lines[1:], start=2):
        if not line.strip():
            raise SeedError("%s row %d is blank" % (path, n))
        f = line.split(",")
        if len(f) != 5:
            raise SeedError("%s row %d: expected exactly 5 fields, got %d"
                            % (path, n, len(f)))

        account = f[0].strip()
        key = normalize_account(account)
        if not key:
            raise SeedError("%s row %d has an empty account" % (path, n))
        if key in records:
            raise SeedError("%s row %d duplicates normalized account %r"
                            % (path, n, key))

        try:
            start = Decimal(f[1].strip())
            dd = Decimal(f[2].strip())
            peak = Decimal(f[3].strip())
        except InvalidOperation:
            raise SeedError("%s row %d has a non-numeric start, drawdown or peak"
                            % (path, n))
        if not start.is_finite() or not dd.is_finite() or not peak.is_finite():
            raise SeedError("%s row %d contains a non-finite number" % (path, n))
        if start <= 0 or dd <= 0 or peak <= 0 or peak < start:
            raise SeedError("%s row %d requires positive start/drawdown/peak and peak >= start"
                            % (path, n))

        stamp = f[4].strip()
        try:
            datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            raise SeedError("%s row %d has invalid updated_utc %r; expected yyyy-MM-ddTHH:mm:ssZ"
                            % (path, n, stamp))

        records[key] = {
            "account": account,
            "start": start,
            "dd": dd,
            "peak": peak,
            "updated_utc": stamp,
        }
    return records


def validate_peak_transition(seeds, path, allow_peak_reset=False):
    """Never let an ordinary helper run lower or replace trusted lifecycle state."""
    if not os.path.exists(path):
        return

    try:
        existing = read_peak_file(path)
    except SeedError:
        if allow_peak_reset:
            return
        raise

    proposed = dict((normalize_account(s["account"]), s) for s in seeds)
    if set(existing) != set(proposed) and not allow_peak_reset:
        raise SeedError(
            "%s account set differs from the proposed book. Refusing to replace lifecycle "
            "state; use --allow-peak-reset only after a documented account reset/replacement."
            % path)

    for key in sorted(set(existing) & set(proposed)):
        old = existing[key]
        new = proposed[key]
        if (old["start"] != new["start"] or old["dd"] != new["dd"]) \
                and not allow_peak_reset:
            raise SeedError(
                "%s account %s changes start/drawdown from %s/%s to %s/%s. "
                "Use --allow-peak-reset only after a documented account reset/tier change."
                % (path, old["account"], old["start"], old["dd"],
                   new["start"], new["dd"]))
        if new["peak"] < old["peak"] and not allow_peak_reset:
            raise SeedError(
                "%s account %s would LOWER trusted peak from %s to %s. The supplied "
                "statement may be stale. Re-export it, or use --allow-peak-reset only "
                "after a documented broker/simulation account reset."
                % (path, old["account"], old["peak"], new["peak"]))


def atomic_replace_bytes(path, payload):
    """Durably write in the destination directory, then atomically replace."""
    directory = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(directory):
        raise SeedError("output directory does not exist: %s" % directory)

    fd, temporary = tempfile.mkstemp(prefix=".%s." % os.path.basename(path),
                                     suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def atomic_replace_text(path, body):
    atomic_replace_bytes(path, body.encode("utf-8"))


def write_peak_file(seeds, path, stamp, allow_peak_reset=False):
    lines = [HEADER]
    for s in sorted(seeds, key=lambda x: x["account"]):
        lines.append("%s,%.2f,%.2f,%.2f,%s"
                     % (s["account"], s["start"], s["dd"], s["peak"], stamp))
    body = "\n".join(lines) + "\n"

    validate_peak_transition(seeds, path, allow_peak_reset)

    # Preserve the previous trusted primary before replacing it. On first creation,
    # seed the backup with the same validated body so recovery is immediately possible.
    if os.path.exists(path):
        with io.open(path, "rb") as fh:
            backup_payload = fh.read()
    else:
        backup_payload = body.encode("utf-8")

    atomic_replace_bytes(path + ".bak", backup_payload)
    atomic_replace_text(path, body)
    return body


def report(seeds):
    print("")
    print("  %-20s %3s %8s %-9s %10s %10s %10s %9s"
          % ("account", "id", "dd", "broker", "balance", "floor", "peak seed", "headroom"))
    print("  " + "-" * 88)
    for s in sorted(seeds, key=lambda x: x["account"]):
        flag = "  FROZEN" if s["frozen"] else ""
        if s["note"]:
            flag += "  " + s["note"]
        print("  %-20s %3d %8.0f %-9s %10.2f %10.2f %10.2f %9.2f%s"
              % (s["account"], s["instance"], s["dd"], s["kind"], s["balance"],
                 s["floor"], s["peak"], s["headroom"], flag))

    unfrozen = [s for s in seeds if not s["frozen"]]
    if unfrozen:
        print("")
        print("  distance to floor freeze (peak must reach start + dd + 100):")
        for s in sorted(unfrozen, key=lambda x: x["account"]):
            print("    %-20s needs peak %10.2f, at %10.2f  (%+.2f)"
                  % (s["account"], s["freeze_at"], s["peak"], s["peak"] - s["freeze_at"]))

    print("")
    print("  max_headroom ranking - the order the router will prefer:")
    for i, s in enumerate(sorted(seeds, key=lambda x: -x["headroom"]), 1):
        print("    %d. %-20s %9.2f%s"
              % (i, s["account"], s["headroom"],
                 "   <- frozen, payout-capable" if s["frozen"] else ""))


def check_existing(seeds, path):
    """Strictly parse a peak file, then compare it with the supplied source data."""
    if not os.path.exists(path):
        raise SeedError("%s does not exist" % path)
    on_disk = read_peak_file(path)

    ok = True
    for s in sorted(seeds, key=lambda x: x["account"]):
        key = normalize_account(s["account"])
        record = on_disk.get(key)
        if record is None:
            print("  MISSING  %s is not in the file" % s["account"])
            ok = False
            continue
        want = (s["start"], s["dd"], s["peak"])
        got = (record["start"], record["dd"], record["peak"])
        if want != got:
            print("  STALE    %s file start/dd/peak=%s, statement implies %s"
                  % (s["account"], "/".join(str(x) for x in got),
                     "/".join(str(x) for x in want)))
            ok = False
        else:
            print("  ok       %s" % s["account"])

    expected = set(normalize_account(s["account"]) for s in seeds)
    for key in sorted(set(on_disk) - expected):
        print("  EXTRA    %s is in the file but not in the supplied source"
              % on_disk[key]["account"])
        ok = False
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Build or verify a PropRouter peak file from a broker statement.")
    ap.add_argument("statement", nargs="?", default=None,
                    help="broker statement CSV (required for books whose source is 'statement')")
    ap.add_argument("--book", default=None,
                    help="Book ID; selects its seat table and router folder (default: LIVE)")
    ap.add_argument("--seats", choices=sorted(LEGACY_SEATS), default=None,
                    help="retired: the Book ID now selects the seat table. 'live' means "
                         "--book LIVE and 'sim' means --book SIM when --book is omitted")
    ap.add_argument("--list-books", action="store_true", dest="list_books",
                    help="list every book with its router, source and seats, then exit")
    ap.add_argument("--out", default=None,
                    help="output path (default: peaks_<BOOK>.csv)")
    ap.add_argument("--report", metavar="ROUTINGCSV", default=None,
                    help="render a PropRouter routing log as a self-contained HTML "
                         "session report instead of touching any peak file")
    ap.add_argument("--check", metavar="PEAKFILE", default=None,
                    help="verify an existing peak file instead of writing one")
    ap.add_argument("--install", action="store_true",
                    help="write straight into the NinjaTrader PropRouter directory, "
                         "naming the file from --book so the Book ID is never retyped")
    ap.add_argument("--nt8-dir", default=None, dest="nt8_dir",
                    help="override the NinjaTrader PropRouter directory used by --install")
    ap.add_argument("--allow-peak-reset", action="store_true",
                    help="DANGEROUS: permit lower peaks, changed account sets, changed tiers, "
                         "or replacement of an invalid existing file after a documented "
                         "broker/simulation account reset")
    args = ap.parse_args(argv)

    if args.report:
        # Read-only: renders a routing log. Never reads or writes a peak file.
        try:
            from routing_report import render, ReportError
        except ImportError:
            print("ERROR: routing_report.py must sit next to this script",
                  file=sys.stderr)
            return 2
        try:
            out, decisions, seat_ids = render(args.report, args.out)
        except ReportError as exc:
            print("ERROR: %s" % exc, file=sys.stderr)
            return 2
        print("Read %d decisions across %d seats from %s"
              % (len(decisions), len(seat_ids), args.report))
        print("Wrote %s" % os.path.abspath(out))
        return 0

    skipped = []
    try:
        validate_books(BOOKS)

        if args.list_books:
            for name in sorted(BOOKS):
                spec = BOOKS[name]
                seats = sorted(spec["seats"].items(), key=lambda kv: kv[1]["instance"])
                print("%-8s router=%-3s  folder=%-12s  source=%-9s  seats=%d"
                      % (name, spec["router"], ROUTER_FOLDERS[spec["router"]],
                         spec["source"], len(seats)))
                for account, cfg in seats:
                    print("    %d  %-20s start=%s dd=%s %s"
                          % (cfg["instance"], account, cfg["start"], cfg["dd"], cfg["kind"]))
            return 0

        if args.seats:
            print("Note: --seats is retired; the Book ID selects the seat table.")
        if args.book is None:
            args.book = LEGACY_SEATS[args.seats] if args.seats else "LIVE"
        args.book = resolve_book(args.book, BOOKS)
        spec = BOOKS[args.book]
        seat_config = spec["seats"]
        if args.seats and spec["source"] != ("statement" if args.seats == "live" else "untraded"):
            raise SeedError("--seats %s contradicts book %s, whose source is %r. Drop --seats; "
                            "the Book ID already selects the table." % (args.seats, args.book,
                                                                         spec["source"]))
        if not seat_config:
            raise SeedError("book %s has no seats yet. Add its accounts to BOOKS[%r]['seats'] "
                            "in make_peak_file.py first." % (args.book, args.book))

        if args.check and args.allow_peak_reset:
            raise SeedError("--allow-peak-reset is a write-only override and cannot be used with --check")

        if args.statement and spec["source"] == "untraded":
            raise SeedError(chr(10).join([
                "book %s does not take a broker statement." % args.book,
                "",
                "  Its accounts are untraded simulation accounts with no statement.",
                "  Peaks come from the seat table with peak = start, which is correct",
                "  while those accounts are untraded.",
                "",
                "  Run instead:",
                "      python make_peak_file.py --book %s --install" % args.book,
                "",
                "  If they have already traded, reset them in NinjaTrader and re-run.",
                "  Do not hand-write a statement to approximate their peaks: every",
                "  number in it must satisfy the same checks as a real broker export,",
                "  including peak - threshold == the configured drawdown.",
            ]))

        if args.statement:
            rows = read_statement(args.statement)
            mine, skipped = split_statement_rows(rows, seat_config, BOOKS, args.book)
            seeds = [build_seed(r, seat_config) for r in mine]
            missing = set(seat_config) - set(s["account"] for s in seeds)
            if missing:
                raise SeedError("statement is missing configured seats of book %s: %s"
                                % (args.book, ", ".join(sorted(missing))))
            source = args.statement
        elif spec["source"] == "statement":
            raise SeedError("book %s reads its peaks from a broker statement; pass the "
                            "statement file" % args.book)
        else:
            seeds = build_untraded_seeds(seat_config)
            source = "the %s seat table (no statement; accounts assumed untraded)" % args.book
    except SeedError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2

    router = spec["router"]
    folder = ROUTER_FOLDERS[router]
    print("Book %s  (%s router, %s folder)" % (args.book, router, folder))
    print("Prepared %d seats from %s" % (len(seeds), source))
    if skipped:
        others = sorted(a for a, b in skipped if b)
        unbooked = sorted(a for a, b in skipped if not b)
        if others:
            print("  skipped (other books): %s" % ", ".join(
                "%s [%s]" % (a, b) for a, b in sorted(skipped) if b))
        if unbooked:
            print("  skipped (in no book):  %s" % ", ".join(unbooked))
    if not args.statement:
        print("")
        print("  Seeded at the starting balance, which is correct ONLY while these")
        print("  accounts have never traded. If they have, reset them in NinjaTrader")
        print("  and re-run - a peak below the real high-water mark overstates headroom.")
    report(seeds)

    if args.check:
        print("")
        print("Checking %s against %s:"
              % (args.check, "the statement" if args.statement else "the seat table"))
        try:
            ok = check_existing(seeds, args.check)
        except SeedError as exc:
            print("ERROR: %s" % exc, file=sys.stderr)
            return 2
        print("")
        print("Peak file matches the supplied source and strict router schema."
              if ok else "Peak file DOES NOT MATCH the supplied source.")
        return 0 if ok else 1

    if args.install and args.out:
        print("ERROR: use either --install or --out, not both", file=sys.stderr)
        return 2

    if args.install:
        state_dir = args.nt8_dir or nt8_state_dir(router)
        if not state_dir:
            print("ERROR: could not locate the NinjaTrader 8 directory. Pass "
                  "--nt8-dir with the %s folder path." % folder, file=sys.stderr)
            return 2
        try:
            if not os.path.isdir(state_dir):
                os.makedirs(state_dir)
        except OSError as exc:
            print("ERROR: cannot create %s: %s" % (state_dir, exc), file=sys.stderr)
            return 2
        out = os.path.join(state_dir, "peaks_%s.csv" % args.book)
    else:
        out = args.out or ("peaks_%s.csv" % args.book)

    print("")
    print("PRE-WRITE CHECK: NinjaTrader and every strategy using this book must be stopped.")
    print("The helper will refuse a lower peak or changed lifecycle unless the explicit")
    print("--allow-peak-reset override was supplied after a documented account reset.")

    stamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        body = write_peak_file(seeds, out, stamp, args.allow_peak_reset)
    except (SeedError, OSError) as exc:
        print("ERROR: peak file was not replaced: %s" % exc, file=sys.stderr)
        return 2

    print("")
    print("Wrote %s" % os.path.abspath(out))
    print("Backup %s" % os.path.abspath(out + ".bak"))
    print("")
    for line in body.rstrip("\n").split("\n"):
        print("  " + line)
    print("")
    print("Chart properties that must match these rows exactly:")
    for s in sorted(seeds, key=lambda x: x["instance"]):
        print("  Instance %d  %s   Seat starting balance=%.0f  Seat trailing drawdown=%.0f"
              % (s["instance"], s["account"], s["start"], s["dd"]))
    print("  All %d charts: Frozen floor offset=%.0f (book manifest - must be identical)"
          % (len(seeds), FROZEN_OFFSET))
    print("  Strategy: %s" % ("the routed GG strategy (PropRouterGG)" if router == "GG"
                              else "the routed RTL strategy (PropRouter)"))
    print("")
    print("Next:")
    if args.install:
        print("  1. The file is already in place. Every strategy in book %r must have"
              % args.book)
        print("     been stopped when this ran - the router rewrites the file on every")
        print("     new equity high and could otherwise race this replacement.")
        print("  2. Fully restart NinjaTrader. Disabling and re-enabling a strategy does")
        print("     NOT reload the peak file; the load is latched per book per process.")
        print("  3. Start the strategies; each should print 'peak seeded at ...'.")
    else:
        print("  1. Stop every strategy in book %r before copying this into place. The"
              % args.book)
        print("     router rewrites the file on every new equity high and would clobber it.")
        print("  2. Copy to:  %s" % os.path.join(
            nt8_state_dir(router) or "<Documents>/NinjaTrader 8/%s" % folder,
            os.path.basename(out)))
        print("  3. Fully restart NinjaTrader, then start the strategies; each should")
        print("     print 'peak seeded at ...'.")
    print("")
    print("  The file name carries the Book ID. This file only serves charts whose")
    print("  Book ID property is exactly %r. A different Book ID looks for a" % args.book)
    print("  different file, finds nothing, and every seat reports PEAK NOT SEEDED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
