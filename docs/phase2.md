# Phase 2: retrieval, hosted answers, and measured regressions

Phase 2 adds a command-line retrieval-augmented question-answering application. Questions search the synthetic document corpus; only the question and retrieved evidence are sent to OpenAI. Actual model answers and citations can then be evaluated by the existing Phase 1 engine. All policies are fictional software test data, not lending guidance.

## Architecture

```mermaid
flowchart LR
    D[Versioned synthetic documents] --> R[Local BM25 retrieval]
    Q[Question] --> R
    C[Retrieval configuration] --> R
    R --> P[Question and evidence prompt]
    P --> O[OpenAI Responses API]
    O --> A[Validated answer and model citations]
    A --> J[Prediction JSONL and detailed traces]
    G[Golden answers and evidence] --> E[Phase 1 evaluation engine]
    J --> E
    E --> F[JSON report and exit status]
```

The retriever and generation interfaces never accept golden answers or supporting IDs. The benchmark runner reads golden questions to form `Question` objects with only `question_id` and `question`. Expected answers are used later by the evaluator. No question-to-answer lookup is used in the application.

## Setup and credentials

From the repository root:

```powershell
.\.venv\Scripts\python -m pip install -e '.[dev]'
```

Expose `OPENAI_API_KEY` through the local process environment, or copy `.env.example` to `.env` and edit it locally. Do not paste a key into chat. `.env` and `.env.*` are ignored by Git; `.env.example` contains no key. `python-dotenv` loads only the chosen `--env-file` (default `.env` in the current directory). Existing environment values take precedence; interpolation is disabled. An empty environment variable must be removed or set explicitly; it intentionally does not get replaced by a file value.

A secret in a personal vault is usable only if the vault exposes it to this local process. Saving a network secret does not necessarily set a Windows or Python environment variable. The app does not retrieve vault contents. Missing credentials cause exit 2 before any API call or benchmark output directory is created. Retrieval commands require no key.

The default configuration uses `gpt-6.1-terra` and OpenAI's Responses API, following the [model documentation](https://developers.openai.com/api/docs/models/gpt-6.1-terra), [Responses API reference](https://developers.openai.com/api/reference/resources/responses/methods/create), and [Structured Outputs guide](https://developers.openai.com/api/docs/guides/structured-outputs). Availability depends on the API account. Model name, HTTPS endpoint, output-token limit, timeout, and reasoning effort are configurable. Requests use `reasoning.effort=none`, a strict JSON schema, `store=false`, and no model tools. No model or API fee is required for offline retrieval/tests. Live generation incurs the provider's API charges.

## Try local retrieval without a key

```powershell
.\.venv\Scripts\python -m opsguard_rag retrieve --question "How old must an applicant be?"
.\scripts\demo_phase2.ps1
```

The first command prints real matching chunks, their text, document IDs, and BM25 scores. The demo runs retrieval benchmarks for both configurations, prints a comparison table, and saves reports to a fresh directory. It does not generate answers or claim model-quality results.

Individual retrieval benchmarks:

```powershell
.\.venv\Scripts\python -m opsguard_rag retrieval-benchmark --config configs/rag_healthy.json
.\.venv\Scripts\python -m opsguard_rag retrieval-benchmark --config configs/rag_broken.json
```

## Ask a question with OpenAI

Once `OPENAI_API_KEY` is available:

```powershell
.\.venv\Scripts\python -m opsguard_rag ask --question "How old must an applicant be?"
```

The JSON output shows the retrieved chunks, generated answer, model-returned citation IDs, abstention flag, prompt version, actual model identifier, latency, and token usage when returned by the provider. The prompt requests a concise, evidence-based answer and abstention when the evidence is insufficient. Model citations are preserved rather than corrected automatically, so the evaluator can catch invalid IDs. Prompt instructions and JSON validation do not prove factual accuracy or resist every prompt injection.

## Generate and evaluate actual predictions

```powershell
.\.venv\Scripts\python -m opsguard_rag benchmark --config configs/rag_healthy.json
.\.venv\Scripts\python -m opsguard_rag benchmark --config configs/rag_broken.json
```

Or run the full comparison demo:

```powershell
.\scripts\demo_phase2.ps1 -WithGeneration
```

Each full benchmark makes one model request per question (30); the full comparison makes 60 requests. There are no automatic retries or silent fallback answers. Timeouts, rate limits, authentication failures, refusals, incomplete outputs, and malformed responses stop the run with exit 2. User cancellation returns exit 130. A completed run returns 0 when aggregate quality thresholds pass, otherwise 1. An intended healthy configuration may still fail when its actual model outputs fall below thresholds.

Use `--output-dir reports/phase2/my-run` to name a run; it must not exist. Default directories have a timestamp and random suffix. This avoids overwriting Phase 1 reports or prior runs. All commands assume the repository root; `--documents`, `--golden`, `--config`, `--eval-config`, and `--env-file` accept explicit paths.

Full-run artifacts:

| File | Contents |
| --- | --- |
| `predictions.jsonl` | Actual answers, retrieved IDs, and model-returned cited IDs in the Phase 1 schema |
| `traces.jsonl` | Question, retrieved text/scores, generation metadata, abstention, and prediction |
| `report.json` | Phase 1 aggregate and per-question scores, thresholds, failed IDs, overall status |
| `manifest.json` | Shared run ID, running/completed/failed status, config, prompt version/hash, input hashes, timestamps, completed question count |

Failed API runs and user-cancelled runs retain partial predictions and traces with a failed manifest and do not produce a completed evaluation report. API key values and provider error bodies are never intentionally logged or saved. The manifest records only the environment-variable name. Reports and traces contain synthetic policy text and model outputs. A local failure while writing the manifest may leave its previous state; treat only completed manifests as complete runs.

Saved predictions can be reevaluated without additional API calls:

```powershell
.\.venv\Scripts\python -m opsguard_eval --predictions reports/phase2/my-run/predictions.jsonl --config configs/rag_quality.json --output reports/phase2/my-run/reevaluation.json
```

## Healthy versus broken configuration

Both configurations use the same corpus, questions, prompt, generation settings, and quality thresholds. Healthy searches the whole corpus. Broken deliberately sets `document_ids` to `["compliance"]`, simulating a wrong document filter: questions about lending eligibility, repayment, interest, and applications can no longer access their policy documents. Neither configuration consults golden evidence to pick retrieval results.

The local retriever uses in-memory BM25 with k1=1.5, b=0.75, basic tokenization, a function-word stop list, positive-score filtering, top-k=3, and chunk-ID tie breaking. Sorted query terms stabilize floating-point accumulation. Empty evidence is supported. There is no stemming, synonym expansion, embedding service, vector database, or persistent index.

Actual retrieval-only measurements across all 30 questions:

| Metric | Healthy | Broken | Shared threshold |
| --- | --- | --- | --- |
| Retrieval recall | 88.33% | 16.67% | 80% |
| Retrieval precision | 38.33% | 11.67% | 30% |
| Chunk hit rate | 90.00% | 16.67% | 85% |
| Retrieval gate | Pass (exit 0) | Fail (exit 1) | All three gates |

See `reports/phase2/retrieval-healthy/report.json` and `reports/phase2/retrieval-broken/report.json`. They explicitly say `report_type: retrieval_only` and `generation_performed: false`. **These are not hosted-model results.** Live answer-generation verification is now complete; see the measured results below.

The lexical baseline misses all expected evidence on q002 (residency), q009 (credit-report recency), and q023 (application-review time), and retrieves partial evidence for some multi-chunk questions. That is a useful real limitation, not a perfect benchmark result.

## Quality profile and interpretation

Phase 1's original fixtures, thresholds, and evaluator remain intact. Phase 2 uses a separate, explicitly named profile in `configs/rag_quality.json` because top-3 retrieval and free-form generated answers behave differently:

- Recall >= 0.80, precision >= 0.30, chunk hit rate >= 0.85.
- Citation grounding >= 0.70 for full generated-answer runs.
- Exact-match threshold = 0.0: exact match is still reported, but it cannot block this retrieval-and-citation gate. Correct paraphrases are likely with a model, and lexical equality is not a semantic judgment.

A full report passing this profile does **not** certify semantic answer quality. The profile intentionally checks retrieval and citation membership. Use stricter thresholds via `--eval-config` when appropriate. No LLM judge, semantic score, or production accuracy claim is included.

## Verified live OpenAI results

The single-question API smoke test returned the correct minimum-age answer with the correct citation. Both full benchmarks then completed with 30 generated answers each using `gpt-6.1-terra`. Their manifests show `completed`; the existing thresholds were unchanged.

| Metric | Healthy | Broken |
| --- | --- | --- |
| Answer exact match (diagnostic) | 30.00% | 10.00% |
| Retrieval recall | 88.33% | 16.67% |
| Retrieval precision | 38.33% | 11.67% |
| Chunk hit rate | 90.00% | 16.67% |
| Citation grounding | 85.00% | 16.67% |
| Full quality gate | Pass (exit 0) | Fail (exit 1) |

The checked-in run is [demo-20261226-201912-8653337c](../reports/phase2/demo-20261226-201912-8653337c/comparison.json), with separate [healthy](../reports/phase2/demo-20261226-201912-8653337c/healthy/report.json) and [broken](../reports/phase2/demo-20261226-201912-8653337c/broken/report.json) reports, predictions, traces, and manifests. These are observed model outputs, not simulated predictions. Later runs may differ.

Review findings:

- Healthy had complete retrieval misses on q002, q009, and q023. The model acknowledged missing evidence on those questions. On q022 it gave the supported review duration and acknowledged that the required-document list was missing from its retrieved context.
- q014's answer correctly added the grace-period length and cited its supporting chunk, but that additional valid citation falls outside the question's narrow expected evidence set and reduces its citation score.
- q016 answered correctly but cited `credit-06`, whose text is identical to expected chunk `rates-01`. Strict chunk-ID matching gives zero citation credit for this alternate valid chunk. This is a known evidence-label limitation, not proof of a false answer.
- Exact match remains a lexical diagnostic and is not part of the Phase 2 blocking gate. Healthy passing certifies the configured retrieval/citation metrics, not comprehensive semantic correctness.

No code or threshold adjustment was needed for the API integration. A check confirmed that the key value does not appear in any live-run artifact. Phase 3 has not started.

## Testing and remaining work

```powershell
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\ruff check .
.\.venv\Scripts\ruff format --check .
```

Final offline verification: **102 tests passed** across Phase 1 and Phase 2. Ruff lint and formatting passed. Provider tests use mocked HTTP responses, never real credentials or network requests. They cover structured requests, evidence isolation, unknown citations, missing keys, HTTP errors, refusals, incomplete and malformed output, empty retrieval, wrong filters, deterministic ranking, partial runs, saved artifacts, and CLI behavior. Mocked generations are test doubles and are never presented as hosted-model measurements.

The live single-question smoke test and both full OpenAI benchmarks have now completed successfully. Healthy passed and broken failed without changing the configured thresholds. Model outputs may vary across runs even with reasoning disabled; artifacts capture the observed outputs and configuration. Model aliases can change; capture the returned model identifier and use a provider-supported snapshot when available. After reviewing those results, improve retrieval on held-out questions before adding CI quality gates in Phase 3. No frontend, cloud infrastructure, database, or deployment was added.
