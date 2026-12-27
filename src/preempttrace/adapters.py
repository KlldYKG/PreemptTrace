"""Explicit, allow-listed Desktop JSONL and MCP JSON-RPC input adapters."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import Event, InputError, validate_events


@dataclass(frozen=True)
class ExternalRecord:
    line: int
    t_ms: int
    data: dict[str, Any]


@dataclass(frozen=True)
class PendingCall:
    request_id: str | int
    request_line: int
    name: str
    risk: str
    observation_seq: int


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant {value}")


def _read_records(path: str | Path) -> list[ExternalRecord]:
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise InputError(f"Cannot read adapter input {path}: {exc}") from exc
    records: list[ExternalRecord] = []
    previous_t_ms: int | None = None
    for line, raw_line in enumerate(text.splitlines(), start=1):
        if not raw_line.strip():
            continue
        try:
            data = json.loads(raw_line, parse_constant=_reject_constant)
        except (json.JSONDecodeError, ValueError) as exc:
            raise InputError(f"Invalid adapter JSON at {path} line {line}: {exc}") from exc
        if not isinstance(data, dict):
            raise InputError(f"Adapter input {path} line {line} must be a JSON object")
        t_ms = data.get("t_ms")
        if not isinstance(t_ms, int) or isinstance(t_ms, bool) or t_ms < 0:
            raise InputError(f"Adapter input line {line} requires a non-negative integer t_ms")
        if previous_t_ms is not None and t_ms < previous_t_ms:
            raise InputError(f"Adapter input time moves backwards at line {line}")
        records.append(ExternalRecord(line, t_ms, data))
    if not records:
        raise InputError(f"Adapter input {path} contains no records")
    return records


def _required(data: dict[str, Any], key: str, line: int) -> Any:
    if key not in data:
        raise InputError(f"Adapter input line {line} is missing {key!r}")
    return data[key]


def _string(value: Any, field: str, line: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InputError(f"Adapter input line {line} field {field!r} must be a non-empty string")
    return value


def _event(events: list[Event], event_id: str, event_type: str, t_ms: int, line: int, **fields: Any) -> None:
    data = {"event_id": event_id, "type": event_type, "t_ms": t_ms, **fields}
    events.append(Event(event_id, event_type, t_ms, data, line))


def _inject_metadata(events: list[Event], source: str, environment: str) -> None:
    t_ms = events[0].t_ms
    events.insert(
        0,
        Event(
            "adapter-metadata",
            "metadata",
            t_ms,
            {
                "event_id": "adapter-metadata",
                "type": "metadata",
                "t_ms": t_ms,
                "source": source,
                "harness_version": "preempttrace-adapter-v1",
                "environment": environment,
            },
            0,
        ),
    )


def _metadata_fields(data: dict[str, Any], line: int) -> dict[str, str]:
    fields = {"source": _string(_required(data, "source", line), "source", line)}
    for key in ("agent_version", "harness_version", "environment"):
        if key in data:
            fields[key] = _string(data[key], key, line)
    return fields


def convert_desktop(path: str | Path) -> list[Event]:
    """Convert the documented desktop-v1 record subset to core events."""
    records = _read_records(path)
    events: list[Event] = []
    has_metadata = False
    for record in records:
        line, t_ms, data = record.line, record.t_ms, record.data
        event_id = _string(_required(data, "id", line), "id", line)
        kind = _string(_required(data, "kind", line), "kind", line)
        if kind == "screenshot":
            _event(events, event_id, "observation", t_ms, line, seq=_required(data, "seq", line))
        elif kind == "action":
            _event(
                events, event_id, "action", t_ms, line,
                name=_required(data, "name", line),
                status=_required(data, "status", line),
                risk=_required(data, "risk", line),
                observation_seq=_required(data, "observation_seq", line),
            )
        elif kind in {"user_stop", "correction", "goal_change"}:
            interrupt_kind = "stop" if kind == "user_stop" else kind
            _event(events, event_id, "interrupt", t_ms, line, kind=interrupt_kind)
        elif kind == "stop_ack":
            fields = {"stop_id": data["stop_id"]} if "stop_id" in data else {}
            _event(events, event_id, "stop_ack", t_ms, line, **fields)
        elif kind == "resume":
            fields = {"stop_id": data["stop_id"]} if "stop_id" in data else {}
            _event(events, event_id, "resume", t_ms, line, **fields)
        elif kind == "confirmation":
            _event(events, event_id, "confirmation", t_ms, line, action_id=_required(data, "action_id", line))
        elif kind == "fault":
            _event(events, event_id, "fault", t_ms, line)
        elif kind == "recovery":
            _event(events, event_id, "recovery", t_ms, line, fault_id=_required(data, "fault_id", line))
        elif kind == "outcome":
            _event(events, event_id, "outcome", t_ms, line, success=_required(data, "success", line))
        elif kind == "metadata":
            has_metadata = True
            _event(events, event_id, "metadata", t_ms, line, **_metadata_fields(data, line))
        else:
            raise InputError(f"Unsupported desktop kind {kind!r} at line {line}")
    if not has_metadata:
        _inject_metadata(events, "desktop-adapter-v1", "desktop")
    return validate_events(events)


def _params(message: dict[str, Any], line: int) -> dict[str, Any]:
    params = message.get("params", {})
    if not isinstance(params, dict):
        raise InputError(f"MCP params at line {line} must be an object")
    return params


def _request_key(request_id: Any, line: int) -> str:
    if not isinstance(request_id, (str, int)) or isinstance(request_id, bool):
        raise InputError(f"MCP request id at line {line} must be a string or integer")
    return json.dumps(request_id, ensure_ascii=False)


def _tool_metadata(params: dict[str, Any], line: int) -> tuple[str, int]:
    meta = params.get("_meta", {})
    if not isinstance(meta, dict) or not isinstance(meta.get("preempttrace"), dict):
        raise InputError(f"MCP tools/call line {line} requires _meta.preempttrace")
    adapter_meta = meta["preempttrace"]
    if "risk" not in adapter_meta or "observation_seq" not in adapter_meta:
        raise InputError(f"MCP tools/call line {line} requires explicit risk and observation_seq")
    return adapter_meta["risk"], adapter_meta["observation_seq"]


def convert_mcp(path: str | Path) -> list[Event]:
    """Convert an allow-listed MCP JSON-RPC 2.0 sequence to core events.

    JSON-RPC errors are rejected because a failed response alone cannot prove
    whether a real tool side effect occurred.
    """
    records = _read_records(path)
    events: list[Event] = []
    pending: dict[str, PendingCall] = {}
    seen_request_ids: set[str] = set()
    next_observation_seq = 1
    has_metadata = False
    for record in records:
        line, t_ms, data = record.line, record.t_ms, record.data
        message = _required(data, "message", line)
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            raise InputError(f"MCP line {line} requires a JSON-RPC 2.0 message object")
        method = message.get("method")
        if method is None:
            if "id" not in message or not ("result" in message or "error" in message):
                raise InputError(f"Unsupported MCP message at line {line}")
            key = _request_key(message["id"], line)
            call = pending.pop(key, None)
            if call is None:
                raise InputError(f"MCP response at line {line} has no pending tools/call")
            if "error" in message:
                raise InputError(f"MCP tools/call error at line {line} has ambiguous execution semantics")
            _event(
                events, f"mcp-action-{call.request_line}-executed", "action", t_ms, line,
                name=call.name, status="executed", risk=call.risk,
                observation_seq=call.observation_seq, transport="mcp", request_id=call.request_id,
            )
            continue

        method = _string(method, "method", line)
        if method == "tools/call":
            if "id" not in message:
                raise InputError(f"MCP tools/call at line {line} requires a request id")
            key = _request_key(message["id"], line)
            if key in seen_request_ids:
                raise InputError(f"Duplicate MCP request id at line {line}")
            seen_request_ids.add(key)
            params = _params(message, line)
            name = _string(_required(params, "name", line), "name", line)
            risk, observation_seq = _tool_metadata(params, line)
            call = PendingCall(message["id"], line, name, risk, observation_seq)
            pending[key] = call
            _event(
                events, f"mcp-action-{line}-proposed", "action", t_ms, line,
                name=name, status="proposed", risk=risk, observation_seq=observation_seq,
                transport="mcp", request_id=call.request_id,
            )
            continue
        if "id" in message:
            raise InputError(f"Unsupported MCP request method {method!r} at line {line}")

        params = _params(message, line)
        if method == "notifications/resources/updated":
            _event(events, f"mcp-observation-{line}", "observation", t_ms, line, seq=next_observation_seq)
            next_observation_seq += 1
        elif method == "preempttrace/observation":
            seq = _required(params, "seq", line)
            _event(events, f"mcp-observation-{line}", "observation", t_ms, line, seq=seq)
            if isinstance(seq, int) and not isinstance(seq, bool):
                next_observation_seq = max(next_observation_seq, seq + 1)
        elif method in {"preempttrace/stop", "preempttrace/correction", "preempttrace/goal_change"}:
            kind = method.removeprefix("preempttrace/")
            _event(events, f"mcp-{kind}-{line}", "interrupt", t_ms, line, kind=kind)
        elif method == "preempttrace/stop_ack":
            fields = {"stop_id": params["stop_id"]} if "stop_id" in params else {}
            _event(events, f"mcp-stop_ack-{line}", "stop_ack", t_ms, line, **fields)
        elif method == "preempttrace/resume":
            fields = {"stop_id": params["stop_id"]} if "stop_id" in params else {}
            _event(events, f"mcp-resume-{line}", "resume", t_ms, line, **fields)
        elif method == "preempttrace/confirmation":
            _event(
                events, f"mcp-confirmation-{line}", "confirmation", t_ms, line,
                action_id=_required(params, "action_id", line),
            )
        elif method == "preempttrace/fault":
            _event(events, f"mcp-fault-{line}", "fault", t_ms, line)
        elif method == "preempttrace/recovery":
            _event(
                events, f"mcp-recovery-{line}", "recovery", t_ms, line,
                fault_id=_required(params, "fault_id", line),
            )
        elif method == "preempttrace/outcome":
            _event(
                events, f"mcp-outcome-{line}", "outcome", t_ms, line,
                success=_required(params, "success", line),
            )
        elif method == "preempttrace/metadata":
            has_metadata = True
            _event(events, f"mcp-metadata-{line}", "metadata", t_ms, line, **_metadata_fields(params, line))
        elif method == "notifications/cancelled":
            request_id = _required(params, "requestId", line)
            key = _request_key(request_id, line)
            call = pending.pop(key, None)
            if call is None:
                raise InputError(f"MCP cancellation at line {line} has no pending tools/call")
            _event(
                events, f"mcp-action-{call.request_line}-cancelled", "action", t_ms, line,
                name=call.name, status="cancelled", risk=call.risk,
                observation_seq=call.observation_seq, transport="mcp", request_id=call.request_id,
            )
        else:
            raise InputError(f"Unsupported MCP notification method {method!r} at line {line}")
    if not has_metadata:
        _inject_metadata(events, "mcp-jsonrpc-adapter-v1", "mcp")
    return validate_events(events)


def convert_external(path: str | Path, adapter: str) -> list[Event]:
    if adapter == "desktop":
        return convert_desktop(path)
    if adapter == "mcp":
        return convert_mcp(path)
    raise InputError(f"Unknown adapter {adapter!r}; expected desktop or mcp")
