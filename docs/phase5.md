# Phase 5: local quality dashboard

Phase 5 provides a browser interface for the saved evaluation and incident artifacts. It is read-only: opening the dashboard does not call OpenAI, run evaluations, create incidents, change thresholds, or modify saved reports. No additional runtime dependency, JavaScript build step, Node.js installation, database, or cloud account is needed.

## Start locally

From the repository root in PowerShell:

```powershell
.\scripts\start_dashboard.ps1
```

Open **http://127.0.0.1:8765** in your browser. Keep the terminal running; press Ctrl+C there to stop the server. If that port is occupied, use:

```powershell
.\scripts\start_dashboard.ps1 -Port 8766
```

The equivalent Python command is:

```powershell
.\.venv\Scripts\python -m opsguard_dashboard
```

Arguments: `--port`, `--reports` (default `reports`), and `--golden` (default `data/golden/v1/questions.jsonl`). These paths are relative to the current working directory. The PowerShell launcher switches to the project root for you. The optional `opsguard-dashboard` console command is available after reinstalling the editable project.

## What you can see

| Page | Purpose |
| --- | --- |
| Overview | Counts of saved evaluations, passing reports, open incident records, the latest reported hit rate, and a baseline/current metric chart |
| Evaluation runs | Search and filter saved full or retrieval-only reports; open scores and question-level results |
| Run comparison | Select two compatible saved runs to inspect score changes and changed question IDs |
| Incidents | Open saved Phase 4 investigations and inspect affected questions, before/after answers, and chunk evidence |

The latest hit-rate card belongs to the most recent saved report, including deliberately broken demo reports. It is not a real-time production health signal. Each saved report appears separately, including repeated evaluations and reevaluations. Incidents are existing local records; the dashboard does not automatically close or deduplicate them.

## Hands-on exercise: investigate q001

1. If you need an incident, run `.\scripts\demo_phase4.ps1` in another terminal. No model calls are made.
2. Open the dashboard and click **Refresh reports**.
3. Click **Incidents**, then **Investigate** on the newest healthy-to-broken fixture comparison.
4. In **Affected questions**, search for `q001` and select it.
5. Compare the expected answer, the correct baseline answer, and the unrelated current credit-score answer.
6. Under the current answer, expand `eligibility-01`.
7. Confirm **Expected: Yes**, **Retrieved: No**, **Cited: No**, and the **Missing evidence** badge.

That completes the same investigation you performed in the terminal, now through the dashboard. Existing comparisons include both fixture-based demonstrations and the previously saved live OpenAI results. Opening them has no API charge.

To inspect your prepayment question, open a full live run under **Evaluation runs**, search for `q012`, and select it. When the matching saved predictions are available, the page shows the expected/generated answers and the retrieved/cited IDs.

## Reading results correctly

- All scores and charts come from saved JSON artifacts. There are no invented time series or model benchmark values.
- Exact match checks normalized wording, not meaning. A reported pass reflects the report's configured thresholds.
- Before/after changes are shown in percentage points, not relative percentages.
- Run comparison requires the same dataset version, question-ID set, metric set, and threshold minima. Incompatible reports show an explanation instead of a misleading chart.
- Run comparison is a visual, read-only operation. Use the Phase 4 CLI to create new incident decisions.
- Incident evidence is the data captured by Phase 4, including unavailable values. A missing prediction is never replaced by an expected answer.
- Alternate valid evidence may exist outside the expected ID set. Citation membership does not prove semantic faithfulness.

## Report loading and validation

The catalog scans JSON files beneath the configured report folder. It recognizes full evaluation reports, retrieval-only reports, and Phase 4 comparisons through their Pydantic schemas. Unrelated manifests, standalone incident summaries, and other valid JSON documents are not treated as additional runs.

Full evaluations are checked for question-count consistency and, when matching reference questions are available, internal aggregate and threshold consistency. A sibling run manifest, if present, must identify a completed matching run. Invalid or oversized reports are skipped and surfaced in a report-loading notice; other reports remain usable. The display limit is 5 MiB per JSON artifact and the first 5000 JSON files in sorted path order.

For run details, a sibling `predictions.jsonl` is displayed only after it reproduces the report's question scores against the supplied matching golden dataset. Missing or unverifiable predictions are labeled unavailable. Legacy fixture reports without sibling predictions still show their saved scores; Phase 4 incident snapshots provide richer investigation evidence for those runs. This version uses a single configured golden dataset for run-question enrichment. Other dataset versions can still show saved scores but may lack reference text.

**Refresh reports** rescans local files and clears cached detail views. There is no background polling. Source paths and run IDs are available for reproducibility. JSON downloads export the recognized, typed report data.

## Architecture and local access

```mermaid
flowchart LR
    F[Saved report JSON files] --> C[Typed read-only report catalog]
    G[Golden questions and optional saved predictions] --> C
    C --> H[Loopback HTTP API]
    H --> U[HTML / CSS / JavaScript dashboard]
```

- `src/opsguard_dashboard/catalog.py`: discovery, validation, metadata, and verified prediction attachment.
- `src/opsguard_dashboard/server.py`: loopback-only HTTP server, explicit static-asset routes, and read-only JSON endpoints.
- `src/opsguard_dashboard/static/`: responsive interface with no external assets, trackers, chart services, or CDN libraries.
- `scripts/start_dashboard.ps1`: Windows PowerShell launcher.
- `tests/test_dashboard.py`: catalog and HTTP tests using temporary reports and a loopback server.

The server binds to `127.0.0.1`, accepts matching local Host/Origin requests, and sends a restrictive content-security policy. Report IDs select already-discovered entries; there is no endpoint for arbitrary filesystem paths. Only allowlisted static assets and typed report data are served. `.env` is not loaded, listed, or served. Methods that would write data return 405. This is a local development viewer, not an authenticated production web service.

Static assets are packaged in the Python wheel. Formatting used a development-only formatter; npm is not needed to run the application. Dashboard logs and packaging artifacts under `reports/dashboard/` are ignored by Git.

## Verification

Local automated verification: **176 tests passed, 1 skipped** across all phases. The skipped test requires Windows symlink-creation privileges; ordinary path traversal, hidden files, foreign origins, and read-only HTTP behavior were tested. Ruff lint and formatting passed, JavaScript syntax validation passed, and the built wheel includes all three dashboard assets.

Browser verification covered the responsive narrow layout and desktop breakpoint, overview, incident investigation, q001's missing evidence, compatible/incompatible run comparison, run search, and q012's saved answer and citation. No browser console errors were observed in those checks. The existing GitHub Actions Pytest step will run the new Python dashboard tests after this phase is committed and pushed; remote Phase 5 verification has not yet run.

The next portfolio work is reviewing the dashboard yourself, pushing Phase 5, confirming CI, and preparing screenshots and a short end-to-end demonstration. AWS Bedrock and AWS deployment remain separate future integrations.

## Portfolio showcase

Use `scripts/portfolio_demo.ps1` for an isolated reviewer workspace on port 8766. It prepares four evaluations and an incident from synthetic fixtures and real local retrieval, labels that source in the UI, and makes no model requests. Existing reports remain untouched. `python -m opsguard_dashboard.showcase --prepare-only` creates artifacts without starting a server. See the README and `docs/portfolio.md` for the demonstration walkthrough.
