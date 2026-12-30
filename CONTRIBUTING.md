# Contributing

Use Python 3.12 and an isolated virtual environment. Install the development dependencies with `python -m pip install -e '.[dev]'`.

Run these checks from the project root before submitting a change:

```text
python -m ruff check .
python -m ruff format --check .
python -m pytest -q
python -m opsguard_eval.quality_gate
```

The tests and offline quality gate require no API credentials. On Windows, the symlink test may skip when the account cannot create symlinks. GitHub Actions also runs the suite on Ubuntu.

For dashboard changes, check `node --check src/opsguard_dashboard/static/app.js` when Node is available and verify navigation, narrow/desktop layouts, comparison compatibility, and the q001 investigation in a browser. Node is a development aid, not a runtime requirement.

Keep changes small and explain their observable behavior and validation. Include a regression test for meaningful scoring, validation, file-access, or incident-rule changes. Do not update expected results or weaken thresholds simply to make a failing test pass.

Golden dataset v1 is immutable. Policy/answer changes belong in a new dataset version with matching documents and predictions. Keep generated reports under their ignored output directories; preserve the small, intentional reference reports and observed live-run artifacts already in the repository.

Never commit `.env` or API keys. Document live-provider calls separately from fixture and offline results. Do not describe a lexical match or citation-ID check as a semantic correctness guarantee.
