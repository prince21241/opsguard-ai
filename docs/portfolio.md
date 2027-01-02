# OpsGuard AI: portfolio case study

## Problem

An AI application can return a response successfully while giving an inaccurate or poorly grounded answer. OpsGuard makes answer/evidence behavior measurable and gives an engineer a path from a score change to an affected question.

This is a local portfolio prototype using a 30-question synthetic financial-policy dataset. It includes actual retrieval, optional OpenAI generation, deterministic evaluation, CI controls, incident comparison, and a read-only dashboard. The offline showcase uses labeled prediction fixtures and real BM25 retrieval; archived live OpenAI outputs are documented separately.

The project was built with AI-assisted development, automated testing, manual failure exercises, and browser verification. Explain the implementation and tradeoffs in your own words. Synthetic results are not evidence of business impact.

## Three-minute demonstration

**0:00–0:30: introduce the problem.**

“OpsGuard checks whether an AI answer has the expected evidence behind it. I can reproduce a quality failure locally without needing a paid API key.”

Run `scripts/portfolio_demo.ps1` and open localhost:8766. Point out the synthetic-demo label, four evaluations, and one saved incident.

**0:30–1:30: follow an incident.**

Open Incidents and investigate q001. The expected answer is a minimum age of 21. The baseline gives that answer and cites eligibility-01. The broken fixture gives a credit-score answer and has not retrieved the age policy. Expand the evidence to show the missing chunk.

**1:30–2:15: explain the controls.**

Show Run comparison. Explain recall versus precision and the difference between a threshold breach and a baseline change. Run `python -m opsguard_eval.quality_gate`: broken controls must fail quality evaluation. An input error is not accepted as a successful detection.

**2:15–3:00: explain limitations and extension.**

“Exact match is lexical, and citation membership cannot prove every sentence is faithful. This is a small synthetic experiment. Bedrock implements the same generator interface with mocked offline coverage; its live comparison is still pending.”

## Observed live experiment

The saved OpenAI experiment evaluated the same 30 questions with normal retrieval and a compliance-only document filter. Recall dropped from 88.33% to 16.67%; citation grounding dropped from 85% to 16.67%. Those are strict evidence-ID metrics, not semantic correctness rates. The comparator identified 25 affected questions. Inspecting those saved results requires no new API calls.

Exact per-question outputs and reports are linked from the README and [Phase 2 guide](phase2.md). This demonstrates detection of a deliberate retrieval misconfiguration; it is not a production benchmark or an A/B-test business outcome.

## Design choices

- **Versioned reference data:** stable IDs make changes reviewable. New policy content should not silently replace the reference answers of an older dataset.
- **Inspectable retrieval:** BM25 is reproducible and exposes concrete limitations with morphology and synonyms.
- **Structured provider contract:** question/evidence input and answer/citation output are separate from golden labels. Another provider can produce predictions for the same evaluator.
- **Separate comparison policy:** a run may still pass its evaluation while a metric drops materially from baseline. The comparator detects that case.
- **Saved investigation artifacts:** predictions, scores, hashes, and manifests can be reviewed without rerunning a model. Missing values remain unknown.
- **Read-only presentation:** the browser displays observed results without triggering model requests or needing client-side credentials.

## Questions to practise

1. Why can recall be high while precision is low?
2. What happens when a prediction is missing a question ID?
3. Why is input-error exit 2 different from quality-failure exit 1?
4. Why can a correct answer receive exact match 0 or citation grounding 0?
5. How does the comparator detect a drop when both evaluations pass?
6. What happens when predictions or reference text are unavailable?
7. Which interface would a Bedrock generator implement?

Useful code entry points: `RagPipeline.answer`, `score_question`, `compare_runs`, `validate_run`, and `ReportCatalog.detail`.

## Resume wording

“Built a Python RAG quality-evaluation and incident-investigation prototype with versioned synthetic data, configurable regression gates, GitHub Actions, and a local dashboard; validated deliberate retrieval failures through saved predictions and question-level evidence.”

Do not add production-user counts, cost savings, accuracy gains, or employer impact that this experiment did not measure.

## Release and next step

The portfolio release is 0.2.0. The credential-free showcase is the reviewer entry point. An optional Bedrock generator and conservative $1 estimated spending guard now have mocked offline coverage. Next: explicitly authorize local AWS setup and a live comparison. See [Bedrock setup and limits](bedrock.md). This work creates no AWS resources or permissions.
