"""Readable local investigation report with escaped evidence text."""

import html
import re

from .models import ComparisonReport


def cell(value: str | None) -> str:
    text = "Unavailable" if value is None else value
    text = html.escape(text)
    text = re.sub(r"([\\`*_{}\[\]()#+.!|>-])", r"\\\1", text)
    return text.replace("\n", "<br>")


def render_markdown(report: ComparisonReport) -> str:
    incident = report.incident
    title = "Quality incident detected" if incident else "No incident detected"
    lines = [
        f"# {title}",
        "",
        f"Comparison: `{report.comparison_id}`",
        f"Dataset: {cell(report.dataset_version)}",
        "",
        f"Baseline: {cell(report.baseline.configuration_name)} ({cell(report.baseline.run_id)})",
        f"Current: {cell(report.current.configuration_name)} ({cell(report.current.run_id)})",
        "",
        "Scores describe deterministic metrics, not proven semantic correctness or root cause.",
        "Delta is current minus baseline, in percentage points (pp).",
        "",
        "| Metric | Baseline | Current | Delta | Allowed drop | Minimum | Monitored |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, change in report.metric_changes.items():
        lines.append(
            f"| {name} | {change.baseline:.2%} | {change.current:.2%} | "
            f"{change.delta * 100:+.2f} pp | {change.max_allowed_drop * 100:.2f} pp | "
            f"{change.minimum:.2%} | {change.monitored} |"
        )
    if not incident:
        lines.extend(
            [
                "",
                "No monitored drop exceeded its allowance and no enabled monitored "
                "threshold check failed.",
                "",
            ]
        )
        return "\n".join(lines)
    lines.extend(["", f"Incident: `{incident.incident_id}` (open)", "", "## Triggers", ""])
    for trigger in incident.triggers:
        if trigger.reason == "metric_drop":
            detail = f"drop {trigger.observed * 100:.2f} pp, allowed {trigger.limit * 100:.2f} pp"
        else:
            detail = f"score {trigger.observed:.2%}, minimum {trigger.limit:.2%}"
        lines.append(f"- {trigger.metric}: {trigger.reason}; {detail}.")
    lines.extend(["", "## Investigation suggestions", ""])
    lines.extend(f"- {hint}" for hint in incident.investigation_hints)
    lines.extend(
        [
            "",
            "Suggestions identify places to inspect; they do not establish the cause.",
            "Reference text comes from the supplied corpus, not reconstructed model context.",
        ]
    )
    for question in report.affected_questions:
        lines.extend(
            [
                "",
                f"## {cell(question.question_id)}: {cell(question.question)}",
                "",
                f"Category: {cell(question.category)}",
                "",
                f"Expected answer: {cell(question.expected_answer)}",
                "",
                f"Regressed metrics: {', '.join(question.regressed_metrics) or 'None'}",
                "",
                f"Breached metrics: {', '.join(question.breached_metrics) or 'None'}",
                "",
            ]
        )
        lines.extend(["| Metric | Baseline | Current |", "| --- | --- | --- |"])
        for name in report.metric_changes:
            lines.append(
                f"| {name} | {getattr(question.baseline.scores, name):.2%} | "
                f"{getattr(question.current.scores, name):.2%} |"
            )
        for label, snapshot in (("Baseline", question.baseline), ("Current", question.current)):
            lines.extend(
                [
                    "",
                    f"### {label}",
                    "",
                    f"Answer: {cell(snapshot.answer)}",
                    "",
                    f"Prediction available: {snapshot.prediction_available}",
                    "",
                    "| Chunk | Document | Expected | Retrieved | Cited | Reference text |",
                    "| --- | --- | --- | --- | --- | --- |",
                ]
            )
            for evidence in snapshot.evidence:
                retrieved = evidence.retrieved if evidence.retrieved is not None else "Unknown"
                cited = evidence.cited if evidence.cited is not None else "Unknown"
                lines.append(
                    f"| {cell(evidence.chunk_id)} | {cell(evidence.document_id)} | "
                    f"{evidence.expected} | {retrieved} | {cited} | {cell(evidence.text)} |"
                )
    lines.append("")
    return "\n".join(lines)
