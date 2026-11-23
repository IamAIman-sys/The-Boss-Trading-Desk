"""Closes reader: official daily closes, and the last close before a date and time.

Two functions (the Week 4 data contract):
  daily_closes(ticker, start_date, end_date)  -> the official daily closes, both dates inclusive
  last_close_before(ticker, when)             -> the last close before a date and time (Eastern)

A trading day's close is at 4:00 PM Eastern. A close counts as "before" a time only when its
4:00 PM is strictly earlier than that time.

The source is set in .env:
  LSEG_APP_KEY=...   LSEG Workspace desktop session (lseg-data); the Workspace app must be open.
  CLOSES_FILE=...    a CSV export kept OUTSIDE this project folder: ticker,date,close[,volume][,session]
If both are set, CLOSES_FILE wins (it lets you work while LSEG is not reachable).
If neither is set, or the source has nothing for the ticker, each function returns
"not available", and the desk and the seeker still finish.

Rules: never estimate a close; never use a when-issued price; never write closes into the
repository. The reader's output travels only as one close (and derived values) in code.
"""
from __future__ import annotations

import argparse
import csv
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import subprocess
import sys
from zoneinfo import ZoneInfo

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent
EASTERN = ZoneInfo("America/New_York")
CLOSE_TIME = time(16, 0)
NOT_AVAILABLE = "not available"

# lseg-data request. CHECK THESE ON YOUR FIRST RUN (Workspace Data Item Browser), and compare
# one close with the exchange's official close: the course rule is that the exchange decides.
# TR.CLOSEPRICE with Adjusted=0 asks for the unadjusted close as reported for that date.
LSEG_CLOSE_FIELD = "TR.CLOSEPRICE"
LSEG_VOLUME_FIELD = "TR.ACCUMULATEDVOLUME"
LSEG_PARAMETERS = {"Adjusted": 0}
LSEG_MAX_ROWS = 10000                       # get_history's documented count limit
RIC_SUFFIXES = (".O", ".N", ".A", ".K", ".P", ".Z")  # Nasdaq, NYSE, NYSE American, NYSE Arca, Arca, Cboe BZX
LOOKBACK_DAYS = 10                          # calendar days searched back for the last close
# lseg-data needs httpx 0.27 and crewAI needs httpx 0.28, so lseg-data lives in its own environment.
# When the desk's Python cannot import it, the reader asks that environment for the rows; the rows
# travel back through memory (stdout), never through a file.
LSEG_VENV = Path.home() / ".codex" / "venvs" / "us-spinoff-lseg"
LSEG_SECONDS = 120


def settings(env_path=ROOT / ".env"):
    return dotenv_values(env_path, interpolate=False) if Path(env_path).exists() else {}


def _day(value):
    return value if isinstance(value, date) and not isinstance(value, datetime) else date.fromisoformat(str(value)[:10])


def _positive(value):
    try:
        number = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, AttributeError):
        return None
    return number if number.is_finite() and number > 0 else None


def parse_when(when):
    """A datetime in Eastern time. Text: 'YYYY-MM-DDTHH:MM:SS' or 'YYYY-MM-DD HH:MM:SS' (Eastern) or ISO with offset."""
    if isinstance(when, datetime):
        moment = when
    else:
        moment = datetime.fromisoformat(str(when).strip().replace(" ", "T", 1))
    return moment.replace(tzinfo=EASTERN) if moment.tzinfo is None else moment.astimezone(EASTERN)


def close_moment(day):
    return datetime.combine(_day(day), CLOSE_TIME, tzinfo=EASTERN)


class FileSource:
    """A CSV export: ticker,date,close[,volume]. It must sit outside the project folder."""

    def __init__(self, path):
        self.path = Path(path).expanduser().resolve()
        if self.path == ROOT or ROOT in self.path.parents:
            raise ValueError("CLOSES_FILE is inside the project folder. Move the export outside it, "
                             "so no agent reads it and it never enters the repository.")
        self.name = f"export file {self.path.name}"

    def rows(self, ticker, start, end):
        if not self.path.exists():
            return None
        found = []
        with self.path.open(newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
                if row.get("ticker", "").upper() != ticker:
                    continue
                day = _day(row["date"])
                if start <= day <= end:
                    found.append({"date": day.isoformat(), "close": row.get("close"), "volume": row.get("volume") or None,
                                  "session": row.get("session") or None})
        return found, True


class LsegSource:
    """LSEG Workspace desktop session through lseg-data, with the App Key from .env."""

    def __init__(self, app_key):
        self.app_key = app_key
        self.name = "LSEG Workspace (lseg-data)"

    def rows(self, ticker, start, end, run=subprocess.run):
        try:
            import lseg.data as ld  # imported here: the tests and the file source do not need it
        except ImportError:
            return self._rows_from_lseg_python(ticker, start, end, run)
        return self._rows_here(ld, ticker, start, end)

    def _rows_from_lseg_python(self, ticker, start, end, run):
        python = next((p for p in (LSEG_VENV / "bin" / "python", LSEG_VENV / "Scripts" / "python.exe") if p.is_file()), None)
        if python is None:
            raise ImportError(f"lseg-data is not installed here or in {LSEG_VENV}")
        done = run([str(python), str(Path(__file__).resolve()), "--lseg-rows", ticker, start.isoformat(), end.isoformat()],
                   capture_output=True, text=True, timeout=LSEG_SECONDS,
                   env={**os.environ, "LSEG_APP_KEY": self.app_key})  # the key goes by environment, not argv
        if done.returncode != 0:
            last = [line.strip() for line in (getattr(done, "stderr", "") or "").splitlines() if line.strip()]
            detail = (last[-1] if last else "no error text")[:300]
            if self.app_key:
                detail = detail.replace(self.app_key, "<key>")  # never print the key
            raise RuntimeError(f"LSEG environment exit code {done.returncode}: {detail}")
        lines = [line for line in done.stdout.splitlines() if line.strip()]
        answer = json.loads(lines[-1]) if lines else None
        if not answer:
            return None
        self.name = answer["name"]
        return answer["rows"], answer["complete"]

    def _rows_here(self, ld, ticker, start, end):
        ld.open_session(app_key=self.app_key)
        try:
            for ric in (ticker + suffix for suffix in RIC_SUFFIXES):
                frame = ld.get_history(universe=ric, fields=[LSEG_CLOSE_FIELD, LSEG_VOLUME_FIELD],
                                       interval="daily", start=start.isoformat(), end=end.isoformat(),
                                       parameters=LSEG_PARAMETERS, count=LSEG_MAX_ROWS,
                                       **_field_name_headers(ld))
                if frame is None or frame.empty:
                    continue
                close = _column(frame, LSEG_CLOSE_FIELD)
                volume = _column(frame, LSEG_VOLUME_FIELD)
                if close is None:
                    continue
                found = [{"date": _day(index).isoformat(), "close": None if str(row[close]) == "nan" else row[close],
                          "volume": None if volume is None or str(row[volume]) == "nan" else row[volume]}
                         for index, row in frame.iterrows()]
                found = [r for r in found if r["close"] is not None]
                if found:
                    self.name = f"LSEG Workspace (lseg-data) {ric} {LSEG_CLOSE_FIELD} Adjusted=0"
                    return found, len(frame) < LSEG_MAX_ROWS  # complete only if not cut at the row limit
            return None
        finally:
            ld.close_session()


def _field_name_headers(ld):
    """Ask for field names (not display titles) as column headers. lseg-data 2.x: header_type; older: a flag."""
    header_type = getattr(ld, "HeaderType", None)
    return {"header_type": header_type.NAME} if header_type is not None else {"use_field_names_in_headers": True}


def _column(frame, field):
    """The frame's column for a field, named "TR.CLOSEPRICE" or "CLOSEPRICE" (any case), or None."""
    wanted = {field.upper(), field.upper().removeprefix("TR.")}
    return next((c for c in frame.columns if str(c).upper() in wanted), None)


def source_from_env(env=None):
    env = settings() if env is None else env
    if env.get("CLOSES_FILE"):
        return FileSource(env["CLOSES_FILE"])
    if env.get("LSEG_APP_KEY"):
        return LsegSource(env["LSEG_APP_KEY"])
    return None


def daily_closes(ticker, start_date, end_date, source=None):
    """The official daily closes between two dates (inclusive), in the seeker's schema, or "not available"."""
    ticker = str(ticker).strip().upper()
    start, end = _day(start_date), _day(end_date)
    if end < start:
        raise ValueError("end_date is before start_date")
    try:
        source = source or source_from_env()
        result = source.rows(ticker, start, end) if source else None
    except ValueError:
        raise
    except Exception as exc:  # the vendor library or the file failed: say so, never guess
        detail = f": {exc}" if isinstance(exc, RuntimeError) and str(exc) else ""
        print(f"Closes reader: source failed ({type(exc).__name__}{detail}); prices not available.", file=sys.stderr)
        return NOT_AVAILABLE
    if not result:
        return NOT_AVAILABLE
    rows, complete = result
    closes, seen = [], {}
    for row in rows:
        price = _positive(row["close"])
        if price is None:
            continue
        if row["date"] in seen and seen[row["date"]] != price:
            print(f"Closes reader: two different closes for {ticker} on {row['date']}; not available.", file=sys.stderr)
            return NOT_AVAILABLE
        seen[row["date"]] = price
        # Keep the source's own labels: a when-issued row stays when-issued, so no part can use it
        # as a first close. A row with no label is a regular-way official close (the RIC asked for).
        item = {"date": row["date"], "close": str(price), "currency": "USD", "session": row.get("session") or "regular",
                "kind": row.get("kind") or "official_close", "source": source.name}
        volume = _positive(row.get("volume")) if row.get("volume") not in (None, "") else None
        if volume is not None:
            item["volume"] = str(volume)
        if row["date"] not in [c["date"] for c in closes]:
            closes.append(item)
    if not closes:
        return NOT_AVAILABLE
    closes.sort(key=lambda c: c["date"])
    return {"status": "ok", "ticker": ticker, "start_date": start.isoformat(), "end_date": end.isoformat(),
            "complete": bool(complete), "closes": closes}


def last_close_before(ticker, when, source=None):
    """The last official close whose 4:00 PM Eastern is strictly before `when`, or "not available"."""
    moment = parse_when(when)
    end = moment.date()
    series = daily_closes(ticker, end - timedelta(days=LOOKBACK_DAYS), end, source=source)
    if series == NOT_AVAILABLE:
        return NOT_AVAILABLE
    before = [c for c in series["closes"] if close_moment(c["date"]) < moment
              and c["session"] == "regular" and c["kind"] == "official_close"]
    if not before:
        return NOT_AVAILABLE
    last = before[-1]
    return {"status": "ok", "ticker": series["ticker"], "date": last["date"], "close": last["close"],
            "source": last["source"], "before_et": moment.isoformat(),
            "rule": "last official close at 4:00 PM Eastern strictly before the time"}


def lseg_rows_main(ticker, start, end):
    """Run inside the LSEG environment: print one JSON line with the rows, for the desk's reader only."""
    source = LsegSource(os.environ.get("LSEG_APP_KEY", ""))
    import lseg.data as ld
    result = source._rows_here(ld, ticker, _day(start), _day(end))
    answer = None if not result else {"name": source.name, "rows": result[0], "complete": result[1]}
    print(json.dumps(answer, default=str))
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--lseg-rows"] and len(argv) == 4:
        return lseg_rows_main(*argv[1:])
    parser = argparse.ArgumentParser(description="Print one official close, or a count of closes (never the list).")
    parser.add_argument("ticker")
    parser.add_argument("when", nargs="?", help="Eastern date and time, YYYY-MM-DDTHH:MM:SS: print the last close before it")
    parser.add_argument("--from", dest="start", help="with --to: print how many closes the source has, and the first and last")
    parser.add_argument("--to", dest="end")
    args = parser.parse_args(argv)
    if args.start and args.end:
        series = daily_closes(args.ticker, args.start, args.end)
        if series == NOT_AVAILABLE:
            print(NOT_AVAILABLE)
            return 1
        first, last = series["closes"][0], series["closes"][-1]
        print(json.dumps({"ticker": series["ticker"], "count": len(series["closes"]), "complete": series["complete"],
                          "first": first, "last": last}, indent=2))
        return 0
    if not args.when:
        parser.error("give a date and time, or --from and --to")
    result = last_close_before(args.ticker, args.when)
    print(json.dumps(result, indent=2) if isinstance(result, dict) else result)
    return 0 if isinstance(result, dict) else 1


if __name__ == "__main__":
    sys.exit(main())
