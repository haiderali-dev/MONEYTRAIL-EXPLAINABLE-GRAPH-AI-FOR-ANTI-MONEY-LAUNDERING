# MoneyTrail

MoneyTrail is a local academic AML analyst workbench. It validates CSV/Parquet transaction data, normalizes monetary values to PKR, detects eight graph-based patterns, ranks grouped cases with a LightGBM model when suitable labels exist, and gives analysts evidence, TreeSHAP reasons, a checked draft narrative, SQLite decisions, and bounded exports.

This is a decision-support demonstration. It does not determine whether an STR should be filed and does not submit reports. Its demonstration XML is not officially validated against FMU/goAML.

## Features

- Seeded Pakistani synthetic transaction data and an exact A17 walkthrough.
- CSV and Parquet ingestion, validation, duplicate handling, explicit foreign-exchange rates, and HMAC account keys.
- Directed NetworkX multigraph and R1-R8 AML rules with evidence transaction IDs and parameters.
- Prior-only temporal account features; B2/B3 LightGBM training on labeled inputs; TreeSHAP when the compatible explainer is available.
- SQLite case and decision persistence, investigation queue, graph view, narrative checks, CSV/XML/PDF evidence pack.
- B0-B3 synthetic evaluation with PR-AUC, precision/recall at alert budgets, and false alerts per confirmed case.

## Technology

Python 3.12.10 was used for the verified workspace run (Python 3.11+ is supported by the project specification). Verified package versions: Streamlit 1.68.0, Pandas 3.1.2, PyArrow 26.0.1, NetworkX 3.7, LightGBM 4.7.0, scikit-learn 1.9.1, SHAP 0.54.1, Plotly 7.2.0, ReportLab 5.1.3, lxml 6.2.1, and pytest 9.2.1.

## Install

Use a Python 3.11+ interpreter and create a local virtual environment:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pip check
```

This workspace already has a working `.venv`; the verified command results were `Python 3.12.10` and `No broken requirements found.`

## Run

```powershell
$env:STREAMLIT_CONFIG_DIR = Join-Path (Get-Location) '.tmp\streamlit-config'
New-Item -ItemType Directory -Force -Path $env:STREAMLIT_CONFIG_DIR | Out-Null
$env:STREAMLIT_BROWSER_GATHER_USAGE_STATS = 'false'
.venv\Scripts\python.exe -m streamlit run app.py
```

The workspace-local Streamlit config avoids profile-directory write-permission problems on locked-down Windows installations.
For presentation mode, add `--client.toolbarMode minimal` to the run command to hide Streamlit's development toolbar.

In the application, open **Data Center**, select **Generate seeded A17 demo**, and inspect the Overview and Investigation Queue. A17 should show 23 receipts, 3 onward payments, PKR 1,461,000 incoming, PKR 1,372,000 outgoing, 93.9% forwarding, R1/R3 evidence, and 26 case transactions. Choose the A17 case to view the graph, rule details, TreeSHAP reasons when available, fact-checked narrative, decision controls, and evidence-pack download.

For uploads, provide a CSV or Parquet file with transaction ID, timestamp, sender account, receiver account, amount, currency, and payment format. Common AMLworld column names are mapped. Configure explicit non-PKR conversion rates under **Settings** before loading those currencies; unknown currencies are rejected. No dataset is downloaded automatically.

## Tests and verified status

```powershell
.venv\Scripts\python.exe -m pytest tests/test_core.py -q
.venv\Scripts\python.exe -m pytest -q
```

Verified on 2026-12-06: focused suite **26 passed**; full suite **26 passed**. Chrome browser testing exercised A17 generation, CSV and Parquet upload, invalid and empty upload feedback, all nine navigation screens at desktop and mobile widths, the R1–R8 detection summary, case investigation, decision persistence, and CSV/PDF/XML/ZIP downloads. Downloaded files were opened or parsed for structure and case evidence.

The demo training run produced B2/B3 LightGBM predictions, TreeSHAP values, and a synthetic temporal-split B3 PR-AUC of approximately 0.727 for the fixed seed observed during verification. This is a small synthetic demonstration result, not a real-world performance estimate or a report hypothesis result.

## Limitations

- The generator is a compact demonstration fixture and is not representative of real banking populations.
- AMLworld-scale processing, memory use, latency, and case-open-time targets have not been benchmarked.
- Evaluation is a one-seed synthetic split; full three-seed, per-pattern, coverage, and hypothesis comparisons remain future work. Undefined metrics are not reported as zero.
- Prior-only feature generation and graph path searches are designed for demo-sized inputs, not millions of transactions.
- UI does not expose foreign-exchange rate configuration; callers can provide explicit rates through the core API.
- Account identifiers are HMAC pseudonyms in the normalized data, not anonymization; source IDs remain available in-memory for analyst evidence.
- Evidence packs are limited to 1,000 transactions. XML is demonstration-only and no STR filing is performed.
- There is no authentication or multi-user authorization. Run locally with synthetic/public data only.
