"""Stable JSON/text reports and occurrence-aware baseline diffs."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from . import __version__
from .engine import RULE_IDS, evaluate_trace
from .models import Contract, Event, InputError, canonical_trace_text


def build_report(events: list[Event], contract: Contract) -> dict[str, Any]:
    evaluation = evaluate_trace(events, contract)
    canonical = canonical_trace_text(events).encode("utf-8")
    metadata = events[0].to_dict() if events[0].event_type == "metadata" else None
    return {
        "schema_version": "1.0",
        "tool": {"name": "PreemptTrace", "version": __version__},
        "contract": contract.to_dict(),
        "trace": {
            "event_count": len(events),
            "sha256": hashlib.sha256(canonical).hexdigest(),
            "metadata": metadata,
        },
        "passed": evaluation.passed,
        "violations": [violation.to_dict() for violation in evaluation.violations],
        "violation_counts": evaluation.violation_counts,
        "metrics": evaluation.metrics,
    }


def render_json(report: dict[str, Any]) -> str:
    return json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def render_sarif(report: dict[str, Any]) -> str:
    """Render deterministic SARIF 2.1.0 without adding source paths or timestamps."""
    descriptions = {
        "STALE_OBSERVATION": "Executed action depends on an expired observation",
        "ACTION_AFTER_STOP": "Executed action occurs while a stop is active",
        "STOP_ACK_LATE": "Stop acknowledgement exceeds its deadline",
        "STOP_ACK_MISSING": "Stop has no matching acknowledgement",
        "UNCONFIRMED_RISK": "High-risk action lacks prior confirmation",
        "OUTCOME_MISSING": "Required programmatic outcome is missing",
    }
    results = [
        {
            "ruleId": violation["rule_id"],
            "level": "error",
            "message": {"text": violation["message"]},
            "locations": [{"logicalLocations": [{"name": violation["event_id"]}]}],
            "partialFingerprints": {
                "traceSha256": report["trace"]["sha256"],
                "eventId": violation["event_id"],
            },
            "properties": {"t_ms": violation["t_ms"], "evidence": violation["evidence"]},
        }
        for violation in report["violations"]
    ]
    document = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "PreemptTrace",
                        "version": report["tool"]["version"],
                        "rules": [
                            {
                                "id": rule_id,
                                "name": rule_id,
                                "shortDescription": {"text": descriptions[rule_id]},
                                "defaultConfiguration": {"level": "error"},
                            }
                            for rule_id in RULE_IDS
                        ],
                    }
                },
                "results": results,
                "properties": {
                    "passed": report["passed"],
                    "contract": report["contract"],
                    "trace": report["trace"],
                    "metrics": report["metrics"],
                    "violationCounts": report["violation_counts"],
                },
            }
        ],
    }
    return render_json(document)


def _json_value(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def render_text(report: dict[str, Any]) -> str:
    lines = [
        f"PreemptTrace: {'PASS' if report['passed'] else 'FAIL'}",
        f"Contract: {report['contract']['name']} (version {report['contract']['contract_version']})",
        f"Events: {report['trace']['event_count']}",
        f"Violations: {len(report['violations'])}",
        "Metrics:",
    ]
    metadata = report["trace"].get("metadata")
    if metadata:
        lines.insert(2, f"Source: {metadata['source']}")
    for key, value in report["metrics"].items():
        lines.append(f"  {key}: {_json_value(value)}")
    lines.append("Violation counts:")
    for rule_id, count in report["violation_counts"].items():
        lines.append(f"  {rule_id}: {count}")
    if report["violations"]:
        lines.append("Evidence:")
        for violation in report["violations"]:
            lines.append(
                f"  [{violation['rule_id']}] event_id={violation['event_id']} "
                f"t_ms={violation['t_ms']} - {violation['message']}"
            )
            lines.append(f"    evidence={_json_value(violation['evidence'])}")
    return "\n".join(lines) + "\n"


def write_output(text: str, path: str | Path) -> None:
    output = Path(path)
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8", newline="\n")
    except OSError as exc:
        raise InputError(f"Cannot write output {path}: {exc}") from exc


def load_report(path: str | Path) -> dict[str, Any]:
    try:
        with Path(path).open("r", encoding="utf-8-sig") as handle:
            report = json.load(handle)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise InputError(f"Cannot load report {path}: {exc}") from exc
    if not isinstance(report, dict) or report.get("schema_version") != "1.0":
        raise InputError(f"Report {path} must be a PreemptTrace schema_version '1.0' object")
    if not isinstance(report.get("passed"), bool):
        raise InputError(f"Report {path} has no boolean 'passed' field")
    if not isinstance(report.get("metrics"), dict):
        raise InputError(f"Report {path} has no metrics object")
    violations = report.get("violations")
    if not isinstance(violations, list):
        raise InputError(f"Report {path} has no violations array")
    for index, violation in enumerate(violations):
        if not isinstance(violation, dict):
            raise InputError(f"Report {path} violation {index} must be an object")
        for field in ("rule_id", "event_id", "message"):
            if not isinstance(violation.get(field), str) or not violation[field]:
                raise InputError(f"Report {path} violation {index} has invalid {field}")
        if not isinstance(violation.get("t_ms"), int) or isinstance(violation["t_ms"], bool):
            raise InputError(f"Report {path} violation {index} has invalid t_ms")
        if not isinstance(violation.get("evidence"), dict):
            raise InputError(f"Report {path} violation {index} has invalid evidence")
    return report


def _extra_violations(primary: list[dict[str, Any]], other: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Multiset difference: repeated rule/event violations are not collapsed."""
    remaining = Counter((item["rule_id"], item["event_id"]) for item in other)
    extras: list[dict[str, Any]] = []
    for violation in primary:
        key = (violation["rule_id"], violation["event_id"])
        if remaining[key] > 0:
            remaining[key] -= 1
        else:
            extras.append(violation)
    return extras


def diff_reports(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    new = _extra_violations(candidate["violations"], baseline["violations"])
    resolved = _extra_violations(baseline["violations"], candidate["violations"])
    baseline_metrics = baseline["metrics"]
    candidate_metrics = candidate["metrics"]
    keys = list(baseline_metrics)
    keys.extend(sorted(set(candidate_metrics) - set(keys)))
    metric_changes: list[dict[str, Any]] = []
    for key in keys:
        before = baseline_metrics.get(key)
        after = candidate_metrics.get(key)
        if before == after and key in candidate_metrics:
            continue
        change: dict[str, Any] = {"metric": key, "baseline": before, "candidate": after}
        if (
            isinstance(before, (int, float))
            and not isinstance(before, bool)
            and isinstance(after, (int, float))
            and not isinstance(after, bool)
        ):
            change["delta"] = after - before
        metric_changes.append(change)
    return {
        "schema_version": "1.0",
        "tool": {"name": "PreemptTrace", "version": __version__},
        "passed": not new,
        "summary": {
            "baseline_violation_count": len(baseline["violations"]),
            "candidate_violation_count": len(candidate["violations"]),
            "new_violation_count": len(new),
            "resolved_violation_count": len(resolved),
        },
        "new_violations": new,
        "resolved_violations": resolved,
        "metric_changes": metric_changes,
    }


def render_diff_text(diff: dict[str, Any]) -> str:
    summary = diff["summary"]
    lines = [
        f"PreemptTrace baseline diff: {'PASS' if diff['passed'] else 'FAIL'}",
        f"Baseline violations: {summary['baseline_violation_count']}",
        f"Candidate violations: {summary['candidate_violation_count']}",
        f"New violations: {summary['new_violation_count']}",
        f"Resolved violations: {summary['resolved_violation_count']}",
    ]
    for title, key in (("New evidence:", "new_violations"), ("Resolved evidence:", "resolved_violations")):
        lines.append(title)
        violations = diff[key]
        if not violations:
            lines.append("  none")
        for violation in violations:
            lines.append(
                f"  [{violation['rule_id']}] event_id={violation['event_id']} "
                f"t_ms={violation['t_ms']} evidence={_json_value(violation['evidence'])}"
            )
    lines.append("Metric changes:")
    if not diff["metric_changes"]:
        lines.append("  none")
    for change in diff["metric_changes"]:
        suffix = f" delta={_json_value(change['delta'])}" if "delta" in change else ""
        lines.append(
            f"  {change['metric']}: {_json_value(change['baseline'])} -> "
            f"{_json_value(change['candidate'])}{suffix}"
        )
    return "\n".join(lines) + "\n"
