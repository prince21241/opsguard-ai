# Phase 3: automatic quality checks

Phase 3 adds a GitHub Actions workflow and a local offline quality gate. Once these changes are committed and pushed, GitHub can run the checks automatically for pushes and pull requests. The workflow can also be started manually from the Actions tab after it is on the default branch.

## What the workflow does

[quality.yml](../.github/workflows/quality.yml) runs on Ubuntu and Windows with Python 3.12. Each job installs the project, runs Ruff lint and formatting checks, runs Pytest, and executes the four offline evaluation controls. Jobs use read-only repository permissions, a 15-minute timeout, independent matrix results, and pinned action commit references. The action references were verified against their official repositories.

| Evaluation | Required exit code | Required report status | Why |
| --- | --- | --- | --- |
| Phase 1 healthy fixture | 0 | passed=true | Good reference predictions still meet thresholds |
| Phase 1 broken fixture | 1 | passed=false | Wrong predictions are detected |
| Phase 2 healthy retrieval | 0 | passed=true | Search over the full corpus meets retrieval thresholds |
| Phase 2 broken retrieval | 1 | passed=false | The incorrect compliance-only filter is detected |

**A deliberately broken evaluation failing is a successful gate check.** It confirms the detector works. The workflow itself fails if a healthy case fails, a broken case unexpectedly passes, an evaluation returns an input/runtime error, or a report is absent/invalid. A generic nonzero exit code is not accepted as proof of detected regression: exit 2 is an error, not an expected quality failure.

The workflow does not use `continue-on-error` to hide failures. Formatting, tests, and evaluations can still run after an earlier check fails (when installation succeeded), while the job keeps the failed result. Reports are uploaded on both successful and failed jobs where available.

## No OpenAI calls in normal CI

Normal CI evaluates the checked-in Phase 1 predictions and performs real local retrieval for Phase 2. It never requests generated answers. It needs no API keys and makes no OpenAI calls. Installing dependencies, checking out code, and uploading artifacts still require network access on GitHub; evaluation itself is offline.

The local gate removes OpenAI key environment variables from child processes and points retrieval commands at a nonexistent environment file in the fresh output directory. Your project `.env` is not loaded by those commands. The workflow uploads only `reports/ci/`, never `.env`, your workspace, or historical live-run folders. Live model benchmarks remain available separately through `scripts/demo_phase2.ps1 -WithGeneration` and are not part of this workflow.

## Run the same gate locally

From the repository root in PowerShell:

```powershell
.\.venv\Scripts\python -m opsguard_eval.quality_gate
$LASTEXITCODE
```

Expected output:

```text
PASS golden-healthy: expected exit 0, got 0
PASS retrieval-healthy: expected exit 0, got 0
PASS golden-broken: expected exit 1, got 1
PASS retrieval-broken: expected exit 1, got 1
Overall quality gate: PASS
```

The gate exits 0 when all four expectations hold, 1 for an unexpected evaluation outcome, and 2 if its own output directory cannot be created/written. The default output directory is a fresh timestamped folder under `reports/quality-gates/`. Use `--output-dir` for an explicit fresh directory; existing directories are rejected. Reports, per-case logs, `summary.json`, and `summary.md` are saved there. Generated CI and local gate directories are ignored by Git.

Run all the local checks, matching the main workflow steps:

```powershell
.\.venv\Scripts\python -m ruff check .
.\.venv\Scripts\python -m ruff format --check .
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python -m opsguard_eval.quality_gate
```

## Hands-on exercise: make the gate fail safely

First run the normal gate and check that its exit code is 0. Next, create a separate, stricter configuration in the ignored reports directory. Keep the checked-in defaults unchanged.

```powershell
.\.venv\Scripts\python -c "import json; from pathlib import Path; p=Path('reports/quality-gates'); p.mkdir(parents=True,exist_ok=True); c=json.loads(Path('configs/default.json').read_text()); c['name']='exercise-strict'; c['thresholds']['answer_exact_match']=1.0; (p/'exercise-strict.json').write_text(json.dumps(c),encoding='utf-8')"

.\.venv\Scripts\python -m opsguard_eval.quality_gate --eval-config reports/quality-gates/exercise-strict.json
$LASTEXITCODE
```

Expected result: `golden-healthy` fails its gate check and the overall exit code is 1. The healthy fixture has 29 exact matches out of 30, so it cannot meet the exercise's 100% exact-match threshold. The other three controls should still behave as expected. This demonstrates failure propagation; it is not an answer-quality improvement or a change to the production profile.

Finally rerun the normal command without `--eval-config`. It should pass again because none of the original data or thresholds was edited.

## See it on GitHub

The local workflow file is not active on GitHub until committed and pushed. The current local GitHub CLI session is not authenticated, and no remote workflow run was started during implementation.

After pushing the changes:

1. Open the repository's **Actions** tab and choose **OpsGuard quality checks**.
2. Open the run for your commit. Both Ubuntu and Windows jobs should appear.
3. Inspect the lint, tests, and evaluation steps. Read the gate table in the job summary.
4. Download the `opsguard-quality-<os>-<run-id>-<attempt>` artifact. It includes JUnit test results and evaluation reports/logs. Retention is set to 14 days, subject to repository limits.

Workflow checks do not automatically prevent merging. To require green checks before merging, configure a branch ruleset or branch protection and select the two quality jobs after they have appeared in a successful workflow run. Repository administrators control that setting; it was not changed here.

## Verification and limits

Local validation covered the passing gate, a stricter healthy threshold failing, a permissive broken threshold unexpectedly passing, missing configuration errors, invalid/missing reports, exit/report disagreement, timeouts, credential stripping, report preservation, and GitHub summary generation. Actionlint also validated the workflow. Local Windows verification is complete; Ubuntu execution and remote artifact upload must still be observed on the first GitHub-hosted run.

These checks detect regressions against a small synthetic dataset. They do not prove semantic correctness, enforce repository branch protections, deploy anything, or replace reviewing model-backed benchmark results. Phase 1 and Phase 2 limitations still apply.

Official references: [workflow triggers](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow), [checkout](https://github.com/actions/checkout), [setup-python](https://github.com/actions/setup-python), and [artifact upload](https://github.com/actions/upload-artifact).
