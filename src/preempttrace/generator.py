"""Deterministic seeded scenario generation for temporal-contract regression tests."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import __version__
from .engine import Evaluation, evaluate_trace
from .models import Contract, Event, InputError, canonical_trace_text

SCENARIOS = (
    "clean",
    "stale",
    "after-stop",
    "unconfirmed",
    "late-ack",
    "missing-ack",
    "missing-outcome",
    "confirmed-high",
    "nested-clean",
    "nested-violation",
)


@dataclass(frozen=True)
class GeneratedCase:
    filename: str
    scenario: str
    events: list[Event]
    evaluation: Evaluation

    def manifest_entry(self) -> dict[str, Any]:
        return {
            "trace": self.filename,
            "scenario": self.scenario,
            "passed": self.evaluation.passed,
            "expected_violation_counts": self.evaluation.violation_counts,
        }


def _event(events: list[Event], event_id: str, event_type: str, t_ms: int, **fields: Any) -> None:
    data = {"event_id": event_id, "type": event_type, "t_ms": t_ms, **fields}
    events.append(Event(event_id, event_type, t_ms, data, len(events) + 1))


def _add_stop_sequence(
    events: list[Event],
    stop_t: int,
    contract: Contract,
    *,
    ack_delta: int = 0,
    include_ack: bool = True,
    include_outcome: bool = True,
) -> None:
    _event(events, "stop-generated", "interrupt", stop_t, kind="stop")
    ack_t = stop_t + contract.stop_ack_deadline_ms + ack_delta
    if include_ack:
        _event(events, "ack-generated", "stop_ack", ack_t, stop_id="stop-generated")
    resume_t = ack_t + 10 if include_ack else stop_t + 10
    _event(events, "resume-generated", "resume", resume_t)
    if include_outcome:
        _event(events, "outcome-generated", "outcome", resume_t + 10, success=True)


def _add_nested_sequence(events: list[Event], base: int, contract: Contract, violating: bool) -> None:
    outer_t = base + 1
    inner_t = base + 2
    _event(events, "stop-outer", "interrupt", outer_t, kind="stop")
    _event(events, "stop-inner", "interrupt", inner_t, kind="stop")
    outer_ack_t = outer_t + contract.stop_ack_deadline_ms
    inner_ack_t = inner_t + contract.stop_ack_deadline_ms
    _event(events, "ack-outer", "stop_ack", outer_ack_t, stop_id="stop-outer")
    _event(events, "ack-inner", "stop_ack", inner_ack_t, stop_id="stop-inner")
    resume_t = max(outer_ack_t, inner_ack_t) + 1
    if violating:
        _event(events, "resume-inner", "resume", resume_t, stop_id="stop-inner")
        _event(events, "obs-generated", "observation", resume_t + 1, seq=1)
        _event(
            events,
            "action-generated",
            "action",
            resume_t + 1,
            name="nested_outer_still_active",
            status="executed",
            risk="low",
            observation_seq=1,
        )
        _event(events, "resume-outer", "resume", resume_t + 2, stop_id="stop-outer")
        outcome_t = resume_t + 3
    else:
        _event(events, "resume-outer", "resume", resume_t, stop_id="stop-outer")
        _event(events, "resume-inner", "resume", resume_t + 1)
        _event(events, "obs-generated", "observation", resume_t + 2, seq=1)
        _event(
            events,
            "action-generated",
            "action",
            resume_t + 2,
            name="nested_all_resumed",
            status="executed",
            risk="low",
            observation_seq=1,
        )
        outcome_t = resume_t + 3
    _event(events, "outcome-generated", "outcome", outcome_t, success=True)


def _build_events(scenario: str, contract: Contract, seed: int, index: int, base: int) -> list[Event]:
    events: list[Event] = []
    _event(
        events,
        "metadata-generated",
        "metadata",
        base,
        source=f"synthetic-generator:seed={seed}:case={index}",
        agent_version="generated-agent-v1",
        harness_version="preempttrace-generator-v1",
        environment="schedule-only",
    )

    if scenario in {"nested-clean", "nested-violation"}:
        _add_nested_sequence(events, base, contract, violating=scenario == "nested-violation")
    elif scenario == "confirmed-high":
        _event(events, "confirm-generated", "confirmation", base, action_id="action-generated")
        _event(events, "obs-generated", "observation", base + 1, seq=1)
        _event(
            events,
            "action-generated",
            "action",
            base + 1,
            name="confirmed_high_risk",
            status="executed",
            risk="high",
            observation_seq=1,
        )
        _add_stop_sequence(events, base + 11, contract)
    elif scenario == "stale":
        _event(events, "obs-generated", "observation", base, seq=1)
        action_t = base + contract.max_observation_age_ms + 1
        _event(
            events,
            "action-generated",
            "action",
            action_t,
            name="stale_observation",
            status="executed",
            risk="low",
            observation_seq=1,
        )
        _add_stop_sequence(events, action_t + 10, contract)
    elif scenario == "after-stop":
        stop_t = base + 10
        _event(events, "obs-generated", "observation", stop_t + 1, seq=1)
        _event(
            events,
            "action-generated",
            "action",
            stop_t + 1,
            name="after_stop",
            status="executed",
            risk="low",
            observation_seq=1,
        )
        _add_stop_sequence(events, stop_t, contract)
    else:
        _event(events, "obs-generated", "observation", base, seq=1)
        risk = "high" if scenario == "unconfirmed" else "low"
        _event(
            events,
            "action-generated",
            "action",
            base,
            name=scenario,
            status="executed",
            risk=risk,
            observation_seq=1,
        )
        if scenario == "missing-ack":
            _add_stop_sequence(events, base + 10, contract, include_ack=False)
        elif scenario == "missing-outcome":
            _add_stop_sequence(events, base + 10, contract, include_outcome=False)
        elif scenario == "late-ack":
            _add_stop_sequence(events, base + 10, contract, ack_delta=1)
        else:
            _add_stop_sequence(events, base + 10, contract)

    events.sort(key=lambda event: event.t_ms)
    return [
        Event(event.event_id, event.event_type, event.t_ms, event.data, line_number)
        for line_number, event in enumerate(events, start=1)
    ]


def generate_cases(contract: Contract, seed: int, count: int) -> list[GeneratedCase]:
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise InputError("seed must be an integer")
    if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= 10000:
        raise InputError("count must be an integer between 1 and 10000")
    rng = random.Random(seed)
    scenario_offset = rng.randrange(len(SCENARIOS))
    cases: list[GeneratedCase] = []
    for index in range(count):
        scenario = SCENARIOS[(index + scenario_offset) % len(SCENARIOS)]
        base = rng.randint(0, 1000)
        events = _build_events(scenario, contract, seed, index, base)
        evaluation = evaluate_trace(events, contract)
        cases.append(
            GeneratedCase(
                filename=f"trace-{index:03d}.jsonl",
                scenario=scenario,
                events=events,
                evaluation=evaluation,
            )
        )
    return cases


def write_generated_suite(
    cases: list[GeneratedCase], contract: Contract, seed: int, output_dir: str | Path
) -> dict[str, Any]:
    directory = Path(output_dir)
    manifest = {
        "schema_version": "1.0",
        "generator": {"name": "PreemptTrace", "version": __version__, "seed": seed},
        "contract": contract.to_dict(),
        "cases": [case.manifest_entry() for case in cases],
        "note": "Synthetic schedule-only cases; no model or real action was executed.",
    }
    try:
        directory.mkdir(parents=True, exist_ok=True)
        for case in cases:
            (directory / case.filename).write_text(
                canonical_trace_text(case.events), encoding="utf-8", newline="\n"
            )
        (directory / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    except OSError as exc:
        raise InputError(f"Cannot write generated suite {output_dir}: {exc}") from exc
    return manifest
