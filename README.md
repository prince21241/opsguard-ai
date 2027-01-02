# OpsGuard AI

**Catch AI quality regressions. Investigate the evidence behind them.**

[![Quality checks](https://github.com/prince21241/opsguard-ai/actions/workflows/quality.yml/badge.svg)](https://github.com/prince21241/opsguard-ai/actions/workflows/quality.yml)

OpsGuard combines a Python evaluation engine, local retrieval, optional hosted generation, offline CI gates, incident comparison, and a read-only dashboard. It makes quality changes measurable and gives an engineer a path from a score drop to the affected question.

![Actual portfolio dashboard with four evaluations and one incident](docs/images/overview.jpg)

The screenshot shows synthetic prediction fixtures and real local BM25 retrieval. It is not a production workload or a hosted-model benchmark.

## Try the portfolio demo

From a fresh checkout in PowerShell:

```powershell
git clone https://github.com/prince21241/opsguard-ai.git
cd opsguard-ai
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -e '.[dev]'
.\scripts\portfolio_demo.ps1
```

Open **http://127.0.0.1:8766**. Keep the terminal running; Ctrl+C stops the server. If the port is occupied, use `-Port 8767`.

The demo creates an isolated snapshot with four measured evaluations, one incident, and a stable comparison. It leaves existing runs and configuration untouched. Installation downloads dependencies; the demonstration itself makes no network or model requests.

On macOS/Linux, activate a Python 3.12 virtual environment, install `'.[dev]'`, and run `python -m opsguard_dashboard.showcase`.

### A two-minute investigation

1. Open **Incidents**, then **Investigate** on the healthy-to-broken comparison.
2. Search for **q001** under **Affected questions**.
3. Compare the correct minimum-age answer with the broken credit-score answer.
4. Expand **eligibility-01**: the expected policy was neither retrieved nor cited.
5. Open **Run comparison** to inspect aggregate score changes.

![Question-level investigation showing the missing age-policy evidence](docs/images/investigation.jpg)

The dashboard only reads saved results. It does not generate answers, create incidents, or change thresholds. Use `scripts/start_dashboard.ps1` on port 8765 to browse your existing workspace rather than the isolated showcase.

## Recorded live experiment

The same 30 questions were evaluated with normal retrieval and a deliberately incorrect compliance-only document filter, using identical OpenAI generation settings.

| Metric | Healthy | Broken |
| --- | --- | --- |
| Retrieval recall | 88.33% | 16.67% |
| Retrieval precision | 38.33% | 11.67% |
| Chunk hit rate | 90.00% | 16.67% |
| Citation grounding | 85.00% | 16.67% |
| Answer exact match, diagnostic | 30.00% | 10.00% |
| Phase 2 retrieval/citation gate | Pass | Fail |

Source: [archived results](reports/phase2/demo-20261226-201912-8653337c/comparison.json), [healthy report](reports/phase2/demo-20261226-201912-8653337c/healthy/report.json), and [broken report](reports/phase2/demo-20261226-201912-8653337c/broken/report.json). Comparing these saved runs flagged **25 affected questions** without additional model calls.

Exact match is not a semantic accuracy measure; it is diagnostic in this profile. These observed model outputs are separate from the synthetic fixture controls used in the credential-free showcase.

## End-to-end architecture

```mermaid
flowchart LR
    Q[Question] --> R[Local BM25 retrieval]
    D[Versioned synthetic documents] --> R
    R --> G[Optional hosted generator]
    G --> P[Predictions and traces]
    F[Offline prediction fixtures] --> P
    P --> E[Deterministic evaluation]
    K[Golden answers and evidence] --> E
    E --> J[JSON reports and CI gates]
    J --> C[Baseline comparison and incident detection]
    C --> U[Read-only local dashboard]
    J --> U
```

Golden answers are used by the evaluator, not supplied to retrieval or generation. The `AnswerGenerator` protocol separates the provider from prediction capture and evaluation. An optional AWS Bedrock adapter now has mocked offline coverage and a conservative cumulative $1 estimated spending guard. See [Bedrock setup and limits](docs/bedrock.md); live verification and deployment remain unfinished.

Read the [portfolio case study and interview walkthrough](docs/portfolio.md) for the problem, design choices, demonstration script, and limitations. See [CONTRIBUTING.md](CONTRIBUTING.md) for development checks.

## Metric contracts

| Metric | Meaning |
| --- | --- |
| Answer exact match | Equality after Unicode, case, and whitespace normalization; punctuation is retained |
| Retrieval recall | Fraction of expected supporting IDs that were retrieved |
| Retrieval precision | Fraction of retrieved IDs belonging to the expected evidence set |
| Chunk hit rate | Whether at least one expected supporting chunk was retrieved |
| Citation grounding | Fraction of cited IDs that were both retrieved and expected |

Scores use sets of chunk IDs and unweighted means across questions. Empty retrieval or citations receive zero for their corresponding metrics. See [metric contracts and edge cases](docs/evaluation.md).

Incident detection monitors retrieval and citation metrics by default. It flags a monitored score that drops beyond its configured allowance or falls below an enabled evaluation minimum. The default allowance is **10 percentage points**. Reports must share their dataset, question set, and evaluation thresholds.

The separate Phase 1 healthy fixture scores 96.67% exact match, 98.33% precision, and 100% on other metrics; the broken fixture scores 0% throughout. These are constructed controls, not model benchmark results.

## Verify locally

```powershell
.\.venv\Scripts\python -m ruff check .
.\.venv\Scripts\python -m ruff format --check .
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python -m opsguard_eval.quality_gate
```

Latest local validation: **176 tests passed, 1 skipped**. The skipped Windows test requires symlink-creation privileges. Tests and offline demonstrations require no API credentials. The GitHub Actions badge reflects the default branch; unpushed portfolio changes are validated locally.

The quality gate succeeds only when healthy cases pass and broken cases return the expected quality failure. Exit 2 means invalid input or a runtime problem and does not count as successful regression detection. CI runs on Ubuntu and Windows and uploads test/evaluation artifacts.

For live generation, expose `OPENAI_API_KEY` locally or use the ignored `.env` file, then follow [Phase 2 setup](docs/phase2.md). Provider calls incur API charges; the offline showcase does not.

## Engineering decisions and limits

| Module | Responsibility |
| --- | --- |
| [opsguard_eval](src/opsguard_eval/) | Validation, scoring, reports, CLI exits, and offline gates |
| [opsguard_rag](src/opsguard_rag/) | Retrieval, OpenAI and optional Bedrock generation, spending guard, traces, and manifests |
| [opsguard_incidents](src/opsguard_incidents/) | Run comparison, configurable triggers, and investigation evidence |
| [opsguard_dashboard](src/opsguard_dashboard/) | Typed report catalog, loopback-only HTTP API, and browser interface |

BM25 keeps retrieval inspectable. Separate schemas make predictions reusable across providers. Fresh directories, atomic report writes, input fingerprints, and failure manifests preserve investigation context. The local UI reads typed reports independently of live model requests.

Exact match cannot establish semantic correctness. ID checks cannot prove full natural-language faithfulness or citation completeness. Labeled evidence can omit alternate valid chunks. The small synthetic dataset does not estimate production performance. There is no semantic judge, continuous production monitoring, automatic remediation, incident resolution/deduplication, notification service, or AWS deployment. Suggestions point to investigation steps, not proven causes.

All financial policies, currency, jurisdictions, and questions are **synthetic test data, not real lending guidance or compliance advice**.

## Detailed guides

- [Portfolio case study and interview walkthrough](docs/portfolio.md)
- [Phase 1: dataset and evaluator](docs/evaluation.md)
- [Phase 2: RAG and recorded live results](docs/phase2.md)
- [Phase 3: CI and failure exercise](docs/phase3.md)
- [Phase 4: incident investigation](docs/phase4.md)
- [Phase 5: dashboard guide](docs/phase5.md)
- [Contributing and validation](CONTRIBUTING.md)

Next: authorize local AWS authentication setup, verify one Bedrock answer, then evaluate against the same dataset within the testing budget. Cloud deployment remains a later decision.
