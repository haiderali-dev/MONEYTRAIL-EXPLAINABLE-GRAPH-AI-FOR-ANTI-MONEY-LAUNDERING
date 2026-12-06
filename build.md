
# MoneyTrail — Developer Build Specification

**Purpose:** Primary implementation instruction for the MoneyTrail academic MVP.  
**Source of truth:** MoneyTrail_Project_Report_Steps1-4.docx (31-page report, including Tables 1–12, Figures 1–4, and Appendix A).  
**Build constraint:** One developer, one working day, laptop, no GPU, synthetic/public data only.  
**Current development state:** Implementation has started; this document remains the primary specification and is being updated with verified implementation status.

### Implementation session status (verified 2026-12-06)

The existing MoneyTrail implementation was resumed and exercised in the current workspace. Python 3.12.10 and the project `.venv` are available; `pip check` reports no broken requirements. Focused and full pytest runs both pass (25 passed each). Streamlit starts on port 8766 and its health endpoint returned HTTP 200. Streamlit AppTest generated the 202-row A17 demo with 20 rule matches and 10 cases, then opened the A17 investigation, passed the narrative check, saved an analyst decision to SQLite, and generated a CSV/XML/PDF evidence pack. A17 has 23 incoming and 3 outgoing transfers, PKR 1,461,000 received, PKR 1,372,000 forwarded (93.9%), R1/R3 matches, and exactly 26 unique transactions in its merged case. The demo also matches R5; this does not change the A17 required R1/R3 behavior.

| Requirement group | Implementation | Tests / verification | Status and limitations |
|---|---|---|---|
| CSV/Parquet loading, validation, PKR mapping, HMAC keys | `moneytrail/core.py` | Core suite passes; PKR and configured FX paths exercised | Implemented for canonical fields and common AMLworld aliases; upload UI does not yet expose an FX-rate editor; raw account IDs remain in memory for graph evidence |
| Synthetic scenarios and exact A17 fixture | `moneytrail/core.py` | A17 assertions and AppTest flow verified | Seeded demo works; scenario library is a compact academic fixture rather than a broad realistic population |
| Directed graph and R1-R8 evidence provenance | `moneytrail/core.py` | Positive/negative rule fixtures and A17 pass | Implemented and tested; R1/R2 share alert windows and R6/R7 use bounded depth searches; large-scale performance is unmeasured |
| Prior-only features, B2/B3, TreeSHAP | `moneytrail/core.py` | Demo generated finite predictions, temporal test PR-AUC, and TreeSHAP contributions | Working for labeled synthetic data; small-sample results are provisional; feature computation is not suitable for multi-million-row data without optimization |
| Cases, investigation UI, decisions | `app.py`, `moneytrail/core.py` | A17 AppTest workflow and SQLite persistence verified | Queue, filters, graph, decision, and notes work; no multi-user access controls |
| Narrative fact-check and CSV/XML/PDF | `app.py`, `moneytrail/core.py` | Fact-injection test and generated artifact assertions pass | Template output and numeric/account checks work; manifest and XML disclaimers present; no FMU/goAML validation or filing |
| B0-B3 evaluation | `moneytrail/core.py`, `app.py` | Demo B2/B3 training and metrics rendered | PR-AUC, P@k, recall-at-budget, and FAC are implemented for one temporal synthetic split; per-pattern recall, three-seed summary, hypothesis operating-point comparison, explanation/narrative/export coverage, and latency study remain incomplete/not measured |
| Environment/dependencies | `.venv`, `requirements.txt` | Python version/imports and `pip check` verified | Python 3.12.10; installed versions recorded in README; no reinstall required |
| Full automated suite and app workflow | `tests/test_core.py`, Streamlit AppTest | Focused 25 passed; full 25 passed; app health 200 | Verified for the seeded A17 demonstration; no benchmark performance claim |

The successful test output included one pytest cache permission warning because `.pytest_cache` is not writable in the managed workspace. Tests themselves all passed. Streamlit emits a non-blocking SHAP output-format warning with LightGBM; the explanation code handles both list and array output. The UI uses current Streamlit stretch-width arguments after the final polish pass.

## How to use this document

Keep requirements and terminology from the source report intact. The MVP decisions below narrow the implementation path; they do not claim that the report's targets have already been achieved. When the report leaves a detail unspecified, use the explicit operational interpretation in this document and keep it configurable where practical.

The report's prototype estimate is 40–45 hours. The requested one-day constraint is shorter. The roadmap therefore targets a coherent, demonstrable end-to-end MVP in about 7 hours 45 minutes of focused build time; it does not promise the report's 5-million-transaction performance target or a production-ready compliance system in that time. All source requirements remain traceable below, and any deferred target must be labeled honestly in the UI and evaluation output.

## 1. Project Overview

MoneyTrail is a local Python analyst workbench for anti-money laundering (AML) transaction monitoring. It accepts CSV or Parquet transaction exports, validates and normalizes them, finds suspicious account-transfer patterns, scores and groups alerts into cases, and presents each case with a graph, rule evidence, model reasons, and a fact-checked draft narrative. Analysts can record a decision and export a bounded evidence pack.

The project addresses four linked analyst problems described in the report:

1. High alert volumes include many benign activities.
2. Transaction-by-transaction rules miss relationships across accounts and time.
3. A score without a reason is hard to review and defend.
4. Evidence selection and narrative preparation are manual.

MoneyTrail is a decision-support prototype. It does not determine whether an STR should be filed, replace a bank's transaction monitoring system, or submit anything to goAML.

## 2. Project Vision and Objectives

### Vision

Give an AML analyst a fast, inspectable path from a transaction file to a prioritized case whose data, graph, rule matches, reasons, narrative, and exports can all be traced back to transactions.

### Objectives

- **O1 — Triage:** Reduce false alerts per confirmed case versus threshold baseline B0 at equal or higher recall.
- **O2 — Explain:** Provide every case shown with plain-language reason codes and an evidence subgraph.
- **O3 — Draft safely:** Generate a template narrative in which every number, date, time, and account reference is checked against case evidence.
- **O4 — Bound evidence:** Export no more than 1,000 relevant transactions in a single evidence pack, recording any excluded context.
- **O5 — Reproduce:** Produce repeatable outputs from fixed seeds and versioned configuration.
- **O6 — Keep an audit trail:** Store case decisions and notes locally so they can be reviewed and used as labels only when the analyst explicitly marks a confirmed/dismissed outcome.

### Hypotheses to test, not assumed results

- **H1:** At the recall achieved by threshold baseline B0 on the temporal test split, full MoneyTrail B3 yields at least 30% fewer false alerts per confirmed case.
- **H2:** Graph features improve PR-AUC: B3 exceeds B2, which uses the same learning approach without graph features.
- **H3:** Every displayed case has a reason code and evidence subgraph, and 100% of generated narratives pass the fact-check.
- **H4:** 100% of exported packs contain at most 1,000 transactions.

No result for H1–H4 is known until evaluation is run. Treat a failed hypothesis as a result, not as a reason to alter the test split.

## 3. Problem Definition

Layering moves funds among accounts and over time. A single-transaction threshold may miss a sequence of small incoming payments followed by rapid forwarding. A model can add ranking value but is difficult to trust if it has no explanation. Analysts also need to decide whether a pattern is suspicious in context: payroll fan-out, merchant fan-in, family remittances, and rent collection can resemble AML motifs.

The project is motivated by Pakistan's AML/CFT/CPF context, the SBP requirement for meaningful automated alerts, and the FMU's move toward structured XML counterparty transactions in STRs. Regulatory and threshold settings in the prototype are configurable and must be verified by the responsible institution before any real-world use. The report's interviews with potential users were not yet conducted; assumptions A1–A5 remain unvalidated.

The research gaps carried into implementation are: integrated graph detection and reporting; a PKR/local scenario test bed; analyst-readable evidence; guarded narrative drafting; no published Pakistani alert-volume baseline; a size-capped STR-F evidence pack; and alert-budget metrics such as precision at k and false alerts per confirmed case.

### Research, market, and solution context from the report

The report's literature review supports graph context, but does not establish MoneyTrail's performance. LaundroGraph reports graph-based AML improvements; work on directed multigraph GNNs demonstrates an alternative; Graph Feature Preprocessor research supports subgraph features with gradient boosting; and AMLworld provides a labeled synthetic benchmark. MoneyTrail chooses graph features plus LightGBM because the report favors CPU-friendly gradient boosting over a GNN for the prototype and because TreeSHAP can explain tree scores. IBM Multi-GNN is an optional comparison, not an MVP dependency. Language-model narrative research is small and identifies hallucination risk, which motivates template-first output and automatic fact checking.

Public descriptions of Quantexa and Hawk AI include contextual detection or explanations, but their cited vendor claims are not comparable measurements. Tazama is an open-source real-time monitoring platform; Marble is an open-source decision/case-management engine; the cited public descriptions do not establish that either provides MoneyTrail's complete graph-evidence, TreeSHAP, fact-check, and bounded export workflow. These are research-context comparisons, not implementation dependencies or claims that commercial products lack undocumented features.

The report cites no public false-positive or alert-volume measure for Pakistani banks. It reports the FY25 SBP digital-payment expansion and FMU STR/CTR inflow as context, not as MoneyTrail training data or in-bank alert-volume estimates. Do not infer local performance from those market figures. AMLworld's HI-Small and LI-Small datasets have complete synthetic labels but very rare positives (about 1 in 981 and 1 in 1,942 respectively); the source authors caution that benchmark performance may not transfer directly to real activity.

The unvalidated user assumptions to preserve are: **A1** analysts spend substantial time clearing benign alerts; **A2** they need reasons before trusting a score; **A3** evidence/narrative assembly consumes material time; **A4** graph views may change decisions on fan-in/fan-out/chains; **A5** institutions would first test on synthetic/exported data and would not provide real customer data to this student project. The source interview guide has ten questions covering alert volumes, investigation steps, explainability, narrative time/data quality, adoption, and wireframe feedback. No interview findings should be presented unless interviews are actually conducted.

## 4. Target Users

| User | Need in MoneyTrail | Human responsibility |
|---|---|---|
| Transaction monitoring analyst | Triage queue, inspect transactions and counterparties, understand reasons, draft evidence | Decide whether activity is explainable or needs escalation |
| Compliance officer / MLRO | Review case quality, narrative, and evidence completeness | Approve any institutional reporting decision |
| Internal auditor / reviewer | Trace data, rule parameters, decisions, and exports | Review process and evidence |
| Academic demonstrator | Reproducible synthetic/public-data walkthrough and evaluation | Explain limits of synthetic evidence |

Do not add customer onboarding, public/customer-facing workflows, user accounts, or role-based access control to the one-day MVP.

## 5. Scope and Exclusions

### In scope

- Offline/batch CSV and Parquet transaction files.
- Synthetic PKR transaction generation, including benign look-alikes and AML scenarios.
- AMLworld/IBM AML public benchmark import through a configurable column mapping.
- Directed, time-aware account graph and evidence subgraphs.
- Rules R1–R8, graph/behavior features, LightGBM ranking, TreeSHAP explanations.
- Case grouping, investigation queue, narrative fact-checking, analyst decisions.
- CSV, demonstration XML, and PDF evidence exports with a 1,000-transaction cap.
- Evaluation of B0–B3 and the report's hypotheses.

### Explicitly out of scope

- Live payment monitoring, streaming, sanctions/name screening, customer onboarding, identity resolution, production bank integration, real customer or bank data, real-time STR filing, automated goAML submission, and autonomous filing decisions.
- Trade-based or cash-based typologies except where represented by transaction transfer patterns and R8 structuring.
- Cloud services, external language-model calls, hosted databases, multi-user access, or GPU/GNN training in the MVP.
- Claiming regulatory approval, legal sufficiency, or official FMU XML compliance.

## 6. Complete Feature Specification

| Capability | Required behavior | One-day delivery treatment |
|---|---|---|
| Data Center | Upload, profile, validate, normalize, preview, and report accepted/rejected rows | Implement for CSV/Parquet and demo-scale data; stage files locally |
| Synthetic data | Seeded legitimate activity, benign look-alikes, and AML scenarios | Include all named scenarios and A17 demo |
| Graph analytics | Directed multigraph, temporal windows, evidence subgraphs, interactive view | Full graph for demo-sized files; indexed/columnar batch path for larger inputs |
| Detection Engine | Eight parameterized rules with transaction-level evidence | All R1–R8 implemented and tested |
| Ranking | Transaction score, case grouping, top-k queue | Train LightGBM from labeled synthetic/public data; make no untrained-model claim |
| Explainability | TreeSHAP contributions plus rule evidence | Show top contributions and distinguish model reasons from rule facts |
| Case workflow | Queue, case detail, notes, status/decision persistence | Local SQLite |
| Narrative | Template-first draft plus deterministic fact-check | No LLM call; block exports when checks fail |
| Exports | CSV/XML/PDF and exclusions manifest; <=1,000 selected transactions | Demonstration XML only; no FMU schema validation or filing |
| Evaluation | B0–B3, temporal split, metrics and hypothesis report | Implement core evaluation; three-seed reporting may be deferred if time expires |
| UI | Professional analyst workbench usable at 1366×768 | Streamlit multi-page layout, Plotly evidence graph |
| Large-file performance | HI-Small (~5M rows) target under 60 minutes on 16 GB RAM | Preserve as a measured target; do not claim it from demo-sized runs |

## 7. Functional Requirements

Preserve the source report's requirement IDs and priorities.

| ID | Functional requirement | Source priority | One-day acceptance |
|---|---|---:|---|
| FR1 | Load CSV or Parquet files and validate fields and types | Must | Complete |
| FR2 | Normalize to PKR via configurable rates and hash account identifiers | Should | Implement minimal deterministic profile |
| FR3 | Build a directed multigraph with 1-hour to 7-day time-window queries | Must | Complete for demo; indexed path for larger files |
| FR4 | Detect R1–R8 with configurable parameters; tag every match with involved transactions | Must | Complete |
| FR5 | Compute graph/behavior features from earlier transactions only | Must | Complete; strict temporal leakage tests |
| FR6 | Score transactions with LightGBM, group alerts, rank cases | Must | Complete for labeled demo data |
| FR7 | Show top-k queue with pattern, score, amount; filter by pattern/score | Must | Complete |
| FR8 | Show size-capped evidence subgraph with time slider | Must | Complete |
| FR9 | Show TreeSHAP reasons and matched rule parameters in plain language | Must | Complete when model is available; never fabricate SHAP values |
| FR10 | Draft and fact-check every number, date, and account reference | Should | Complete for template output; strict export gate |
| FR11 | Export CSV, XML, PDF evidence pack of at most 1,000 transactions | Should | Complete for demonstration format |
| FR12 | Record analyst decisions and export eligible labels for retraining | Should | Complete for local persistence |

## 8. Non-Functional Requirements

- **NFR1 Reproducibility (Must):** Fixed synthetic seed, stable sort, versioned thresholds/rates/config, deterministic ID aliases, and identical logical outputs on rerun. Save a config hash with each run.
- **NFR2 Data protection (Must):** Synthetic or public data only; hash account identifiers; no network calls by default; do not log raw uploaded account IDs or transaction contents.
- **NFR3 Performance (Should):** Process AMLworld HI-Small (~5 million transactions) in under 60 minutes on a laptop with 16 GB RAM; open a case view within 2 seconds. Measure and report hardware, row count, and elapsed time. Do not make this claim unless measured.
- **NFR4 Explanation coverage (Must):** Every displayed case has at least one reason code and one evidence subgraph.
- **NFR5 Usability (Could):** Queue, case view, and export are usable within a 1366×768 viewport; export can be completed in three clicks from the queue.
- **Correctness:** Rule boundaries are inclusive/exclusive exactly as specified in §20; money math uses decimal-safe/integer minor units.
- **Auditability:** Preserve dataset/run/config identifiers, rule parameters, selected/excluded transaction IDs, analyst decision, and export timestamp.
- **Failure behavior:** Invalid files fail with actionable row/field feedback; invalid narrative checks prevent download; unsupported XML conformance is visibly stated.

## 9. One-Day MVP Strategy

Use a modular monolith, one local dataset at a time, one analyst, one seeded synthetic profile, and one complete case path. Prioritize a correct, demonstrable vertical slice over optional breadth.

### Must Have for the demonstration

1. Functional data loader, validation summary, CSV/Parquet support.
2. Reproducible synthetic dataset with legitimate activities, benign look-alikes, all eight suspicious motifs, and the exact A17 example.
3. All eight rule evaluators with positive/negative tests and transaction provenance.
4. Time-aware graph/evidence extraction; cap visualization independently from evidence export.
5. Features from prior transactions, a real LightGBM fit on labels, case grouping/ranking, and honest model status.
6. Queue, case detail, graph, reasons, narrative/fact-check status, and decision logging.
7. CSV, demonstration XML, PDF, manifest, and exclusions accounting; strict 1,000-item cap.
8. Smoke/integration tests plus rule-by-rule boundary tests.

### Should Have if the vertical slice is stable

- AMLworld column presets and benchmark evaluation.
- Three-seed B0–B3 evaluation, full per-pattern recall, and run comparison.
- Large-file/HI-Small streaming or chunked processing.
- Full editing/revalidation of analyst-modified narratives.
- Rich filters, search, saved profiles, and settings version history.

### Could Have

- Optional LLM paraphrase (off by default and not needed for MVP).
- PyVis alternative, GNN/B4 comparison, model ablations, advanced graph layouts, multi-user security, and visual polish beyond the defined design system.

If a dependency fails to install, keep the workflow honest: continue rules and explicit rule-derived explanations, show “model unavailable” rather than presenting a heuristic as LightGBM, and do not claim the relevant model hypothesis passed. Do not remove tests for the eight rules.

## 10. Architecture Decisions

| Decision | Options considered | Selection and reason |
|---|---|---|
| Application shape | Microservices vs modular monolith | Modular Python package + Streamlit. One-day, local, single-user scope does not justify service boundaries. |
| Transaction storage | SQLite-only vs Parquet + SQLite | Parquet is canonical for imported/bulk transactions; SQLite stores datasets, runs, cases, decisions, notes, and demo/small-data transaction cache. Avoid duplicating all 5M benchmark rows in SQLite. |
| Graph | Full NetworkX graph for every row vs columnar edge table + local graphs | Represent the conceptual graph as a directed multigraph. Use time-indexed edge tables/vectorized group windows for batch detection; materialize NetworkX MultiDiGraph for demo and bounded candidate/evidence subgraphs. NetworkX alone is not a safe 5M-edge memory plan. |
| Model | GNN vs graph features + tree model | LightGBM over temporal graph/behavior features. It is CPU-friendly, matches the report, and supports TreeSHAP. GNN/B4 is optional. |
| Narrative | Free-form LLM vs template + checker | Fixed templates with provenance/fact checking. This is reproducible, offline, and reduces hallucination risk. |
| Graph UI | PyVis vs Plotly | Plotly graph using NetworkX-derived positions. It integrates with Streamlit and supports hover details/time filtering without another UI component framework. PyVis remains optional. |
| Export | Official FMU XML vs demo schema | CSV + lxml demonstration XML + ReportLab PDF. Official schemas were not supplied; label XML as unvalidated and never submit it. |
| Model fit on unlabeled upload | Pretend-trained score vs explicit state | Reuse a compatible saved model only when schema/config match; otherwise show rule alerts and “model not trained for this dataset.” Never create labels for user uploads. |

Module boundaries must remain importable and testable without Streamlit. UI code calls service functions; business logic does not import Streamlit.

## 11. System Architecture Diagram

~~~mermaid
flowchart LR
    A[CSV or Parquet upload] --> B[Schema validation and row audit]
    G[Seeded PKR generator] --> C[Canonical transaction frame]
    H[AMLworld public benchmark] --> B
    B --> C
    C --> D[PKR normalization and identifier hashing]
    D --> E[Parquet transaction store]
    E --> F[Time-indexed directed multigraph]
    F --> R[Rules R1-R8]
    F --> X[Temporal graph and behavior features]
    R --> M[LightGBM ranker]
    X --> M
    R --> K[Case builder and evidence links]
    M --> K
    K --> SH[TreeSHAP and rule explanations]
    K --> N[Template narrative and fact checker]
    SH --> U[Streamlit analyst workbench]
    N --> U
    E --> EX[Evidence selector]
    K --> EX
    U --> EX
    EX --> CSV[CSV evidence]
    EX --> XML[Demonstration XML]
    EX --> PDF[PDF report]
    U --> DB[(SQLite case store)]
    DB --> U
    DB --> L[Analyst labels]
    L -. explicit retraining only .-> M
~~~

SQLite is the operational case/decision store. Parquet is the bulk transaction store. A run references immutable dataset and configuration identifiers so its outputs can be reproduced.

## 12. Complete Application Workflow Diagram

~~~mermaid
flowchart TD
    A[1. Select file or generate synthetic data] --> B[2. Validate schema, types, duplicates, missing rows]
    B -->|invalid| B1[Show row errors and downloadable rejection report]
    B -->|valid| C[3. Normalize timestamps/currency and hash accounts]
    C --> D[4. Persist canonical Parquet and dataset metadata]
    D --> E[5. Build time-indexed graph]
    E --> F[6. Run R1-R8 and preserve matched transaction IDs]
    E --> G[7. Compute prior-only features]
    F --> H[8. Score with LightGBM when a compatible labeled model exists]
    G --> H
    F --> I[9. Group related alerts into cases]
    H --> I
    I --> J[10. Rank top-k cases]
    J --> K[11. Build capped evidence subgraph and transaction table]
    K --> L[12. Generate TreeSHAP reasons and rule facts]
    L --> M[13. Draft narrative and check every fact]
    M --> N[14. Analyst reviews, edits, confirms/dismisses/escalates]
    N --> O[15. Export CSV/XML/PDF if checks pass and pack <= 1000]
    N --> P[16. Persist decision, notes, and eligible label]
    P -. deliberate retraining .-> H
    O --> P
~~~

## 13. Project Folder Structure

This is the planned structure for the separate development task; do not create these application files as part of this specification task.

~~~text
moneytrail/
├── app.py                         # Streamlit entry point and page routing
├── build.md                       # This primary build specification
├── requirements.txt               # Required and optional dependency pins
├── README.md                      # Setup, demo workflow, scope, limitations
├── .gitignore                     # Ignore environments, uploads, DBs, exports, secrets
├── .streamlit/
│   └── config.toml                # Local theme and server settings; no telemetry-dependent logic
├── config/
│   ├── defaults.yaml              # Rule, currency, threshold, model, and display defaults
│   └── schema.yaml                # Canonical field mapping and validation profile
├── data/
│   ├── demo/                      # Seeded synthetic demo output; generated, not committed if large
│   ├── uploads/                   # Local user uploads; ignored by Git
│   ├── processed/                 # Canonical Parquet and feature artifacts; ignored by Git
│   └── models/                    # Local model artifacts and metadata; ignored by Git
├── exports/                       # Generated evidence packs; ignored by Git
├── src/
│   └── moneytrail/
│       ├── __init__.py            # Package marker and version
│       ├── config.py              # Typed settings and config hashing
│       ├── contracts.py           # Data classes and enums shared across modules
│       ├── data/
│       │   ├── __init__.py
│       │   ├── schema.py          # Canonical schema and field mapping
│       │   ├── loader.py          # CSV/Parquet readers and chunk adapters
│       │   ├── validation.py      # Row validation, duplicate and rejection report
│       │   ├── normalize.py       # Timestamps, currency conversion, HMAC IDs
│       │   └── synthetic.py       # Seeded benign and suspicious transaction generator
│       ├── graph/
│       │   ├── __init__.py
│       │   ├── index.py           # Time-sorted adjacency/window queries
│       │   ├── builder.py         # Directed MultiDiGraph for demo/candidate subgraphs
│       │   └── evidence.py        # Pattern-centered evidence subgraphs and caps
│       ├── detection/
│       │   ├── __init__.py
│       │   ├── rules.py           # R1-R8 conditions and RuleMatch records
│       │   ├── features.py        # Prior-only graph and behavior features
│       │   ├── model.py           # LightGBM train/load/score and model metadata
│       │   ├── cases.py           # Alert grouping, case scoring, top-k
│       │   └── evaluation.py      # B0-B3, temporal split, metrics and hypotheses
│       ├── explain/
│       │   ├── __init__.py
│       │   ├── shap.py            # TreeSHAP contributions
│       │   ├── reasons.py         # Feature/rule code to analyst-facing reasons
│       │   ├── narrative.py       # Template rendering and fact ledger
│       │   └── fact_check.py      # Number/date/time/account verification
│       ├── storage/
│       │   ├── __init__.py
│       │   ├── database.py       # SQLite connection, schema creation, transactions
│       │   ├── repository.py     # Dataset/run/case/decision/note CRUD
│       │   └── parquet_store.py  # Canonical transaction read/write abstraction
│       ├── exports/
│       │   ├── __init__.py
│       │   ├── selection.py      # Priority selection and 1000-transaction gate
│       │   ├── csv_export.py     # Transaction and exclusion CSV
│       │   ├── xml_export.py     # Demonstration XML using lxml
│       │   └── pdf_export.py     # ReportLab case report and graph drawing
│       ├── services/
│       │   ├── __init__.py
│       │   ├── pipeline.py       # Dataset-to-case orchestration
│       │   └── case_service.py   # Case detail, decision, narrative, export orchestration
│       └── ui/
│           ├── __init__.py
│           ├── components.py     # Shared KPI, risk, state and table components
│           ├── graph_view.py     # Plotly graph component and time control
│           ├── styles.py         # Theme/CSS tokens and layout helpers
│           └── pages/
│               ├── overview.py
│               ├── data_center.py
│               ├── transaction_explorer.py
│               ├── detection_engine.py
│               ├── investigation_queue.py
│               ├── case_details.py
│               ├── graph_analytics.py
│               ├── reports_exports.py
│               ├── model_evaluation.py
│               └── settings.py
└── tests/
    ├── conftest.py                # Shared seeded graph/transaction fixtures
    ├── unit/
    │   ├── test_validation.py
    │   ├── test_normalization.py
    │   ├── test_synthetic.py
    │   ├── test_graph.py
    │   ├── test_rules.py
    │   ├── test_features.py
    │   ├── test_model.py
    │   ├── test_explanations.py
    │   ├── test_fact_check.py
    │   └── test_exports.py
    ├── integration/
    │   ├── test_pipeline.py
    │   ├── test_storage.py
    │   └── test_case_workflow.py
    └── e2e/
        └── test_demo_acceptance.py # Seeded A17 vertical-slice assertions
~~~

Test file responsibilities are one-to-one with their names: validation and normalization fixtures cover import behavior; synthetic tests cover seeds/scenarios; graph/rule tests cover topology, windows, thresholds, and provenance; feature/model/explanation tests cover leakage, training, compatibility, and reasons; fact-check/export tests cover narrative and artifact gates; integration tests cover persistence, case workflow, and the complete data pipeline; the E2E test verifies the A17 analyst walkthrough. The named UI page modules each own the screen described in §29.

## 14. Technology Stack and Dependencies

| Tool | Status | Responsibility / implementation choice |
|---|---|---|
| Python 3.11+ | Required | Application language; use standard library for datetime, hashing, SQLite, JSON, logging |
| Streamlit | Required | Local analyst workbench and multi-page navigation |
| Pandas | Required | Canonical tabular transforms and demo-sized pipelines |
| PyArrow | Required | Parquet read/write and larger-file columnar access |
| SQLite | Required (stdlib) | Local case, run, decision, note, and configuration persistence |
| NetworkX | Required | Directed MultiDiGraph and bounded graph/evidence operations |
| LightGBM | Required for model path | CPU gradient-boosted ranker; class imbalance weights |
| Scikit-learn | Required | Metrics, split helpers where appropriate, model evaluation utilities |
| SHAP | Required for TreeSHAP path | Tree model contributions; no made-up explanation fallback |
| Plotly | Required | Interactive evidence graph and dashboard charts |
| ReportLab | Required | PDF investigation report |
| lxml | Required | Demonstration XML serialization and well-formedness validation |
| pytest | Required (dev) | Unit, integration, and acceptance tests |

Optional only: PyVis (alternate graph renderer), pytest-cov (coverage report), Kaleido (static Plotly image only if desired), an LLM SDK (not installed or called in default build), and IBM Multi-GNN/GPU dependencies (out of one-day scope). Avoid adding a UI framework, server, ORM, or graph database. Pin mutually compatible versions after a clean Python 3.11 install; commit the resolved dependency pins in the development task, not this document-only task.

## 15. Database Design

### Ownership and storage

- Parquet is the source of truth for bulk transactions and feature frames.
- SQLite is the source of truth for dataset/run metadata, rule matches, case state, analyst decisions, notes, settings, and export manifests.
- A small demo may cache all canonical transactions in SQLite. For large AMLworld files, persist only case-linked transaction summaries/row references and retrieve full rows from Parquet.
- Transaction IDs are unique within a dataset. Account keys are dataset-scoped HMACs. Never use account display aliases as model features.

### Tables and relationships

| Table | Purpose and important fields |
|---|---|
| datasets | dataset_id PK, name, source_type (synthetic/upload/AMLworld), source_hash, canonical_path, schema_version, row counts, rate_profile, created_at |
| accounts | dataset_id + account_key composite PK, dataset_id FK, synthetic display_alias, bank_code, first_seen, last_seen; unique(dataset_id, display_alias) |
| transactions | dataset_id + tx_id composite PK, timestamp_utc, sender_key, receiver_key, amount_pkr_paisa, source_currency, payment_format, cross_bank, optional label, Parquet row reference; demo cache or evidence-linked rows |
| detection_runs | run_id PK, dataset_id FK, config_hash, code/model version, random_seed, status, started_at, completed_at, parameters JSON |
| detection_results | run_id + tx_id PK, score, threshold, model_status, selected_for_alert, primary rule code |
| rule_matches | match_id PK, run_id FK, rule_code, anchor_account_key, start/end timestamps, parameters JSON, confirmation_time |
| rule_match_transactions | match_id FK + tx_id, composite PK; preserves exact trigger-edge provenance |
| cases | case_id PK, run_id FK, primary_account_key, primary_pattern, max_score, risk_band, total_amount_pkr_paisa, first/last seen, status, created/updated timestamps |
| case_transactions | case_id FK + dataset_id + tx_id, role (trigger/context), score, inclusion reason; composite PK |
| analyst_decisions | decision_id PK, case_id FK, decision (confirmed/dismissed/escalated), optional explicit training_label, rationale, decision_time |
| investigation_notes | note_id PK, case_id FK, text, created_at; no customer PII |
| export_manifests | export_id PK, case_id FK, format/version, included count, excluded count, narrative_check_status, created_at, artifact paths |
| app_config | config_key PK, JSON value, config_version, updated_at |

### Indexes

Create indexes on transactions(dataset_id, timestamp_utc), transactions(sender_key, timestamp_utc), transactions(receiver_key, timestamp_utc), detection_results(run_id, score DESC), rule_matches(run_id, rule_code, anchor_account_key), cases(run_id, max_score DESC), cases(status, updated_at), case_transactions(case_id), analyst_decisions(case_id, decision_time), and export_manifests(case_id, created_at).

### Relationships and key constraints

- One dataset owns many accounts, transactions, and detection runs.
- An account is identified by the composite key (dataset_id, account_key). Each transaction's sender and receiver reference accounts in the same dataset.
- A transaction is identified by (dataset_id, tx_id). Detection results are scoped to a run and transaction; enforce a matching dataset/run relationship.
- A detection run owns its rule matches and cases. Rule matches relate to transactions many-to-many through rule_match_transactions; cases relate to transactions many-to-many through case_transactions.
- A case owns many analyst decisions, investigation notes, and export manifests. Preserve decision history instead of overwriting it.
- Use unique constraints to make ingestion and repeated pipeline runs idempotent where their dataset/config keys match.

Use foreign keys, explicit transactions for multi-row case writes, parameterized SQL, and migrations via a schema version table or idempotent schema creation. Store exact amounts as integer paisa in SQLite; convert to display PKR using decimal-safe formatting.

## 16. Transaction Data Schema

Canonical fields:

| Field | Type | Required | Meaning and validation |
|---|---|---:|---|
| transaction_id | string | Yes | Stable source ID; unique per dataset |
| timestamp | timezone-aware timestamp | Yes | Normalize to UTC; accept configured local timezone for naive input |
| sender_account_id | string | Yes | Source account; hashed before persistence/output |
| sender_bank | string | No | Synthetic or source institution code |
| receiver_account_id | string | Yes | Destination account; hashed |
| receiver_bank | string | No | Institution code |
| amount | decimal | Yes | Finite and >0; preserve precision |
| currency | ISO-like string | Yes | PKR or configured conversion-rate key |
| payment_format | enum/string | Yes | Transfer, cash deposit/withdrawal, salary, bill, merchant, remittance, etc. |
| laundering_label | nullable bool/int | No | 1 positive, 0 known negative, null unknown; unknown is never negative |

Map AMLworld source fields into this schema with a user-visible profile. Preserve source pattern/type labels for per-pattern evaluation as metadata, not features. Never silently guess an unknown currency rate or treat a missing label as clean.

The report describes six AMLworld HI/LI Small, Medium, and Large synthetic datasets. Prioritize HI-Small (about 5 million transactions) and LI-Small (about 7 million) for benchmark import; Small spans about 10 days, Medium 16 days, and Large 97 days, with the largest dataset around 180 million transactions. Dataset labels are complete by construction, unlike real-world observed labels. Support the public schema through mapping configuration rather than assuming a single source header spelling. Obtain the data manually and honor its CDLA-Sharing-1.0 data license; the app makes no download call.

### Validation and duplicate policy

- Reject rows missing transaction ID, timestamp, sender/receiver ID, amount, or currency; require payment format to map R8 cash transactions.
- Reject malformed timestamps, non-finite/zero/negative amounts, unsupported currencies without a configured rate, and impossible field types.
- If the same ID and identical canonical payload repeats, keep one and log the duplicate count. If the same ID has conflicting payloads, reject every conflicting copy and list row numbers/reasons.
- Optional missing bank fields become an explicit unknown value. Do not invent banks.
- Account self-transfers are retained and surfaced as context; they are not automatically an AML match.
- Show input, accepted, duplicate, rejected, and label-known row counts. Provide a downloadable validation/rejection report with row number and reason, not raw account identifiers.
- Apply HMAC-SHA256 account keys before persistence. Keep only an in-memory source-to-key map during import; display stable synthetic aliases such as A17 for the demo.
- Normalize all amount comparisons to PKR using a versioned, user-configurable rate table. Store source currency and rate-profile/version. Do not imply an official FX rate.
- Sort stably by UTC timestamp then transaction_id.

## 17. Data Processing Pipeline

1. Receive a local file or synthetic-generation request.
2. Compute file hash and identify CSV/Parquet reader; show mapping profile and timezone/rate settings.
3. Validate row fields/types and apply duplicate policy; stop if no valid rows remain.
4. Normalize timestamps, currency, amount precision, and account identifiers. Write canonical Parquet partitioned by dataset/run when useful.
5. Create a time-sorted edge index and account adjacency/window index. Avoid materializing a 5M-row NetworkX object.
6. Run R1–R8; save parameter snapshot, triggering transaction IDs, account anchor, interval, and match confirmation time.
7. Compute temporal features. Each scored transaction's graph/behavior history may use only transactions with timestamp strictly earlier than the scored transaction. Use deterministic tx_id tie-breaks only for storage, not to let same-time future rows leak into history.
8. Train or load a compatible LightGBM model, score transactions, and record model status/version. If labels are absent, do not train on invented labels.
9. Build alert records, group related events into cases, rank cases.
10. Extract bounded evidence subgraph, reason codes, and case facts.
11. Draft and fact-check narrative; require pass before export.
12. Persist case, notes, decisions, and export manifest locally.

## 18. Synthetic Data Generation

Implement deterministic generation with a user-provided seed (default 42), with scenario ID and seed stored in metadata. Use deterministic timestamps, account/bank aliases, and transaction IDs; changing the seed should change transactions, while rerunning the same seed/config should reproduce them exactly.

### Legitimate and benign look-alike scenarios

Include salaries, utility bills, merchant purchases, family remittances, rent collection, payroll fan-out, merchant fan-in, regular person-to-person transfers, and cash activity. Payroll fan-out and merchant fan-in are labeled benign despite resembling graph motifs. Keep normal activity sufficient to train/test negative examples.

### Suspicious scenarios

Include R1 fan-in, R2 fan-out, R3 pass-through, R4 scatter-gather, R5 gather-scatter, R6 simple cycle, R7 layered stack/chain, R8 structuring, plus AMLworld-style random and bipartite motif transactions as labeled examples even though there is no dedicated rule.

Provide two generator profiles: **demo-balanced** with enough positive examples for a short temporal split and clear walkthrough, and **benchmark-like** with a documented rare-positive ratio. Synthetic performance is not evidence of real-world effectiveness. Never include raw customer information.

### A17 end-to-end demo fixture

Generate exactly 26 case transactions with stable presentation aliases:

- A17 receives 23 transfers from 23 distinct synthetic accounts across six synthetic banks between 09:10 and 21:40.
- Incoming total is PKR 1,461,000 (average about PKR 63,500); for deterministic construction, use 22 × PKR 63,500 plus one × PKR 64,000.
- A17 sends PKR 1,372,000 onward within four hours of the last incoming transaction (and within the R3 six-hour limit): B04 receives PKR 540,000, B09 PKR 480,000, and B12 PKR 352,000.
- Outgoing/incoming ratio is approximately 93.9%. There are 23 distinct senders, three outgoing counterparties, six source banks, and 26 transactions total.
- R1 (fan-in) and R3 (pass-through) must fire and share a case. The evidence pack selects the 26 transactions.
- Show the time range, counts, amount totals, ratio, matched rule parameters, reason codes, and fact-check pass. A single-transaction amount threshold should not be required to trigger this case.
- A17 and B04/B09/B12 are synthetic display aliases. The underlying internal account keys are still hashed.

## 19. Graph Engine Design

### Representation

- Conceptual graph: directed multigraph G=(V,E), where V are hashed accounts and each transaction is a distinct directed edge.
- Node attributes: synthetic display alias, bank code(s), first/last-seen time, prior in/out degree, and optional case role.
- Edge attributes: tx_id, timestamp_utc, amount_pkr_paisa, source currency, payment format, sender/receiver bank, cross-bank flag, source row reference, and optional label (label is never a feature).
- Multiple transfers between the same accounts remain separate parallel edges; retain direction and time.
- For demo data, build NetworkX MultiDiGraph directly. For large datasets, use Parquet/Pandas/PyArrow time-indexed edge tables and adjacency/window indexes; materialize only candidate and evidence subgraphs into NetworkX.
- Implement indexed queries for 1h, 24h, 48h, 7d and configurable 1h–7d windows.

### Evidence subgraphs and graph display

Start with every edge that triggered a rule, then include only bounded context selected by case logic. Default UI display cap: 50 nodes and 200 edges, configurable. Always preserve and disclose the full matched transaction count separately; graph display truncation never changes evidence-pack selection. Prioritize rule-triggering edges, then largest/frequent counterparties. Show omitted-node/edge counts.

Use Plotly directed edges with arrowheads and nodes with hover fields (alias, bank, prior degree, rule role). Color nodes by sender/central/receiver/context and edges by rule/pattern; do not encode risk by color alone. Include timestamp, amount, tx ID, and rule in hover. A time slider filters the displayed edge interval and table together. Layout is deterministic per case (seeded spring layout or layered layout).

## 20. AML Detection Rules R1–R8

All defaults below come from source-report Table 10 unless explicitly marked as an operational interpretation. Keep settings visible and versioned; tune only on validation data. A rule match must include rule code, account anchor, start/end time, parameter snapshot, transaction IDs, evidence values, and confirmation time. Deduplicate repeated overlapping windows into a stable match without losing their constituent transaction IDs.

| Rule | Default pattern and exact report condition |
|---|---|
| R1 Fan-in | At least 8 distinct senders pay one account within 48 hours. |
| R2 Fan-out | One account pays at least 8 distinct receivers within 48 hours. |
| R3 Pass-through | Within a 48-hour window, an account sends out at least 90% of the amount it received, and all outgoing transfers follow within 6 hours of the last incoming transfer. |
| R4 Scatter-gather | One account sends funds to at least 3 intermediate accounts, and all of them pay one common receiver, within 48 hours. |
| R5 Gather-scatter | One account receives from at least 3 senders and pays at least 3 receivers within 48 hours, and sends out at least 80% of what it received. |
| R6 Simple cycle | A closed path of at most 6 time-ordered transfers returns funds to the starting account within 7 days. |
| R7 Stack / layered chain | A path of at least 3 consecutive transfers in which each transfer forwards at least 80% of the previous amount within 24 hours. |
| R8 Structuring | At least 3 cash transactions from the same account within 7 days, each from 0.8T up to but not including T. T = PKR 3,000,000 by default and PKR 2,000,000 for older data. |

### Operational matching details

- All thresholds use PKR-normalized amounts where amounts are involved. All windows are inclusive at the configured start/end boundary. Use a deterministic half-open internal interval if needed, but test equivalent boundary semantics.
- R1/R2 count **distinct account IDs**, not edge count. Multiple payments by the same sender/receiver do not satisfy the distinct-count threshold alone.
- R3 computes sum of outgoing matched transfers divided by sum of incoming matched transfers for the same account/window. Incoming total must be >0. For a match, all included outgoing edges must occur after the last included incoming edge and within six hours of it; all relevant edges fit in the 48-hour observation interval. Outgoing ratio >=0.90 is inclusive.
- R4 requires one source, at least three distinct intermediate accounts, a common receiver reached from every included intermediate, and all path edges in one 48-hour interval. Preserve each source→intermediate and intermediate→receiver transaction.
- R5 evaluates inbound and outbound transfers for the same anchor in a common 48-hour observation window. Count distinct senders/receivers; outgoing total/incoming total >=0.80 inclusive. The report does not specify per-counterparty amount constraints.
- R6 uses a time-increasing path of 2–6 transaction edges, returns to its starting account within seven days, and has no repeated intermediate account. The report does not state a minimum cycle size; the practical interpretation excludes a one-edge self-loop and allows a two-edge return. Record this as an implementation assumption and keep minimum configurable. Search only candidate accounts with both inbound and outbound activity; bound DFS to depth six and deduplicate by transaction IDs.
- R7's report does not specify whether “within 24 hours” is a total-path window or a per-hop limit. Implement it as each next transfer occurring no later than 24 hours after the previous transfer, with strictly increasing time and amount_next >= 0.80 × amount_previous. Require at least three edges. Document the per-hop interpretation in configuration and UI.
- R8 maps a configurable set of payment formats to cash. Count qualifying cash transactions for the same account in a rolling seven-day window; each individual amount is >=0.8T and <T. Default profile uses T=3,000,000; an explicitly selected legacy profile uses T=2,000,000. The report does not state the effective date of the threshold change, so do not infer one from a transaction date. Cash/non-cash mapping and threshold profile must be explicit. Do not count ordinary transfers as cash.

### Positive/negative rule acceptance fixtures

| Rule | Positive case | Negative/boundary case |
|---|---|---|
| R1 | 8 distinct senders to one receiver within 48h | 7 senders; or 8 edges from only 7 distinct senders |
| R2 | One sender to 8 distinct receivers within 48h | 7 receivers; or repeated payments to only 7 distinct receivers |
| R3 | >=90% forwarded after last incoming within six hours; all fit 48h | 89.99%; one outgoing before last incoming; one outgoing >6h after last incoming; or window >48h |
| R4 | Source → 3 intermediates → same receiver within 48h | Only 2 intermediates; one intermediate does not reach common receiver; path exceeds 48h |
| R5 | >=3 senders, >=3 receivers, exactly 80% forwarded in 48h | 79.99%; only 2 senders/receivers; no positive inbound amount |
| R6 | Two-edge (minimum default) or three-edge time-ordered closed cycle within seven days | Open path; 7 edges; time order broken; closure after seven days; self-loop alone |
| R7 | Three-edge chain, each hop forwards exactly 80%, each gap <=24h | Only 2 edges; any hop forwards 79.99%; any hop gap >24h |
| R8 | 3 cash transactions each at least 0.8T and below T within seven days | 2 qualifying transactions; one amount below 0.8T; one amount exactly T; non-cash entries; or span >7d |

## 21. Feature Engineering

Create one feature row per transaction for B2/B3. Account identifiers, transaction IDs, labels, future outcomes, case IDs, and source scenario IDs must not be model features.

### Required feature groups

- **Degree/counterparties:** sender and receiver in/out transaction counts and distinct counterparties over prior 1h, 24h, 7d windows.
- **Flow/velocity:** prior amount in/out totals; prior out-to-in ratio with safe zero handling; elapsed time from earlier receipt to onward transfer when available; prior transactions per hour; amount in current edge as a raw input.
- **Patterns:** rule-match indicators and prior/account pattern match counts. A transaction's model features cannot use a rule outcome that depends on future transactions.
- **Context:** amount divided by the account's prior median amount; payment format; new-counterparty flag; cross-bank indicator; hour-of-day features.
- **Optional case aggregates:** only when computed at the case's observation time without future data.

### Leakage rules

- Compute history features using event timestamps strictly earlier than the scored transaction. For tied timestamps, do not use another tied transaction as history.
- A rule can evaluate a batch window using all evidence in that window. For model input, expose a rule/pattern flag only after the pattern has become observable as of the scored event; do not backfill a future-completed pattern onto earlier transactions.
- Split train/validation/test chronologically by timestamp into 60/20/20 portions, preserving entire timestamp ties on one side of each boundary. Test-time features may use transaction history before the test time because it would be observable, but never test labels.
- Fit transforms/feature selection and tune parameters on train/validation only. Keep original validation/test class mix. Exclude laundering labels from graph attributes and feature calculations.
- For AMLworld pattern recall, preserve pattern type outside the training feature matrix.

## 22. Machine Learning Architecture

- Fit CPU LightGBM binary classifier on the training split. Use class weights/positive weighting for rare laundering transactions; do not oversample validation/test.
- Build B2 with transaction fields/simple account aggregates but no graph-pattern features; build B3 with graph/behavior features and pattern flags.
- Fit all preprocessing and threshold choices using training/validation data. Select alert cut-off on validation only. Never use test to tune rules, rank thresholds, or parameters.
- A model artifact includes model version, feature names/order, seed, dataset/config hash, training timestamp, temporal boundaries, label prevalence, and library version. Reject incompatible model artifacts.
- Provide a deterministic rule-priority or score fallback for unlabeled uploads only if it is labeled as a fallback, not a model prediction. For the primary demo, train from generated labels and show model provenance.
- Keep transaction scores in [0,1] when produced by LightGBM. Case score is the maximum transaction score among the case's alerts. Rank descending by case score, with deterministic tie-break on earliest event and case ID.
- For the report's final evaluation, run three seeds and report mean/range. The one-day first pass may run one seed to prove the pipeline; do not report the three-seed target as completed if it was not run.
- Avoid account-specific memorization: account keys and display aliases are excluded; use temporal splits and synthetic scenario diversity.

## 23. Explainable AI Design

- Compute TreeSHAP contributions for the highest-scoring transaction in each case (optionally aggregate the top transaction reasons at case level). Store feature name, contribution sign/magnitude, actual feature value, reference/typical value when available, model version, and transaction ID.
- Select a small number (default 3–5) of strongest non-zero contributions. Map features to plain language, e.g. “Distinct senders in prior 24 hours: 23; typical prior count: 2.” Avoid causal or legal conclusions.
- Display matched-rule evidence independently: rule name, threshold/parameters, observed value, time interval, and triggering transaction links.
- Separate badges/labels: **Model contribution (TreeSHAP)**, **Rule evidence**, and **Context**. Never present a rule match as SHAP or SHAP as proof of laundering.
- If SHAP cannot run, keep rule evidence and mark model explanation unavailable; do not fabricate a substitute contribution.
- Explanation coverage = displayed cases with at least one reason code and one evidence subgraph / all displayed cases. Target 100%.

## 24. Case Management

### Alert grouping and ranking

- Each rule match and score-threshold alert is an alert candidate tied to transaction IDs and anchor accounts.
- Join alerts into a case when they share an account and fall within seven days. Use deterministic connected grouping with stored links and timestamps; prevent duplicate matches from creating duplicate case transactions.
- Case contains every matched transaction from its rule matches, relevant scored alerts, and explicitly marked context transactions. Preserve transaction role/source.
- Rank by highest transaction score; when no model exists, use a clearly labeled rule-only ordering. Show primary pattern, all matched patterns, score, PKR amount, date range, and case status.
- Default queue is top 50. Filters: score range, rule/pattern, status, date, bank/cross-bank, search by synthetic display alias/case ID. Use pagination/virtualization rather than rendering all graph rows.

### Workflow

Statuses: **New → In Review → Confirmed / Dismissed / Escalated**. Store analyst decision separately from workflow status. Escalated means needs further review and is not automatically a positive training label. Confirmed/dismissed can become explicit labels; require analyst confirmation before exporting them for retraining. Persist decisions and notes in SQLite with timestamps and case/run references.

## 25. Narrative Generation

Use deterministic templates only in the MVP. Narrative fields:

1. **Who:** synthetic account alias and bank context.
2. **When:** UTC/local display window with timezone stated.
3. **What:** matched pattern, number of counterparties, incoming/outgoing amounts, transaction counts.
4. **How:** forwarding ratio, elapsed hours, flow direction.
5. **Why flagged:** rule codes/parameters and checked model reason facts.
6. **Evidence:** selected transaction count, related accounts, and data source.

Use facts from typed case/evidence objects rather than reconstructing facts from UI text. Every variable slot must have provenance (transaction IDs or rule match ID). Do not generate a factual value from model output alone. Template narrative should state that it is an analyst draft and that the analyst is responsible for review/editing.

An optional paraphrase is out of scope for the one-day MVP. If added later, keep it off by default, make no external call without explicit operator configuration, and run the same fact checker on the final text.

## 26. Fact-Checking Engine

Build a fact ledger from the case: allowed account aliases, exact counts, money values with rounding rules, event dates/times with timezone, ratios, pattern names, rule parameters, and included transaction count.

- Render the template, extract numeric tokens, date/time tokens, and account-like references, and compare each against the fact ledger.
- Counts and IDs must match exactly. Amounts may use one declared display rounding rule; the unrounded value remains in the ledger/export.
- Reject unsupported numbers, dates, times, or account aliases. Do not simply check that a value is present somewhere in the transaction set; bind each narrative slot to a particular computed fact and provenance.
- Produce pass/fail, individual check list, reason, and narrative hash/version. Any failure blocks CSV/XML/PDF pack creation until the narrative is corrected and checked again.
- A narrative changed by the analyst must be rechecked before export.
- Test altered amounts, swapped dates, unknown aliases, missing provenance, valid rounding, and intentionally injected unsupported facts.

## 27. Evidence Export System

### Selection and limits

- Default pack is three required formats: CSV transactions, XML demonstration listing, and PDF summary. Bundle them with a manifest and excluded-transactions record.
- Include every transaction that triggered a rule first. If mandatory trigger transactions alone exceed 1,000, block export and ask the analyst to narrow the case/time selection; never silently discard triggering evidence or imply completeness.
- If trigger transactions are below 1,000, add context transactions ranked by counterparty total amount, then frequency, with deterministic tie-breaks until the cap.
- Hard enforce 1,000 selected transaction records across every output. Write selected count and excluded transaction IDs/reasons/count to manifest/exclusions file; disclose omitted context in PDF.
- Include a separate excluded_transactions.csv audit file with the excluded transaction ID, case ID, timestamp, synthetic display aliases, PKR amount, and exclusion reason. It records what was left out and is not the transaction list submitted in the demonstration XML; the 1,000 cap applies to selected evidence transaction entries. Never include raw account identifiers.
- Restrict pack generation when narrative fact-check fails, case lacks evidence provenance, or selection cannot satisfy the cap.

### CSV

Include transaction ID, timestamp/timezone, hashed or synthetic display account aliases, bank codes, PKR amount, original currency/rate profile, payment format, rule/case linkage, inclusion reason, and label only when allowed. Use safe CSV quoting and formula-injection protection for user-controlled text fields.

### XML

Produce well-formed UTF-8 XML using lxml with a documented MoneyTrail demonstration namespace/structure and all selected transactions. Validate the generated document for well-formedness and required demo fields. Clearly print in the UI, PDF, filename/manifest, and XML metadata: **Demonstration XML only — not validated against the official FMU/goAML schema.** Do not represent it as an official STR-F and do not automatically file STRs or connect to goAML.

### PDF

ReportLab investigation report: case ID, dataset/run/config reference, generated time, case window, score/model status, matched rules/parameters, TreeSHAP reasons, checked narrative, graph image, selected transaction table, inclusion/exclusion summary, and demo-only/XML/non-filing notice. Keep pages readable; repeat table headers; avoid truncating amounts or IDs.

Use ReportLab vector drawing for a static graph preview to avoid requiring an image-export runtime. The interactive graph remains in the app.

### Click path and audit

From the queue: select/open case (click 1), generate evidence pack (click 2), download pack (click 3). Store export manifest, file hashes, counts, fact-check status, and output paths in SQLite. This is a draft aid for analyst review; filing remains outside MoneyTrail.

## 28. UI/UX Design System

### Design philosophy

Make MoneyTrail feel like a calm financial-intelligence SaaS product: information-dense but legible, evidence first, clear states, restrained color, and no “AI magic” language. Surface what happened, what data supports it, and what the analyst can do next. Use accessible contrast, keyboard-friendly controls, clear labels, and non-color status cues.

### Palette and typography

| Token | Value | Use |
|---|---|---|
| Ink/navy | #142B42 | Main text, sidebar, primary navigation |
| Canvas | #F4F7FB | App background |
| Surface | #FFFFFF | Cards, tables, panels |
| Border | #D8E1EA | Dividers and card edges |
| Teal | #0F766E | Trusted data, active selections, graph edges |
| AML orange | #C94F1D | Rule hits, selected risk evidence, primary action |
| Green | #2F855A | Fact-check pass/confirmed state |
| Amber | #A56A00 | Warning, needs review |
| Red | #B42318 | Validation error/export blocked |
| Muted | #5B6B7A | Secondary text |

Use system sans-serif or Inter when locally available; do not make the app depend on a remote font. Use 14–16 px body, 12–13 px dense table labels, 20–28 px screen titles, and tabular numerals for amounts/scores. Do not rely on red/green alone: pair color with text and icon.

### Layout tokens

Use an 8 px spacing rhythm, 12 px card radius, subtle one-pixel borders, minimal shadows, and consistent 16–24 px panel padding. Sidebar target width 240 px; main content uses responsive columns. At 1366×768, keep the primary queue/case summary visible without horizontal scrolling; use internal table scroll or pagination and allow vertical page scroll for secondary details.

### Shared components and states

- Persistent sidebar + top bar showing product name, active dataset, run status, and “synthetic/public data” banner.
- KPI cards with label, value, comparison/context, and accessible icon.
- Tables with sticky header, sort, paging, visible row count, row selection, and empty-state text.
- Risk levels display score plus label and matched reasons; never color alone.
- Loading: staged progress (“Validate → Normalize → Detect → Rank → Explain”) with current step and elapsed time.
- Empty: explain why no cases/data exist and provide “Generate demo data” / “Upload data.”
- Error: actionable field/row error, safe retry, and rejection download; do not show traceback to analyst.
- Warning: disclose fallback model, truncated graph, missing labels, unverified FX mapping, or demo XML.
- Responsive: at tablet/narrow width, stack KPI cards and panels, collapse sidebar, preserve selected-case controls; do not require a 1366-wide screen to finish work.

## 29. Screen-by-Screen Interface Specification

### 29.1 Overview Dashboard

**Purpose:** orient analyst to current data/run and triage.  
**Components:** data status banner; KPI cards for transactions, accounts, cases, confirmed/dismissed/escalated, and model status; time-series activity chart; case-risk distribution; top patterns; top 5 cases; recent decisions.  
**Actions:** upload/generate data, run detection, open queue, open evaluation.  
**Data:** dataset and run metadata, aggregate counts, top-ranked cases, status counts. If no active run, show empty-state CTA rather than zero-filled charts.

### 29.2 Data Center

**Purpose:** import, validate, normalize, and manage a dataset.  
**Components:** CSV/Parquet uploader, AMLworld mapping profile, timezone and currency-rate profile, seed/scenario controls, schema preview, validation summary, rejected-row table/download, accepted-field preview, dataset history.  
**Interactions:** choose file or generate synthetic; map source columns; set threshold profile; preview before ingestion; start pipeline with progress; inspect accepted/duplicate/rejected counts.  
**Errors:** unsupported type, missing field, conflicting IDs, unknown currency, empty valid dataset. Never silently coerce unsupported data.

### 29.3 Transaction Explorer

**Purpose:** inspect normalized transactions without replacing case investigation.  
**Components:** filter bar (time, account alias, bank, amount, format, rule, label), searchable/paginated table, transaction detail drawer, links to cases and graph.  
**Data:** transaction rows from Parquet adapter and case/rule links. For large files, require filters and page data instead of loading all rows into the browser.

### 29.4 Detection Engine

**Purpose:** configure and run detection.  
**Components:** R1–R8 parameter cards with enabled state, window/threshold controls, CTR profile, model status, feature profile, temporal split summary, Run Detection button, progress/last-run summary.  
**Interactions:** show default thresholds; validate settings; save config version; run only after data is validated; compare run to previous.  
**Safety:** rule changes invalidate config/model compatibility; mark untrained models clearly.

### 29.5 Investigation Queue

**Purpose:** rank and filter cases for review.  
**Components:** queue KPI strip; top 50 default case table/cards; filters for pattern/rule, score, amount, time, status, bank; search by case ID/display alias; sorting and pagination.  
**Columns:** rank, case ID, primary account alias, primary/all patterns, score/risk label, amount, transaction count, date range, status.  
**Interactions:** select case; open details; update status; export in three-click path. Provide explicit “No cases match these filters” and “No alerts generated” states.

### 29.6 Case Details

**Purpose:** make one case inspectable and actionable.  
**Layout:** at 1366×768, three-column main area where space permits: evidence graph (~40%), facts/rule matches (~30%), reasons/narrative (~30%); place transaction table and notes below or in tabs.  
**Components:** case summary/risk label; interactive evidence graph/time slider; matched rule cards with parameters and linked transactions; TreeSHAP reason cards; transaction table with trigger/context badges; checked narrative editor; fact-check status; notes; Confirm, Dismiss, Escalate, Export controls.  
**Interactions:** selecting a graph edge filters/highlights the transaction table; clicking a rule highlights its evidence edges; time slider updates graph and table; editing narrative reruns checks; decision requires optional rationale; export disabled when checks/cap fail.  
**Data:** case, evidence subgraph, triggering tx IDs, explanations, narrative fact ledger/status, prior decisions/notes.

### 29.7 Graph Analytics

**Purpose:** compare account neighborhoods and motifs independently of one case.  
**Components:** account/case selector, time-window controls, graph, node/edge legend, neighborhood table, pattern summary.  
**Interactions:** select account, expand bounded one-hop context, inspect edge details, jump to case. Enforce graph node/edge cap and show omitted counts.

### 29.8 Reports and Exports

**Purpose:** review/download generated evidence packs.  
**Components:** case selector, pack contents and counts, narrative-check status, selected/excluded transaction summary, format status (CSV/XML/PDF), export history, download bundle.  
**Interactions:** regenerate after editing/decision; inspect exclusions; download. Prominent demo XML notice and 1,000-record limit. No filing controls.

### 29.9 Model Evaluation

**Purpose:** show empirical results without overstating them.  
**Components:** B0–B3 selector, temporal split dates/prevalence, PR curve/PR-AUC, precision/recall at R/2R/5R budgets, FAC, per-pattern recall, explanation coverage, narrative pass, pack compliance, case latency, seed range.  
**Interactions:** compare runs, export metrics CSV, inspect hypothesis pass/fail/untested. Show “Not measured” for missing runs, not zero.  
**Data:** evaluation result artifact linked to dataset/config/model hash. Do not mix synthetic generator data and AMLworld results without labeling.

### 29.10 Settings

**Purpose:** manage reproducible local configuration.  
**Components:** rule thresholds, PKR conversion rates, timezone, legacy/current CTR profile, cash-format mapping, feature windows, case top-k, graph caps, seed, model location, data retention, configuration version/history.  
**Interactions:** edit and validate; save as new version; show which runs/models the change affects. Keep network/external LLM disabled and no secrets field in the UI.

### Navigation and screen flow

Sidebar: Overview, Data Center, Transaction Explorer, Detection Engine, Investigation Queue, Graph Analytics, Reports & Exports, Model Evaluation, Settings. Case Details opens contextually from the queue/graph and retains a back-to-queue path. This follows the report's analyst journey: Load → Triage → Investigate → Draft → Decide/Export → Learn.

## 30. Module Responsibilities

| Module | Owns | Must not own |
|---|---|---|
| data.schema/loader/validation | file parsing, column mapping, row audit | rule logic, UI layout |
| data.normalize | timestamps, currencies, account HMAC aliases | model training |
| data.synthetic | seeded scenario transactions and labels | app state |
| graph.index/builder/evidence | time windows, graph materialization, bounded evidence | narrative text |
| detection.rules | R1–R8 exact logic/provenance | Streamlit, model scores |
| detection.features | prior-only feature frame | labels as inputs |
| detection.model | fit/load/score LightGBM and provenance | case persistence |
| detection.cases | alert grouping and deterministic ranking | UI interactions |
| detection.evaluation | B0–B3 and metrics | changing parameters after test results |
| explain.shap/reasons | model contributions and human-readable mappings | unsupported claims |
| explain.narrative/fact_check | typed template facts and export gate | LLM/network calls |
| storage.* | SQLite/Parquet persistence abstractions | display formatting |
| exports.* | selected evidence and CSV/XML/PDF | automatic submission |
| services.pipeline/case_service | orchestration and transaction boundaries | business-rule duplication |
| ui.* | navigation, components, rendering, user input | core AML calculations |

## 31. Module Interfaces and Data Contracts

Implement typed dataclasses/enums in contracts.py and keep interfaces independent of Streamlit.

- **CanonicalTransactionFrame:** dataset_id, schema_version, DataFrame/Arrow table, column map, validation summary, rate_profile, config_hash.
- **ValidationReport:** input_count, accepted_count, exact_duplicate_count, rejected_count, per-field errors, rejection rows (row number + reason; no raw ID).
- **RuleMatch:** match_id, rule_code, anchor_account_key, start_utc, end_utc, confirmation_time_utc, tx_ids, parameters, observed_values, operational_interpretation_version.
- **FeatureFrame:** transaction_id index, ordered feature names, values, feature cutoff semantics, dataset/run/config references.
- **ModelArtifactMetadata:** model_version, feature list/order, seed, training data hash, temporal boundaries, label prevalence, package version.
- **ScoredTransaction:** transaction_id, score nullable, model_status, rule codes, threshold decision.
- **CaseRecord:** case_id, dataset/run/config, anchor, patterns, transaction references, max score, amount, time range, status.
- **EvidenceBundle:** case_id, full trigger IDs, selected context IDs, display subgraph, omitted counts, provenance.
- **ExplanationBundle:** TreeSHAP contributions (possibly unavailable), rule reasons, coverage status.
- **NarrativeResult:** text, fact ledger, individual checks, pass/fail, template version.
- **ExportResult:** artifact paths/hashes, selected/excluded IDs/counts, manifest, XML demo warning, fact-check status.

Recommended service signatures (names may vary but contracts must remain):

- load_and_validate(path_or_buffer, profile) -> (CanonicalTransactionFrame, ValidationReport)
- normalize_transactions(frame, currency_profile, hmac_key, timezone) -> CanonicalTransactionFrame
- generate_synthetic(seed, profile, include_a17=True) -> CanonicalTransactionFrame
- build_graph_index(frame) -> GraphIndex
- run_rules(graph_index, config) -> list[RuleMatch]
- compute_features(graph_index, rule_matches, feature_config) -> FeatureFrame
- train_ranker(features, labels, temporal_split, seed) -> ModelArtifact
- score_transactions(model, features) -> list[ScoredTransaction]
- build_cases(matches, scores, graph_index, config) -> list[CaseRecord]
- build_evidence(case, graph_index, config) -> EvidenceBundle
- explain_case(case, model, feature_frame, evidence) -> ExplanationBundle
- draft_and_check(case, evidence, explanation, template) -> NarrativeResult
- export_case(case, evidence, narrative, formats) -> ExportResult

All persistence calls include dataset_id/run_id/case_id. Errors should be typed domain errors that the UI can explain; raw tracebacks go to local developer logs only.

## 32. Security and Privacy

- Use only synthetic/public data. The product banner and README must say so.
- Hash account identifiers with HMAC-SHA256 using a local key. For reproducible synthetic runs use a documented deterministic demo key; for any approved private test later, use a random local secret kept outside Git. Do not promise anonymity: hashing is pseudonymization and source IDs can be linkable.
- Discard raw account strings after canonicalization. Do not put them in logs, errors, exports, or stack traces.
- Keep uploads, processed data, SQLite DB, model files, secrets, and exports out of Git. Add .gitignore rules.
- No network calls, analytics, remote fonts, LLMs, or automatic file submissions by default.
- Validate file extension and content parser; enforce configurable upload size/row limits for the MVP; avoid arbitrary XML entity resolution and disable external entities in lxml parsing.
- Use parameterized SQLite queries; escape/fix spreadsheet formula prefixes in CSV; sanitize narrative and notes for display.
- This single-user academic app has no authentication or authorization. Do not expose it to a shared network or use real financial data.
- Keep an export manifest and config hashes for audit. Delete data only through an explicit local action with clear confirmation.

## 33. Model Evaluation

### Temporal methodology

Sort by timestamp and assign first 60% to train, next 20% validation, final 20% test; keep timestamp ties together. Report sample count and laundering prevalence per split. Train/tune on train and validation; evaluate test once after final configuration. Repeat with three seeds for final reporting and give mean/range. The one-day MVP may show a single-seed provisional run but must label it.

### Baselines

- **B0 Threshold baseline:** single-transaction and per-account counters with fixed thresholds; order by counter value and evaluate at the same review budgets.
- **B1 Pattern rules:** R1–R8 only, no ML model.
- **B2 Non-graph LightGBM:** same learner without graph features, using transaction fields/simple account aggregates.
- **B3 Full MoneyTrail:** pattern flags, graph/behavior features, LightGBM.
- **B4 optional:** IBM Multi-GNN only if time and environment permit; not a one-day acceptance dependency.

### Metrics

- **PR-AUC:** transaction score precision-recall area; primary model comparison B2/B3 due class imbalance.
- **Precision at k:** Pk = confirmed cases among top k / k.
- **Recall at budget:** laundering cases in top k / all laundering cases in test; evaluate k=R, 2R, 5R where R is number of laundering cases in test.
- **False alerts per confirmed case (FAC):** (alerts reviewed − confirmed cases) / confirmed cases. If confirmed=0, report undefined, not 0.
- **Per-pattern recall:** where AMLworld annotations exist; separately show random/bipartite, which have no dedicated rule.
- **Explanation coverage:** share of shown cases with >=1 reason code and evidence subgraph.
- **Narrative fact-check rate:** share of generated narratives passing every fact check.
- **Export compliance:** share of generated packs with <=1,000 selected transactions and valid manifest.
- **Latency:** case-open time; target <=2s. Also record processing time, hardware, file size/row count, peak memory if measurable.

For H1, freeze B0/B3 models and validation-selected configurations before opening the test results. Compare B3 FAC at the ranking budget whose test recall matches B0's test recall (use an exact discrete point when available; otherwise state the interpolation method). This is a reported test operating point, not permission to retune the model/rules from test labels; keep the fixed validation-selected operating point visible as well. H2 compares B3 PR-AUC to B2. H3 and H4 use strict coverage/compliance denominators. Report absolute values, sample sizes, seed range, and hypothesis status: supported, not supported, or not measured. Do not use accuracy as the headline metric or compare metrics from different splits.

## 34. Testing Strategy

Run tests in the subsequent development task; this document-only task has not run application tests.

### Unit tests

- **Validation:** each required field missing; wrong types; malformed timestamp; NaN/inf/zero/negative amount; unknown currency; identical duplicate removed/logged; conflicting duplicate rejected; blank optional bank retained as unknown.
- **Normalization:** PKR unchanged; configured FX rate applied; unknown rate rejected; UTC conversion; naive timezone profile; deterministic HMAC and alias mapping; raw IDs absent from persisted rows/logs.
- **Synthetic:** same seed gives same transactions/labels; different seed changes appropriate values; legitimate look-alikes are negative; all eight suspicious scenarios are represented; A17 totals/counts/timing exactly match §18.
- **Graph:** directed orientation; parallel edges preserved; edge attributes; time-window inclusive boundaries; query does not leak future/tied-time edges; evidence caps disclose omitted counts.
- **Rules:** run every positive and negative/boundary fixture in §20. Include threshold equality, exact time-window boundary, duplicate counterparties, transaction provenance, and stable deduplication.
- **Features:** only prior rows contribute; same-time events do not leak; no label/account-ID/scenario-ID columns; out/in zero handling; deterministic feature order.
- **Model:** temporal split order/tie groups; class weights; train/save/load compatibility; unknown labels excluded; model output finite; no fitting on test; model metadata persisted.
- **Explainability:** TreeSHAP output dimensions match features; top reason mapping stable; rule evidence separate; missing model marks unavailable, not fabricated.
- **Narrative/fact checker:** valid template passes; wrong amount/date/time/account/count fails; rounding rule passes; edited text rechecked; any failure blocks exports.
- **Exports:** CSV includes selected fields and safe quoting; XML parses with lxml and contains demo notice; PDF exists with required sections; 1,000 passes, 1,001 blocked/truncated only under stated policy; >1,000 mandatory triggers blocks; exclusions recorded; no official-schema or filing claim.

### Integration tests

- CSV and Parquet → validation → normalization → graph → rules/features → model → case → explanation/narrative → export.
- A17 generates one merged case with R1/R3, 26 matching transactions, expected sums/ratio, passing narrative, and 26 selected records.
- SQLite round-trip for dataset/run/case/rule matches/decisions/notes/export manifest; foreign keys and duplicate writes behave consistently.
- Unlabeled upload produces rule-only outputs and an explicit no-trained-model status, with no invented labels.

### End-to-end UI workflow

Using seeded demo data: open app → generate/load A17 → view validation summary → run detection → open top case → select graph edge and see transaction row → review TreeSHAP/rule reasons → confirm fact-checked narrative → record decision/note → export CSV/XML/PDF → verify manifest and cap → inspect evaluation page. Confirm empty, loading, warning, and validation-error states.

### Acceptance thresholds

- All eight rules pass their positive and negative fixtures.
- A17 contract is exact and repeatable.
- No future feature leakage tests fail.
- Every displayed case has a rule reason or model reason and an evidence subgraph.
- Narrative/export gate blocks a fact-check failure.
- Every generated pack has no more than 1,000 selected transactions.
- E2E workflow succeeds on the supported demo dataset.
- Performance targets are reported only if measured on named hardware.

## 35. Acceptance Criteria

A release candidate is acceptable for academic demonstration when:

1. Installation and run instructions work in a clean Python 3.11 environment.
2. CSV/Parquet import displays counts and rejects invalid records with actionable reasons.
3. Synthetic data generation is repeatable and includes all scenario types plus the A17 case.
4. R1–R8 use the documented default conditions and each has positive/negative tests.
5. Graph evidence is directed, time-aware, bounded in display, and links back to transactions.
6. Feature history is prior-only; LightGBM model provenance and label status are visible.
7. Queue ranking/grouping, case view, TreeSHAP reasons, rule evidence, notes, and decisions work end-to-end.
8. Template narrative passes the fact checker for A17 and deliberately altered facts fail.
9. CSV, demonstration XML, PDF, and exclusion manifest are generated; XML limitations/non-filing status are visible.
10. Export is blocked on failed narrative validation or an impossible mandatory-evidence cap.
11. Evaluation page distinguishes measured, unmeasured, and failed hypotheses.
12. UI supports the main case-review path at 1366×768 without horizontal page scrolling.
13. Tests are executed and actual pass/fail counts are reported in the development task. Do not report tests as passed based only on writing them.
14. No app source, real data, credentials, model files, uploaded datasets, or exports are committed accidentally.

## 36. One-Day Development Roadmap

The phases below total about 7 hours 45 minutes of focused work, not counting breaks. Install dependencies at the start. Stop optional polish if a phase overruns; keep the vertical slice and rule tests. Each milestone ends with a runnable/checkable artifact.

| Phase / time | Objective and tasks | Files to create | Dependencies | Expected outcome, tests, and completion criteria |
|---|---|---|---|---|
| 0 — 25 min | Create package skeleton, pin/install stack, define config and shared dataclasses, verify Streamlit starts | requirements.txt, .gitignore, README.md, app.py, config/defaults.yaml, src/moneytrail/{__init__,config,contracts}.py | None | App shell launches; import/version smoke check passes; no data or UI polish yet |
| 1 — 55 min | Implement canonical schema, CSV/Parquet loader, duplicate/missing handling, PKR/time/account normalization, seeded synthetic fixtures including A17 | src/moneytrail/data/{schema,loader,validation,normalize,synthetic}.py; tests/unit/{test_validation,test_normalization,test_synthetic}.py | Phase 0 | A17 contract and loader tests pass; validation report usable; same seed reproduces |
| 2 — 90 min | Build time index and demo MultiDiGraph; implement R1–R8, match provenance, evidence subgraph | src/moneytrail/graph/{index,builder,evidence}.py; src/moneytrail/detection/rules.py; tests/unit/{test_graph,test_rules}.py | Phase 1 | Every rule positive/negative/boundary fixture passes; A17 fires R1/R3; no graph UI dependency |
| 3 — 70 min | Compute prior-only features; temporal split; fit LightGBM B2/B3 and score; TreeSHAP/reason mapping; add fallback status | src/moneytrail/detection/{features,model,evaluation}.py; src/moneytrail/explain/{shap,reasons}.py; tests/unit/{test_features,test_model,test_explanations}.py | Phases 1–2 | Labeled synthetic run produces scores and provenance; no label leakage; unavailable model is honestly labeled |
| 4 — 35 min | Group alerts to cases, rank, persist operational records, create SQLite schema/repository | src/moneytrail/detection/cases.py; src/moneytrail/storage/{database,repository,parquet_store}.py; tests/integration/{test_storage,test_case_workflow}.py | Phases 1–3 | A17 is one case; case/run/rule/decision persistence round-trips |
| 5 — 85 min | Build Streamlit shell and core pages: Overview, Data Center, Queue, Case Details, Model Evaluation; Plotly graph/time interaction | src/moneytrail/ui/{components,graph_view,styles}.py; src/moneytrail/ui/pages/{overview,data_center,investigation_queue,case_details,model_evaluation}.py; app.py | Phases 1–4 | User can run and inspect A17; primary screen fits target resolution; empty/loading/error states exist |
| 6 — 45 min | Add typed narrative, fact checker, selection cap, CSV/XML/PDF and manifest/exclusions | src/moneytrail/explain/{narrative,fact_check}.py; src/moneytrail/exports/{selection,csv_export,xml_export,pdf_export}.py; tests/unit/{test_fact_check,test_exports}.py | Phases 1–5 | Valid A17 exports; tampered fact blocks; XML is well-formed/demo-labeled; cap is enforced |
| 7 — 60 min | Wire pipeline, remaining pages/navigation, run full tests, inspect complete demo, fix integration issues, write actual results/limitations in README | src/moneytrail/services/{pipeline,case_service}.py; remaining ui/pages; tests/integration/test_pipeline.py; tests/e2e/test_demo_acceptance.py; README.md | Phases 0–6 | Clean startup; full A17 workflow passes; test results reported; no unverified performance or hypothesis claims |

### Integration order

Data contracts/config → loader/generator → graph index → rule tests → features/model → cases/storage → service orchestration → UI → narrative/export → full E2E. Keep feature branches/modules importable without Streamlit so the graph/model work can proceed independently of UI layout. The UI can use temporary seeded fixtures until the pipeline service is ready, but replace them before acceptance.

## 37. Implementation Order and Dependencies

1. **Contracts and configuration first:** fixes schema, rule parameters, and stable interfaces.
2. **Data path second:** loader, validator, normalizer, synthetic generator; everything downstream uses canonical fields only.
3. **Graph index and rule engine:** lock down graph direction, windows, edge provenance, and rule boundaries before model work.
4. **Feature/model path:** derive strict prior-only features; only then train B2/B3 and add TreeSHAP.
5. **Cases and storage:** group alerts, persist rule/case/decision links, use Parquet as transaction owner and SQLite as case owner.
6. **Explanation and exports:** typed evidence facts, fact check, selection cap, outputs.
7. **Services and UI:** orchestrate stable modules; render states and analyst workflow.
8. **Evaluation and acceptance:** test untouched temporal test set and complete A17 E2E.

Independent after contracts: UI styling/components can be developed against mock contracts; PDF/XML format work can be developed against fixed CaseRecord/EvidenceBundle fixtures; rule evaluators can be developed independently once canonical schema is fixed. Model depends on features; case UI depends on case/evidence contracts; export depends on fact-check and evidence selection.

## 38. Technical Risks and Fallback Strategies

| Risk | Effect | Practical response |
|---|---|---|
| One day vs report's 40–45h estimate | Full polish/scale verification may not fit | Finish a narrow end-to-end slice; keep every report requirement traceable; label unmeasured items |
| NetworkX on millions of edges | Memory/time blow-up | Use columnar edge index and vectorized windows; instantiate NetworkX only for demo/candidate/evidence subgraphs |
| SHAP/LightGBM install incompatibility | Model or TreeSHAP path unavailable | Verify imports in Phase 0; retain rule engine; mark model/XAI unavailable and do not claim H1/H2 |
| Very rare labels / too few positives | Unstable PR-AUC and empty test positives | Demo-balanced seed for integration; benchmark-like profile for evaluation; report counts and undefined metrics |
| Time-window leakage | Inflated performance | Prior-only features, temporal split, tie-group boundaries, rule-match observability, dedicated tests |
| Threshold update/effective date unclear | Wrong R8 policy on historical data | Explicit current/legacy profile; no guessed effective date; visible configured T and run snapshot |
| R6 combinatorial search | Slow cycle detection | Candidate-account pruning, max six edges, bounded DFS, deduplication; benchmark separately |
| Huge evidence case >1,000 triggers | Cannot both include all triggers and stay under cap | Block pack; require analyst to narrow scope, preserve omission explanation |
| AMLworld column differences/license | Import failure or misuse | Mapping profile, manual file selection, attribution/license note, no auto-download |
| Narrative checker false pass/fail | Unsafe draft or blocked export | Typed fact ledger/provenance, narrow template grammar, adversarial tests; manual review remains required |
| Synthetic bias/overfit | Misleading performance | Separate generator seeds/patterns, no account IDs/scenario IDs, disclose synthetic-only evidence |
| UI overloaded at 1366×768 | Case cannot be reviewed efficiently | Three-column case summary, tabs/table paging, graph caps, test target viewport |
| PDF graph image export dependency | Install friction | Draw static graph with ReportLab primitives; no Kaleido dependency for baseline |
| Currency/time ambiguity | Incorrect comparison/window | Explicit rates and timezone settings, store profile/version, reject unknown mapping |
| User upload has no labels | No valid supervised fit | Reuse compatible model only; otherwise provide rule-only output with explicit status |

## 39. Installation and Execution Plan

Verified runtime for this development session: Python 3.12.10 in the existing `.venv`; `pip check` reports no broken requirements. Python 3.11+ remains the supported project range. Do not reinstall dependencies unless an import failure identifies a missing package.

~~~powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pytest -q
streamlit run app.py
~~~

The app was launched successfully on port 8766 and the local health endpoint returned HTTP 200. The seeded A17 demo and CSV/Parquet upload controls are available. The app does not download AMLworld data automatically; users obtain the public dataset themselves and honor its license. AMLworld common field aliases are mapped, but the complete benchmark and pattern annotations have not been evaluated.

Verified 2026-12-06: Python 3.12.10; Streamlit 1.68.0; Pandas 3.1.2; PyArrow 26.0.1; NetworkX 3.7; LightGBM 4.7.0; scikit-learn 1.9.1; SHAP 0.54.1; Plotly 7.2.0; ReportLab 5.1.3; lxml 6.2.1; pytest 9.2.1. Focused tests: 25 passed; full suite: 25 passed. The tests include A17 and model training; do not interpret the synthetic test measurements as real-world performance.

## 40. Final Delivery Checklist

### Source fidelity

- [ ] Functional and non-functional requirements FR1–FR12/NFR1–NFR5 are traceable.
- [ ] R1–R8 default parameters, time windows, thresholds, and edge interpretations are documented.
- [ ] A17 values, 26 transactions, R1/R3 matches, and case merge are demonstrated.
- [ ] Four hypotheses remain measurable targets, not assumed results.
- [ ] B0–B3 and report metrics are implemented or explicitly marked not measured.
- [ ] User-validation assumptions A1–A5 remain identified as unvalidated unless interviews actually occur.

### Product workflow

- [ ] CSV/Parquet validation, PKR normalization profile, hashing, synthetic data, graph, queue, case, explanations, narrative check, decisions, and exports work together.
- [ ] UI includes all ten requested sections, with Case Details contextual to the queue.
- [ ] Main path is usable at 1366×768.
- [ ] Empty/loading/error/warning states are present.
- [ ] Export path takes three clicks from queue in the supported workflow.

### Safety and evidence

- [ ] Only synthetic/public data are used.
- [ ] Unlabeled input is not treated as clean and is not used for invented model labels.
- [ ] Every case shows evidence and reasons or clearly identifies unavailable model explanation.
- [ ] Failed narrative checks block export.
- [ ] No pack exceeds 1,000 transactions; impossible mandatory-evidence overflow blocks export.
- [ ] XML is labeled demonstration-only, not FMU/goAML validated; automatic STR filing is absent.
- [ ] Excluded transactions and reasons are recorded.

### Engineering and QA

- [ ] SQLite and Parquet ownership follows §15.
- [ ] Config, seed, data, model, and run provenance are stored.
- [ ] Every rule has positive/negative tests; temporal leakage, exports, narrative, graph, and UI workflow are tested.
- [ ] Full automated test suite is run and actual results are reported.
- [ ] Performance targets and H1–H4 are reported as measured, not measured, supported, or not supported.
- [ ] No uploads, local DBs, secrets, exports, or model artifacts are accidentally committed.

**End state:** A local academic decision-support MVP that demonstrates an inspectable route from transaction data to a ranked, explainable, fact-checked AML case and evidence pack. The analyst remains responsible for review and any reporting decision.



## Verified Implementation Checklist (2026-12-06)

Status labels: **Implemented**, **Tested**, **Verified** mean the corresponding code, automated test, and observed execution are all present. **Partial** means the core path works but the documented full requirement is narrower or unmeasured. **Not implemented** means no claim is made.

| Requirement | Implementation | Tests | Runtime verification | Status / limitation |
|---|---|---|---|---|
| CSV/Parquet canonical loading and validation | Implemented | Tested for schema, AMLworld aliases, IDs, currencies | CSV/Parquet control exists; upload not separately browser-driven | Partial: UI does not edit FX rates; canonical parser is covered |
| Synthetic data and A17 fixture | Implemented | Tested | AppTest loaded 202 rows | Verified |
| R1-R8 logic and evidence provenance | Implemented | Positive, negative, ratio/count and time-boundary tests | A17 and app rule results observed | Verified for configured academic semantics |
| R3 overlap selection and deduplication | Implemented | A17 has exactly 26 merged tx; boundary and ratio tests | Observed in A17 UI | Verified |
| Prior-only behavioral features | Implemented | Strictly prior and tied-time leak test | Used during LightGBM training | Verified for demo data |
| B2/B3 LightGBM, temporal splits, TreeSHAP | Implemented | Training, output-range, evaluator, and reason-code test | App generated model score and reasons | Verified for labeled synthetic sample; not benchmark validated |
| Case generation and analyst workflow | Implemented | SQLite persistence/export tests | A17 decision and pack generation passed AppTest | Verified |
| Graph visualization and queue filters | Implemented | Core graph tests | Streamlit screen executed without exceptions | Verified for demo; click-to-select graph interactions are not implemented |
| Narrative and fact checker | Implemented | Supported and injected-fact cases tested | A17 narrative passed | Partial: narrow token check, not a general semantic fact verifier |
| CSV/XML/PDF evidence pack | Implemented | File, XML notice, and PDF checks | A17 pack was generated | Partial: hard 1,000-row ceiling; no ranked exclusion manifest for over-cap cases |
| B0-B3 evaluation | Implemented | Synthetic split metrics test | Evaluation screen renders measured synthetic values | Partial: single seed, no per-pattern recall, coverage/latency study or full H1?H4 test |
| Database durability | Implemented | Cases, evidence references, decisions tested | Analyst decision persisted in local SQLite | Partial: uploaded transaction dataset is not durably stored as a versioned Parquet run |
| Installation and dependencies | Implemented | `pip check` | Python 3.12.10; `pip check` clean | Verified |
| Streamlit startup | Implemented | AppTest execution | Port 8766 health returned HTTP 200 | Verified |
| AMLworld benchmark, 5M scale, 16 GB / 60 minute target | Not implemented | Not tested | Not measured | No benchmark claim |
| Three-seed evaluation and H1?H4 conclusions | Not implemented | Not tested | Not measured | Hypotheses remain untested |

Final automated result: `pytest tests/test_core.py -q -p no:cacheprovider`: **25 passed**; `pytest -q -p no:cacheprovider`: **25 passed**. One non-blocking SHAP warning notes its LightGBM binary output is a list of arrays; the explanation path handles both list and array forms.
