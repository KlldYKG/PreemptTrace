"""Deterministic counterfactual timing-grid sweep for one recorded stop."""

from __future__ import annotations

import hashlib
from collections import Counter
from typing import Any

from . import __version__
from .engine import Evaluation, evaluate_trace
from .models import Contract, Event, InputError, canonical_trace_text
from .replay import shift_stop
from .report import render_json

MAX_PROBE_SAMPLES = 1001


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _violation_refs(evaluation: Evaluation) -> list[dict[str, Any]]:
    return [
        {"rule_id": violation.rule_id, "event_id": violation.event_id, "t_ms": violation.t_ms}
        for violation in evaluation.violations
    ]


def _extra_refs(primary: list[dict[str, Any]], other: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Occurrence-aware multiset difference over (rule_id, event_id)."""
    remaining = Counter((item["rule_id"], item["event_id"]) for item in other)
    extras: list[dict[str, Any]] = []
    for item in primary:
        key = (item["rule_id"], item["event_id"])
        if remaining[key] > 0:
            remaining[key] -= 1
        else:
            extras.append(item)
    return extras


def probe_stop(
    events: list[Event],
    contract: Contract,
    event_id: str,
    min_delta_ms: int,
    max_delta_ms: int,
    step_ms: int,
) -> dict[str, Any]:
    """Evaluate every timing shift on a bounded grid around one stop event."""
    for name, value in (
        ("min_delta_ms", min_delta_ms),
        ("max_delta_ms", max_delta_ms),
        ("step_ms", step_ms),
    ):
        if not _is_int(value):
            raise InputError(f"{name} must be an integer")
    if step_ms <= 0:
        raise InputError("step_ms must be a positive integer")
    if min_delta_ms > max_delta_ms:
        raise InputError("min_delta_ms must not exceed max_delta_ms")

    matches = [event for event in events if event.event_id == event_id]
    if not matches:
        raise InputError(f"No event has event_id {event_id!r}")
    target = matches[0]
    if target.event_type != "interrupt" or target.data.get("kind") != "stop":
        raise InputError(f"Event {event_id!r} is not a stop interrupt")
    if target.t_ms + min_delta_ms < 0:
        raise InputError(
            f"Probe range would produce negative t_ms {target.t_ms + min_delta_ms}; "
            "raise min_delta_ms"
        )

    sample_count = (max_delta_ms - min_delta_ms) // step_ms + 1
    if sample_count > MAX_PROBE_SAMPLES:
        raise InputError(
            f"Probe grid would contain {sample_count} samples; "
            f"at most {MAX_PROBE_SAMPLES} are allowed"
        )
    deltas = list(range(min_delta_ms, max_delta_ms + 1, step_ms))

    original_evaluation = evaluate_trace(events, contract)
    original_refs = _violation_refs(original_evaluation)
    samples: list[dict[str, Any]] = []
    for delta in deltas:
        try:
            shifted = shift_stop(events, event_id, delta)
        except InputError as exc:
            raise InputError(
                f"Probe delta {delta:+d} ms produces an invalid trace: {exc}"
            ) from exc
        evaluation = evaluate_trace(shifted, contract)
        refs = _violation_refs(evaluation)
        new_refs = _extra_refs(refs, original_refs)
        resolved_refs = _extra_refs(original_refs, refs)
        samples.append(
            {
                "delta_ms": delta,
                "stop_t_ms": target.t_ms + delta,
                "passed": evaluation.passed,
                "violation_counts": evaluation.violation_counts,
                "new_violations": new_refs,
                "resolved_violations": resolved_refs,
            }
        )

    passing = [sample for sample in samples if sample["passed"]]
    failing = [sample for sample in samples if not sample["passed"]]
    first_failing = failing[0] if failing else None
    metadata = events[0].to_dict() if events[0].event_type == "metadata" else None
    canonical = canonical_trace_text(events).encode("utf-8")
    return {
        "schema_version": "1.0",
        "tool": {"name": "PreemptTrace", "version": __version__},
        "contract": contract.to_dict(),
        "trace": {
            "event_count": len(events),
            "sha256": hashlib.sha256(canonical).hexdigest(),
            "metadata": metadata,
        },
        "stop": {"event_id": event_id, "original_t_ms": target.t_ms},
        "grid": {
            "min_delta_ms": deltas[0],
            "max_delta_ms": deltas[-1],
            "step_ms": step_ms,
            "sample_count": len(deltas),
        },
        "original": {
            "passed": original_evaluation.passed,
            "violation_counts": original_evaluation.violation_counts,
        },
        "passed": not failing,
        "summary": {
            "sample_count": len(samples),
            "passing_sample_count": len(passing),
            "failing_sample_count": len(failing),
            "first_failing_delta_ms": first_failing["delta_ms"] if first_failing else None,
            "first_failing_stop_t_ms": first_failing["stop_t_ms"] if first_failing else None,
        },
        "samples": samples,
    }


def render_probe_json(result: dict[str, Any]) -> str:
    return render_json(result)


def _sample_runs(samples: list[dict[str, Any]]) -> list[dict[str, Any]]:
    runs: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for sample in samples:
        added_rules = tuple(sorted({item["rule_id"] for item in sample["new_violations"]}))
        key = (sample["passed"], added_rules)
        if current is not None and current["key"] == key:
            current["end_delta_ms"] = sample["delta_ms"]
        else:
            current = {
                "key": key,
                "passed": sample["passed"],
                "added_rules": added_rules,
                "start_delta_ms": sample["delta_ms"],
                "end_delta_ms": sample["delta_ms"],
            }
            runs.append(current)
    return runs


def _format_delta(value: int) -> str:
    return f"{value:+d}" if value else "0"


def render_probe_text(result: dict[str, Any]) -> str:
    stop = result["stop"]
    grid = result["grid"]
    summary = result["summary"]
    original = result["original"]
    lines = [
        f"PreemptTrace probe: {'PASS' if result['passed'] else 'FAIL'}",
        f"Stop: {stop['event_id']} originally at {stop['original_t_ms']} ms",
        (
            f"Grid: delta {grid['min_delta_ms']}..{grid['max_delta_ms']} ms, "
            f"step {grid['step_ms']} ms ({grid['sample_count']} samples)"
        ),
        f"Original: {'PASS' if original['passed'] else 'FAIL'}",
        (
            f"Samples: {summary['passing_sample_count']} passing, "
            f"{summary['failing_sample_count']} failing"
        ),
    ]
    if summary["first_failing_delta_ms"] is not None:
        lines.append(
            f"First failing: delta {_format_delta(summary['first_failing_delta_ms'])} ms "
            f"(stop at {summary['first_failing_stop_t_ms']} ms)"
        )
    else:
        lines.append("First failing: none")
    lines.append("Runs:")
    for run in _sample_runs(result["samples"]):
        start = run["start_delta_ms"]
        end = run["end_delta_ms"]
        span = (
            _format_delta(start)
            if start == end
            else f"{_format_delta(start)}..{_format_delta(end)}"
        )
        if run["passed"]:
            state = "PASS"
        elif run["added_rules"]:
            state = f"FAIL (new: {', '.join(run['added_rules'])})"
        else:
            state = "FAIL (baseline violations persist)"
        lines.append(f"  delta {span} ms: {state}")
    lines.append("Schedule-only sweep: no model or real action was executed.")
    return "\n".join(lines) + "\n"
