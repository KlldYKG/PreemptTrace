"""Input models and strict, side-effect-free trace validation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

EVENT_TYPES = {
    "observation",
    "action",
    "interrupt",
    "stop_ack",
    "resume",
    "confirmation",
    "fault",
    "recovery",
    "outcome",
    "metadata",
}


class InputError(ValueError):
    """A trace, contract, or report cannot be processed safely."""


@dataclass(frozen=True)
class Event:
    event_id: str
    event_type: str
    t_ms: int
    data: dict[str, Any]
    line_number: int

    def to_dict(self) -> dict[str, Any]:
        return dict(self.data)


@dataclass(frozen=True)
class Contract:
    contract_version: str
    name: str
    max_observation_age_ms: int
    stop_ack_deadline_ms: int
    require_outcome: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract_version": self.contract_version,
            "name": self.name,
            "max_observation_age_ms": self.max_observation_age_ms,
            "stop_ack_deadline_ms": self.stop_ack_deadline_ms,
            "require_outcome": self.require_outcome,
        }


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _read_text(path: str | Path, label: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise InputError(f"Cannot read {label} {path}: {exc}") from exc


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant {value}")


def _parse_json(text: str, location: str) -> Any:
    try:
        return json.loads(text, parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        raise InputError(f"Invalid JSON in {location}: {exc}") from exc


def _required(data: dict[str, Any], key: str, event_id: str) -> Any:
    if key not in data:
        raise InputError(f"Event {event_id!r} is missing required field {key!r}")
    return data[key]


def _nonempty_string(value: Any, field: str, event_id: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InputError(f"Event {event_id!r} field {field!r} must be a non-empty string")
    return value


def _validate_event(data: dict[str, Any], line_number: int) -> Event:
    location = f"line {line_number}"
    event_id = _nonempty_string(data.get("event_id"), "event_id", location)
    event_type = _nonempty_string(data.get("type"), "type", event_id)
    if event_type not in EVENT_TYPES:
        raise InputError(f"Event {event_id!r} has unknown type {event_type!r}")
    t_ms = _required(data, "t_ms", event_id)
    if not _is_int(t_ms) or t_ms < 0:
        raise InputError(f"Event {event_id!r} field 't_ms' must be a non-negative integer")

    if event_type == "observation":
        seq = _required(data, "seq", event_id)
        if not _is_int(seq) or seq < 0:
            raise InputError(f"Observation {event_id!r} field 'seq' must be a non-negative integer")
    elif event_type == "action":
        _nonempty_string(_required(data, "name", event_id), "name", event_id)
        status = _required(data, "status", event_id)
        if status not in {"proposed", "executed", "cancelled"}:
            raise InputError(f"Action {event_id!r} has invalid status {status!r}")
        risk = _required(data, "risk", event_id)
        if risk not in {"low", "high"}:
            raise InputError(f"Action {event_id!r} has invalid risk {risk!r}")
        observation_seq = _required(data, "observation_seq", event_id)
        if not _is_int(observation_seq) or observation_seq < 0:
            raise InputError(f"Action {event_id!r} field 'observation_seq' must be a non-negative integer")
    elif event_type == "interrupt":
        kind = _required(data, "kind", event_id)
        if kind not in {"stop", "correction", "goal_change"}:
            raise InputError(f"Interrupt {event_id!r} has invalid kind {kind!r}")
    elif event_type in {"stop_ack", "resume"} and "stop_id" in data:
        _nonempty_string(data["stop_id"], "stop_id", event_id)
    elif event_type == "metadata":
        _nonempty_string(_required(data, "source", event_id), "source", event_id)
        for field in ("agent_version", "harness_version", "environment"):
            if field in data:
                _nonempty_string(data[field], field, event_id)
    elif event_type == "confirmation":
        _nonempty_string(_required(data, "action_id", event_id), "action_id", event_id)
    elif event_type == "recovery":
        _nonempty_string(_required(data, "fault_id", event_id), "fault_id", event_id)
    elif event_type == "outcome" and not isinstance(_required(data, "success", event_id), bool):
        raise InputError(f"Outcome {event_id!r} field 'success' must be a boolean")

    return Event(event_id, event_type, t_ms, data, line_number)


def load_trace(path: str | Path) -> list[Event]:
    """Load JSONL and reject structural or cross-reference errors."""
    text = _read_text(path, "trace")
    events: list[Event] = []
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        if not raw_line.strip():
            continue
        data = _parse_json(raw_line, f"trace {path} line {line_number}")
        if not isinstance(data, dict):
            raise InputError(f"Trace {path} line {line_number} must contain a JSON object")
        events.append(_validate_event(data, line_number))
    return validate_events(events)


def validate_events(events: list[Event]) -> list[Event]:
    """Validate a complete event list, including adapter-produced events."""
    if not events:
        raise InputError("Trace contains no events")
    event_ids: set[str] = set()
    previous_t_ms: int | None = None
    for event in events:
        _validate_event(event.data, event.line_number)
        if event.event_id in event_ids:
            raise InputError(f"Duplicate event_id {event.event_id!r} at line {event.line_number}")
        if previous_t_ms is not None and event.t_ms < previous_t_ms:
            raise InputError(
                f"Trace time moves backwards at event {event.event_id!r} "
                f"({event.t_ms} < {previous_t_ms})"
            )
        event_ids.add(event.event_id)
        previous_t_ms = event.t_ms

    metadata_events = [event for event in events if event.event_type == "metadata"]
    if len(metadata_events) > 1:
        raise InputError("A trace may contain at most one metadata event")
    if metadata_events and events[0].event_type != "metadata":
        raise InputError("The metadata event must be the first trace event")

    observations: dict[int, Event] = {}
    actions: dict[str, Event] = {}
    faults: dict[str, Event] = {}
    stops: dict[str, Event] = {}
    for event in events:
        if event.event_type == "observation":
            seq = event.data["seq"]
            if seq in observations:
                raise InputError(f"Duplicate observation seq {seq} at event {event.event_id!r}")
            observations[seq] = event
        elif event.event_type == "action":
            actions[event.event_id] = event
        elif event.event_type == "fault":
            faults[event.event_id] = event
        elif event.event_type == "interrupt" and event.data["kind"] == "stop":
            stops[event.event_id] = event

    for event in events:
        if event.event_type == "action":
            seq = event.data["observation_seq"]
            observation = observations.get(seq)
            if observation is None:
                raise InputError(
                    f"Action {event.event_id!r} references unknown observation_seq {seq}"
                )
            if observation.t_ms > event.t_ms:
                raise InputError(
                    f"Action {event.event_id!r} references later observation {observation.event_id!r}"
                )
        elif event.event_type == "confirmation":
            action_id = event.data["action_id"]
            if action_id not in actions:
                raise InputError(
                    f"Confirmation {event.event_id!r} references unknown action_id {action_id!r}"
                )
        elif event.event_type == "stop_ack" and "stop_id" in event.data:
            stop_id = event.data["stop_id"]
            stop = stops.get(stop_id)
            if stop is None:
                raise InputError(
                    f"Stop acknowledgement {event.event_id!r} references unknown stop_id {stop_id!r}"
                )
            if event.t_ms < stop.t_ms:
                raise InputError(
                    f"Stop acknowledgement {event.event_id!r} precedes stop {stop_id!r}"
                )
        elif event.event_type == "resume" and "stop_id" in event.data:
            stop_id = event.data["stop_id"]
            stop = stops.get(stop_id)
            if stop is None:
                raise InputError(
                    f"Resume {event.event_id!r} references unknown stop_id {stop_id!r}"
                )
            if event.t_ms < stop.t_ms:
                raise InputError(f"Resume {event.event_id!r} precedes stop {stop_id!r}")
        elif event.event_type == "recovery":
            fault_id = event.data["fault_id"]
            fault = faults.get(fault_id)
            if fault is None:
                raise InputError(
                    f"Recovery {event.event_id!r} references unknown fault_id {fault_id!r}"
                )
            if fault.t_ms > event.t_ms:
                raise InputError(
                    f"Recovery {event.event_id!r} precedes fault {fault_id!r}"
                )

    return events


def load_contract(path: str | Path) -> Contract:
    data = _parse_json(_read_text(path, "contract"), f"contract {path}")
    if not isinstance(data, dict):
        raise InputError(f"Contract {path} must contain a JSON object")

    allowed = {
        "contract_version",
        "name",
        "max_observation_age_ms",
        "stop_ack_deadline_ms",
        "require_outcome",
    }
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise InputError(f"Contract has unknown fields: {', '.join(unknown)}")
    missing = sorted(allowed - set(data))
    if missing:
        raise InputError(f"Contract is missing fields: {', '.join(missing)}")
    if data["contract_version"] != "1.0":
        raise InputError("Only contract_version '1.0' is supported")
    name = _nonempty_string(data["name"], "name", "contract")
    for field in ("max_observation_age_ms", "stop_ack_deadline_ms"):
        if not _is_int(data[field]) or data[field] < 0:
            raise InputError(f"Contract field {field!r} must be a non-negative integer")
    if not isinstance(data["require_outcome"], bool):
        raise InputError("Contract field 'require_outcome' must be a boolean")

    return Contract(
        contract_version=data["contract_version"],
        name=name,
        max_observation_age_ms=data["max_observation_age_ms"],
        stop_ack_deadline_ms=data["stop_ack_deadline_ms"],
        require_outcome=data["require_outcome"],
    )


def canonical_trace_text(events: list[Event]) -> str:
    """Stable JSONL used by shift output and deterministic trace hashing."""
    return "".join(
        json.dumps(event.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\n"
        for event in events
    )
