# Phase 1 review

Reviewed the implementation against the original Phase 1 requirements before starting Phase 2.

## Findings fixed

- High: the CLI permitted report output to overwrite the golden dataset, document corpus, predictions, or configuration. Output alias checks now reject identical resolved paths and hard links before loading or writing.
- Medium: exact-match normalization removed financial punctuation, making distinct expressions such as `8.5 percent` and `8 5 percent`, or negative and positive amounts, compare equal. Normalization now retains punctuation while normalizing Unicode, case, and whitespace. This is deliberately conservative and can reject equivalent punctuation variants.
- Medium: custom predictions used the default healthy report path. Their default output now derives from the prediction filename stem. Explicit fixture selection and custom predictions are mutually exclusive to prevent ambiguous runs.
- Medium: report writes could truncate an existing report on failure. Reports now serialize first, write to a temporary sibling file, flush, and atomically replace the destination. Temporary files are cleaned on failure.
- Low: direct calls to the public single-question scorer could compare different question IDs. They now raise a clear validation error.

## Verification and requirement audit

The 30 golden examples cover all six requested categories. Answers are supported by their referenced synthetic documents, with two multi-chunk questions. All five deterministic metrics, shared configurable thresholds, aggregate and per-question reports, local failure IDs, UTC timestamps, unique run IDs, and CLI quality exit codes are present. The judge protocol introduces no external dependency. Financial-data disclaimers and metric limitations are documented. No Phase 2 services or cloud dependencies were added.

The expanded offline suite exercises malformed schemas and files, evidence integrity, mixed versions, ID alignment, metric edge cases, financial punctuation, report failures and serialization, output/input collisions including hard links, custom outputs, argument ambiguity, and real subprocess exit codes 0, 1, and 2. Final results: 60 tests passed; Ruff lint and formatting passed. Both fixture evaluations were rerun with the shared configuration: healthy passed (exact match 29/30, precision 29.5/30, all other metrics 1); broken failed (all metrics 0).

## Remaining limitations

These are small synthetic fixtures, not production benchmarks. Exact match does not establish semantic correctness. Citation IDs cannot prove natural-language faithfulness or evidence completeness. Corpus validation checks references; textual support for the checked-in dataset is covered by tests and review. Dependency ranges allow newer compatible releases rather than providing a locked environment. Defaults assume execution from the repository root. Reusing an output filename intentionally replaces its previous report; choose distinct `--output` paths to retain run history.

No missing Phase 1 requirement was found after these fixes. Phase 2 has not been started.
