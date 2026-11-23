"""Closes reader tests on made-up data. No network, no vendor library, no real export."""
import tempfile
import unittest
from pathlib import Path

import closes_reader as reader

# Made-up closes for a made-up ticker. 2030-01-04 is a Friday; 2030-01-05/06 are a weekend.
ROWS = [
    {"date": "2030-01-02", "close": "10.00", "volume": "1000"},
    {"date": "2030-01-03", "close": "11.00", "volume": "2000"},
    {"date": "2030-01-04", "close": "12.50", "volume": None},
    {"date": "2030-01-07", "close": "13.00", "volume": "4000"},
]


class FakeSource:
    name = "fake source"

    def __init__(self, rows=ROWS, complete=True):
        self.data, self.complete = rows, complete

    def rows(self, ticker, start, end):
        if ticker != "ZZZT":
            return None
        return [r for r in self.data if start.isoformat() <= r["date"] <= end.isoformat()], self.complete


class ClosesReaderTests(unittest.TestCase):
    def test_unknown_ticker_is_not_available(self):
        self.assertEqual(reader.daily_closes("QQQX", "2030-01-01", "2030-01-31", source=FakeSource()), "not available")
        self.assertEqual(reader.last_close_before("QQQX", "2030-01-04T17:00:00", source=FakeSource()), "not available")

    def test_no_source_configured_is_not_available(self):
        self.assertIsNone(reader.source_from_env({}))

    def test_daily_closes_use_the_seeker_schema(self):
        series = reader.daily_closes("zzzt", "2030-01-03", "2030-01-04", source=FakeSource())
        self.assertEqual(series["status"], "ok")
        self.assertEqual(series["ticker"], "ZZZT")
        self.assertTrue(series["complete"])
        self.assertEqual([c["date"] for c in series["closes"]], ["2030-01-03", "2030-01-04"])
        first = series["closes"][0]
        self.assertEqual((first["close"], first["currency"], first["session"], first["kind"]),
                         ("11.00", "USD", "regular", "official_close"))
        self.assertEqual(first["volume"], "2000")
        self.assertNotIn("volume", series["closes"][1])

    def test_before_four_pm_gives_the_previous_trading_day(self):
        result = reader.last_close_before("ZZZT", "2030-01-04T15:59:00", source=FakeSource())
        self.assertEqual((result["date"], result["close"]), ("2030-01-03", "11.00"))

    def test_after_four_pm_gives_that_day(self):
        result = reader.last_close_before("ZZZT", "2030-01-04T16:01:00", source=FakeSource())
        self.assertEqual((result["date"], result["close"]), ("2030-01-04", "12.50"))

    def test_exactly_four_pm_is_not_before(self):
        result = reader.last_close_before("ZZZT", "2030-01-04T16:00:00", source=FakeSource())
        self.assertEqual(result["date"], "2030-01-03")

    def test_weekend_gives_friday(self):
        for when in ("2030-01-05T12:00:00", "2030-01-06 09:00:00"):
            self.assertEqual(reader.last_close_before("ZZZT", when, source=FakeSource())["date"], "2030-01-04")

    def test_utc_offset_time_is_converted_to_eastern(self):
        # 21:30 UTC = 16:30 Eastern in January
        result = reader.last_close_before("ZZZT", "2030-01-04T21:30:00+00:00", source=FakeSource())
        self.assertEqual(result["date"], "2030-01-04")

    def test_bad_or_zero_close_is_skipped_never_estimated(self):
        rows = [{"date": "2030-01-03", "close": "0", "volume": None}, {"date": "2030-01-04", "close": "n/a", "volume": None}]
        self.assertEqual(reader.daily_closes("ZZZT", "2030-01-01", "2030-01-31", source=FakeSource(rows)), "not available")

    def test_two_different_closes_on_one_date_are_not_available(self):
        rows = [{"date": "2030-01-03", "close": "11", "volume": None}, {"date": "2030-01-03", "close": "12", "volume": None}]
        self.assertEqual(reader.daily_closes("ZZZT", "2030-01-01", "2030-01-31", source=FakeSource(rows)), "not available")

    def test_when_issued_label_is_kept_and_never_used_as_a_close(self):
        rows = [{"date": "2030-01-03", "close": "11", "volume": None, "session": "when_issued"},
                {"date": "2030-01-04", "close": "12", "volume": None}]
        series = reader.daily_closes("ZZZT", "2030-01-01", "2030-01-31", source=FakeSource(rows))
        self.assertEqual([c["session"] for c in series["closes"]], ["when_issued", "regular"])
        self.assertEqual(reader.last_close_before("ZZZT", "2030-01-04T12:00:00", source=FakeSource(rows)), "not available")

    def test_cut_series_is_not_complete(self):
        self.assertFalse(reader.daily_closes("ZZZT", "2030-01-01", "2030-01-31", source=FakeSource(complete=False))["complete"])

    def test_source_error_is_not_available(self):
        class Broken:
            name = "broken"

            def rows(self, *args):
                raise ConnectionError("down")
        self.assertEqual(reader.daily_closes("ZZZT", "2030-01-01", "2030-01-31", source=Broken()), "not available")

    def test_export_file_inside_the_project_is_refused(self):
        with self.assertRaises(ValueError):
            reader.FileSource(reader.ROOT / "closes.csv")

    def test_export_file_outside_the_project_is_read(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "made_up.csv"
            path.write_text("Ticker,Date,Close,Volume\nZZZT,2030-01-03,11.00,2000\nOTHR,2030-01-03,5.00,1\n", encoding="utf-8")
            series = reader.daily_closes("ZZZT", "2030-01-01", "2030-01-31", source=reader.FileSource(path))
            self.assertEqual([(c["date"], c["close"]) for c in series["closes"]], [("2030-01-03", "11.00")])


class LsegEnvironmentTests(unittest.TestCase):
    """lseg-data lives in its own environment; the desk's reader asks it for rows through memory."""
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.venv = Path(self.folder.name)
        (self.venv / "bin").mkdir()
        (self.venv / "bin" / "python").write_text("", encoding="utf-8")
        self.saved, reader.LSEG_VENV = reader.LSEG_VENV, self.venv

    def tearDown(self):
        reader.LSEG_VENV = self.saved
        self.folder.cleanup()

    def fake_run(self, stdout, code=0):
        calls = []

        class Done:
            returncode, stdout_text = code, stdout

        def run(command, **kwargs):
            calls.append((command, kwargs))
            done = Done()
            done.stdout = stdout
            return done
        return run, calls

    def test_rows_come_back_through_memory_and_the_key_is_not_in_argv(self):
        answer = {"name": "LSEG test", "complete": True, "rows": [{"date": "2030-01-03", "close": "11.0", "volume": None}]}
        run, calls = self.fake_run("library log line\n" + reader.json.dumps(answer) + "\n")
        source = reader.LsegSource("SECRET-KEY")
        source._rows_here = None  # must not be used when lseg-data is missing here
        rows, complete = source._rows_from_lseg_python("ZZZT", reader._day("2030-01-01"), reader._day("2030-01-31"), run)
        self.assertEqual((rows[0]["close"], complete, source.name), ("11.0", True, "LSEG test"))
        command, kwargs = calls[0]
        self.assertNotIn("SECRET-KEY", " ".join(command))
        self.assertEqual(kwargs["env"]["LSEG_APP_KEY"], "SECRET-KEY")

    def test_failed_environment_is_not_available(self):
        run, _ = self.fake_run("", code=1)
        source = reader.LsegSource("k")
        source.rows = lambda ticker, start, end: source._rows_from_lseg_python(ticker, start, end, run)
        self.assertEqual(reader.daily_closes("ZZZT", "2030-01-01", "2030-01-31", source=source), "not available")

    def test_environment_error_line_is_shown_without_the_key(self):
        run, _ = self.fake_run("", code=1)
        real = run

        def run_with_error(command, **kwargs):
            done = real(command, **kwargs)
            done.stderr = "Traceback...\nlseg.data.errors.LDError: session failed for SECRET-KEY"
            return done
        source = reader.LsegSource("SECRET-KEY")
        with self.assertRaises(RuntimeError) as caught:
            source._rows_from_lseg_python("ZZZT", reader._day("2030-01-01"), reader._day("2030-01-31"), run_with_error)
        self.assertIn("LDError: session failed for <key>", str(caught.exception))
        self.assertNotIn("SECRET-KEY", str(caught.exception))

    def test_no_lseg_environment_is_not_available(self):
        (self.venv / "bin" / "python").unlink()
        source = reader.LsegSource("k")
        source.rows = lambda ticker, start, end: source._rows_from_lseg_python(ticker, start, end, None)
        self.assertEqual(reader.daily_closes("ZZZT", "2030-01-01", "2030-01-31", source=source), "not available")


class LsegRequestShapeTests(unittest.TestCase):
    """lseg-data 2.x takes header_type; older versions took use_field_names_in_headers."""
    def test_new_library_gets_header_type_name(self):
        class HeaderType:
            NAME = "name"

        class NewLd:
            pass
        NewLd.HeaderType = HeaderType
        self.assertEqual(reader._field_name_headers(NewLd), {"header_type": "name"})

    def test_old_library_gets_the_flag(self):
        class OldLd:
            pass
        self.assertEqual(reader._field_name_headers(OldLd), {"use_field_names_in_headers": True})

    def test_column_found_with_or_without_the_tr_prefix(self):
        class Frame:
            def __init__(self, columns):
                self.columns = columns
        self.assertEqual(reader._column(Frame(["TR.CLOSEPRICE", "x"]), "TR.CLOSEPRICE"), "TR.CLOSEPRICE")
        self.assertEqual(reader._column(Frame(["ClosePrice"]), "TR.CLOSEPRICE"), "ClosePrice")
        self.assertIsNone(reader._column(Frame(["Close Price"]), "TR.CLOSEPRICE"))


if __name__ == "__main__":
    unittest.main()
