#!/usr/bin/env python3
"""Run the Lab 06 filing-backed spinoff screen. Human factors are required."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

from core import (CORE_FACTS, REGISTRATION_FORMS, WINDOW_UNITS, SeekerError, build_record, choose_prices,
                  classify, day, load_factors, measurements, rank, value)
from edgar import SECClient, base_url, discover, domestic_status, read_filing, submissions

SKILL = Path(__file__).resolve().parents[1]
ROOT = Path(__file__).resolve().parents[4]


def save(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)


def load_reader(path):
    if path is None:
        return None
    path = Path(path).resolve()
    if not path.is_file():
        raise SeekerError("Closes-reader file does not exist. Supply your own Python reader path.")
    spec = importlib.util.spec_from_file_location("spinoff_user_closes_reader", path)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception:
        raise SeekerError("Could not load closes reader; check it separately. No exception content was logged.") from None
    reader = getattr(module, "daily_closes", None)
    if not callable(reader):
        raise SeekerError("Your reader must export daily_closes(ticker, start_date, end_date). See references/contracts.md.")
    return reader


def prices_for(record, reader, as_of):
    distribution, ticker = value(record, "distribution_date"), value(record, "ticker")
    if not distribution or not ticker:
        return {"reason": "Missing distribution date or filing-backed regular-way ticker; prices not available."}
    distribution = day(distribution)
    if distribution >= as_of:
        return {"reason": "No completed date after distribution in this run's range."}
    if reader is None:
        return {"reason": "No closes reader supplied; prices not available."}
    try:
        payload = reader(ticker, (distribution + timedelta(days=1)).isoformat(), as_of.isoformat())
    except Exception:
        return {"reason": "Closes reader failed; prices not available. Check the reader separately."}
    return choose_prices(payload, ticker, distribution, as_of)


def collect_company(client, cik, index_by_cik, as_of, metrics, evidence, previous=None):
    metadata, own_filings = submissions(client, cik, as_of)
    # Index rows catch records not yet incorporated into the submissions response.
    indexed = index_by_cik.get(cik, [])
    merged = {f["accession"]: f for f in indexed}
    merged.update({f["accession"]: f for f in own_filings})
    own_filings = sorted(merged.values(), key=lambda f: (f["filed"], f["accession"]))
    name = metadata.get("name") or next((f["name"] for f in indexed), cik)
    documents, issues = [], []
    for filing in own_filings:
        if filing["form"] not in REGISTRATION_FORMS | {"CERT", "CERT/A", "8-K", "8-K/A"}:
            continue
        try:
            docs, errors = read_filing(client, filing, evidence)
            documents.extend(docs)
            issues.extend(errors)
        except SeekerError as exc:
            issues.append(str(exc))
    record = build_record(cik, name, documents, own_filings, metrics, issues, domestic_status(metadata))
    record["incorporation_source"] = {"url": f"https://data.sec.gov/submissions/CIK{cik}.json",
                                      "stateOfIncorporation": metadata.get("stateOfIncorporation")}
    parent_cik = value(record, "parent_cik")
    stored_parent = None
    if previous and not parent_cik and not any(f["field"] == "parent_cik" for f in record["history"]):
        candidate = previous["facts"].get("parent_cik")
        current_parent = value(record, "parent")
        old_parent = value(previous, "parent")
        parent_conflict = any("Conflicting parent " in issue for issue in record["issues"])
        if (candidate and not parent_conflict and (not current_parent or old_parent == current_parent)
                and candidate.get("source", {}).get("filing") and candidate["source"].get("section")
                and candidate["source"].get("filed") and day(candidate["source"]["filed"]) <= as_of):
            stored_parent = candidate
            parent_cik = candidate["value"]
    if parent_cik and parent_cik != cik:
        try:
            _, parent_filings = submissions(client, parent_cik, as_of)
            parent_by_accession = {f["accession"]: f for f in index_by_cik.get(parent_cik, [])}
            parent_by_accession.update({f["accession"]: f for f in parent_filings})
            parent_filings = sorted(parent_by_accession.values(), key=lambda f: (f["filed"], f["accession"]))
            for filing in parent_filings:
                if filing["form"] not in {"8-K", "8-K/A"}:
                    continue
                try:
                    docs, errors = read_filing(client, filing, evidence)
                    documents.extend({**doc, "parent_document": True} for doc in docs)
                    issues.extend(errors)
                except SeekerError as exc:
                    issues.append(str(exc))
        except SeekerError as exc:
            issues.append(str(exc))
        new = build_record(cik, name, documents, own_filings, metrics, issues, domestic_status(metadata))
        new["incorporation_source"] = record["incorporation_source"]
        record = new
        if stored_parent:
            record["facts"]["parent_cik"] = stored_parent
            record["history"].append(stored_parent)
    elif not parent_cik:
        record["issues"].append("Parent CIK not found in readable filings; parent's distribution 8-K could not be searched.")
    return record


def screen(records, config, start, as_of, reader=None):
    rows, eligible = [], []
    for record in records:
        status = classify(record, as_of, start, config["window_days"], config.get("window_unit", "calendar_days"))
        prices = prices_for(record, reader, as_of) if status["category"] in {"window", "unranked", "past"} else {"reason": "No trading name eligible for a price in this section."}
        row = {"cik": record["cik"], "name": record["name"], "status": status, "prices": prices,
               "facts": record["facts"], "measurements": measurements(record, prices, as_of),
               "issues": record["issues"], "rejections": record["rejections"]}
        rows.append(row)
        if status["category"] == "window":
            eligible.append(row)
    ranked = rank(eligible, config["factors"], newest_first_on_ties=config.get("newest_first_on_ties", False))
    for row in eligible:
        if row["missing_factors"]:
            row["status"]["category"] = "unranked"
            row["status"]["reasons"].append("Missing active factor inputs: " + ", ".join(row["missing_factors"]))
    return rows, ranked


def safe(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def fact_value(row, key):
    item = row["facts"].get(key)
    if not item:
        return "not found"
    if key == "distribution_ratio":
        return f"{item['value']['numerator']} for {item['value']['denominator']}"
    return str(item["value"])


def source_text(source):
    if not source:
        return "not found"
    return f"{source.get('filing', '')}; {source.get('document', '')}; section {source.get('section', '')}; L{source.get('line', '')}; {source.get('quote', '')}"


def dated_price(quote):
    return f"{quote['close']} USD on {quote['date']}" if quote else "not available"


def render(rows, ranked, config, run_date, index_sources, start, index_start, as_of, errors):
    price_dates = sorted({r["prices"][key]["date"] for r in rows for key in ("first", "latest") if key in r["prices"]})
    index_date = max((s["through"] for s in index_sources if s.get("through")), default="not available")
    tie_rule = ("Equal totals put the later distribution date first. Equal dates then use CIK for stable display."
                if config.get("newest_first_on_ties") else "Equal totals use CIK for stable display.")
    lines = [f"Run date: {run_date} | Price date(s): {', '.join(price_dates) or 'not available'} | Index date: {index_date}", "",
             "# Spinoff screen", "", f"Distribution start: {start}; as of: {as_of}; index search starts: {index_start}.",
             f"Window: distribution date through distribution date + {config['window_days']} {WINDOW_UNITS[config.get('window_unit', 'calendar_days')]}, inclusive. Trading proof is required.",
             "Weights and directions are unvalidated screen settings. This run does not test predictive returns.",
             "Points = weight × within-factor percentile. Percentile = (worse values + 0.5 × equal OTHER values) / (pool size − 1); a one-name pool receives 0.5. Higher/lower follows the factor file.",
             tie_rule,
             "Each factor's pool includes all otherwise eligible in-window names with that metric, even if another metric is missing. A zero weight removes only that factor's points. Missing active metrics leave the name unranked.", "",
             "## Declared factors", ""]
    for factor in config["factors"]:
        lines.append(f"- {safe(factor['name'])}: metric {safe(factor['metric'])}; direction {factor['direction']}; weight {factor['weight']}; chapter {safe(factor['chapter'])}." + (" Adds no points." if str(factor['weight']) in {"0", "0.0"} else ""))
    lines += ["", "## In-window names by rank", "", "| Name | Parent | Distribution | Window ends | First close | Points per factor |", "| --- | --- | --- | --- | --- | --- |"]
    for row in ranked:
        points = ", ".join(f"{safe(name)} {item['points']}" for name, item in row["points"].items())
        lines.append(f"| {safe(row['name'])} | {safe(fact_value(row, 'parent'))} | distributed {fact_value(row, 'distribution_date')} | window ends {row['status']['window_end']} | {dated_price(row['prices'].get('first'))} | {points} |")
    if not ranked:
        lines.append("\nNo names could be ranked from the established facts and active factors.")
    for row in rows:
        if row.get("points"):
            lines += ["", f"### Factor points: {safe(row['name'])} ({row['cik']})"]
            if "rank" in row:
                lines.append(f"Rank {row['rank']}, total points {row['total_points']}.")
                for key in ("first", "latest"):
                    quote = row["prices"].get(key)
                    if quote:
                        lines.append(f"- {key} close: {dated_price(quote)} ({safe(quote['source'])})")
            for name, points in row["points"].items():
                if points["weight"] == "0":
                    lines.append(f"- {safe(name)}: 0 points (weight 0).")
                    continue
                measurement = points["source"]
                evidence = measurement["source"]
                metric = points["metric"]
                display = points["value"]
                if metric in {"first_close", "latest_close"}:
                    display = dated_price(evidence)
                    reference = evidence["source"]
                elif metric == "return_since_first_close_pct":
                    display += "%"
                    reference = " to ".join(f"{dated_price(evidence[k])} ({evidence[k]['source']})" for k in ("first", "latest"))
                else:
                    reference = json.dumps(measurement, ensure_ascii=False)
                lines.append(f"- {safe(name)}: value {display}; {points['arithmetic']} = {points['points']} points; pool {points['pool_size']}, worse {points['worse_count']}, tied others {points['equal_other_count']}.")
                lines.append("  Input evidence: " + safe(reference))
    for category, heading in (("watch", "Watch list: registered or listing approved, not yet proven trading"),
                              ("unranked", "Unranked: missing evidence or inputs"), ("dropped", "Dropped and why"),
                              ("past", "Past the window"), ("outside", "Before the requested distribution start"),
                              ("outside_us", "Outside the U.S. screen")):
        lines += ["", "## " + heading, ""]
        subset = [r for r in rows if r["status"]["category"] == category]
        if category == "unranked":
            subset.extend(r for r in rows if r["status"]["category"] == "watch"
                          and any(not r["facts"].get(k) for k in ("distribution_date", "record_date")))
        if not subset:
            lines.append("None.")
        for row in subset:
            lines.append(f"- {safe(row['name'])} ({row['cik']}): {row['status']['stage']}; distribution {fact_value(row, 'distribution_date')}; " + safe("; ".join(row["status"]["reasons"])))
            for reason in row["rejections"]:
                lines.append("  " + safe(reason["reason"] + ": " + source_text(reason["source"])))
            for key in ("first", "latest"):
                if key in row["prices"]:
                    p = row["prices"][key]
                    lines.append(f"  {key} close: {p['close']} USD on {p['date']}; {safe(p['source'])}.")
    lines += ["", "## Registry facts and citations", ""]
    for row in rows:
        lines.append(f"### {safe(row['name'])} ({row['cik']})")
        for key in CORE_FACTS:
            fact = row["facts"].get(key)
            lines.append(f"- {key}: {safe(fact_value(row, key))}. " + safe(source_text(fact["source"]) if fact else "Not found; registry value is blank."))
    lines += ["", "## What the data cannot show", "",
              "Extraction accepts explicit labels and supported sentences only. Unrecognized tables, image-only documents, indirect parent identifiers, conditional dates and ambiguous statements require manual filing review. Blank does not mean zero or absent.",
              "The screen does not establish historical index membership, forced selling, analyst coverage, standalone cost adjustments, value or investment suitability. No model estimates those facts.",
              "U.S. scope uses the SEC submissions state-of-incorporation code. Unknown domicile remains unranked. Submissions metadata is current, not a reconstructed historical snapshot.",
              "First close is strictly after the distribution date, from a reader-attested complete series of official regular-way USD closes. Same-day, when-issued and adjusted prices are never used as the first close. No reader or incomplete coverage means not available.",
              "This is a filing-date screen, not a point-in-time backtest; a same-day filing may arrive after market close. Full indexes may have publication lag. Index date above is the latest indexed filing date actually read."]
    if index_start > date(1994, 7, 1):
        lines.append("Search coverage is restricted by --index-start. Registrations before that date can be missed unless already in the registry or found through a later CERT; this screen is not an exhaustive historical universe.")
    for error in errors:
        lines.append("- Incomplete coverage: " + safe(error))
    for row in rows:
        missing = [k for k in CORE_FACTS if not row["facts"].get(k)]
        if missing:
            lines.append(f"- {row['cik']}: missing {', '.join(missing)}.")
        for issue in row["issues"]:
            lines.append(f"- {row['cik']}: {safe(issue)}")
        if "reason" in row["prices"]:
            lines.append(f"- {row['cik']}: {safe(row['prices']['reason'])}")
    lines += ["", "## Index sources", ""]
    lines.extend(f"- {s['url']} (through {s['through'] or 'no rows in range'})" for s in index_sources)
    lines += ["", "screens, not recommendations"]
    return "\n".join(lines) + "\n"


def run(args, client, reader, config):
    start, as_of, index_start = day(args.start_date), day(args.as_of), day(args.index_start)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M-%S-%fZ")
    folder = Path(args.output) / stamp
    folder.mkdir(parents=True, exist_ok=False)
    save(folder / "factors_used.json", config)
    registry_path = Path(args.output) / "registry.json"
    previous = {}
    if registry_path.exists():
        try:
            previous = json.loads(registry_path.read_text(encoding="utf-8"))
        except ValueError:
            raise SeekerError("Existing registry is invalid JSON; restore it before running.") from None
    rows, indexes = discover(client, index_start, as_of)
    index_by_cik = {}
    candidates = set()
    for row in rows:
        index_by_cik.setdefault(row["cik"], []).append(row)
        if row["form"] in REGISTRATION_FORMS | {"CERT", "CERT/A"}:
            candidates.add(row["cik"])
    del rows
    candidates.update(previous.get("companies", {}))
    records, errors = [], []
    metrics = [f["metric"] for f in config["factors"]]
    for cik in sorted(candidates):
        print(f"Reading registration trail for CIK {cik}", flush=True)
        try:
            records.append(collect_company(client, cik, index_by_cik, as_of, metrics, folder / "filings",
                                           previous.get("companies", {}).get(cik)))
        except SeekerError as exc:
            errors.append(f"CIK {cik}: {exc}")
    screen_rows, ranked = screen(records, config, start, as_of, reader)
    payload = {"schema_version": 1, "run_date": stamp, "as_of": args.as_of, "start_date": args.start_date,
               "index_start": args.index_start, "index_sources": indexes, "errors": errors,
               "companies": {r["cik"]: r for r in records}}
    # Retain old rows when retrieval fails, but never rank stale rows as current.
    for cik, old in previous.get("companies", {}).items():
        if cik not in payload["companies"]:
            payload["companies"][cik] = {**old, "stale": True}
    save(folder / "registry.json", payload)
    save(registry_path, payload)
    save(folder / "screen.json", {"run_date": stamp, "rows": screen_rows, "errors": errors})
    report = render(screen_rows, ranked, config, stamp, indexes, start, index_start, as_of, errors)
    path = folder / "report.md"
    path.write_text(report, encoding="utf-8")
    print(f"Report: {path.resolve()}")
    print(f"Registry: {registry_path.resolve()}")
    return 2 if errors else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-date", required=True, help="Include distributions on or after YYYY-MM-DD")
    parser.add_argument("--as-of", default=datetime.now(ZoneInfo("America/New_York")).date().isoformat())
    parser.add_argument("--index-start", default="1994-07-01", help="Registration discovery begins here; shortening this range restricts coverage")
    parser.add_argument("--factors", type=Path, default=SKILL / "factors.json")
    parser.add_argument("--env", type=Path, default=ROOT / ".env")
    parser.add_argument("--closes-reader", type=Path, help="Your own Python module with daily_closes(ticker, start_date, end_date)")
    parser.add_argument("--output", type=Path, default=ROOT / "runs" / "spinoff-seeker")
    args = parser.parse_args(argv)
    try:
        config = load_factors(args.factors)  # Before network, reader import or output creation.
        start, as_of, index_start = day(args.start_date), day(args.as_of), day(args.index_start)
        if not date(1994, 7, 1) <= index_start <= start <= as_of:
            raise SeekerError("Require 1994-07-01 <= index-start <= start-date <= as-of.")
        if as_of > datetime.now(ZoneInfo("America/New_York")).date():
            raise SeekerError("As-of cannot be in the future.")
        reader_path = args.closes_reader
        if reader_path is None and (ROOT / "closes_reader.py").is_file():
            reader_path = ROOT / "closes_reader.py"
        reader = load_reader(reader_path)
        client = SECClient(args.env, args.output / "cache")
        return run(args, client, reader, config)
    except (SeekerError, OSError) as exc:
        print("ERROR:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
