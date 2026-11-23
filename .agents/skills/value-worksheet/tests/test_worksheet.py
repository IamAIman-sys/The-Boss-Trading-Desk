"""Worksheet skill and hook tests on made-up data. No network, no vendor data, no real model."""
from datetime import datetime
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
sys.path.insert(0, str(HERE.parents[4] / "hooks"))

import worksheet as ws  # noqa: E402
import check_numbers as hook  # noqa: E402
import closes_reader  # noqa: E402

CIK, ACCN, F4 = "0000000001", "0000000001-30-000001", "0000000002-30-000009"
PERIOD = ("2029-01-01", "2029-12-31")


def fact(val, start=PERIOD[0], end=PERIOD[1], filed="2030-02-01"):
    entry = {"end": end, "val": val, "accn": ACCN, "fy": 2029, "fp": "FY", "form": "10-K", "filed": filed}
    if start:
        entry["start"] = start
    return entry


def companyfacts(filed="2030-02-01"):
    usd = {
        "NetIncomeLoss": [fact(1000, filed=filed)],
        "DepreciationDepletionAndAmortization": [fact(200, filed=filed)],
        "PaymentsToAcquireProductiveAssets": [fact(300, filed=filed)],  # a fallback tag: the first is absent
        "NetCashProvidedByUsedInOperatingActivities": [fact(1100, filed=filed)],
        "ProceedsFromIssuanceOfLongTermDebt": [fact(500, filed=filed)],
        "PaymentsForRepurchaseOfCommonStock": [fact(50, filed=filed)],
        "CashAndCashEquivalentsAtCarryingValue": [fact(400, start=None, filed=filed)],
        "LongTermDebtNoncurrent": [fact(600, start=None, filed=filed)],
        "LongTermDebtCurrent": [fact(100, start=None, filed=filed)],
    }
    return {"facts": {"us-gaap": {
        **{tag: {"units": {"USD": rows}} for tag, rows in usd.items()},
        "WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": [fact(80, filed=filed)]}},
    }}}


FORM4 = """<?xml version="1.0"?>
<ownershipDocument>
<reportingOwner>
<reportingOwnerId>
<rptOwnerName>Made Up Director</rptOwnerName>
</reportingOwnerId>
</reportingOwner>
<nonDerivativeTable>
<nonDerivativeTransaction>
<transactionDate>
<value>2029-12-15</value>
</transactionDate>
<transactionCoding>
<transactionCode>P</transactionCode>
</transactionCoding>
<transactionAmounts>
<transactionShares>
<value>100</value>
</transactionShares>
<transactionPricePerShare>
<value>9.5</value>
</transactionPricePerShare>
</transactionAmounts>
</nonDerivativeTransaction>
<nonDerivativeTransaction>
<transactionCoding>
<transactionCode>S</transactionCode>
</transactionCoding>
<transactionAmounts>
<transactionShares>
<value>999</value>
</transactionShares>
<transactionPricePerShare>
<value>9.9</value>
</transactionPricePerShare>
</transactionAmounts>
</nonDerivativeTransaction>
</nonDerivativeTable>
</ownershipDocument>
"""

CLOSES = [("2029-12-27", "9.00", "1000"), ("2029-12-28", "10.00", "2000"), ("2029-12-31", "11.00", "3000"),
          ("2030-01-02", "12.00", "4000"), ("2030-01-03", "13.00", "5000"), ("2030-01-04", "14.00", "6000")]


class FakeSource:
    name = "fake closes"

    def rows(self, ticker, start, end):
        if ticker != "ZZZT":
            return None
        return [{"date": d, "close": c, "volume": v} for d, c, v in CLOSES if start.isoformat() <= d <= end.isoformat()], True


class EmptySource:
    name = "empty"

    def rows(self, *args):
        return None


class FakeModel:
    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def complete(self, instructions, payload, max_tokens=0):
        self.calls.append((instructions, payload))
        return self.answers.pop(0)


GOOD = {"why_cheap_or_not": "The seller had no reason to keep it; the market may not have looked.",
        "what_would_change_it": "A next filing that shows capital spending rising faster than cash from operations."}

CONFIG = {
    "persona_file": "",
    "value_range": {"method": "owner_cash_flow_multiple", "subtract_net_debt": True,
                    "low": {"multiple": 10}, "mid": {"multiple": 15}},
    "view": {"compare_price_with": "mid"},
    "client": {"purchase_size_usd": 1000, "max_share_of_daily_volume_pct": 5, "median_volume_days": 3},
    "insiders": {"lookback_days": 365},
    "conviction": {"high_if_margin_of_safety_pct_at_least": 20, "high_requires_buyable": True,
                   "high_requires_insider_purchases": False},
}


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.run = self.tmp / "MADE_UP_CO__2030-01-04"
        self.run.mkdir()
        write = lambda name, obj: (self.run / name).write_text(json.dumps(obj), encoding="utf-8")
        write("manifest.json", {"company": {"ticker": "ZZZT", "cik": CIK, "name": "Made Up Co"}})
        write("facts.json", {"company": {"ticker": "ZZZT", "cik": CIK, "name": "Made Up Co"},
                             "periods": {"current": {"start": PERIOD[0], "end": PERIOD[1]}}})
        write("companyfacts.json", companyfacts())
        write("selected_filings.json", {"8-K": {"accessionNumber": "0000000001-30-000002", "accepted": "2030-01-04 16:30:00"},
                                        "10-K": {"accessionNumber": ACCN}})
        write("submissions.json", {"filings": {"recent": {"form": ["4", "8-K"], "filingDate": ["2029-12-16", "2030-01-04"],
                                                          "accessionNumber": [F4, "0000000001-30-000002"],
                                                          "primaryDocument": ["xslF345X05/form4.xml", "a.htm"]}}})
        cache = self.run / "worksheet" / "form4"
        cache.mkdir(parents=True)
        (cache / f"{F4}.xml").write_text(FORM4, encoding="utf-8")
        persona = self.tmp / "persona.md"
        persona.write_text("Identity: a patient value investor (made up for the test).", encoding="utf-8")
        self.config = json.loads(json.dumps(CONFIG))
        self.config["persona_file"] = str(persona)
        self.config_path = self.tmp / "worksheet.json"
        self.config_path.write_text(json.dumps(self.config), encoding="utf-8")
        self.registry = self.tmp / "registry.json"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def build(self, source=FakeSource(), model=None, registry=None, minute=0):
        return ws.build(self.run, self.config, registry_path=registry or self.registry, sec=None,
                        model=model or FakeModel([GOOD]), source=source, config_path=self.config_path,
                        now=datetime(2030, 1, 4, 18, minute, tzinfo=closes_reader.EASTERN))

    def text(self, folder):
        return (folder / "worksheet.md").read_text(encoding="utf-8")


class ConfigTests(unittest.TestCase):
    def test_blank_template_stops_and_lists_what_you_must_write(self):
        with self.assertRaises(ws.WorksheetError) as caught:
            ws.load_config(ws.WORKSHEET_FILE)
        for key in ("value_range.method", "client.purchase_size_usd", "persona_file"):
            self.assertIn(key, str(caught.exception))

    def test_growing_method_needs_rate_above_growth(self):
        with tempfile.TemporaryDirectory() as folder:
            config = json.loads(json.dumps(CONFIG))
            config["persona_file"] = "x.md"
            config["value_range"].update(method="owner_cash_flow_growing",
                                         low={"discount_rate_pct": 5, "growth_pct": 6}, mid={"discount_rate_pct": 9, "growth_pct": 2})
            path = Path(folder) / "w.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            with self.assertRaises(ws.WorksheetError):
                ws.load_config(path)


class WorksheetTests(Fixture):
    def test_owner_cash_flow_and_value_range_arithmetic_is_printed(self):
        text = self.text(self.build())
        self.assertIn("1,000 + 200 - 300 = 900 USD [computed]", text)        # owner cash flow
        self.assertIn("600 + 100 - 400 = 300 USD [computed]", text)          # net debt
        self.assertIn("900 × 10 = 9,000 USD [computed]", text)               # low case
        self.assertIn("9,000 - 300 = 8,700 USD [computed]", text)
        self.assertIn("8,700 / 80 = 108.75 USD [computed]", text)            # low case per share
        self.assertIn("13,500 - 300 = 13,200", text)
        self.assertIn("[tag us-gaap:PaymentsToAcquireProductiveAssets; period 2029-01-01 to 2029-12-31; 10-K", text)

    def test_price_is_the_last_close_before_the_filing_time(self):
        text = self.text(self.build())
        self.assertIn("- price: 14.00 USD, close of 2030-01-04", text)  # 16:30 filing: that day's 4:00 PM close
        self.assertIn("14 / 108.75 = 0.13 x [computed]", text)

    def test_view_conviction_and_liquidity(self):
        text = self.text(self.build())
        self.assertIn("- view: more than the price", text)
        self.assertIn("[worksheet line", text)
        # median of 12x4000, 13x5000, 14x6000 = 65,000; 1,000 / 65,000 = 1.5385 %
        self.assertIn("1,000 / 65,000 × 100 = 1.5385 % [computed]", text)
        self.assertIn("- can you buy it at the purchase size: yes", text)
        self.assertIn("- conviction: high", text)

    def test_only_code_p_purchases_are_counted(self):
        text = self.text(self.build())
        self.assertIn("Made Up Director, 2029-12-15: 100 shares", text)
        self.assertIn("100 × 9.5 = 950.00 USD [computed]", text)
        self.assertNotIn("999", text)

    def test_not_in_registry_prints_not_applicable_and_the_rest_runs(self):
        text = self.text(self.build())
        self.assertIn("spinoff facts (parent, ratio, dates): not applicable", text)
        self.assertIn("## What the parent pushed into it\n- not applicable", text)
        self.assertIn("historical [tag", text)

    def test_no_close_prints_not_computed(self):
        text = self.text(self.build(source=EmptySource()))
        self.assertIn("- price: not computed", text)
        self.assertIn("- view: not computed", text)
        self.assertIn("- conviction: not computed", text)
        self.assertIn("price: the closes reader returned not available", text.split("## Not known")[1])

    def test_model_numbers_are_sent_back_once_then_refused(self):
        bad = {"why_cheap_or_not": "It trades at 5 times cash.", "what_would_change_it": "x"}
        model = FakeModel([bad, bad])
        text = self.text(self.build(model=model))
        self.assertEqual(len(model.calls), 2)
        self.assertIn("Judgment: not written", text)
        self.assertNotIn("5 times", text)

    def test_model_sees_facts_and_value_range_but_not_liquidity(self):
        model = FakeModel([GOOD])
        self.build(model=model)
        payload = json.dumps(model.calls[0][1])
        self.assertIn("owner cash flow", payload)
        self.assertNotIn("median daily dollar volume", payload)
        self.assertNotIn("purchase size", payload)

    def test_spinoff_facts_come_from_the_registry_texts(self):
        text_file = self.tmp / "seeker_text.txt"
        text_file.write_text("Information statement\nParent: Made Up Parent Corp\n"
                             "Distribution ratio: one share for every 4 shares\n"
                             "We will make a cash distribution of $250 million to Made Up Parent Corp.\n"
                             "We will incur indebtedness of $300 million under a term loan.\n"
                             "Under the tax matters agreement we indemnify the parent.\n", encoding="utf-8")
        doc = {"form": "10-12B", "filing": "https://www.sec.gov/x-index.html", "url": "https://www.sec.gov/x.htm",
               "filed": "2029-06-01", "text_file": str(text_file)}
        source = lambda line, quote: {"filing": doc["filing"], "document": doc["url"], "filed": doc["filed"], "form": "10-12B",
                                      "section": "Cover", "line": line, "quote": quote, "text_file": str(text_file)}
        record = {"cik": CIK, "documents": [doc], "facts": {
            "parent": {"value": "Made Up Parent Corp", "source": source(2, "")},
            "distribution_ratio": {"value": "one share for every 4 shares", "source": source(3, "")},
            "distribution_date": {"value": "2029-07-01", "source": source(3, "")}}}
        self.registry.write_text(json.dumps({"companies": {CIK: record}}), encoding="utf-8")
        folder = self.build()
        text = self.text(folder)
        self.assertIn("- distribution ratio: one share for every 4 shares [file form10/", text)
        self.assertIn("cash to the parent (line found; read it): $250 million; pro forma [file form10/", text)
        self.assertIn("reported after the spin [tag", text)   # the 10-K was filed after the distribution date
        self.assertIn("- record date: not known", text)
        self.assertEqual(hook.check_file_all(folder / "worksheet.md"), [])


class HookTests(Fixture):
    def test_clean_worksheet_is_silent(self):
        folder = self.build()
        self.assertEqual(hook.check_file_all(folder / "worksheet.md"), [])
        self.assertEqual(hook.main([str(folder / "worksheet.md")]), 0)

    def seeded(self, folder, old, new):
        text = self.text(folder)
        self.assertIn(old, text)
        seeded = folder / "worksheet_seeded.md"
        seeded.write_text(text.replace(old, new, 1), encoding="utf-8")
        return seeded, text.split("\n").index(next(l for l in text.split("\n") if old in l)) + 1

    def test_seeded_tag_amount_is_refused_by_line(self):
        folder = self.build()
        seeded, line = self.seeded(folder, "- after-tax earnings (net income): 1,000 USD", "- after-tax earnings (net income): 1,001 USD")
        failures = hook.check_file_all(seeded)
        self.assertEqual([n for n, _ in failures], [line])
        self.assertIn("1,001 is not us-gaap:NetIncomeLoss", failures[0][1])
        self.assertEqual(hook.main([str(seeded)]), 2)

    def test_seeded_computed_amount_is_refused(self):
        folder = self.build()
        seeded, line = self.seeded(folder, "= 900 USD [computed]", "= 901 USD [computed]")
        self.assertEqual([n for n, _ in hook.check_file_all(seeded)], [line])

    def test_seeded_rate_price_and_filing_line_are_refused(self):
        folder = self.build()
        for old, new in (("multiple: 10 [worksheet file", "multiple: 11 [worksheet file"),
                         ("- price: 14.00 USD", "- price: 15.00 USD"),
                         (": 100 shares [file", ": 101 shares [file")):
            seeded, line = self.seeded(folder, old, new)
            self.assertEqual([n for n, _ in hook.check_file_all(seeded)], [line], old)

    def test_number_with_no_claim_and_number_in_judgment_fail(self):
        folder = self.build()
        ctx = hook.Context(folder / "worksheet.md")
        self.assertIn("no source claim", hook.check_line("- a figure: 42 USD", ctx))
        self.assertIn("states a number", hook.check_line("Judgment: it trades at 3 times sales", ctx))
        self.assertIn("no known kind", hook.check_line("- a figure: 42 USD [press release]", ctx))

    def test_identifiers_are_skipped(self):
        folder = self.build()
        ctx = hook.Context(folder / "worksheet.md")
        for line in ("Filings read: 8-K 0000000001-30-000002; 10-K 0000000001-30-000001; Form 4 0000000002-30-000009.",
                     "Worksheet run: 2030-01-04 18:00:00 Eastern. Saved run: `MADE_UP_CO__2030-01-04`.",
                     "- Form 4s read: those filed 2029-01-04 to 2030-01-04, saved in `../form4/`"):
            self.assertIsNone(hook.check_line(line, ctx), line)

    def test_changed_worksheet_file_copy_is_refused(self):
        folder = self.build()
        (folder / "worksheet_file_used.json").write_text("{}", encoding="utf-8")
        self.assertTrue(hook.check_file_all(folder / "worksheet.md"))

    def test_hook_mode_blocks_once_then_lets_the_agent_stop(self):
        folder = self.build()
        seeded, _ = self.seeded(folder, "= 900 USD [computed]", "= 901 USD [computed]")
        original = hook.recent_worksheets
        hook.recent_worksheets = lambda: [folder / "worksheet.md", seeded]
        stdin = sys.stdin
        try:
            import io
            sys.stdin = io.StringIO("{}")
            self.assertEqual(hook.main(["--hook"]), 2)
            sys.stdin = io.StringIO('{"stop_hook_active": true}')
            self.assertEqual(hook.main(["--hook"]), 0)
        finally:
            hook.recent_worksheets, sys.stdin = original, stdin

    def test_arithmetic_reader(self):
        self.assertEqual(hook.evaluate("900 × (1 + 2 / 100) / (9 / 100 - 2 / 100)"), hook.Decimal("13114.28571428571428571428571"))
        with self.assertRaises(ValueError):
            hook.evaluate("900 × import os")


if __name__ == "__main__":
    unittest.main()
