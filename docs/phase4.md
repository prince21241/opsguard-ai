# Phase 4: local incident detection and investigation

Phase 4 compares a saved evaluation with a baseline and produces a local incident when configured metrics deteriorate. It reuses the existing reports and predictions. No network, API key, model call, cloud account, database, or dashboard is required.

## What is implemented

- A reusable `compare_runs` engine under `src/opsguard_incidents/`.
- Configurable metric monitoring, maximum score drops, and absolute-threshold checks.
- Validation of report consistency, dataset/question compatibility, and shared evaluation thresholds.
- Optional prediction attachment, with rescoring to confirm predictions belong to the reports.
- Before-and-after answers, metric scores, expected evidence, retrieved chunks, and citations.
- JSON comparison/incident records and a readable Markdown investigation.
- A PowerShell 5.1-compatible hands-on demo and offline automated tests.

```mermaid
flowchart LR
    B[Baseline evaluation] --> V[Validate compatible reports]
    C[Current evaluation] --> V
    V --> D[Compare scores against incident policy]
    P[Predictions and synthetic corpus] --> E[Attach investigation evidence]
    D --> E
    E --> N[No incident comparison]
    E --> I[Incident JSON and Markdown investigation]
```

## Incident rules

`configs/incidents.json` monitors recall, precision, chunk hit rate, and citation grounding. Exact match is shown as a diagnostic but is not monitored by default, because lexical differences can be valid paraphrases. Add it to `monitored_metrics` to monitor it explicitly.

Two independent triggers are available:

1. **Metric drop:** baseline score minus current score exceeds `max_allowed_drop` for a monitored metric. The default maximum is 0.10, meaning **10 percentage points**, not a 10% relative reduction. Equality is allowed; differences within 1e-12 are treated as equal to avoid floating-point boundary noise.
2. **Threshold breach:** a monitored current metric is below its evaluation report's minimum and `trigger_on_threshold_failure` is enabled. Equality passes. An already-bad run can still trigger a threshold incident even if it has not worsened.

An incident is created if either rule triggers. A metric can trigger both rules. All five metric changes remain visible even when some are not monitored. `delta` is current minus baseline: a negative number is deterioration. A comparison with no incident does not automatically mean the full evaluation passed; the incident policy can exclude a metric or disable threshold checks.

Affected questions are those with lower scores on a metric that triggered a drop, or below-minimum scores on a metric that triggered an aggregate threshold breach. Previously failing questions are not automatically treated as new regressions. An aggregate trigger can therefore identify both newly worse questions and continuing threshold failures.

## Try the hands-on demo

From the repository root in PowerShell:

```powershell
.\scripts\demo_phase4.ps1
$LASTEXITCODE
```

The demo performs four steps:

1. Evaluate healthy fixture predictions to create a fresh baseline.
2. Evaluate broken fixture predictions using the same thresholds.
3. Compare the baseline with itself: expect `no_incident`, no incident file, and comparison exit 0.
4. Compare baseline with broken: expect `incident_detected`, 30 affected questions, and comparison exit 1.

The script checks those outcomes. It prints two `PASS` lines and returns demonstration exit 0 when both comparisons behave correctly. A comparison exit 1 means a detected incident; it is not an input error. The script prints the generated investigation and comparison paths. Use `Get-Content` on the printed `investigation.md` path to inspect the incident, or open that file in your editor.

No reference data or original thresholds are edited. Every demo uses a fresh directory under the ignored `reports/incidents/` folder.

## Compare reports directly

For the existing Phase 1 fixture reports, attach the matching predictions explicitly:

```powershell
.\.venv\Scripts\python -m opsguard_incidents --baseline reports/healthy.json --current reports/broken.json --baseline-predictions data/predictions/healthy.jsonl --current-predictions data/predictions/broken.jsonl
$LASTEXITCODE
```

You can also compare the previously saved full live OpenAI runs without paying for another generation:

```powershell
.\.venv\Scripts\python -m opsguard_incidents --baseline reports/phase2/demo-20261226-201912-8653337c/healthy/report.json --current reports/phase2/demo-20261226-201912-8653337c/broken/report.json
```

If `predictions.jsonl` exists beside a report, the CLI loads it automatically. Explicit `--baseline-predictions` and `--current-predictions` override that discovery. If predictions are absent, report-only comparison still works, but actual answers and retrieved/cited status are marked unavailable/unknown. Expected answers are never substituted for missing generated answers.

Other arguments: `--policy`, `--golden`, `--documents`, and `--output-dir`. The output directory must be fresh. Without it, a timestamp and UUID suffix are used. The optional installed console command is `opsguard-incidents`; reinstall with `python -m pip install -e '.[dev]'` if needed. Module commands work from the installed project's environment.

Exit codes:

| Exit | Meaning |
| --- | --- |
| 0 | No configured incident trigger |
| 1 | Incident detected and reports written |
| 2 | Invalid/missing/incompatible inputs or output write failure |

## Output files

| File | Contents |
| --- | --- |
| `comparison.json` | Run references, policy, all metric changes, affected-question investigations, optional incident record, and source SHA-256 fingerprints |
| `incident.json` | Created only when triggered: incident ID, open status, time, trigger reasons, affected IDs, suggestions, and links to the local investigation files |
| `investigation.md` | Metric changes, trigger details, question-level scores, expected/generated answers, and before/after evidence tables |

Evidence tables show the supplied reference document text for known IDs. Unknown IDs retain their names but have unavailable document/text fields. Missing expected evidence is explicitly shown with `retrieved=false` when predictions are attached. Missing prediction data uses `null`/Unknown instead of falsely asserting that nothing was retrieved.

Suggestions point to corpus/index/filter settings, citation handling, or evidence labels as appropriate. They are deterministic investigation suggestions, **not proven root causes**. The report does not claim that ID membership proves natural-language faithfulness.

## Input validation

This version accepts full Phase 1 or full Phase 2 `EvaluationReport` files. It rejects retrieval-only reports, partial question sets, duplicate question IDs, inconsistent counts, mismatched versions, inconsistent aggregates, incorrect threshold outcomes, incorrect per-question pass flags, and inconsistent failed-ID lists.

Both reports must use the same minimum thresholds. If you want a different evaluation profile, reevaluate both sets of saved predictions with that profile first. Keep those new reports in a separate directory so they are not paired with an original run's manifest.

Attached predictions must reproduce the corresponding question scores using the supplied golden dataset. A wrong prediction file is an input error, not an incident. If a sibling run manifest exists, it must be completed, match the report run ID, and match recorded golden/document byte fingerprints when those hashes are present. Every comparison records the hashes of its input report, corpus, golden, policy, and attached prediction files.

Dataset-version strings alone do not prove that reference text never changed. For runs without manifests, use immutable versioned datasets. Evidence text in an investigation comes from the supplied reference corpus; use original traces when you need the exact model context.

## Actual local verification

Observed comparisons, with unchanged evaluation thresholds:

| Comparison | Result | Affected questions |
| --- | --- | --- |
| Healthy fixture vs itself | No incident, exit 0 | 0 |
| Healthy fixture vs broken fixture | Incident, exit 1 | 30 |
| Saved healthy OpenAI run vs saved broken OpenAI run | Incident, exit 1 | 25 |

The saved live comparison detected these changes without new API calls:

| Monitored metric | Baseline | Current |
| --- | --- | --- |
| Retrieval recall | 88.33% | 16.67% |
| Retrieval precision | 38.33% | 11.67% |
| Chunk hit rate | 90.00% | 16.67% |
| Citation grounding | 85.00% | 16.67% |

Tests also cover improvement/stability, ongoing threshold failures, policy exclusions, decimal drop boundaries, passing evaluations that still regress, unknown citations, absent predictions, malformed inputs, mismatched predictions, manifests, report serialization, and CLI process exit codes. They run under the existing GitHub Actions Pytest step; no new credentials are required.

## Scope and remaining limitations

Incidents are local records, not external alerts. Each triggered comparison receives a new incident ID. There is no deduplication, severity model, automatic incident resolution, durable incident database, notification service, remediation, or deployment. Repeatedly comparing the same runs can create multiple incident records. A later improvement produces a no-incident comparison but does not close an older record.

Small synthetic datasets and strict evidence labels still limit what the scores establish. Alternate valid chunks and correct paraphrases can be penalized. Improve evidence coverage and verify semantics before treating a metric change as proof of an incorrect financial answer. All included financial policies remain fictional software test data.
