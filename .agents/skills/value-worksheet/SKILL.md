---
name: value-worksheet
description: Write the value worksheet for one saved agent-team run (Week 4 Lab 07) - filing-cited facts, owner cash flow, a low and mid value range, the price against the low case, insiders' code P purchases, liquidity, a view and a conviction - in code, with one persona model call for the judgment. Use after the agent team has saved a run; not for writing the student's worksheet.json or persona.
---

# Value worksheet

Run the script. Do not write any number into the worksheet yourself. Never fill in, change or
"improve" `worksheet.json` or the persona file: the student writes both by hand. If
`worksheet.json` is blank, the script stops and lists each blank value; report that list.

From the project root:

```sh
.venv/bin/python .agents/skills/value-worksheet/scripts/worksheet.py runs/live/TICKER_DATE/RUN
.venv/bin/python .agents/skills/value-worksheet/scripts/worksheet.py RUN --offline --no-model   # replay: no fetch, no model
.venv/bin/python hooks/check_numbers.py PATH/TO/worksheet.md                                  # the hook, by hand
.venv/bin/python -m unittest discover -s .agents/skills/value-worksheet/tests -v
```

`RUN` is a `runs/live/...` record folder, a `runs/<COMPANY>/flow/<time>` folder or a data run folder.

What the code does (no model computes a number):
- Facts from the run's own `companyfacts.json` for the run's fiscal year, 10-K only, one line per fact,
  each with its tag, period and accession, and "not known" when the 10-K has no fact. A 10-Q's cash
  flow is year to date, so the worksheet uses the annual figures only.
- Each figure is marked historical, pro forma (a line from the information statement) or reported
  after the spin (a 10-K filed on or after the registry's distribution date).
- Spinoff parts only when the run's CIK is in `runs/spinoff-seeker/registry.json` with a distribution
  date; else "not applicable" and the rest runs. The registry's saved texts are copied with the
  worksheet so the registry's line numbers stay true.
- Owner cash flow = after-tax earnings + depreciation and amortization - capital spending, printed.
- The low and mid case by the method and rates in `worksheet.json`; net debt subtracted when the
  file says so; per share on diluted weighted-average shares.
- The price is the closes reader's last close before the filing time (the 8-K's Accepted time or
  `--filed`). When it is "not available", the price lines, the view and the conviction print "not computed".
- Insiders: Form 4s filed inside `insiders.lookback_days`, transaction code P only.
- One model call with the student's persona writes the judgment from the facts, the value range and
  the price against the low case only. It may write no digit; one send-back, then "not written".
- The liquidity line (median daily dollar volume against the purchase size) is added after the call.
- The view compares `view.compare_price_with` (low or mid) per share with the price.

Outputs (in the ignored `runs/` folder): `worksheet/<time>/worksheet.md`, `worksheet_meta.json`,
`reader_output.json` (one close and one median only: never a list of closes),
`worksheet_file_used.json`, and the saved filing texts. The hook reads `worksheet.md` itself.

Each rule has a test on made-up data. Change a rule only after its test. Nothing in the code
names a company.
