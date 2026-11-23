"""Value worksheet: one name, one file, every figure with its source (Week 4 Lab 07).

Input: a saved run of the agent team (a runs/live record folder, a flow run folder, or a data run
folder). The facts come from the run's own saved files, in code. One model call writes the
judgment from the filing facts, the value range and the price against the low case; it may write
no number. The liquidity line, the view and the conviction are added in code after the call.

Every line with an amount ends with its claim, in brackets, so the hook can check it:
  [tag us-gaap:X; period S to E; 10-K ACCN]   an XBRL fact in the run's companyfacts.json, exactly
  [tag us-gaap:X; at E; 10-K ACCN]            an instant XBRL fact
  [file PATH Ln]                              a line of a filing text saved with the worksheet
  [computed]                                  "a op b ... = c", recomputed from the printed inputs
  [worksheet file: key.path]                  a rate or a setting in worksheet.json
  [closes reader: key]                        a value in reader_output.json, saved with the worksheet
  [worksheet line n]                          the same number as on line n of this worksheet

No model computes a number. Nothing in the code names a company.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import re
import shutil
import statistics
import sys

SKILL_DIR = Path(__file__).resolve().parents[1]
ROOT = SKILL_DIR.parents[2]
sys.path.insert(0, str(ROOT))

import closes_reader  # noqa: E402
import equity_desk as data  # noqa: E402

WORKSHEET_FILE = SKILL_DIR / "worksheet.json"
REGISTRY = ROOT / "runs" / "spinoff-seeker" / "registry.json"
ANNUAL_FORMS = {"10-K", "10-K/A"}
NOT_KNOWN, NOT_COMPUTED, NOT_APPLICABLE = "not known", "not computed", "not applicable"

# key: (label, kind, unit, tags in order of preference)
CONCEPTS = {
    "net_income": ("after-tax earnings (net income)", "duration", "USD", ("NetIncomeLoss", "ProfitLoss")),
    "depreciation": ("depreciation and amortization", "duration", "USD", (
        "DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
        "DepreciationAndAmortization", "Depreciation")),
    "capex": ("capital spending", "duration", "USD", (
        "PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets")),
    "cfo": ("cash from operations", "duration", "USD", ("NetCashProvidedByUsedInOperatingActivities",)),
    "debt_raised": ("debt raised", "duration", "USD", (
        "ProceedsFromIssuanceOfLongTermDebt", "ProceedsFromIssuanceOfSeniorLongTermDebt",
        "ProceedsFromIssuanceOfDebt", "ProceedsFromDebtNetOfIssuanceCosts")),
    "debt_repaid": ("debt repaid", "duration", "USD", (
        "RepaymentsOfLongTermDebt", "RepaymentsOfSeniorDebt", "RepaymentsOfDebt")),
    "buybacks": ("share buybacks", "duration", "USD", ("PaymentsForRepurchaseOfCommonStock",)),
    "dividends": ("dividends paid", "duration", "USD", ("PaymentsOfDividendsCommonStock", "PaymentsOfDividends")),
    "acquisitions": ("acquisitions, net of cash acquired", "duration", "USD", ("PaymentsToAcquireBusinessesNetOfCashAcquired",)),
    "cash": ("cash and cash equivalents", "instant", "USD", ("CashAndCashEquivalentsAtCarryingValue",)),
    "debt_noncurrent": ("long-term debt, noncurrent", "instant", "USD", (
        "LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations")),
    "debt_current": ("long-term debt, current portion", "instant", "USD", (
        "LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent")),
    "diluted_shares": ("diluted weighted-average shares", "duration", "shares", ("WeightedAverageNumberOfDilutedSharesOutstanding",)),
}
METHODS = {
    "owner_cash_flow_multiple": ("multiple",),
    "owner_cash_flow_yield": ("required_yield_pct",),
    "owner_cash_flow_growing": ("discount_rate_pct", "growth_pct"),
}
# Information-statement searches (spinoff names only). Each finds whole lines; a person reads them.
CASH_TO_PARENT = re.compile(r"\bcash\b.*\b(distribution|dividend|payment|transfer)\b|\b(distribution|dividend|payment|transfer)\b.*\bcash\b", re.I)
DEBT_RAISED = re.compile(r"\b(incur|borrow|issue|enter into|raise)\w*\b.*\b(indebtedness|notes|term loan|credit facility|debt)\b", re.I)
LEFT_BY_PARENT = {
    "indemnification": re.compile(r"\bindemnif", re.I),
    "tax matters agreement": re.compile(r"\btax matters agreement\b", re.I),
    "transition services agreement": re.compile(r"\btransition services agreement\b", re.I),
    "employee matters agreement": re.compile(r"\bemployee matters agreement\b", re.I),
    "non-compete or restriction": re.compile(r"\bnon-?compet|\brestrict(ion|ed|s)?\b.*\b(compete|business|dividend|activities)\b", re.I),
    "guarantee": re.compile(r"\bguarante", re.I),
}
AMOUNT = re.compile(r"\$\s?\d[\d,]*(?:\.\d+)?(?:\s(?:thousand|million|billion))?", re.I)
MAX_LINES_PER_SEARCH = 3


class WorksheetError(Exception):
    pass


# ---------- formatting and arithmetic ----------

def num(value):
    return value if isinstance(value, Decimal) else Decimal(str(value))


def show(value, places=None):
    value = num(value)
    if places is not None:
        value = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
        return f"{value:,.{places}f}"
    text = f"{value:,f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def operand(value):
    """A number as an input of a printed expression: a negative one in parentheses."""
    return f"({show(value)})" if num(value) < 0 else show(value)


def get_path(config, path):
    item = config
    for key in path.split("."):
        item = item.get(key) if isinstance(item, dict) else None
    return item


# ---------- inputs ----------

def resolve_run(path):
    """(data run folder, flow run folder or None, live record folder or None) for any saved run folder."""
    path = Path(path).resolve()
    if (path / "live.json").exists():
        flow = Path(json.loads((path / "live.json").read_text(encoding="utf-8"))["source_run"])
        return flow.parents[1], flow, path
    if path.parent.name == "flow" and (path / "report.md").exists():
        return path.parents[1], path, None
    if (path / "manifest.json").exists():
        flows = sorted((path / "flow").glob("*/report.md")) if (path / "flow").exists() else []
        return path, (flows[-1].parent if flows else None), None
    raise WorksheetError(f"{path} is not a saved run: give a runs/live record folder, a flow run folder or a data run folder.")


def load_config(path=WORKSHEET_FILE, need_persona=True):
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    blank = []

    def need(key):
        value = get_path(config, key)
        if value is None or value == "":
            blank.append(key)
        return value

    method = need("value_range.method")
    if method and method not in METHODS:
        raise WorksheetError(f"value_range.method must be one of {', '.join(METHODS)}; it is {method!r}.")
    need("value_range.subtract_net_debt")
    for case in ("low", "mid"):
        for rate in METHODS.get(method, ()):
            need(f"value_range.{case}.{rate}")
    compare = need("view.compare_price_with")
    if compare and compare not in ("low", "mid"):
        raise WorksheetError("view.compare_price_with must be low or mid.")
    for key in ("client.purchase_size_usd", "client.max_share_of_daily_volume_pct", "client.median_volume_days",
                "insiders.lookback_days", "conviction.high_if_margin_of_safety_pct_at_least",
                "conviction.high_requires_buyable", "conviction.high_requires_insider_purchases"):
        need(key)
    if need_persona:
        need("persona_file")
    if blank:
        raise WorksheetError(f"{Path(path).name} has blank values you must write by hand: " + ", ".join(blank)
                             + ". The skill never fills them in.")
    if method == "owner_cash_flow_growing":
        for case in ("low", "mid"):
            if num(get_path(config, f"value_range.{case}.discount_rate_pct")) <= num(get_path(config, f"value_range.{case}.growth_pct")):
                raise WorksheetError(f"value_range.{case}: discount_rate_pct must be above growth_pct.")
    return config


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def xbrl_fact(companyfacts, key, period):
    """The 10-K fact for the run's fiscal period, first tag in order that has one; None if none."""
    label, kind, unit, tags = CONCEPTS[key]
    taxonomy = companyfacts.get("facts", {}).get("us-gaap", {})
    for tag in tags:
        matches = [e for e in taxonomy.get(tag, {}).get("units", {}).get(unit, [])
                   if e.get("form") in ANNUAL_FORMS and e.get("end") == period["end"]
                   and (e.get("start") == period["start"] if kind == "duration" else not e.get("start"))]
        if matches:
            entry = max(matches, key=lambda e: (e.get("filed", ""), e.get("accn", "")))
            return {"key": key, "label": label, "kind": kind, "unit": unit, "tag": f"us-gaap:{tag}",
                    "value": num(entry["val"]), "start": entry.get("start"), "end": entry["end"],
                    "accn": entry["accn"], "form": entry["form"], "filed": entry["filed"]}
    return None


def registry_record(cik, path=REGISTRY):
    if not Path(path).exists():
        return None
    companies = read_json(path).get("companies", {})
    return companies.get(str(cik).zfill(10)) or companies.get(str(int(cik)))


# ---------- the worksheet ----------

class Sheet:
    def __init__(self):
        self.lines, self.not_known = [], []

    def add(self, text=""):
        self.lines.append(text)
        return len(self.lines)  # 1-based line number of the line just added

    def unknown(self, label, reason):
        self.not_known.append(f"{label}: {reason}")
        return self.add(f"- {label}: {NOT_KNOWN} ({reason})")


def fact_line(sheet, fact, mark):
    period = f"period {fact['start']} to {fact['end']}" if fact["kind"] == "duration" else f"at {fact['end']}"
    return sheet.add(f"- {fact['label']}: {show(fact['value'])} {fact['unit']}; {mark} "
                     f"[tag {fact['tag']}; {period}; {fact['form']} {fact['accn']}]")


def computed(sheet, label, expression, value, unit="USD", places=None):
    return sheet.add(f"- {label}: {expression} = {show(value, places)} {unit} [computed]".replace("  [", " ["))


def search_lines(text, pattern, need_amount=True, limit=MAX_LINES_PER_SEARCH):
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        if pattern.search(line) and (AMOUNT.search(line) or not need_amount):
            found.append((number, line))
            if len(found) == limit:
                break
    return found


def save_filing_texts(record, folder, sec):
    """The registry's Form 10 / information statement texts, saved with the worksheet. [(label, path, doc)]."""
    out, saved = folder / "form10", []
    for doc in record.get("documents", []):
        if doc.get("parent_document"):
            continue
        name = re.sub(r"[^\w.-]+", "_", f"{doc.get('form', 'doc')}_{doc.get('filing', '')[-24:]}_{Path(doc.get('url', 'doc')).name}")[:120]
        target = out / (name + ".txt")
        source = Path(doc["text_file"]) if doc.get("text_file") else None
        if source and not source.is_absolute():
            source = ROOT / source
        out.mkdir(parents=True, exist_ok=True)
        if source and source.exists():
            shutil.copyfile(source, target)  # the seeker's own text: its line numbers match the registry
        elif doc.get("url") and sec:
            target.write_text(data.plain_text(sec.get(doc["url"])), encoding="utf-8")
        else:
            continue
        saved.append((f"{doc.get('form')} {doc.get('filing', '')}", target, doc))
    return saved


def form4_purchases(submissions, cik, filed_at, lookback_days, cache, sec):
    """Code P rows from the issuer's Form 4s filed inside the lookback. [(row dict)], [form 4 accessions read]."""
    recent = submissions.get("filings", {}).get("recent", {})
    first_day = (filed_at - timedelta(days=int(lookback_days))).date().isoformat()
    last_day = filed_at.date().isoformat()
    rows, read, missing = [], [], []
    for i, form in enumerate(recent.get("form", [])):
        day = recent["filingDate"][i]
        if form != "4" or not first_day <= day <= last_day:
            continue
        accn, document = recent["accessionNumber"][i], recent["primaryDocument"][i].split("/")[-1]
        target = cache / f"{accn}.xml"
        if not target.exists():
            if sec is None:
                missing.append(accn)
                continue
            cache.mkdir(parents=True, exist_ok=True)
            target.write_bytes(sec.get(data.archive_base(cik, accn) + document))
        read.append(accn)
        rows.extend(code_p_rows(target, accn))
    return rows, read, missing, first_day, last_day


def code_p_rows(path, accn):
    """Open-market purchases (transaction code P) in one Form 4 XML, with the line of each value."""
    lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    text = "\n".join(lines)
    owner = re.search(r"<rptOwnerName>\s*([^<]+?)\s*</rptOwnerName>", text)
    rows = []
    for block in re.finditer(r"<nonDerivativeTransaction>.*?</nonDerivativeTransaction>", text, re.S):
        body = block.group(0)
        if not re.search(r"<transactionCode>\s*P\s*</transactionCode>", body):
            continue
        start_line = text.count("\n", 0, block.start()) + 1

        def value(tag):
            match = re.search(rf"<{tag}>\s*(?:<footnoteId[^>]*/>\s*)*<value>\s*([^<]+?)\s*</value>", body, re.S)
            if not match:
                return None, None
            offset = block.start() + match.start(1)
            return match.group(1), text.count("\n", 0, offset) + 1

        shares, shares_line = value("transactionShares")
        price, price_line = value("transactionPricePerShare")
        day, _ = value("transactionDate")
        rows.append({"accn": accn, "file": path, "owner": owner.group(1) if owner else NOT_KNOWN,
                     "date": (day or "")[:10], "shares": shares, "shares_line": shares_line,
                     "price": price, "price_line": price_line, "block_line": start_line})
    return rows


def median_dollar_volume(ticker, filed_at, days, source=None):
    """Median of close x volume over the last `days` trading days whose close is before the filing time."""
    start = (filed_at - timedelta(days=int(days) * 2 + 14)).date()
    series = closes_reader.daily_closes(ticker, start, filed_at.date(), source=source)
    if series == closes_reader.NOT_AVAILABLE:
        return None
    rows = [c for c in series["closes"] if closes_reader.close_moment(c["date"]) < filed_at and c.get("volume")
            and c.get("session") == "regular" and c.get("kind") == "official_close"]
    rows = rows[-int(days):]
    if len(rows) < int(days):
        return None
    values = [num(c["close"]) * num(c["volume"]) for c in rows]
    return {"median_dollar_volume": str(statistics.median(values)), "volume_days_found": len(rows),
            "volume_first_date": rows[0]["date"], "volume_last_date": rows[-1]["date"]}


DIGIT = re.compile(r"\d")


def judgment(model, persona, payload, attempts=2):
    """One model call (one send-back if it states a number). Returns (dict or None, note)."""
    instructions = (persona.strip() + "\n\n---\nRules of this task (code checks them):\n"
                    "Return JSON only: {\"why_cheap_or_not\": \"...\", \"what_would_change_it\": \"...\"}.\n"
                    "why_cheap_or_not: why this name may be cheap, or why it is not that story, from the facts given.\n"
                    "what_would_change_it: what in the next filing would change the view.\n"
                    "Name at least one thing that no number in the facts shows.\n"
                    "Write NO digits at all. Refer to a figure by its name (for example: the low case, owner cash flow). "
                    "Do not compute anything. Use only the facts given.")
    message = dict(payload)
    for attempt in range(attempts):
        result = model.complete(instructions, message, max_tokens=3000)
        texts = [str(result.get("why_cheap_or_not", "")).strip(), str(result.get("what_would_change_it", "")).strip()]
        if all(texts) and not any(DIGIT.search(t) for t in texts):
            return ({"why_cheap_or_not": texts[0], "what_would_change_it": texts[1]},
                    "one model call" if attempt == 0 else "two model calls, after one send-back")
        message = {**payload, "send_back": "Your answer had a digit or an empty field. Write both fields with no digits."}
    return None, "the model's answer had digits or an empty field in both attempts"


def build(run_path, config, *, registry_path=REGISTRY, sec=None, model=None, source=None, filed=None, now=None,
          config_path=WORKSHEET_FILE):
    """Write the worksheet. Returns the worksheet folder."""
    data_run, flow, live = resolve_run(run_path)
    now = now or datetime.now(closes_reader.EASTERN)
    folder = data_run / "worksheet" / now.strftime("%Y-%m-%d_%H-%M-%S")
    folder.mkdir(parents=True, exist_ok=False)
    facts_file = read_json(data_run / "facts.json")
    company, period = facts_file["company"], facts_file["periods"]["current"]
    companyfacts = read_json(data_run / "companyfacts.json")
    selected = read_json(data_run / "selected_filings.json")
    filed = filed or (selected.get("8-K") or {}).get("accepted")
    filed_at = closes_reader.parse_when(filed) if filed else None
    ticker = company["ticker"]
    record = registry_record(company["cik"], registry_path)
    spin = record is not None and bool((record.get("facts") or {}).get("distribution_date"))
    distribution = record["facts"]["distribution_date"]["value"] if spin else None

    def mark(fact):
        if not spin:
            return "historical"
        return "reported after the spin" if fact["filed"] >= distribution else "historical"

    s = Sheet()
    reader_out = {}
    s.add(f"# {company['name']} ({ticker}): value worksheet, {now.date().isoformat()}")
    filings_line = s.add("")  # filled in at the end: the filings read
    s.add(f"Worksheet run: {now.strftime('%Y-%m-%d %H:%M:%S')} Eastern. Filing time used: "
          f"{filed_at.strftime('%Y-%m-%d %H:%M:%S') + ' Eastern' if filed_at else NOT_KNOWN}. "
          f"Saved run: `{data_run.name}`.")
    s.add("Screens to look at, not a recommendation.")
    read = [f"{form} {row['accessionNumber']}" for form, row in selected.items() if isinstance(row, dict) and row.get("accessionNumber")]

    # Facts
    s.add()
    s.add("## Facts")
    facts = {key: xbrl_fact(companyfacts, key, period) for key in CONCEPTS}
    if spin:
        texts = save_filing_texts(record, folder, sec)
        read += [label for label, _, _ in texts]
        for key, label in (("parent", "parent"), ("parent_cik", "parent CIK"), ("distribution_ratio", "distribution ratio"),
                           ("record_date", "record date"), ("distribution_date", "distribution date")):
            fact = record["facts"].get(key)
            source_doc = next((t for t in texts if fact and Path(t[2].get("text_file") or "").name
                               and Path(t[2].get("text_file")).name == Path(fact["source"].get("text_file") or "").name), None)
            if not fact:
                s.unknown(label, "the seeker's registry has no filing-backed value")
            elif source_doc is None:
                s.unknown(label, "the registry's saved filing text is missing, so its line cannot be checked")
            else:
                s.add(f"- {label}: {fact['value']} [file {source_doc[1].relative_to(folder)} L{fact['source']['line']}]")
    else:
        texts = []
        s.add(f"- spinoff facts (parent, ratio, dates): {NOT_APPLICABLE} (the ticker is not in the seeker's registry)")
    s.add(f"- fiscal period of the statements: {period['start']} to {period['end']} (annual, from the 10-K)")
    for key in ("net_income", "depreciation", "capex", "cfo", "cash", "debt_noncurrent", "debt_current", "diluted_shares"):
        if facts[key]:
            fact_line(s, facts[key], mark(facts[key]))
        else:
            s.unknown(CONCEPTS[key][0], f"no 10-K fact for the period under {', '.join(CONCEPTS[key][3])}")

    # Debt raised and where the cash went
    s.add()
    s.add("## Debt raised and where the cash went")
    for key in ("debt_raised", "debt_repaid", "buybacks", "dividends", "acquisitions"):
        if facts[key]:
            fact_line(s, facts[key], mark(facts[key]))
        else:
            s.unknown(CONCEPTS[key][0], f"no 10-K fact for the period under {', '.join(CONCEPTS[key][3])}")
    if spin:
        for title, pattern in (("cash to the parent (line found; read it)", CASH_TO_PARENT),
                               ("debt raised at the spin (line found; read it)", DEBT_RAISED)):
            hits = [(t, n, line) for t in texts for n, line in search_lines(t[1].read_text(encoding="utf-8"), pattern)][:MAX_LINES_PER_SEARCH]
            for t, n, line in hits:
                s.add(f"- {title}: {', '.join(m.group(0) for m in AMOUNT.finditer(line))}; pro forma "
                      f"[file {t[1].relative_to(folder)} L{n}]")
            if not hits:
                s.unknown(title.split(" (")[0], "looked in the information statement texts, found no line with an amount")

    # Value range
    s.add()
    s.add("## Value range")
    method = config["value_range"]["method"]
    s.add(f"- method: {method} [worksheet file: value_range.method]")
    owner = None
    if all(facts[k] for k in ("net_income", "depreciation", "capex")):
        a, b, c = facts["net_income"]["value"], facts["depreciation"]["value"], facts["capex"]["value"]
        owner = a + b - c
        computed(s, "owner cash flow (after-tax earnings plus depreciation minus capital spending)",
                 f"{operand(a)} + {operand(b)} - {operand(c)}", owner)
    else:
        s.unknown("owner cash flow", "an input above is not known")
    net_debt = None
    if config["value_range"]["subtract_net_debt"]:
        parts = [facts[k] for k in ("debt_noncurrent", "debt_current", "cash")]
        lease = {"CapitalLease" in p["tag"] for p in parts[:2] if p}
        if all(parts) and len(lease) == 1:
            net_debt = parts[0]["value"] + parts[1]["value"] - parts[2]["value"]
            computed(s, "net debt (noncurrent debt plus current debt minus cash)",
                     f"{show(parts[0]['value'])} + {show(parts[1]['value'])} - {show(parts[2]['value'])}", net_debt)
        else:
            s.unknown("net debt", "a debt or cash input is not known, or the two debt tags use different lease definitions")
    per_share = {}
    for case in ("low", "mid"):
        rates = {r: num(config["value_range"][case][r]) for r in METHODS[method]}
        for r, v in rates.items():
            s.add(f"- {case} case {r.replace('_pct', '').replace('_', ' ')}: {show(v)}{' %' if r.endswith('_pct') else ''} "
                  f"[worksheet file: value_range.{case}.{r}]")
        if owner is None:
            s.unknown(f"{case} case value", "owner cash flow is not known")
            continue
        if method == "owner_cash_flow_multiple":
            value, expr = owner * rates["multiple"], f"{operand(owner)} × {show(rates['multiple'])}"
        elif method == "owner_cash_flow_yield":
            value, expr = owner / (rates["required_yield_pct"] / 100), f"{operand(owner)} / ({show(rates['required_yield_pct'])} / 100)"
        else:
            r, g = rates["discount_rate_pct"], rates["growth_pct"]
            value = owner * (1 + g / 100) / (r / 100 - g / 100)
            expr = f"{operand(owner)} × (1 + {operand(g)} / 100) / ({show(r)} / 100 - {operand(g)} / 100)"
        value = value.quantize(Decimal(1), rounding=ROUND_HALF_UP)
        computed(s, f"{case} case value of the business", expr, value)
        if config["value_range"]["subtract_net_debt"]:
            if net_debt is None:
                s.unknown(f"{case} case equity value", "net debt is not known")
                continue
            equity = value - net_debt
            computed(s, f"{case} case equity value", f"{operand(value)} - {operand(net_debt)}", equity)
        else:
            equity = value
        if not facts["diluted_shares"]:
            s.unknown(f"{case} case value per share", "diluted shares are not known")
            continue
        ps = (equity / facts["diluted_shares"]["value"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        per_share[case] = (ps, computed(s, f"{case} case value per share",
                                        f"{operand(equity)} / {show(facts['diluted_shares']['value'])}", ps, places=2))

    # Price against the low case
    price = None
    close = closes_reader.last_close_before(ticker, filed_at, source=source) if filed_at else closes_reader.NOT_AVAILABLE
    if isinstance(close, dict):
        price = num(close["close"])
        reader_out["last_close"] = close["close"]
        s.add(f"- price: {close['close']} USD, close of {close['date']}, last close before the filing time "
              f"(source `{close['source']}`) [closes reader: last_close]")
        if "low" in per_share and per_share["low"][0] > 0:
            low = per_share["low"][0]
            computed(s, "price against the low case (price / low case value per share)", f"{show(price)} / {show(low)}",
                     price / low, unit="x", places=2)
            margin = (low - price) / low * 100
            computed(s, "margin of safety against the low case", f"({show(low)} - {show(price)}) / {show(low)} × 100",
                     margin, unit="%", places=2)
        else:
            s.add(f"- price against the low case: {NOT_COMPUTED} (the low case value per share is not known or not positive)")
    else:
        s.add(f"- price: {NOT_COMPUTED} (the closes reader returned not available)")
        s.add(f"- price against the low case: {NOT_COMPUTED}")
        s.not_known.append("price: the closes reader returned not available")
    value_lines = list(s.lines)

    # What the parent pushed into it, and the parent after the spin
    s.add()
    s.add("## What the parent pushed into it")
    if not spin:
        s.add(f"- {NOT_APPLICABLE} (the ticker is not in the seeker's registry)")
    else:
        for label, pattern in LEFT_BY_PARENT.items():
            hits = [(t, n, line) for t in texts for n, line in search_lines(t[1].read_text(encoding="utf-8"), pattern, need_amount=False)][:1]
            if not hits:
                s.add(f"- {label}: looked in the information statement texts, found none")
                continue
            t, n, line = hits[0]
            amounts = [m.group(0) for m in AMOUNT.finditer(line)]
            s.add(f"- {label}: {', '.join(amounts) + '; pro forma' if amounts else 'amount not stated on the line'} "
                  f"[file {t[1].relative_to(folder)} L{n}]")
    s.add()
    s.add("## The parent after the spin")
    if not spin:
        s.add(f"- {NOT_APPLICABLE} (the ticker is not in the seeker's registry)")
    else:
        parent_cik = (record["facts"].get("parent_cik") or {}).get("value")
        after = None
        if parent_cik and sec:
            recent = sec.json(f"https://data.sec.gov/submissions/CIK{str(parent_cik).zfill(10)}.json")["filings"]["recent"]
            reports = sorted((recent["filingDate"][i], recent["form"][i], recent["accessionNumber"][i])
                             for i in range(len(recent["form"])) if recent["form"][i] in ("10-Q", "10-K")
                             and recent["filingDate"][i] >= distribution)
            after = reports[0] if reports else None
        if after:
            s.add(f"- the parent's first periodic report after the spin: {after[1]} {after[2]}, filed {after[0]}")
            read.append(f"parent {after[1]} {after[2]}")
        else:
            s.unknown("the parent after the spin", "no parent CIK in the registry, or no parent 10-Q or 10-K after the distribution date")

    # Insiders and catalysts
    s.add()
    s.add("## Insiders and catalysts")
    insider_total = None
    if filed_at:
        rows, form4s, missing, first_day, last_day = form4_purchases(read_json(data_run / "submissions.json"), company["cik"], filed_at,
                                                            config["insiders"]["lookback_days"], data_run / "worksheet" / "form4", sec)
        s.add(f"- insider lookback days: {show(config['insiders']['lookback_days'])} [worksheet file: insiders.lookback_days]")
        s.add(f"- Form 4s read: those filed {first_day} to {last_day}, saved in `../form4/`")
        read += [f"Form 4 {a}" for a in form4s]
        amounts = []
        for row in rows:
            rel = Path("..") / "form4" / Path(row["file"]).name
            if not row["shares"] or not row["price"] or row["shares_line"] is None or row["price_line"] is None:
                s.unknown(f"open-market purchase in Form 4 {row['accn']}", "the shares or the price is not stated")
                continue
            s.add(f"- open-market purchase (code P), {row['owner']}, {row['date']}: {row['shares']} shares [file {rel} L{row['shares_line']}]")
            s.add(f"- price paid: {row['price']} USD per share [file {rel} L{row['price_line']}]")
            amount = num(row["shares"]) * num(row["price"])
            amounts.append(amount)
            computed(s, "amount", f"{row['shares']} × {row['price']}", amount, places=2)
        if amounts:
            insider_total = sum(amounts)
            if len(amounts) > 1:
                computed(s, "insiders' open-market purchases, total", " + ".join(show(a, 2) for a in amounts), insider_total, places=2)
        elif missing:
            s.unknown("insiders' open-market purchases (code P)",
                      "some Form 4s in the window were not saved and were not fetched (offline); "
                      "run the skill without --offline")
        else:
            insider_total = Decimal(0)
            s.add("- insiders' open-market purchases (code P): none in the Form 4s read")
        if missing and amounts:
            s.not_known.append("insiders' purchases: some Form 4s in the window were not read (offline), so the total may be low")
    else:
        s.unknown("insiders' purchases", "no filing time, so no lookback window")
    if facts["buybacks"]:
        s.add(f"- buybacks: see the share buybacks line under Debt raised and where the cash went")

    # Judgment (one model call), then the liquidity line in code
    s.add()
    s.add("## Why it may be cheap, or why it is not that story")
    persona_path = ROOT / config["persona_file"] if config.get("persona_file") else None
    note = None
    if model is None:
        result, note = None, "no model call (--no-model)"
    elif not persona_path or not persona_path.exists() or not persona_path.read_text(encoding="utf-8").strip():
        result, note = None, f"the persona file {config.get('persona_file')!r} is missing or empty"
    else:
        payload = {"company": company["name"], "filing_facts_and_value_range": [l for l in value_lines if l.startswith("- ")],
                   "spinoff": bool(spin)}
        result, note = judgment(model, persona_path.read_text(encoding="utf-8"), payload)
    if result:
        s.add(f"Judgment: {result['why_cheap_or_not']}")
        s.add()
        s.add("## What would change the view")
        s.add(f"What would change it: {result['what_would_change_it']}")
        s.add(f"(the persona `{config['persona_file']}`; {note})")
    else:
        s.add(f"Judgment: not written ({note})")
        s.not_known.append(f"judgment: {note}")

    s.add()
    s.add("## Can you buy it")
    liquidity = median_dollar_volume(ticker, filed_at, config["client"]["median_volume_days"], source=source) if filed_at else None
    buyable = None
    size = num(config["client"]["purchase_size_usd"])
    s.add(f"- client's purchase size: {show(size)} USD [worksheet file: client.purchase_size_usd]")
    s.add(f"- median volume days asked: {show(config['client']['median_volume_days'])} [worksheet file: client.median_volume_days]")
    if liquidity:
        reader_out.update(liquidity)
        mddv = num(liquidity["median_dollar_volume"]).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        reader_out["median_dollar_volume"] = str(mddv)
        s.add(f"- median daily dollar volume, {liquidity['volume_first_date']} to {liquidity['volume_last_date']}: "
              f"{show(mddv)} USD [closes reader: median_dollar_volume]")
        share = size / mddv * 100
        computed(s, "purchase size as a share of one day's median dollar volume", f"{show(size)} / {show(mddv)} × 100",
                 share, unit="%", places=4)
        limit = num(config["client"]["max_share_of_daily_volume_pct"])
        s.add(f"- limit: {show(limit)} % [worksheet file: client.max_share_of_daily_volume_pct]")
        buyable = share.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP) <= limit
        s.add(f"- can you buy it at the purchase size: {'yes' if buyable else 'no'}")
    else:
        s.add(f"- median daily dollar volume: {NOT_COMPUTED} (the closes reader has no closes with volumes for the days asked)")
        s.not_known.append("median daily dollar volume: the closes reader returned not available or too few days")

    # View and conviction
    s.add()
    s.add("## View on the release")
    compare = config["view"]["compare_price_with"]
    view = NOT_COMPUTED
    if price is not None and compare in per_share:
        value, line_no = per_share[compare]
        view = "more than the price" if value > price else "less than the price"
        s.add(f"- view: {view}")
        s.add(f"- the one number that decides it: {compare} case value per share {show(value, 2)} USD [worksheet line {line_no}], "
              f"against the price [worksheet line {next(i for i, l in enumerate(s.lines, 1) if l.startswith('- price: '))}]")
    else:
        s.add(f"- view: {NOT_COMPUTED} (the price or the {compare} case value per share is not known)")
    conviction = NOT_COMPUTED
    rule = config["conviction"]
    threshold = num(rule["high_if_margin_of_safety_pct_at_least"])
    s.add(f"- conviction threshold, margin of safety at least: {show(threshold)} % "
          f"[worksheet file: conviction.high_if_margin_of_safety_pct_at_least]")
    if price is not None and "low" in per_share and per_share["low"][0] > 0:
        margin = ((per_share["low"][0] - price) / per_share["low"][0] * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        reasons = ["the margin of safety is " + ("at or above" if margin >= threshold else "below") + " the threshold"]
        high = margin >= threshold
        if rule["high_requires_buyable"]:
            reasons.append("the purchase size is " + ({True: "within", False: "above"}.get(buyable, "not known against") + " the volume limit"))
            high = high and buyable is True
        if rule["high_requires_insider_purchases"]:
            reasons.append("insiders' open-market purchases are " + ("present" if insider_total else "absent or not known"))
            high = high and bool(insider_total)
        conviction = "high" if high else "low"
        s.add(f"- conviction: {conviction} ({'; '.join(reasons)})")
    else:
        s.add(f"- conviction: {NOT_COMPUTED} (the price or the low case is not known)")

    s.add()
    s.add("## Not known")
    for item in s.not_known or ["nothing listed"]:
        s.add(f"- {item}")
    s.add()
    s.add("This is a learning exercise, not financial advice.")
    s.add("AI assistance: Codex, Claude, Gemini, Purdue GenAI Studio (`gpt-oss:120b`). "
          "Human source verification and sign-off are pending.")

    s.lines[filings_line - 1] = "Filings read: " + "; ".join(dict.fromkeys(read)) + "."
    (folder / "worksheet.md").write_text("\n".join(s.lines) + "\n", encoding="utf-8")
    data.save_json(folder / "reader_output.json", reader_out)
    data.save_json(folder / "worksheet_meta.json", {
        "run": str(data_run), "flow_run": str(flow) if flow else None, "live_record": str(live) if live else None,
        "facts_file": str(data_run / "companyfacts.json"), "worksheet_file": str(config_path),
        "worksheet_file_sha256": hashlib.sha256(Path(config_path).read_bytes()).hexdigest(),
        "filed_et": filed_at.isoformat() if filed_at else None, "view": view, "conviction": conviction,
        "spinoff": bool(spin), "written_et": now.isoformat()})
    shutil.copyfile(config_path, folder / "worksheet_file_used.json")
    return folder


def main(argv=None):
    parser = argparse.ArgumentParser(description="Write the value worksheet for a saved agent-team run.")
    parser.add_argument("run", help="a runs/live record folder, a flow run folder, or a data run folder")
    parser.add_argument("--worksheet-file", default=str(WORKSHEET_FILE), help="your worksheet.json")
    parser.add_argument("--registry", default=str(REGISTRY), help="the seeker's registry.json")
    parser.add_argument("--filed", help="filing time override, YYYY-MM-DDTHH:MM:SS Eastern (default: the 8-K's Accepted time)")
    parser.add_argument("--no-model", action="store_true", help="skip the judgment's model call")
    parser.add_argument("--offline", action="store_true", help="no SEC requests: use only files already saved")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.worksheet_file, need_persona=not args.no_model)
        sec = None if args.offline else data.SECClient()
        model = None
        if not args.no_model:
            from model_client import ModelClient
            model = ModelClient()
        folder = build(args.run, config, registry_path=Path(args.registry), sec=sec, model=model,
                       filed=args.filed, config_path=Path(args.worksheet_file))
    except (WorksheetError, data.DeskError, OSError, ValueError, KeyError) as exc:
        print("ERROR:", exc, file=sys.stderr)
        return 1
    print("Worksheet:", folder / "worksheet.md")
    print("Check it with the hook: .venv/bin/python hooks/check_numbers.py", folder / "worksheet.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
