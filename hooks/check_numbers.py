"""The hook: read every number in a saved worksheet and check it against its source (Week 4 Lab 07).

It reads the worksheet itself, never a file written for the hook. Each number outside brackets
and backticks is a claim, and the bracket at the end of its line says what kind:
  [tag us-gaap:X; period S to E; FORM ACCN]  looked up EXACTLY in the run's facts file (companyfacts.json)
  [tag us-gaap:X; at E; FORM ACCN]           the same, for an instant fact
  [file PATH Ln]                             every number is on line n of that saved filing text
  [computed]                                 "a op b ... = c": recomputed from the printed inputs
  [worksheet file: key.path]                 matched against the skill's worksheet file
  [closes reader: key]                       matched against the reader's output saved with the worksheet
  [worksheet line n]                         the same number is on line n (which is checked too)
A date, a time, an accession number, a line number, a CIK, a form name ("10-K", "Form 4") or
anything in backticks is an identifier, not a claim, and is skipped. A number of no such kind is
a failure. The judgment lines may state no number at all.

  .venv/bin/python hooks/check_numbers.py PATH/worksheet.md     check one file; silent when it passes
  .venv/bin/python hooks/check_numbers.py --hook                 the agent's Stop event (reads JSON on stdin)

Exit 0: every number holds (no output). Exit 2: refused; each failed line is printed on stderr.
It reads files only. It makes no network request and no model call.
"""
from __future__ import annotations

import argparse
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
WINDOW_MINUTES = int(os.environ.get("CHECK_NUMBERS_WINDOW_MINUTES", "120"))  # --hook: files written this recently

IDENTIFIERS = [
    r"`[^`]*`",                                   # anything in backticks
    r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:[+-]\d{2}:\d{2})?)?\b",  # dates and times
    r"\b\d{2}:\d{2}:\d{2}\b",
    r"\b\d{10}-\d{2}-\d{6}\b",                    # accession numbers
    r"\bL\d+(?:-L?\d+)?\b",                       # line numbers
    r"\bCIK\s*\d+\b",
    r"\b(?:10-K|10-Q|8-K|10-12[BG]|S-1|S-4|EX-\d+(?:\.\d+)?)(?:/A)?\b",
    r"\bForm\s+(?:10|4|3|5)(?:/A)?s?\b",
    r"\bworksheet line \d+\b",
]
IDENTIFIER = re.compile("|".join(IDENTIFIERS))
NUMBER = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?")
BRACKET = re.compile(r"\[([^\[\]]*)\]")
NO_NUMBER_LINES = ("Judgment:", "What would change it:")


def dec(text):
    try:
        return Decimal(str(text).replace(",", "").replace("$", "").strip())
    except InvalidOperation:
        return None


def places(text):
    text = text.replace(",", "")
    return len(text.split(".")[1]) if "." in text else 0


def numbers(text):
    """Number tokens outside identifiers, as written."""
    return [m.group(0) for m in NUMBER.finditer(IDENTIFIER.sub(" ", text))]


# ---------- a tiny arithmetic reader (+ - × * / and parentheses), Decimal only ----------

def evaluate(expression):
    tokens = re.findall(r"\d[\d,]*(?:\.\d+)?|[-+×*/()]", expression)
    if "".join(tokens).replace(",", "") != re.sub(r"\s+", "", expression).replace(",", ""):
        raise ValueError("the expression has text that is not arithmetic")
    position = 0

    def peek():
        return tokens[position] if position < len(tokens) else None

    def take():
        nonlocal position
        position += 1
        return tokens[position - 1]

    def factor():
        token = take()
        if token == "(":
            value = expr()
            if take() != ")":
                raise ValueError("unbalanced parentheses")
            return value
        if token == "-":
            return -factor()
        return Decimal(token.replace(",", ""))

    def term():
        value = factor()
        while peek() in ("×", "*", "/"):
            op = take()
            right = factor()
            value = value * right if op in ("×", "*") else value / right
        return value

    def expr():
        value = term()
        while peek() in ("+", "-"):
            op = take()
            right = term()
            value = value + right if op == "+" else value - right
        return value

    result = expr()
    if position != len(tokens):
        raise ValueError("the expression did not end where expected")
    return result


# ---------- the checks ----------

class Context:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.folder = self.path.parent
        self.lines = self.path.read_text(encoding="utf-8").splitlines()
        meta_path = self.folder / "worksheet_meta.json"
        self.meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        self._facts = self._reader = self._config = None

    def facts(self):
        if self._facts is None:
            self._facts = json.loads(Path(self.meta["facts_file"]).read_text(encoding="utf-8"))
        return self._facts

    def reader(self):
        if self._reader is None:
            self._reader = json.loads((self.folder / "reader_output.json").read_text(encoding="utf-8"))
        return self._reader

    def config(self):
        if self._config is None:
            copy = self.folder / "worksheet_file_used.json"
            if hashlib.sha256(copy.read_bytes()).hexdigest() != self.meta.get("worksheet_file_sha256"):
                raise ValueError("the saved worksheet file does not match the hash recorded when the worksheet ran")
            self._config = json.loads(copy.read_text(encoding="utf-8"))
        return self._config


def check_tag(claim, body_numbers, ctx):
    match = re.fullmatch(r"tag ([\w-]+):(\w+); (?:period (\S+) to (\S+)|at (\S+)); (\S+) (\d{10}-\d{2}-\d{6})", claim.strip())
    if not match:
        return "the tag claim is not in the form 'tag T; period S to E; FORM ACCN'"
    taxonomy, tag, start, end, at, form, accn = match.groups()
    if len(body_numbers) != 1:
        return f"a tag claim holds one number; the line has {len(body_numbers)}"
    entries = [e for units in ctx.facts().get("facts", {}).get(taxonomy, {}).get(tag, {}).get("units", {}).values() for e in units]
    wanted = [e for e in entries if e.get("accn") == accn and e.get("form") == form and e.get("end") == (end or at)
              and (e.get("start") == start if start else not e.get("start"))]
    if not wanted:
        return f"{body_numbers[0]} is not in the facts file: no {taxonomy}:{tag} for that period in {form} {accn}"
    if not any(Decimal(str(e["val"])) == dec(body_numbers[0]) for e in wanted):
        return f"{body_numbers[0]} is not {taxonomy}:{tag} in {form} {accn} (the facts file has {wanted[0]['val']})"
    return None


def check_file(claim, body_numbers, ctx):
    match = re.fullmatch(r"file (.+?) L(\d+)", claim.strip())
    if not match:
        return "the file claim is not in the form 'file PATH Ln'"
    path = (ctx.folder / match.group(1)).resolve()
    if not path.exists():
        return f"the saved filing text {match.group(1)} is missing"
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    n = int(match.group(2))
    if not 1 <= n <= len(lines):
        return f"{match.group(1)} has no line {n}"
    on_line = {dec(t) for t in NUMBER.findall(lines[n - 1])}
    for token in body_numbers:
        if dec(token) not in on_line:
            return f"{token} is not on line {n} of {match.group(1)}"
    return None


def check_computed(body, ctx):
    statement = body.split(": ", 1)[1] if ": " in body else body
    statement = IDENTIFIER.sub(" ", statement)
    if statement.count("=") != 1:
        return "a computed claim needs exactly one '='"
    left, right = statement.split("=")
    result = NUMBER.search(right)
    if not result:
        return "the computed claim has no result"
    if numbers(right) != [result.group(0)]:
        return "the result side has more than one number"
    try:
        value = evaluate(left.strip())
    except (ValueError, InvalidOperation, ZeroDivisionError) as exc:
        return f"cannot recompute '{left.strip()}': {exc}"
    shown = result.group(0)
    rounded = value.quantize(Decimal(1).scaleb(-places(shown)), rounding=ROUND_HALF_UP)
    if rounded != dec(shown):
        return f"{shown} is not {left.strip()} (recomputed: {rounded})"
    return None


def check_setting(claim, body_numbers, ctx):
    key = claim.split(":", 1)[1].strip()
    value = ctx.config()
    for part in key.split("."):
        value = value.get(part) if isinstance(value, dict) else None
    if value is None:
        return f"the worksheet file has no value at {key}"
    for token in body_numbers:
        if dec(token) != dec(value):
            return f"{token} is not {key} in the worksheet file ({value})"
    return None


def check_reader(claim, body_numbers, ctx):
    key = claim.split(":", 1)[1].strip()
    value = ctx.reader().get(key)
    if value is None:
        return f"the reader's output has no {key}"
    if len(body_numbers) != 1 or dec(body_numbers[0]) != dec(value):
        return f"{', '.join(body_numbers)} is not the reader's {key} ({value})"
    return None


def check_line_reference(claims, body_numbers, ctx):
    pool = set()
    for claim in claims:
        n = int(re.fullmatch(r"worksheet line (\d+)", claim.strip()).group(1))
        if 1 <= n <= len(ctx.lines):
            pool |= {dec(t) for t in numbers(BRACKET.sub(" ", ctx.lines[n - 1]))}
    for token in body_numbers:
        if dec(token) not in pool:
            return f"{token} is not on the worksheet line it names"
    return None


def check_line(text, ctx):
    """None when the line holds, else the reason."""
    if not text.strip() or text.startswith("#"):
        return None
    claims = BRACKET.findall(text)
    body = BRACKET.sub(" ", text)
    found = numbers(body)
    if text.startswith(NO_NUMBER_LINES):
        return f"the judgment states a number ({found[0]})" if found else None
    if not found:
        return None
    kinds = [c.strip() for c in claims]
    if not kinds:
        return f"{found[0]} has no source claim"
    if any(k == "computed" for k in kinds):
        return check_computed(body.strip().lstrip("- "), ctx)
    if any(k.startswith("tag ") for k in kinds):
        return check_tag(next(k for k in kinds if k.startswith("tag ")), found, ctx)
    if any(k.startswith("file ") for k in kinds):
        return check_file(next(k for k in kinds if k.startswith("file ")), found, ctx)
    if any(k.startswith("worksheet file:") for k in kinds):
        return check_setting(next(k for k in kinds if k.startswith("worksheet file:")), found, ctx)
    if any(k.startswith("closes reader:") for k in kinds):
        return check_reader(next(k for k in kinds if k.startswith("closes reader:")), found, ctx)
    references = [k for k in kinds if re.fullmatch(r"worksheet line \d+", k)]
    if references:
        return check_line_reference(references, found, ctx)
    return f"{found[0]} has a claim of no known kind [{kinds[0]}]"


def check_file_all(path):
    """[(line number, reason)] for one worksheet; [] when every number holds."""
    ctx = Context(path)
    if not ctx.meta:
        return [(0, "no worksheet_meta.json beside the worksheet, so the run's facts file is not known")]
    failures = []
    for n, text in enumerate(ctx.lines, 1):
        try:
            reason = check_line(text, ctx)
        except (OSError, ValueError, KeyError) as exc:
            reason = f"cannot check: {exc}"
        if reason:
            failures.append((n, reason))
    return failures


def recent_worksheets(root=ROOT / "runs", minutes=WINDOW_MINUTES):
    since = time.time() - minutes * 60
    return sorted(p for p in Path(root).glob("**/worksheet/*/worksheet*.md") if p.stat().st_mtime >= since)


def report(path, failures):
    lines = [f"refused: {path}"]
    lines += [f"refused: line {n}, {reason}" for n, reason in failures]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check every number in a saved worksheet against its source.")
    parser.add_argument("paths", nargs="*", help="worksheet files to check")
    parser.add_argument("--hook", action="store_true", help="run as the agent's Stop hook (JSON on stdin)")
    args = parser.parse_args(argv)
    if args.hook:
        try:
            event = json.loads(sys.stdin.read() or "{}")
        except ValueError:
            event = {}
        paths = recent_worksheets()
    else:
        event, paths = {}, [Path(p) for p in args.paths]
        if not paths:
            parser.error("give a worksheet path, or --hook")
    refused = [(p, f) for p in paths if (f := check_file_all(p))]
    if not refused:
        return 0
    text = "\n".join(report(p, f) for p, f in refused)
    if args.hook:
        text += ("\nThe skill's output has numbers that do not hold. Do not say the task is done. "
                 "Fix the worksheet by running the skill again, or report each refused line to the user.")
        if event.get("stop_hook_active"):
            # Already sent back once this turn: let the agent stop, but the refusal stays on record.
            print(text, file=sys.stderr)
            return 0
    print(text, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
