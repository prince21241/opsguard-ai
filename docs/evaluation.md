# Evaluation contracts

All included financial material is synthetic test data, not real lending guidance.

## JSONL inputs

Each nonblank line is a JSON object. Blank lines are skipped; empty files are rejected. Schema validation forbids unknown fields and coerced types. Text identifiers are stripped and must be nonempty.

Golden records require `question_id`, `question`, `expected_answer`, `source_document_id`, `expected_chunk_ids`, `category`, and `dataset_version`. Expected evidence must be nonempty with unique IDs. A run must contain exactly one dataset version and unique question IDs. Document records require `document_id`, `title`, `synthetic: true`, and nonempty `chunks` with `chunk_id` and `text`. Document and chunk IDs must be unique; supporting chunks must belong to the declared document. These checks establish reference integrity, not textual entailment. The checked-in corpus additionally has a test that each answer is the concatenation of its supporting chunks.

Predictions require `question_id`, `answer` (an empty string is allowed), `retrieved_chunk_ids`, and `cited_chunk_ids`. Both ID lists are required; use `[]` for missing retrieval or citations. Missing, null, or malformed lists are input errors. Nonempty unknown IDs are valid predictions and receive no relevance credit. Duplicate retrieval/citation IDs collapse to sets. Every golden question must have exactly one prediction; extra questions are errors.

## Configuration and reports

Configuration requires a name and all five metric thresholds, each a finite number in [0, 1]. The CLI adds the fixture name or custom prediction filename stem to the configuration name. The same thresholds are applied to both included fixtures. Gates are derived from actual scores and use inclusive comparison.

Reports contain a UUID run ID, dataset version, configuration name, timezone-aware UTC timestamp, total question count, aggregate scores, per-question scores and local pass flags, failed question IDs, per-metric minimum/actual/pass values, and overall pass. Only aggregate gates determine the process quality exit status. Reports are UTF-8 JSON; output parent directories are created automatically. Writes use a temporary file in the output directory and atomic replacement; failure leaves an existing report intact. The CLI rejects outputs that resolve to an input or share its filesystem identity. Custom predictions default to `reports/<prediction-file-stem>.json`; explicit fixture and prediction arguments are mutually exclusive. Report timestamps and IDs vary; fixture metric values do not.

## Reuse and extension

Use `load_jsonl(path, GoldenExample)`, `load_jsonl(path, Document)`, and `validate_golden(golden, documents)` for corpus validation. Load predictions and configuration, then call `evaluate(golden, predictions, config)` and optionally `write_report(path, report)`. All paths are `pathlib.Path` objects. No CLI or logging setup is needed for library use.

`AnswerJudge.judge(question, prediction, evidence)` is a structural protocol returning a `JudgeResult` with a numeric score and rationale. An eventual implementation must define its own prompt/version management, uncertainty handling, and validation. It is independent of the deterministic Phase 1 gate; no provider or API dependency is present.

## Interpretation

See the README for formulas, empty-set conventions, measured fixture results, and limitations. Exact-match normalization uses NFKC, case folding, and whitespace collapse. Punctuation is retained because removing it can conflate decimals, signs, and numeric ranges. `score_question` rejects mismatched question IDs. All question scores carry equal weight, including multi-chunk questions. A grounding score of 1 does not establish completeness, semantic faithfulness, or absence of unsupported claims. Chunk-hit rate can be 1 despite incomplete evidence. Synthetic fixed-policy results should never be presented as financial advice or production accuracy estimates.
