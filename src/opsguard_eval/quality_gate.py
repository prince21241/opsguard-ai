"""Offline CI gate: healthy evaluations pass and broken evaluations fail cleanly."""

import argparse
import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from opsguard_rag.retrieval_evaluation import RetrievalReport

from .models import EvaluationReport


@dataclass(frozen=True)
class GateCase:
    name: str
    module: str
    arguments: tuple[str, ...]
    expected_exit: int
    retrieval_only: bool = False


@dataclass
class CaseResult:
    name: str
    expected_exit: int
    actual_exit: int | None
    report_passed: bool | None
    passed: bool
    report: str
    error: str | None = None


def build_cases(eval_config: Path, rag_eval_config: Path) -> list[GateCase]:
    cases = []
    for scenario, expected in (("healthy", 0), ("broken", 1)):
        cases.append(
            GateCase(
                name=f"golden-{scenario}",
                module="opsguard_eval",
                arguments=("--fixture", scenario, "--config", str(eval_config)),
                expected_exit=expected,
            )
        )
        cases.append(
            GateCase(
                name=f"retrieval-{scenario}",
                module="opsguard_rag",
                arguments=(
                    "retrieval-benchmark",
                    "--config",
                    f"configs/rag_{scenario}.json",
                    "--eval-config",
                    str(rag_eval_config),
                ),
                expected_exit=expected,
                retrieval_only=True,
            )
        )
    return cases


def run_case(case: GateCase, output_dir: Path) -> CaseResult:
    if case.retrieval_only:
        report_path = output_dir / case.name / "report.json"
        output_args = [
            "--output-dir",
            str(report_path.parent),
            "--env-file",
            str(output_dir / "no-env-file"),
        ]
    else:
        report_path = output_dir / f"{case.name}.json"
        output_args = ["--output", str(report_path)]
    command = [sys.executable, "-m", case.module, *case.arguments, *output_args]
    # These evaluations have no use for credentials, including on developer machines.
    environment = os.environ.copy()
    for key in ("OPENAI_API_KEY", "OPSGUARD_API_KEY"):
        environment.pop(key, None)
    result = CaseResult(case.name, case.expected_exit, None, None, False, str(report_path))
    try:
        process = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=environment,
            timeout=120,
            check=False,
        )
        result.actual_exit = process.returncode
        (output_dir / f"{case.name}.log").write_text(
            process.stdout + process.stderr, encoding="utf-8"
        )
        schema = RetrievalReport if case.retrieval_only else EvaluationReport
        report = schema.model_validate_json(report_path.read_text(encoding="utf-8"))
        result.report_passed = report.passed
        if process.returncode != case.expected_exit:
            result.error = f"expected exit {case.expected_exit}, received {process.returncode}"
        elif report.passed != (case.expected_exit == 0):
            result.error = "report status does not match the expected quality outcome"
        else:
            result.passed = True
    except subprocess.TimeoutExpired:
        result.error = "evaluation timed out"
    except (OSError, ValueError):
        result.error = "evaluation did not produce a valid report; inspect the case log"
    return result


def render_summary(results: list[CaseResult]) -> str:
    lines = [
        "# OpsGuard offline quality gate",
        "",
        "Broken evaluations must return exit 1 and a failed quality report. "
        "Input errors (exit 2) do not count as detected regressions.",
        "",
        "| Check | Expected exit | Actual exit | Report passed | Gate check |",
        "| --- | --- | --- | --- | --- |",
    ]
    for result in results:
        lines.append(
            f"| {result.name} | {result.expected_exit} | {result.actual_exit} | "
            f"{result.report_passed} | {'PASS' if result.passed else 'FAIL'} |"
        )
    for result in results:
        if result.error:
            lines.append(f"\n- {result.name}: {result.error}")
    passed = all(r.passed for r in results)
    lines.extend(["", f"Overall gate: **{'PASS' if passed else 'FAIL'}**", ""])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--eval-config", type=Path, default=Path("configs/default.json"))
    parser.add_argument("--rag-eval-config", type=Path, default=Path("configs/rag_quality.json"))
    args = parser.parse_args(argv)
    name = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    output = args.output_dir or Path("reports/quality-gates") / name
    try:
        output.mkdir(parents=True, exist_ok=False)
        results = []
        for case in build_cases(args.eval_config, args.rag_eval_config):
            result = run_case(case, output)
            results.append(result)
            print(
                f"{'PASS' if result.passed else 'FAIL'} {result.name}: "
                f"expected exit {result.expected_exit}, got {result.actual_exit}"
            )
        passed = all(r.passed for r in results)
        summary = render_summary(results)
        (output / "summary.json").write_text(
            json.dumps(
                {
                    "passed": passed,
                    "generation_performed": False,
                    "results": [asdict(r) for r in results],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        (output / "summary.md").write_text(summary, encoding="utf-8")
        if destination := os.environ.get("GITHUB_STEP_SUMMARY"):
            with Path(destination).open("a", encoding="utf-8") as handle:
                handle.write(summary)
        print(f"Overall quality gate: {'PASS' if passed else 'FAIL'}")
        print(f"Reports: {output}")
        return 0 if passed else 1
    except OSError:
        print(
            "Quality gate could not write its reports; use a fresh, writable output directory.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
