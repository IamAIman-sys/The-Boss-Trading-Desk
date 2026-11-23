"""Desk page tests: input checks, the files it may show, and one job with a fake desk command."""
import sys
import tempfile
import unittest
from pathlib import Path

import desk_ui


class CommandTests(unittest.TestCase):
    def test_command_is_a_list_with_the_options(self):
        command = desk_ui.build_command({"ticker": " zzzt ", "peers": "aaa, bbb ccc", "price": "12.5", "live": True})
        self.assertEqual(command[3:], ["ZZZT", "--peers", "AAA,BBB,CCC", "--price", "12.5", "--live"])

    def test_empty_price_leaves_it_to_the_closes_reader(self):
        self.assertNotIn("--price", desk_ui.build_command({"ticker": "ZZZT", "price": ""}))

    def test_bad_input_is_refused(self):
        for form in ({"ticker": ""}, {"ticker": "ZZZT; rm -rf"}, {"ticker": "ZZZT", "peers": "A$B"},
                     {"ticker": "ZZZT", "price": "-1"}, {"ticker": "ZZZT", "price": "1e9"}):
            with self.assertRaises(ValueError, msg=form):
                desk_ui.build_command(form)


class FileTests(unittest.TestCase):
    def test_only_markdown_inside_runs_is_shown(self):
        self.assertFalse(desk_ui.inside_runs(desk_ui.ROOT / ".env"))
        self.assertFalse(desk_ui.inside_runs(desk_ui.ROOT / "README.md"))
        self.assertFalse(desk_ui.inside_runs(desk_ui.ROOT / "runs" / ".." / "README.md"))


class JobTests(unittest.TestCase):
    def test_nodes_and_report_path_are_read_from_the_output(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / "fake_desk.py"
            fake.write_text("for n in ['gather_filings', 'research_analyst']:\n    print('Node: ' + n)\n"
                            "print('Node: research_analyst (send-back)')\n"
                            "print('Verified report: /x/flow/1/verified/2/verified_report.md - 3 numbers: 3 Correct')\n",
                            encoding="utf-8")
            desk_ui.JOBS["t"] = {"command": [sys.executable, "-u", str(fake)], "lines": [], "nodes": [], "done": False,
                                 "team_exit": None, "report": None, "worksheet": None, "hook": None}
            desk_ui.run_job("t", {"worksheet": False})
            job = desk_ui.JOBS.pop("t")
        self.assertTrue(job["done"])
        self.assertEqual(job["team_exit"], 0)
        self.assertEqual(job["nodes"], ["gather_filings", "research_analyst", "research_analyst (send-back)"])
        self.assertEqual(job["report"], "/x/flow/1/verified/2/verified_report.md")


if __name__ == "__main__":
    unittest.main()
