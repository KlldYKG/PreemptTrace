"""Regression-corpus verification against stored, reviewable expectations."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path, PureWindowsPath
from typing import Any

from . import __version__
from .engine import RULE_IDS
from .models import Contract, InputError, load_trace
from .report import build_report, render_json


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant {value}")


def _load_manifest(path: str | Path) -> tuple[dict[str, Any], str]:
    manifest_path = Path(path)
    try:
        raw = manifest_path.read_bytes()
        manifest = json.loads(raw.decode("utf-8-sig"), parse_constant=_reject_constant)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise InputError(f"Cannot load corpus manifest {path}: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("schema_version") != "1.0":
        raise InputError("Corpus manifest must be a schema_version '1.0' object")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or not cases:
        raise InputError("Corpus manifest requires a non-empty cases array")
    if len(cases) > 10000:
        raise InputError("Corpus manifest may contain at most 10000 cases")
    return manifest, hashlib.sha256(raw).hexdigest()


def _case_expectations(entry: Any, index: int) -> tuple[str, str, bool, dict[str, int], dict[str, Any] | None]:
    if not isinstance(entry, dict):
        raise InputError(f"Corpus case {index} must be an object")
    trace = entry.get("trace")
    if not isinstance(trace, str) or not trace.strip():
        raise InputError(f"Corpus case {index} requires a relative trace path")
    scenario = entry.get("scenario", "unlabeled")
    if not isinstance(scenario, str) or not scenario.strip():
        raise InputError(f"Corpus case {index} has an invalid scenario")
    if not isinstance(entry.get("passed"), bool):
        raise InputError(f"Corpus case {index} requires boolean passed")
    counts = entry.get("expected_violation_counts")
    if not isinstance(counts, dict) or set(counts) != set(RULE_IDS):
        raise InputError(f"Corpus case {index} must define every rule in expected_violation_counts")
    for rule_id in RULE_IDS:
        value = counts[rule_id]
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise InputError(f"Corpus case {index} has invalid count for {rule_id}")
    review = entry.get("review")
    if review is not None:
        if not isinstance(review, dict) or not isinstance(review.get("status"), str) or not review["status"].strip():
            raise InputError(f"Corpus case {index} has an invalid review object")
        if "reviewer" in review and (
            not isinstance(review["reviewer"], str) or not review["reviewer"].strip()
        ):
            raise InputError(f"Corpus case {index} has an invalid reviewer")
        if review["status"] == "approved" and "reviewer" not in review:
            raise InputError(f"Corpus case {index} approved review requires a reviewer")
    return trace, scenario, entry["passed"], counts, review


def _safe_trace_path(root: Path, relative: str, index: int) -> Path:
    raw_path = Path(relative)
    if raw_path.is_absolute() or raw_path.drive or PureWindowsPath(relative).drive:
        raise InputError(f"Corpus case {index} trace must be a relative path")
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise InputError(f"Corpus case {index} trace escapes the manifest directory: {relative!r}") from exc
    return candidate


def verify_manifest(path: str | Path, contract: Contract, require_reviewed: bool = False) -> dict[str, Any]:
    manifest, manifest_sha256 = _load_manifest(path)
    manifest_contract = manifest.get("contract")
    if not isinstance(manifest_contract, dict):
        raise InputError("Corpus manifest requires a contract object matching --contract")
    if manifest_contract != contract.to_dict():
        raise InputError(
            "Corpus manifest contract does not match the supplied contract; "
            "regenerate and re-review expectations for the new contract"
        )
    root = Path(path).parent.resolve()
    case_results: list[dict[str, Any]] = []
    for index, entry in enumerate(manifest["cases"]):
        trace, scenario, expected_passed, expected_counts, review = _case_expectations(entry, index)
        trace_path = _safe_trace_path(root, trace, index)
        actual = build_report(load_trace(trace_path), contract)
        actual_counts = actual["violation_counts"]
        mismatches: list[dict[str, Any]] = []
        review_status = review["status"] if review is not None else "missing"
        if require_reviewed and review_status != "approved":
            mismatches.append({"field": "review.status", "expected": "approved", "actual": review_status})
        if actual["passed"] != expected_passed:
            mismatches.append({"field": "passed", "expected": expected_passed, "actual": actual["passed"]})
        for rule_id in RULE_IDS:
            if actual_counts[rule_id] != expected_counts[rule_id]:
                mismatches.append(
                    {
                        "field": f"violation_counts.{rule_id}",
                        "expected": expected_counts[rule_id],
                        "actual": actual_counts[rule_id],
                    }
                )
        case_results.append(
            {
                "trace": trace,
                "scenario": scenario,
                "review": review,
                "passed": not mismatches,
                "expected_passed": expected_passed,
                "actual_passed": actual["passed"],
                "expected_violation_counts": expected_counts,
                "actual_violation_counts": actual_counts,
                "mismatches": mismatches,
            }
        )
    failed_count = sum(not case["passed"] for case in case_results)
    return {
        "schema_version": "1.0",
        "tool": {"name": "PreemptTrace", "version": __version__},
        "passed": failed_count == 0,
        "review_required": require_reviewed,
        "manifest": {"sha256": manifest_sha256},
        "contract": contract.to_dict(),
        "summary": {
            "case_count": len(case_results),
            "failed_case_count": failed_count,
            "unreviewed_case_count": sum(
                case["review"] is None or case["review"]["status"] != "approved"
                for case in case_results
            ),
            "expected_violation_count": sum(
                sum(case["expected_violation_counts"].values()) for case in case_results
            ),
            "actual_violation_count": sum(
                sum(case["actual_violation_counts"].values()) for case in case_results
            ),
        },
        "cases": case_results,
    }


def render_verification_text(result: dict[str, Any]) -> str:
    summary = result["summary"]
    lines = [
        f"PreemptTrace corpus verify: {'PASS' if result['passed'] else 'FAIL'}",
        f"Cases: {summary['case_count']}",
        f"Failed cases: {summary['failed_case_count']}",
        f"Unreviewed cases: {summary['unreviewed_case_count']}",
        f"Expected violations: {summary['expected_violation_count']}",
        f"Actual violations: {summary['actual_violation_count']}",
    ]
    for case in result["cases"]:
        if case["passed"]:
            continue
        lines.append(f"  [{case['scenario']}] {case['trace']}")
        for mismatch in case["mismatches"]:
            expected = json.dumps(mismatch["expected"], ensure_ascii=False, sort_keys=True)
            actual = json.dumps(mismatch["actual"], ensure_ascii=False, sort_keys=True)
            lines.append(f"    {mismatch['field']}: expected={expected} actual={actual}")
    return "\n".join(lines) + "\n"


def render_verification_json(result: dict[str, Any]) -> str:
    return render_json(result)
