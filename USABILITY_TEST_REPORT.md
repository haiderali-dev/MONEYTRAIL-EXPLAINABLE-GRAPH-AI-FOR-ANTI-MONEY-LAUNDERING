# MoneyTrail Usability Test Report

**Test date:** 2026-12-06 (Asia/Karachi)  
**Application:** MoneyTrail, `http://localhost:8766`  
**Environment:** Windows, Python 3.12.10, project `.venv`  
**Browser:** Google Chrome 158.0.8127.108, headless Chromium with DevTools Protocol input and viewport emulation  
**Result:** Final user acceptance workflow passed; 26 browser interaction scenarios passed after fixes; 36 screen/viewport layout checks passed. Automated suite: 26 passed.

## Testing methodology

I launched the existing Streamlit application with a workspace-local Streamlit config because the default user profile directory returned Windows `PermissionError`. I opened the real rendered app in installed Chrome and used browser pointer, keyboard, file-upload, resize, and download interactions. The browser rendered the Streamlit app at `localhost:8766`; screenshots were reviewed for dashboard, investigation, graph, mobile, and PDF states. The app health endpoint returned HTTP 200 after the final launch.

I tested all nine navigation destinations at 1366×768, 1440×900, 1920×1080, and a 390×844 mobile emulation. For each, I checked that the correct page heading rendered and that the page and main content had no horizontal overflow. I also exercised the main analyst workflow using the seeded A17 data, uploaded CSV and Parquet fixtures, and generated evidence downloads from the app.

## Screens and results

| Screen / journey | Result | Observations |
|---|---|---|
| First-time Overview | Pass | Purpose, next action, and A17 start button are clear. |
| Overview dashboard | Pass | Seeded dataset displays 202 accepted transactions, alert and case summaries, risk distribution, rule chart, and recent activity. Selecting R1 in the dashboard pattern filter updates the displayed case distribution. Metrics come from the active pipeline. |
| Data Center | Pass | A17 generation, valid CSV upload, valid Parquet upload, preview, validation counts, and recovery after an invalid upload work. |
| Transaction Explorer | Pass | Search for `A17-IN-01` returns 1 of 202 transactions after Enter. |
| Detection Engine | Pass | Running detection on the seeded dataset reports 20 matches. The visible rule summary includes the R1–R8 rows; synthetic fixture unit tests cover each rule’s positive, negative, and boundary behavior. |
| Investigation Queue | Pass | Case table, risk band, status, search, pattern filter, status filter, and sorting work. Searching A17 and filtering to Confirmed returns one matching case; selecting “Most transactions” updates the sort control. |
| A17 case details | Pass | CASE-E5F1319CF9 shows 26 evidence transfers, R1 with 23 incoming transaction IDs, R3 with all 26 IDs, PKR 1,461,000 incoming, PKR 1,372,000 outgoing, and a 0.9391 (93.9%) forwarding ratio. The merged evidence has 23 incoming and 3 outgoing transactions. |
| Case graph | Pass | Plotly evidence graph renders the A17 fan-in/fan-out network with account labels and directional arrows. Graph Analytics account selection changes the graph neighborhood from A17 (26 transfers) to S01 (1 transfer) and back. Mobile graph viewport has no page-level horizontal overflow. |
| TreeSHAP | Pass | Real feature, contribution, and value rows render for the trained synthetic LightGBM model. No explanation is shown where the compatible model/explainer is unavailable. |
| Narrative / fact-check | Pass | A17 draft passes. Adding unsupported amount `999,999` through the UI fails the fact check and disables evidence-pack creation. |
| Analyst decision | Pass | False positive and Confirmed choices were saved through the UI. Confirmed status and investigation notes were visible after browser reload and re-generation of the A17 pipeline. |
| CSV export | Pass | Browser download opens as CSV with 26 records, case ID CASE-E5F1319CF9, transaction IDs, and PKR amounts. |
| PDF export | Pass | Download opened in Chrome PDF viewer. One-page A17 report contains case ID, wrapped narrative, all 26 transaction IDs, timestamps, counterparties, and amounts. |
| XML export | Pass | Download parses with lxml; case ID, narrative, 26 transactions, and the demonstration-only notice are present. |
| ZIP export | Pass | Download opens as ZIP and contains CSV, PDF, XML, and manifest with matching case ID and narrative. |
| Model Evaluation | Pass | Synthetic temporal-split B2/B3 results and labels render; page describes the metrics as synthetic and hypotheses as unproven. |
| Settings | Pass | FX-rate and CTR fields, privacy notice, XML limitation, and no-STR-filing notice render. |

### Upload validation scenarios

| Input | Result |
|---|---|
| Valid A17 CSV | 26 rows accepted. |
| Valid A17 Parquet | 26 rows accepted. |
| Missing-schema CSV | Clear missing-column error; no previous dataset remains visible as if accepted. |
| Empty CSV with canonical headers | Clear “no rows met the required transaction schema” message; no application exception. |
| Invalid amount plus unsupported `ZZZ` currency | Clear PKR-rate and invalid-amount message; no stale dataset preview. |
| Duplicate transaction records | One accepted row and one exact duplicate reported. |

### Responsive and accessibility checks

All nine screens were checked at each of the four requested viewport sizes. At 1366×768, 1440×900, 1920×1080, and 390×844, the browser document and Streamlit main region had zero measured horizontal overflow. At the mobile width, navigation collapses and KPI cards stack. Wide tables remain dense and may require horizontal scrolling within the table component.

Visible labels, text-based risk bands, readable chart labels, and keyboard interaction on search, select, decision, and narrative controls were checked. This was a manual browser audit; no screen reader or automated WCAG contrast audit was run. Full assistive-technology accessibility remains unverified.

## Bugs found and fixes

| Severity | Screen / symptom | Root cause | Fix | Retest |
|---|---|---|---|---|
| High | Streamlit sessions showed connection loss and permission errors during interaction. | Streamlit attempted to write installation/profile data under a protected `C:\Users\...\.streamlit` path. | Restarted with a workspace-local `STREAMLIT_CONFIG_DIR`; documented the environment setup in README. Presentation launch also supports Streamlit’s minimal toolbar mode. | New app process started at port 8766; health endpoint returned HTTP 200; browser upload and navigation remained connected. |
| High | Empty CSV caused an uncaught Arrow/Pandas boolean-operation error. | The zero-row Arrow-backed frame reached row-wise boolean validation, which attempted an unsupported empty `or_kleene` operation. | `load_frame()` now returns a canonical empty frame and audit summary before row-level validation. | Repeated empty CSV upload in Chrome; clear validation message, no Streamlit exception. Added an empty-frame regression test. |
| High | Case narrative confirmation displayed an internal Streamlit object/debug text. | A conditional expression rendered the `st.success()`/`st.error()` return value instead of selecting a branch. | Replaced the expression with explicit conditional branches. | Case page now displays only “Fact-check passed” or the actionable failed-check message. |
| Medium | Invalid replacement upload left the previous successful dataset preview visible under the new-file error. | The pipeline session state was not cleared before processing a replacement upload. | Clear the active pipeline before processing; display an explicit no-dataset empty state on failure. | Invalid ZZZ/amount upload shows the error and no stale preview; A17 generation recovers normally. |
| High | PDF narrative ran off the right edge; PDF omitted transaction-level detail. XML/CSV did not carry full case narrative metadata. | PDF used unwrapped `drawString` calls and only printed a short narrative fragment and transaction count; XML had no case ID or narrative. | Rebuilt PDF with wrapped narrative and paginated transaction table; added case ID to CSV/XML and narrative to XML and ZIP manifest. Formatted report timestamps to readable UTC seconds. | Downloaded artifacts reopened/parsed. Chrome PDF viewer shows wrapped narrative and readable 26-row A17 evidence table. CSV/XML/ZIP metadata and transaction counts match the selected case. |

## Before / after

- **Before:** Streamlit profile permission errors disrupted sessions. **After:** app runs with local config, and Chrome retains the session through upload and navigation.
- **Before:** empty upload crashed; failed upload left old data displayed. **After:** empty/invalid files get actionable errors and no misleading old preview.
- **Before:** case confirmation text leaked an internal object. **After:** the case page presents a clear fact-check state.
- **Before:** PDF narrative clipped and transactions were absent. **After:** PDF wraps the narrative and includes case ID and transaction-level evidence on a readable page.

## Regression results

Command executed:

```powershell
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
```

Result: **26 passed**, **0 failed**, in 12.88 seconds. One upstream SHAP warning was emitted: LightGBM binary TreeExplainer output has changed to a list of arrays. The application handles the current output and the TreeSHAP test passes.

`app.py` and `moneytrail/core.py` also compiled with `py_compile`. LightGBM B2/B3 training, temporal split, metrics, TreeSHAP, R1–R8 tests, A17 core contract, persistence, narrative checks, and export assertions are covered in the passing automated suite.

## Final acceptance workflow

The scenario count is based on the screen/workflow rows and upload-validation paths above; dashboard filtering, graph account switching, and queue sorting add three interaction checks. The final browser acceptance pass started from the Overview and generated A17 in the UI, then:

1. Validated the generated 202-row dataset and inspected the A17 case.
2. Ran R1–R8 detection on the seeded dataset (20 aggregate matches); A17 shows R1, R3, and R5. R5 also meets its configured gather-scatter thresholds for this data.
3. Inspected R1 and R3 transaction evidence, graph, TreeSHAP rows, and passing narrative.
4. Submitted an unsupported narrative claim and verified export became disabled.
5. Saved a Confirmed decision and verified status/notes after reload.
6. Built and downloaded CSV, PDF, XML, and ZIP from the UI; inspected the files as described above.

**A17 contract observed in the case:** 23 incoming transfers, 3 outgoing transfers, PKR 1,461,000 received, PKR 1,372,000 forwarded, 93.9% forwarding ratio, R1 and R3 matched, and 26 merged evidence transactions.

**Final acceptance: PASS.**

## Limitations and unverified items

- Chrome was headless but used the installed Chrome browser engine and actual rendered app. No headed desktop session was available through the computer-use surface.
- No screen-reader or automated WCAG test was performed; color contrast was visually reviewed, not formally measured.
- Mobile data tables are dense and use their own constrained viewport; no page-level horizontal overflow was measured.
- CSV and Parquet were tested with the synthetic A17 fixture, not a full AMLworld benchmark dataset. Large-data memory and latency were not measured.
- The displayed ranking and evaluation metrics use synthetic labels only. They are not real-world AML effectiveness claims.
- The demonstration XML remains unvalidated against the FMU/goAML schema. The application does not automatically file STRs.
- No authenticated multi-user deployment or role-based access behavior was tested; this is a local academic prototype.
