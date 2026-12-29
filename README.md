# OpsGuard AI

OpsGuard AI is a production-style AI observability and incident-response project focused on silent quality regressions: an application can remain available while returning inaccurate or poorly grounded answers.

Phase 1 provides an offline, reusable Python evaluation engine, a versioned golden dataset, deterministic prediction fixtures, configurable quality gates, and JSON reports. It requires no credentials, paid APIs, or network access at evaluation or test time.

**Phase 2:** Local document retrieval and OpenAI answer generation are now implemented. See the [Phase 2 guide](docs/phase2.md) for setup, the local demo, benchmarks, and verified live OpenAI results.

**Phase 3:** GitHub Actions now runs offline tests, lint, and healthy/broken quality controls. See the [Phase 3 guide](docs/phase3.md) for the local gate and a safe failure exercise. The workflow has been verified on GitHub-hosted Ubuntu and Windows jobs.

**Phase 4:** Local incident detection now compares evaluation runs, flags configured regressions, and produces question-level investigations. See the [Phase 4 guide](docs/phase4.md) and run `scripts/demo_phase4.ps1` for the offline exercise.

**All financial policies, Q&A examples, currency, and jurisdictions in this repository are synthetic. They are software test data, not real lending guidance or compliance advice.**

## Architecture

```text
Versioned documents + golden JSONL --> Pydantic + corpus integrity validation
Prediction JSONL -------------------> question ID alignment
                                      |
                                      v
                               deterministic scoring
                                      |
Config JSON thresholds -------------> macro aggregation + quality gates
                                      |
                                      v
                              JSON report + CLI exit code
```

- `src/opsguard_eval/models.py`: strict schemas for documents, questions, predictions, configuration, and reports.
- `src/opsguard_eval/io.py`: line-aware JSONL loading, evidence integrity checks, and report serialization.
- `src/opsguard_eval/engine.py`: pure scoring functions, aggregation, gates, and a future `AnswerJudge` protocol.
- `src/opsguard_eval/cli.py`: argument parsing, JSON event logging to stderr, and process exit codes.
- `data/documents/v1/documents.jsonl`: six synthetic policy documents with stable chunk IDs.
- `data/golden/v1/questions.jsonl`: 30 questions, five per category; two require multiple chunks.
- `data/predictions/`: healthy and deliberately broken predictions for the same question IDs.
- `configs/default.json`: shared metric thresholds.
- `reports/`: actual sample evaluation reports, including per-question results.
- `tests/test_evaluation.py`: offline validation, scoring, reporting, and CLI tests.
- `docs/evaluation.md`: input and metric contracts, edge cases, and limitations.

## Setup

Python 3.12 is required. From the repository root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e '.[dev]'
```

Installation downloads dependencies; subsequent evaluation and tests are offline. The Phase 1 evaluator uses Pydantic; the Phase 2 CLI additionally uses python-dotenv for local credential loading. Pytest and Ruff are development extras. You can activate the environment to use the `opsguard-eval` console command directly.

## Run evaluations

```powershell
.\.venv\Scripts\python -m opsguard_eval --fixture healthy
.\.venv\Scripts\python -m opsguard_eval --fixture broken
```

The first writes `reports/healthy.json` and exits 0. The second writes `reports/broken.json` and intentionally exits 1. Custom predictions default to `reports/<prediction-file-stem>.json`. Explicit `--fixture` and `--predictions` are mutually exclusive. Output paths that alias an input are rejected. Reports are written atomically, preserving an existing report if replacement fails. Repeated runs overwrite their output paths; use `--output reports/my-run.json` to retain a separate report. Each run has a fresh UUID and UTC timestamp; metric scores are deterministic.

Custom inputs:

```powershell
.\.venv\Scripts\python -m opsguard_eval --golden data/golden/v1/questions.jsonl --documents data/documents/v1/documents.jsonl --predictions data/predictions/healthy.jsonl --config configs/default.json --output reports/custom.json
```

Exit codes: **0** aggregate thresholds pass, **1** quality regression, **2** invalid inputs or file errors. Invalid-input messages identify the file and line where applicable. Each prediction must have exactly one matching golden question ID; missing, duplicate, and extra IDs are rejected rather than silently excluded. Custom input paths are relative to the current directory; the defaults assume the repository root.

## Metrics and results

Let E be expected supporting IDs, R retrieved IDs, and C cited IDs. ID lists are scored as sets, so duplicates never boost scores. All metrics range from 0 to 1; aggregate scores are unweighted means over questions.

| Metric | Per-question definition | Threshold | Healthy actual | Broken actual |
| --- | --- | --- | --- | --- |
| Answer exact match | Equality after NFKC, case folding, and whitespace normalization (punctuation retained) | 0.90 | 0.966667 | 0.000000 |
| Retrieval recall | size(R intersect E) / size(E) | 0.90 | 1.000000 | 0.000000 |
| Retrieval precision | size(R intersect E) / size(R) | 0.90 | 0.983333 | 0.000000 |
| Chunk hit rate | 1 if R intersects E, otherwise 0 | 0.95 | 1.000000 | 0.000000 |
| Citation grounding | size(C intersect R intersect E) / size(C) | 0.90 | 1.000000 | 0.000000 |

These are measured fixture results, not model benchmarks. Healthy includes one paraphrase that fails exact match and one irrelevant retrieved chunk. Broken simulates a retrieval mapping shifted by five questions with empty retrieval every third question, returning answers from the wrong policies. These Phase 1 fixtures are simulated; Phase 2 adds actual retrieval and generation separately.

Threshold comparison is inclusive (`score >= minimum`). Overall pass requires every aggregate threshold to pass. `failed_question_ids` independently identifies questions that fail any of those thresholds locally; therefore a passing aggregate report can contain failed questions. Healthy identifies `q001` and `q002`; broken identifies all 30 questions.

Empty retrieval yields zero recall, precision, and hit rate. Empty citations score zero grounding. Unknown citations and expected chunks that were cited but never retrieved earn no grounding credit. Expected evidence must be nonempty and belong to the question's declared source document.

## Verification

```powershell
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\ruff check .
.\.venv\Scripts\ruff format --check .
```

The current implementation was verified locally on Python 3.12.10: **149 tests passed**, Ruff lint passed, and formatting passed. Tests cover dataset support, schema errors, duplicate/missing/extra IDs, metric edge cases, configurable inclusive thresholds, JSON reports, and CLI exit codes. No AWS credentials or API keys are used.

## Limitations and next phase

Exact match is lexical, not a semantic correctness measure. Correct paraphrases and punctuation variants may fail. Normalization retains punctuation to avoid conflating financial amounts, signs, or ranges. Citation grounding verifies ID membership only: it cannot prove that answer claims follow from cited text or detect contradictions. It also does not penalize incomplete citations if all provided citations are valid. Golden evidence may omit other valid support; ranking, latency, cost, and production drift are not measured. Synthetic fixtures are small and intentionally separable, so their results do not estimate production performance.

The engine exposes an optional `AnswerJudge` protocol for future question, prediction, and evidence evaluation. Phase 1 does not implement or call a model judge. Direct library users should call `validate_golden` before `evaluate` when corpus integrity checking is required; `evaluate` independently checks question IDs and dataset versions.

Phase 2 now implements a retrieval-backed command-line application with OpenAI generation, prediction capture, traces, and benchmark integration. See [docs/phase2.md](docs/phase2.md) for actual retrieval and verified live-model results. Phase 1 remains the offline regression baseline. Phase 3 adds an offline GitHub Actions quality gate; see [docs/phase3.md](docs/phase3.md). Phase 4 adds local incident detection and investigation; see [docs/phase4.md](docs/phase4.md). Frontend, cloud infrastructure, and deployment remain outside the implemented scope.
