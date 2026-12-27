"""Test the gate's positive/negative controls without calling any model."""

import json
import subprocess
from pathlib import Path

import pytest

from opsguard_eval.quality_gate import GateCase, build_cases, main, run_case

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def isolate_github_summary(monkeypatch):
    # Tests must not append intentionally failing examples to the real Actions summary.
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)


@pytest.mark.parametrize(
    "expected,actual,report_passed,passed",
    [
        (0, 0, True, True),
        (1, 1, False, True),
        (1, 2, False, False),
        (1, 0, True, False),
        (1, 1, True, False),
        (0, 1, False, False),
    ],
)
def test_expected_exit_and_report_status(
    tmp_path, monkeypatch, expected, actual, report_passed, passed
):
    report = json.loads((ROOT / "reports/healthy.json").read_text())
    report["passed"] = report_passed

    def simulate(command, **kwargs):
        output = Path(command[command.index("--output") + 1])
        output.write_text(json.dumps(report))
        return subprocess.CompletedProcess(command, actual, "", "simulated output")

    monkeypatch.setattr(subprocess, "run", simulate)
    case = GateCase("test", "opsguard_eval", (), expected)
    result = run_case(case, tmp_path)
    assert result.passed is passed
    assert result.actual_exit == actual
    assert result.report_passed is report_passed


@pytest.mark.parametrize("contents", [None, "{}", "not JSON"])
def test_expected_failure_needs_valid_report(tmp_path, monkeypatch, contents):
    def simulate(command, **kwargs):
        if contents is not None:
            Path(command[-1]).write_text(contents)
        return subprocess.CompletedProcess(command, 1, "", "")

    monkeypatch.setattr(subprocess, "run", simulate)
    result = run_case(GateCase("broken", "opsguard_eval", (), 1), tmp_path)
    assert not result.passed
    assert result.actual_exit == 1
    assert result.error


def test_timeout_is_gate_failure(tmp_path, monkeypatch):
    def timeout(command, **kwargs):
        raise subprocess.TimeoutExpired(command, 120)

    monkeypatch.setattr(subprocess, "run", timeout)
    result = run_case(GateCase("test", "opsguard_eval", (), 0), tmp_path)
    assert not result.passed
    assert result.actual_exit is None
    assert result.error == "evaluation timed out"


def test_child_process_does_not_receive_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "unit-test-secret")
    monkeypatch.setenv("OPSGUARD_API_KEY", "another-test-secret")
    observed = []

    def simulate(command, **kwargs):
        observed.append((command, kwargs["env"]))
        return subprocess.CompletedProcess(command, 2, "", "")

    monkeypatch.setattr(subprocess, "run", simulate)
    case = next(c for c in build_cases(Path("a"), Path("b")) if c.retrieval_only)
    run_case(case, tmp_path)
    command, env = observed[0]
    assert "OPENAI_API_KEY" not in env
    assert "OPSGUARD_API_KEY" not in env
    assert command[command.index("--env-file") + 1] == str(tmp_path / "no-env-file")


def test_full_offline_gate_and_github_summary(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    github_summary = tmp_path / "github-summary.md"
    github_summary.write_text("existing summary\n")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(github_summary))
    output = tmp_path / "run"
    assert main(["--output-dir", str(output)]) == 0
    summary = json.loads((output / "summary.json").read_text())
    assert summary["passed"] is True
    assert summary["generation_performed"] is False
    assert len(summary["results"]) == 4
    assert all(row["passed"] for row in summary["results"])
    assert {row["actual_exit"] for row in summary["results"]} == {0, 1}
    assert github_summary.read_text().startswith("existing summary")
    assert "Overall gate: **PASS**" in github_summary.read_text()


@pytest.mark.parametrize("mode", ["strict", "permissive", "invalid"])
def test_gate_rejects_real_bad_outcomes(tmp_path, monkeypatch, mode):
    monkeypatch.chdir(ROOT)
    path = tmp_path / "quality.json"
    if mode != "invalid":
        config = json.loads((ROOT / "configs/default.json").read_text())
        if mode == "strict":
            config["thresholds"]["answer_exact_match"] = 1.0
        else:
            config["thresholds"] = {k: 0.0 for k in config["thresholds"]}
        path.write_text(json.dumps(config))
    output = tmp_path / "run"
    assert main(["--eval-config", str(path), "--output-dir", str(output)]) == 1
    summary = json.loads((output / "summary.json").read_text())
    assert not summary["passed"]
    results = {row["name"]: row for row in summary["results"]}
    if mode == "strict":
        assert results["golden-healthy"]["actual_exit"] == 1
    elif mode == "permissive":
        assert results["golden-broken"]["actual_exit"] == 0
    else:
        assert results["golden-broken"]["actual_exit"] == 2
    assert all(results[f"retrieval-{name}"]["passed"] for name in ["healthy", "broken"])


def test_existing_directory_is_preserved(tmp_path):
    marker = tmp_path / "keep.txt"
    marker.write_text("keep")
    assert main(["--output-dir", str(tmp_path)]) == 2
    assert marker.read_text() == "keep"
    assert not (tmp_path / "summary.json").exists()
