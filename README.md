# Equity research data desk

`equity_desk.py` implements the data tools that support the filing analysis,
financial calculations, and peer comparisons in Section 3.1 of Francis and
Zhang (2026). The source paper is `FRL-CanAIReplaceAnalyst.pdf` in this repository,
pages 2–4. `research_desk.py` adds the four model roles through Purdue GenAI
Studio, using `gpt-oss:120b` and the official OpenAI Python SDK.

Checkpoint 1 requirements, preparation status, and the recorded student audit are in
[`checkpoint-1/`](checkpoint-1/README.md).

The main entry point is **`research_desk.py`**. Keep these files together in the
project root:

| File | Purpose |
| --- | --- |
| `research_desk.py` | Runs the seven data steps and four model roles; writes the report |
| `equity_desk.py` | Retrieves SEC filings and facts and calculates financial ratios |
| `model_client.py` | Connects to Purdue GenAI Studio using settings from `.env` |
| `financial_datasets.py` | Optional closing prices and comparisons with annual SEC facts |
| `requirements.txt` | Lists the Python packages to install |
| `.env.example` | Provides settings placeholders; contains no credentials |
| `.gitignore` | Excludes `.env`, `.venv`, and local generated runs |
| `README.md` | Provides setup and run instructions |

The saved Checkpoint 1 report is [NOC.md](checkpoint-1/reports/NOC.md).
Its [source evidence](checkpoint-1/evidence/NOC/) and
[human audit sheet](checkpoint-1/audits/NOC.md) are included. The audit records
Ryan Lease’s confirmed checks, including the final Buy recommendation, and
Samuel Parfait’s two partner checks. The report includes the course disclosure.
`test_equity_desk.py` and `test_research_desk.py` provide verification tests;
they are not required to run the desk. The paper and prompt library document
the design and are not runtime dependencies.

Use Python 3.10 or later. Run these commands from this folder:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Before running the desk, create a local `.env` from `.env.example` if you do not
already have one. Set `SEC_USER_AGENT` to your name and email, and `API_KEY` to
your Purdue GenAI Studio key. Keep `.env` private. The `.venv` directory is
created locally by the setup command; it is not part of the Git repository.

To run the full desk, including the model report:

```sh
.venv/bin/python research_desk.py NOC --peers RTX,LMT,GD --price 510.65 --price-date 2026-10-19 --price-source https://investor.northropgrumman.com/stock-information/historical-price-lookup
```

The NOC price, date, and LSEG source attribution were supplied by the student.
The source record is [price_reference.json](checkpoint-1/evidence/NOC/price_reference.json).
P/E uses the supplied price divided by latest fiscal-year GAAP diluted EPS.
The source adjusts historical prices for subsequent splits and/or dividends.
The observed 1:1 split factor does not establish that the price is unadjusted
for dividends. The report uses the displayed historical price; see the
[human price check and qualification](checkpoint-1/audits/NOC.md).
Change the ticker, peers, price and price reference for a different company.

To run only the data steps, without model calls, use this example:

```sh
.venv/bin/python equity_desk.py AAPL --peers MSFT GOOGL --price 200
```

The model settings in `.env` are:

```dotenv
API_KEY=your-purdue-genai-studio-key
SEC_USER_AGENT="Your Name your-email@example.edu"
API_BASE_URL=https://genai.rcac.purdue.edu/api
MODEL=gpt-oss:120b
```

One Purdue key serves all four roles. Calls go to Purdue, not OpenAI's hosted
API. Test the connection with `.venv/bin/python model_client.py`. The script
prints the requested and returned model IDs, without printing the key.

Add `--reuse` to `research_desk.py` to use the latest saved data run for a ticker.
The saved steps must be complete. Supplied peers must match the saved peer list.
A supplied price recalculates step 5; it does not fetch a market price. Date and
source flags must be supplied together with the price. Full source texts remain
available even when model input uses shorter excerpts.

### Optional Financial Datasets connection

Set `FINANCIAL_DATASETS_API_KEY` in your existing local `.env`. Keep `API_KEY`
as your Purdue key. No extra Python packages are needed for this connection.
The provider receives `X-API-KEY` and your `SEC_USER_AGENT` on each request.
Keys and response error bodies are not printed. Redirects are not followed.

Run both optional features, with no model calls:

```sh
.venv/bin/python equity_desk.py NOC --peers RTX --fetch-price-date 2026-10-19 --compare-financial-datasets
```

To run the same data checks and then generate a new model report:

```sh
.venv/bin/python research_desk.py NOC --peers RTX --fetch-price-date 2026-10-19 --compare-financial-datasets
```

These are example inputs, not defaults. The new run goes under ignored `runs/`;
it does not replace the saved Checkpoint 1 report or its LSEG price evidence.
The Financial Datasets price is a separate source; it is not labeled as LSEG
or as an exchange quote. Check the course's source requirement before using
it in a submission.

`--fetch-price-date` requires an exact completed date before today in New York.
It cannot be combined with `--price`, `--price-date`, or `--price-source`.
If no unique price exists for that date, the command fails without selecting
another trading day. Choose the trading day you intend to use. The provider's
`close` field supplies the numerator for P/E; annual SEC GAAP diluted EPS
still supplies the denominator. The endpoint does not specify split/dividend
adjustment treatment, so the saved source and generated report state that
limitation. USD is assumed for the requested US listing if currency is absent.
A historical price does not make the latest SEC facts a point-in-time dataset.

`--compare-financial-datasets` compares all nine main-company facts and each
requested peer's facts, for the current and prior annual periods. It requires
matching ticker, annual period, period end, and USD currency. Values are compared
exactly, without rounding tolerance. It records both filing references when
available. Different filing versions, restatements, or definitions may explain
a difference; a numeric match is not a completed human audit. Vendor start dates
are unavailable, so only annual period ends can be matched. Debt and capital
expenditure always require definition review; no cash-flow sign conversion is
applied. Missing fields stay missing. SEC facts continue to drive every ratio.

Saved local evidence:

| File in the run folder | Contents |
| --- | --- |
| `price_reference.json` | Fetched price, exact date, source query, retrieval time, and adjustment limitation |
| `calculations.json` | SEC-based calculations, with the fetched price reference when requested |
| `financial_datasets_comparison.json` | Selected main-company values, differences, definitions, and filing references |
| `peers/TICKER/financial_datasets_comparison.json` | The same comparison for a peer |

Full vendor response bodies are not saved. Keep the selected vendor evidence
under ignored `runs/`; do not add it to the Checkpoint 1 evidence folder.
Endpoint errors stop the requested operation with a readable error; they do not
replace missing data with zero or a different provider.

For saved data, `research_desk.py --reuse` still avoids SEC requests, but these
optional flags make new Financial Datasets requests. They update the latest run
and generate a new report there. For the data-only desk, price lookup can run
with `--step 5`; statement comparison can run with `--step 4` or `--step 7`.
Step 4 and step 7 fetch SEC facts again. Omit both new flags to retain the prior
SEC-only behavior and manual `--price` input.

Run the offline checks:

```sh
.venv/bin/python -m unittest test_equity_desk test_research_desk test_financial_datasets
```

API references: [historical prices](https://docs.financialdatasets.ai/api/prices/historical)
and [all financial statements](https://docs.financialdatasets.ai/api/financials/all-financial-statements).

The manager sends separate JSON tasks to Research Analyst, Financial Analyst,
Investment Advisor, and Strategy Manager. The Research Analyst receives Business
and MD&A excerpts and the release. The Financial Analyst receives annual facts,
Python calculations, quarterly evidence, peer facts, and 10-Q MD&A excerpts.
Each Business/MD&A excerpt is limited to the first 25,000 characters on complete
lines. The Investment Advisor receives only the two analysts' outputs and their
Python evidence. The manager reviews the assembled five parts and may request
one revision per role. A changed analyst output also triggers one advisor
revision. The model's review does not replace the required human audit.

Additional financial calculations use a restricted Python expression reader;
the model may request at most four expressions in one round. They can use only
known fact names, arithmetic, and constants 0, 1, 2, 100. Python supplies the
report's core numerical evidence table. Model-written claims can still be wrong.

Model outputs are `report.md`, `role_calls.json`, `quarter_facts.json`, and
`report_status.json` in the run folder. Unresolved manager corrections produce
`report_draft.md` and a nonzero exit status. Every report remains an unaudited
draft until the student and partner complete their required checks. No script
fills human marks or claims that human source verification has occurred.

The tickers and price above are example inputs. `200` is a supplied USD price,
not a fetched market price. The program has no company names or ticker defaults.
Peers can be separated by spaces or commas. A dot in a ticker is normalized to
a hyphen for SEC lookup.

The program reads `SEC_USER_AGENT` directly from the `.env` beside the script.
It does not print the value. Every HTTP request, retry, and redirect uses that
header. The SEC data layer does not use `API_KEY`; the model client does. SEC requests are sequential, with at least 0.21
seconds between starts, and retries are limited. The implementation follows the
[SEC API documentation](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)
and [SEC access guidance](https://www.sec.gov/about/developer-resources).

Each full run prints seven steps:

1. Resolve the ticker from SEC `company_tickers.json` and print the CIK.
2. Print filing records from the submissions API. Select the latest original
   10-K, 10-Q, and 8-K with Item 2.02 in its primary document. Read older submission
   files if needed. Print each accession and the exact `Accepted` display value
   from its EDGAR index page. The displayed time is not converted to UTC.
3. Save all three primary documents plus the selected 8-K's Exhibit 99.1. Save
   each original and its plain text. An absent or ambiguous Exhibit 99.1 produces
   an error; the program does not silently select an older release. If an issuer
   supplies a single EX-99 and its Item 2.02 document explicitly identifies that
   exhibit, the reader accepts it and retains the actual `Exhibit 99` label.
4. Save raw company facts. Print the nine requested concepts for revenue's latest
   fiscal period, with the prior fiscal period beside it. Each available value
   includes its unit, tag, period end, accession, and filing date.
5. Calculate revenue growth, operating margin, return on average equity, debt to
   equity, free cash flow, and P/E. Print the substituted numbers and arithmetic.
6. Print source lines for quarterly revenue and diluted EPS from Exhibit 99.1,
   with line numbers and nearby context. Table matches include available period
   headings and units. Preserve GAAP/non-GAAP labels and comparative columns.
7. Fetch the same annual facts for each peer. Calculate operating income divided
   by revenue on the same definition. Each peer uses its own latest fiscal year;
   its period dates are printed so different year ends remain visible.

Outputs are saved under `runs/<SEC company name>__<local date and time>/`.
The timestamp includes the UTC offset and microseconds. Main outputs are:

| File | Contents |
| --- | --- |
| `manifest.json` | Company, run time, and step status |
| `submissions.json`, `filings.json` | Original submissions and the filing list |
| `selected_filings.json`, `*_index.html` | Selected accessions, index pages, and Accepted times |
| `10-K.txt`, `10-Q.txt`, `8-K.txt`, `earnings_release.txt` | Plain text, with original HTML or PDF beside it |
| `documents.json` | Document URLs, accessions, and local file paths |
| `companyfacts.json`, `facts.json` | Raw XBRL data and selected facts with source links |
| `calculations.json` | Price input, formulas, values, and missing-data reasons |
| `release_lines.json` | Release matches, source lines, and context |
| `peers.json`, `peers/<ticker>/` | Peer results and raw/selected peer facts |

The `.env`, Python environment, and generated runs are ignored by Git.

Use `--step` to run exactly one step. Step 1 creates a new folder. Steps 2–7 use
the most recent saved run for that ticker and require these saved results:

| Step | Required completed step |
| --- | --- |
| 1 | None |
| 2 | 1 |
| 3 | 2 |
| 4 | 1 |
| 5 | 4 |
| 6 | 3 |
| 7 | 1 |

For example, recalculate from saved facts with a different price:

```sh
.venv/bin/python equity_desk.py AAPL --step 5 --price 210
```

Pass `--peers` again when running step 7 alone. A single-step run does not execute
missing prerequisites. If a prerequisite is rerun, dependent results become
stale until those steps run again. Old files remain available for review. A full
run continues with independent steps after an error and exits with status 1 if
any step fails. Missing individual facts are marked `MISSING`; affected ratios
are `N/A`.

Fact selection uses standard US-GAAP tags and USD units. Annual duration facts
must come from 10-K or 10-K/A filings and span 330–400 days. This includes normal
52/53-week years. For each concept, the candidate tag with the newest annual
period end wins; the declared tag order breaks ties. For the same year, `Revenues`
is preferred to contract revenue because the latter can omit membership and
other income. Confirm the selected value against the consolidated income
statement; tag names alone do not prove its definition. All selected current-year
facts must match revenue's period dates. Balance sheet facts must match its end
date. Prior-year facts use the immediately preceding revenue period. The chosen
tag must also contain that prior period or the value remains missing.

For duplicate facts, the most recently filed annual disclosure wins, including
restated comparative amounts. Selection uses `start` and `end`, not the XBRL
`fy` field, which can describe the filing year for both current and comparative
values. Thus, this is a current-data tool, not a historical point-in-time backtest.

The calculator uses these definitions:

| Measure | Arithmetic |
| --- | --- |
| Revenue growth | `(current revenue - prior revenue) / prior revenue * 100` |
| Operating margin | `operating income / revenue * 100` |
| Return on average equity | `net income / ((current equity + prior equity) / 2) * 100` |
| Debt to equity | `(noncurrent long-term debt + current portion of long-term debt) / equity` |
| Free cash flow | `cash from operations - payments to acquire PP&E` |
| P/E | `supplied USD share price / latest fiscal-year diluted EPS` |

Debt excludes separately reported short-term borrowings. If the selected debt
tags include finance/capital leases, that definition is printed explicitly.
Current and noncurrent debt must use matching lease definitions or the ratio is
unavailable.
The generic `LongTermDebt` tag can include the current portion, so it is not used
as noncurrent debt. Missing debt is not treated as zero. A zero denominator gives
`N/A`. P/E also gives `N/A` for zero or negative EPS, or when `--price` is absent.
Negative equity can produce negative ROE or debt-to-equity; the arithmetic is
shown without changing its sign. If the `ProfitLoss` fallback is used for net
income, inspect its disclosed scope, including noncontrolling interests.

Some issuers use custom tags, IFRS, other currencies, unusual fiscal periods, or
different debt/capital-expenditure definitions. Unsupported facts stay missing;
the program does not substitute unrelated concepts or years. It does not OCR
image-only PDFs. Earnings-line matching is rule based. It can miss unusual
wording, and source context must be checked when a release has multiple periods,
guidance, or GAAP and non-GAAP measures. Full source text is retained for review.

Run the deterministic tests without SEC requests:

```sh
.venv/bin/python -m unittest -v
```

## Verifier (Week 3, Checkpoint 2)

`verifier.py` marks every number in a compiled report as Correct, Wrong or
Unsupported. It uses code only: exact XBRL match, the number on its cited line,
and ratios recomputed. It writes `verified/<date-time>/verified_report.md`
with the table of marks under the first line. `research_desk.py` and
`flow_desk.py` run it after every report.

For a citation to a "Python evidence" line (for example a prior-year or peer
ratio), the Verifier rebuilds those lines itself from the saved facts,
calculations and peers, in code. It does not read the roles' copy.

```sh
.venv/bin/python research_desk.py --verify-only RUN_FOLDER
```

The four Lab 04 tests (seeded EPS, invented growth, clean report, skip test)
and their marks are in [checkpoint-2/README.md](checkpoint-2/README.md).

## The agent team as a graph in code (Week 3, Lab 04)

`flow_desk.py` runs the four roles as a crewAI Flow. The graph is fixed in
code, and it is the same on every run. A model never decides which node runs
next.

```
gather_filings -> research_analyst -> financial_analyst -> investment_advisor -> strategy_manager
                        ^                    ^                     ^                |
                        +---- revise_research / revise_financial / revise_advisor --+
                                                                                    |
                                                   report_ready -> compile_report -> verifier
```

- **Role instructions** are in `roles/`, one file per role:
  `research_analyst.md`, `financial_analyst.md`, `investment_advisor.md` and
  `strategy_manager.md`. Each model role gets its file word for word, then its
  persona from `personas/`. The rules win over the persona.
- **Research Analyst** (qualitative) and **Financial Analyst** (margins,
  cash flow, returns, debt, peers, P/E) read the same evidence package. Each
  is one model call that returns claims with a quote and a citation.
- **Investment Advisor** gets only the two analysts' outputs and the price
  note. It returns Buy, Hold or Sell, a thesis in words, one deciding number
  copied from an analyst claim, support, risks, what would change the view,
  and an `Insight:` line.
- **Strategy Manager** is code, not a model. It checks that the five parts are
  present (Overview; Market Positioning and Growth Outlook; Valuation
  Insights; Future Developments and Strategic Recommendations; Investment
  Recommendation) and consistent: each quote is on its cited line, each
  number is on that line, each `Insight:` number is on a cited evidence line,
  the Financial Analyst cites the review-signal line, and the Advisor cites
  only lines that an analyst cited and states no number in its thesis except
  the deciding number. A failed part goes back to its owner one time, with the
  problems. **No role runs more than 2 times in one run.**
- **Quote repair (code).** When a quote is not on its cited line, the code
  looks for the closest unbroken text on that same line. If it is at least 90%
  alike and every number is the same, the quote is replaced by the line's exact
  words. Each part between "..." is repaired on its own. Every repair is logged
  (`quote_repairs` in the role's JSON file, and a count in the report header).
  A changed number or a different statement is never repaired. For the
  Investment Advisor, a quote that is not on its line is first replaced by the
  analysts' quote for the same citation (its rules say to copy it exactly).
  A repair fault is logged and never stops a run.
- **Citation repair (code).** This runs before quote repair. When an exact
  quote is not on its cited line, the code looks for the same words on the
  nearby lines: 2 lines before to 5 lines after, in spans of at most 3 lines.
  This fixes a sentence that wraps onto the next line (the citation becomes,
  for example, `[10-K L263-L264]`) and a heading cited in place of the line
  below it. If the nearby lines do not hold the quote, and the quote has at
  least 5 words, the code uses the one line of the same source that holds it
  (for example, the wrong Python evidence line). If 2 or more lines hold it,
  nothing changes. Only an exact quote moves a citation, and the quote's words
  never change. Each move is logged (`new_citation` in `quote_repairs`, and a
  count in the report header). In the NVDA, TSN and GEV runs of Nov 17, 2026,
  this and the rescaled-number rule below fixed 11 of 14 failed claims.
- **Rescaled numbers.** A claim may restate a line's number with "million" or
  "billion", for example "$196.7 billion" for "$ 196,721" in a table in
  millions. The check accepts it by the Verifier's rule (unit scaling, then
  rounding to the digits shown), so the check and the Verifier agree. A number
  without a scale word must match exactly.
- **Persona rule check (Investment Advisor).** `persona_rules.py` applies the
  Buy/Hold/Sell rules from the "Scored criteria" part of
  `personas/investment_advisor.md` to the Python evidence lines. The rules are:
  net profit margin has the most weight; a relative change within ±2 % is
  equal; coverage below 1.5x blocks Buy; a negative cash-flow margin blocks
  Buy. If the Advisor's recommendation or deciding number differs, the
  Strategy Manager sends it back once with the expected result and the
  reasons. Where the persona's words allow more than one result, each one is
  accepted. **If you change the persona's "Scored criteria", the check stops
  and prints a note** (a hash guard, `PERSONA_SHA`) until `persona_rules.py`
  is updated to the new rules.
- **One claim per bullet.** The check reads each bullet on its own. A claim
  without a line citation is named as a problem, and its quote is never
  checked against the next claim's citation.
- **Model-call deadline.** One role attempt may run at most 600 seconds
  (`ROLE_CALL_SECONDS`). The 180-second LLM timeout applies to each HTTP try,
  but crewAI retries, so one attempt once waited 22 minutes. After the deadline
  the attempt fails, and the Strategy Manager sends it back once.
- **Interest expense tags.** Interest coverage uses the first reported tag of
  `InterestExpenseNonoperating`, `InterestExpense`, `InterestAndDebtExpense`
  and `InterestExpenseDebt`; the tag used is kept in the inputs. XBRL tag names
  are case-sensitive. Before Nov 17, 2026 the code used
  `InterestExpenseNonOperating` (capital "O"), so coverage was unavailable for
  every company that reports only `InterestExpenseNonoperating` (for example
  NVDA, LCID, REZI, TTWO and TSN). Runs before that date have this error.
- **10-K sections.** Item 1 and Item 7 are found by their headings, also when a
  heading is split over two lines ("ITEM" / "1 - BUSINESS"). A 10-K in
  cross-reference format (no Item headings in the text) uses a fallback: the
  Item 1 title from the cross-reference index, and the first "Management's
  Discussion and Analysis" or "Results of Operations" heading. The run's
  `availability` states when the fallback was used.
- **compile_report** writes `report.md`: the filings line first, then the five
  parts in template order. Only claims that pass the check go into the five
  parts. A claim that still fails after the send-back is moved to "Remaining
  review items", with its problem; a failed Insight line or deciding number is
  shown as "not shown" with the same pointer. The Python evidence table (the 11 core claims) is
  added to Valuation Insights unchanged. Problems that remain after the
  send-back are listed under "Remaining review items".
- **verifier** runs on every compiled report. No option turns it off. It reads
  only `report.md` and the evidence snapshot (`evidence/`: facts, filing texts,
  quarter facts, price). It skips the Investment Recommendation.
- Each node prints its name as it starts (`Node: ...`).
- Each run writes a new folder, `<data run>/flow/<date-time>/`, and never
  overwrites an earlier run. It holds each role's input and output
  (`research_model_input.json`, `advisor_input.json`, `*_analyst.json`,
  `investment_advisor.json`), the Strategy Manager's reviews
  (`strategy_manager.json`), `report.md`, and `verified/<date-time>/`.
- The `Insight:` line (all three roles) must state at least one number, and
  each number must be on a line that one of its `insight_evidence` claims
  cites. The report puts that line's tag beside the sentence, so the Verifier
  can check the number at its line.
- The exit code is 0 only when all three roles pass the Strategy Manager's
  checks, and 2 when one does not.

The Verifier's model step ("does the line state that number for that period,
in that definition?") is not built yet. See the limits in
[checkpoint-2/README.md](checkpoint-2/README.md).

Lab 04 command (COST, with the Checkpoint 1 price):

```sh
.venv/bin/python flow_desk.py COST --peers WMT,TGT,BJ --price 1001.57
```

**Live record run** (project Part 2: one report per week in Weeks 4 to 7,
committed within 24 hours of the earnings 8-K's EDGAR "Accepted" time):

```sh
.venv/bin/python flow_desk.py NVDA --peers AMD,AVGO,INTC --live
```

`--live` fetches fresh SEC data (it cannot be combined with `--reuse`). Before
any model call, it reads the selected earnings 8-K's Accepted time (Eastern) and
stops if the 24-hour window has closed. The report header states the accession,
the Accepted time, the end of the window and whether the report was compiled
inside it. The report, the verified report, the marks and `live.json` are
copied to `runs/live/<TICKER>_<date>/<run>/`, which is committed (practice runs
in `runs/` stay ignored). Commit and push at once: the commit's time is the record.

Add `--reuse` to use the saved SEC data. `--price-date YYYY-MM-DD` and
`--price-source https://...` record where the price came from; without them,
the report says the price's date and source are not confirmed.

To inspect inputs without a model call:

```sh
.venv/bin/python flow_desk.py NOC --reuse --peers RTX,LMT,GD --prepare-only
```

To run the full team on the same saved data:

```sh
.venv/bin/python flow_desk.py NOC --reuse --peers RTX,LMT,GD
```

Without `--reuse`, Python runs SEC steps 1–7 first. `--reuse` selects a complete
run with the requested peer set; it does not silently substitute different
peers. `--run-folder PATH` selects a specific complete run. The ticker, selected
10-K, facts, periods and saved calculations are checked for consistency.

The input package includes:

- 10-K Business and MD&A excerpts; 10-Q MD&A excerpts; the earnings release.
  10-K Item 8 and 10-Q Item 1 (the financial statements) are not sent to the
  model, because Purdue's `gpt-oss:120b` accepts at most 65,536 tokens. Their
  numbers reach the model as Python evidence lines with filing tags and
  accessions. The full texts stay in the run's source snapshot.
- Annual XBRL facts and peer facts, including tags, accessions, units and periods.
- Python calculations for operating margin, net profit margin, operating cash
  flow, cash-flow margin, return on average equity, debt and debt-to-equity,
  and interest coverage where the required facts exist. Cash-flow margin is
  provided for comparing companies of different sizes.
- Current/prior annual comparisons. Prior ROE requires the earlier opening
  equity balance. Missing or nonpositive denominators remain unavailable.
- A high-priority review flag at an absolute operating-margin change of at
  least 5 percentage points (500 basis points). Smaller changes can still merit
  the analyst's review. These flags do not assign a recommendation.
- A separate debt/ROE warning when debt rises, interest coverage falls, and ROE
  rises. If any required comparison is unavailable, the flag is unknown.

Interest coverage uses operating income divided by reported interest expense,
accepting only `InterestExpenseNonOperating` or `InterestAndDebtExpense` for the
same annual period and filing. The actual tag is shown; net-interest tags are
not substituted. The debt measure is long-term debt plus its current portion;
it excludes separately reported short-term borrowings. Lease definitions are
shown and must match. These definitions must be considered before comparing
peers. No automatic peer ranking is performed.

Output and send-back: each analyst returns lists of claims. Each claim
has three required fields: `claim`, `quote` and `citation`. Python writes the
report from them, so a claim cannot be saved without a quote. The check then
tests each quote and number against its cited line. A quote shortened with
"..." passes only when each part is on that line, in order. If the check fails,
the Flow sends the problem list back once (at most 2 attempts, as Week 3
allows). If the send-back call itself fails, the report keeps the first draft
and records the error. `research_analyst.json` and `financial_analyst.json`
keep every attempt. The check
cannot judge meaning: a claim such as "coverage fell" can pass with an exact
quote that shows only one year. Human audit remains necessary.

Input size: before each model call, the Flow estimates the input at 3.5
characters per token (Purdue counted 3.5 and 3.75 on NOC inputs) and stops
with no model call above 52,000 tokens. The answer may use up to 12,000 tokens;
Purdue's limit for both together is 65,536. `--prepare-only` prints the same estimate.
Each evidence line is sent as plain text that starts with its citation tag,
for example `[10-K L128] ...`. Python evidence shows percentages and ratios
to 2 decimal places and dollars as whole numbers; JSON files keep exact values.
The check compares numbers by value, so 0.10 and 0.1 match.

`--prepare-only` saves an input package, not a report or a verification result.
Every model run saves `research_model_input.json` (the exact context sent),
`research_context.json` (the full evidence package), `financial_evidence.json`,
and snapshots of the source files under `evidence/`. Python calculations are
cited as `[Python evidence L<number>]` and retain their underlying filing tags,
periods and accessions. They are not represented as SEC quotations.

Management presentations are optional, explicit inputs. To include one, save a
text transcription or labeled excerpt next to a JSON manifest. Preserve page
or slide numbers in the text. Each manifest item needs `file`, `title`, `date`
(YYYY-MM-DD), and the original public HTTPS `url`. The file must be within the
manifest folder and use `.txt` or `.md`, with at most 100 KB per document.
Pass the manifest with `--supplements PATH`. The source text, metadata and hash
are saved with the run. No presentation supplied means "not supplied", not
"reviewed". Management statements remain claims to evaluate against filings.

Filing excerpts are capped at 25,000 characters per selected Item; the complete
source texts are retained in the run snapshot. In the Flow, the cap is made
shorter in steps of 2,500 characters (to at least 12,500) until the largest
first message plus a 4,000-token send-back reserve fits the 52,000-token input
limit. The run's `availability` and `excerpt_policy` state the cap used. The model must not claim to have
read omitted notes. Peer inputs are SEC XBRL facts, not complete peer filings.
The present checker matches quotes and numbers to the cited lines. It does not
establish semantic correctness, complete claim coverage, or the investment thesis.
Human review and the full Week 3 Verifier remain necessary.

## The desk's page (Lab 05)

```sh
.venv/bin/python desk_ui.py        # then open http://127.0.0.1:8765
```

Type a ticker, optional peers and an optional price, and press Run. The page shows
each node's name as it runs, then the verified report with its marks. With the
box ticked, it then runs the value worksheet and the hook on the team's saved run
and shows the worksheet too. The order is fixed in code. The page listens on this
computer only, and it shows only Markdown files inside `runs/`. Every terminal
command works as before.

## Closes reader (Week 4)

`closes_reader.py` has two functions: `daily_closes(ticker, start_date, end_date)`
and `last_close_before(ticker, when)`. A trading day's close is at 4:00 PM
Eastern. Set one source in `.env`:

- `LSEG_APP_KEY`: an LSEG Workspace desktop session through lseg-data. The
  Workspace app must be open. Install the library with
  `uv pip install --python .venv/bin/python lseg-data`.
- `CLOSES_FILE`: a CSV export (`ticker,date,close[,volume]`) kept outside this
  folder. The reader refuses a file inside it.

```sh
.venv/bin/python closes_reader.py TICKER 2026-11-17T16:20:51   # the last close before a filing time
.venv/bin/python -m unittest test_closes_reader
```

Check one close it prints against the exchange's official close for that date.
The LSEG field names (`TR.CLOSEPRICE` with `Adjusted=0`, `TR.ACCUMULATEDVOLUME`)
are at the top of the file; confirm them in Workspace on the first run. If no
source is set, or the source has nothing for a ticker, the reader returns "not
available" and the desk still finishes.

When you give no `--price`, `flow_desk.py` takes the last close before the
earnings 8-K's Accepted time as the one market number for P/E. `--filed
YYYY-MM-DDTHH:MM:SS` (Eastern) overrides the time. No role receives anything
else from the reader. The run saves that one close in
`closes_reader_output.json`; a list of closes is never saved or committed.

## Value worksheet and the hook (Lab 07)

```sh
.venv/bin/python .agents/skills/value-worksheet/scripts/worksheet.py runs/live/TICKER_DATE/RUN
.venv/bin/python hooks/check_numbers.py PATH/TO/worksheet.md
.venv/bin/python -m unittest discover -s .agents/skills/value-worksheet/tests
```

The worksheet skill reads the values in `.agents/skills/value-worksheet/worksheet.json`:
the method and rates for the value range, the client's purchase size, the
volume limit, the Form 4 lookback, the conviction rule and the persona file.
We write these by hand; the skill stops and lists each blank value. Every line
with an amount ends with its source in brackets: an XBRL tag and period, a saved
filing line, `[computed]` with the arithmetic printed, a value in
`worksheet.json`, or the closes reader. See the skill's `SKILL.md`.

The hook (`hooks/check_numbers.py`) reads the worksheet itself and checks each
number against that source. On any failure it prints the line and exits 2;
when every number holds, it prints nothing. To make the coding agent run it when
it finishes a turn, copy `hooks/codex_hooks.json` to `.codex/hooks.json` and trust
it with `/hooks` in Codex (or merge `hooks/claude_settings_hook.json` into
`.claude/settings.json`). Read the hook's file first: it runs with your permissions.

## Coding-agent skills

`.agents/skills/` holds 8 skills from crewAI's official skill pack
([crewAIInc/skills](https://github.com/crewAIInc/skills), MIT license, see
`.agents/skills/CREWAI-SKILLS-LICENSE.txt`). They teach a coding agent such as
Codex the current crewAI 1.15.x API and Flows. They are tools for building the
desk. They are not desk code, and we did not write them.

---

AI assistance: Codex, Claude, Gemini, Purdue GenAI Studio (gpt-oss:120b). I verified the sources myself; the judgments are mine.
