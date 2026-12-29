"""Explicit, allow-listed Desktop JSONL and MCP JSON-RPC input adapters."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import __version__
from .models import Event, InputError, canonical_trace_text, validate_events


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
    audit: dict[str, str] | None = None


@dataclass(frozen=True)
class MCPConversion:
    full_session: bool
    risk_policy: str
    input_sha256: str
    decisions: tuple[dict[str, Any], ...]
    events: list[Event]

    def report(self) -> dict[str, Any]:
        return _conversion_report(
            events=self.events,
            decisions=self.decisions,
            full_session=self.full_session,
            risk_policy=self.risk_policy,
            input_sha256=self.input_sha256,
        )


class ConversionRejected(InputError):
    """Adapter conversion rejection with an auditable decision ledger."""

    def __init__(
        self,
        message: str,
        decisions: tuple[dict[str, Any], ...],
        full_session: bool,
        risk_policy: str,
        input_sha256: str,
    ) -> None:
        super().__init__(message)
        self.decisions = decisions
        self.full_session = full_session
        self.risk_policy = risk_policy
        self.input_sha256 = input_sha256

    def report(self) -> dict[str, Any]:
        return _conversion_report(
            events=None,
            decisions=self.decisions,
            full_session=self.full_session,
            risk_policy=self.risk_policy,
            input_sha256=self.input_sha256,
        )


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant {value}")


def _read_input(path: str | Path) -> tuple[list[ExternalRecord], str]:
    try:
        raw = Path(path).read_bytes()
        text = raw.decode("utf-8-sig")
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
    return records, hashlib.sha256(raw).hexdigest()


def _read_records(path: str | Path) -> list[ExternalRecord]:
    return _read_input(path)[0]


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


def _inject_metadata(
    events: list[Event], source: str, environment: str, fallback_t_ms: int = 0
) -> None:
    t_ms = events[0].t_ms if events else fallback_t_ms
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


MCP_SESSION_REQUEST_METHODS = {
    "initialize",
    "tools/list",
    "resources/list",
    "resources/subscribe",
    "ping",
}
MCP_SESSION_NOTIFICATION_METHODS = {
    "notifications/initialized",
    "notifications/progress",
    "notifications/message",
    "notifications/resources/list_changed",
    "notifications/tools/list_changed",
    "notifications/prompts/list_changed",
    "notifications/roots/list_changed",
}
MCP_RISK_POLICIES = {"explicit", "read-only-hint"}


def _message_metadata(message: Any) -> tuple[str, str | None, str | int | None]:
    if not isinstance(message, dict):
        return "invalid", None, None
    method_value = message.get("method")
    method = method_value if isinstance(method_value, str) else None
    raw_id = message.get("id")
    request_id = raw_id if isinstance(raw_id, (str, int)) and not isinstance(raw_id, bool) else None
    if method_value is not None:
        return ("request" if "id" in message else "notification"), method, request_id
    if "id" in message and ("result" in message or "error" in message):
        return "response", None, request_id
    return "invalid", None, request_id


def _decision(
    record: ExternalRecord,
    message: Any,
    action: str,
    reason: str,
    event_ids: list[str] | tuple[str, ...] = (),
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    kind, method, request_id = _message_metadata(message)
    result: dict[str, Any] = {
        "line": record.line,
        "t_ms": record.t_ms,
        "message_kind": kind,
        "method": method,
        "request_id": request_id,
        "action": action,
        "reason": reason,
        "event_ids": list(event_ids),
    }
    if details:
        result["details"] = details
    return result


def _conversion_report(
    *,
    events: list[Event] | None,
    decisions: tuple[dict[str, Any], ...],
    full_session: bool,
    risk_policy: str,
    input_sha256: str,
) -> dict[str, Any]:
    counts = {
        action: sum(item["action"] == action for item in decisions)
        for action in ("kept", "skipped", "rejected")
    }
    trace_sha256 = (
        hashlib.sha256(canonical_trace_text(events).encode("utf-8")).hexdigest()
        if events is not None
        else None
    )
    return {
        "schema_version": "1.0",
        "tool": {"name": "PreemptTrace", "version": __version__},
        "adapter": "mcp",
        "mode": "full-session" if full_session else "strict-whitelist",
        "risk_policy": risk_policy,
        "input_sha256": input_sha256,
        "output": {
            "converted": events is not None,
            "trace_sha256": trace_sha256,
            "event_count": len(events) if events is not None else 0,
        },
        "summary": {
            "records": len(decisions),
            "kept": counts["kept"],
            "skipped": counts["skipped"],
            "rejected": counts["rejected"],
        },
        "decisions": list(decisions),
    }


def _tool_fields(
    params: dict[str, Any],
    line: int,
    name: str,
    risk_policy: str,
    tool_annotations: dict[str, str],
    latest_observation_seq: int | None,
) -> tuple[str, int, dict[str, str]]:
    meta = params.get("_meta")
    adapter_meta: Any = None
    if meta is not None:
        if not isinstance(meta, dict):
            raise InputError(f"MCP tools/call line {line} field '_meta' must be an object")
        adapter_meta = meta.get("preempttrace")
        if adapter_meta is not None and not isinstance(adapter_meta, dict):
            raise InputError(f"MCP tools/call line {line} field '_meta.preempttrace' must be an object")

    if risk_policy == "explicit":
        if adapter_meta is None:
            raise InputError(f"MCP tools/call line {line} requires _meta.preempttrace")
        if "risk" not in adapter_meta or "observation_seq" not in adapter_meta:
            raise InputError(f"MCP tools/call line {line} requires explicit risk and observation_seq")
        return adapter_meta["risk"], adapter_meta["observation_seq"], {
            "risk_source": "explicit",
            "observation_source": "explicit",
        }

    explicit = adapter_meta or {}
    if "risk" in explicit:
        risk = explicit["risk"]
        risk_source = "explicit"
    elif name in tool_annotations:
        risk = tool_annotations[name]
        risk_source = "tools/list.annotations.readOnlyHint"
    else:
        risk = "high"
        risk_source = "policy:annotation_missing.conservative_high"
    if risk not in {"low", "high"}:
        raise InputError(f"MCP tools/call line {line} has invalid risk {risk!r}")

    if "observation_seq" in explicit:
        observation_seq = explicit["observation_seq"]
        observation_source = "explicit"
    else:
        if latest_observation_seq is None:
            raise InputError(f"MCP tools/call line {line} has no prior observation for observation_seq")
        observation_seq = latest_observation_seq
        observation_source = "latest_prior_observation"
    return risk, observation_seq, {
        "risk_source": risk_source,
        "observation_source": observation_source,
    }


def _record_tool_annotations(message: dict[str, Any], annotations: dict[str, str]) -> int:
    result = message.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("tools"), list):
        return 0
    registered = 0
    for tool in result["tools"]:
        if not isinstance(tool, dict) or not isinstance(tool.get("name"), str):
            continue
        tool_annotations_value = tool.get("annotations")
        annotation = tool_annotations_value if isinstance(tool_annotations_value, dict) else {}
        read_only = annotation.get("readOnlyHint") is True
        annotations[tool["name"]] = "low" if read_only else "high"
        registered += 1
    return registered


def convert_mcp_detailed(
    path: str | Path,
    *,
    full_session: bool = False,
    risk_policy: str = "explicit",
) -> MCPConversion:
    """Convert MCP JSON-RPC while recording an auditable decision per record."""
    if risk_policy not in MCP_RISK_POLICIES:
        raise InputError(f"Unknown MCP risk policy {risk_policy!r}")
    if not full_session and risk_policy != "explicit":
        raise InputError("MCP risk_policy read-only-hint requires full-session mode")
    records, input_sha256 = _read_input(path)
    events: list[Event] = []
    decisions: list[dict[str, Any]] = []
    pending: dict[str, PendingCall] = {}
    pending_protocol: dict[str, str] = {}
    seen_request_ids: set[str] = set()
    tool_annotations: dict[str, str] = {}
    next_observation_seq = 1
    latest_observation_seq: int | None = None
    has_metadata = False

    def add_decision(
        record: ExternalRecord,
        message: Any,
        action: str,
        reason: str,
        event_ids: list[str] | tuple[str, ...] = (),
        details: dict[str, Any] | None = None,
    ) -> None:
        decisions.append(_decision(record, message, action, reason, event_ids, details))

    def fail(
        record: ExternalRecord,
        message: Any,
        reason: str,
        error: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        add_decision(record, message, "rejected", reason, details=details)
        raise ConversionRejected(
            error, tuple(decisions), full_session, risk_policy, input_sha256
        )

    def keep(
        record: ExternalRecord,
        message: Any,
        reason: str,
        event_ids: list[str],
        details: dict[str, Any] | None = None,
    ) -> None:
        add_decision(record, message, "kept", reason, event_ids, details)

    def process(record: ExternalRecord, message: dict[str, Any]) -> None:
        nonlocal next_observation_seq, latest_observation_seq, has_metadata
        line, t_ms = record.line, record.t_ms
        method = message.get("method")
        if method is None:
            if "id" not in message or not ("result" in message or "error" in message):
                fail(record, message, "unsupported_response", f"Unsupported MCP message at line {line}")
            key = _request_key(message["id"], line)
            if key in pending:
                call = pending.pop(key)
                if "error" in message:
                    fail(
                        record,
                        message,
                        "tools_call_error",
                        f"MCP tools/call error at line {line} has ambiguous execution semantics",
                    )
                event_id = f"mcp-action-{call.request_line}-executed"
                _event(
                    events, event_id, "action", t_ms, line,
                    name=call.name, status="executed", risk=call.risk,
                    observation_seq=call.observation_seq, transport="mcp", request_id=call.request_id,
                )
                keep(record, message, "action.tool_executed", [event_id], call.audit)
                return
            if full_session and key in pending_protocol:
                protocol_method = pending_protocol.pop(key)
                annotations_registered = 0
                if protocol_method == "tools/list" and "error" not in message:
                    annotations_registered = _record_tool_annotations(message, tool_annotations)
                add_decision(
                    record, message, "skipped", f"session.response.{protocol_method}",
                    details={"request_method": protocol_method, "annotations_registered": annotations_registered},
                )
                return
            error = (
                f"MCP response at line {line} has no pending tools/call"
                if not full_session
                else f"MCP response at line {line} has no pending request"
            )
            fail(record, message, "orphan_response", error)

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
            risk, observation_seq, audit = _tool_fields(
                params, line, name, risk_policy, tool_annotations, latest_observation_seq
            )
            call = PendingCall(message["id"], line, name, risk, observation_seq, audit)
            pending[key] = call
            event_id = f"mcp-action-{line}-proposed"
            _event(
                events, event_id, "action", t_ms, line,
                name=name, status="proposed", risk=risk, observation_seq=observation_seq,
                transport="mcp", request_id=call.request_id,
            )
            keep(record, message, "action.tool_proposed", [event_id], audit)
            return
        if full_session and method in MCP_SESSION_REQUEST_METHODS:
            if "id" not in message:
                raise InputError(f"MCP {method} at line {line} requires a request id")
            key = _request_key(message["id"], line)
            if key in seen_request_ids:
                raise InputError(f"Duplicate MCP request id at line {line}")
            seen_request_ids.add(key)
            pending_protocol[key] = method
            add_decision(
                record, message, "skipped", f"session.request.{method}",
                details={"request_method": method},
            )
            return
        if "id" in message:
            fail(
                record,
                message,
                "unsupported_request",
                f"Unsupported MCP request method {method!r} at line {line}",
            )

        params = _params(message, line)
        if full_session and method in MCP_SESSION_NOTIFICATION_METHODS:
            add_decision(record, message, "skipped", f"session.notification.{method}")
        elif method == "notifications/resources/updated":
            seq = next_observation_seq
            next_observation_seq += 1
            latest_observation_seq = seq
            event_id = f"mcp-observation-{line}"
            _event(events, event_id, "observation", t_ms, line, seq=seq)
            keep(record, message, "observation.resource_updated", [event_id])
        elif method == "preempttrace/observation":
            seq = _required(params, "seq", line)
            event_id = f"mcp-observation-{line}"
            _event(events, event_id, "observation", t_ms, line, seq=seq)
            if isinstance(seq, int) and not isinstance(seq, bool):
                next_observation_seq = max(next_observation_seq, seq + 1)
                latest_observation_seq = seq
            keep(record, message, "observation.preempttrace", [event_id])
        elif method in {"preempttrace/stop", "preempttrace/correction", "preempttrace/goal_change"}:
            kind = method.removeprefix("preempttrace/")
            event_id = f"mcp-{kind}-{line}"
            _event(events, event_id, "interrupt", t_ms, line, kind=kind)
            keep(record, message, f"control.{kind}", [event_id])
        elif method == "preempttrace/stop_ack":
            fields = {"stop_id": params["stop_id"]} if "stop_id" in params else {}
            event_id = f"mcp-stop_ack-{line}"
            _event(events, event_id, "stop_ack", t_ms, line, **fields)
            keep(record, message, "control.stop_ack", [event_id])
        elif method == "preempttrace/resume":
            fields = {"stop_id": params["stop_id"]} if "stop_id" in params else {}
            event_id = f"mcp-resume-{line}"
            _event(events, event_id, "resume", t_ms, line, **fields)
            keep(record, message, "control.resume", [event_id])
        elif method == "preempttrace/confirmation":
            event_id = f"mcp-confirmation-{line}"
            _event(
                events, event_id, "confirmation", t_ms, line,
                action_id=_required(params, "action_id", line),
            )
            keep(record, message, "control.confirmation", [event_id])
        elif method == "preempttrace/fault":
            event_id = f"mcp-fault-{line}"
            _event(events, event_id, "fault", t_ms, line)
            keep(record, message, "control.fault", [event_id])
        elif method == "preempttrace/recovery":
            event_id = f"mcp-recovery-{line}"
            _event(
                events, event_id, "recovery", t_ms, line,
                fault_id=_required(params, "fault_id", line),
            )
            keep(record, message, "control.recovery", [event_id])
        elif method == "preempttrace/outcome":
            event_id = f"mcp-outcome-{line}"
            _event(
                events, event_id, "outcome", t_ms, line,
                success=_required(params, "success", line),
            )
            keep(record, message, "control.outcome", [event_id])
        elif method == "preempttrace/metadata":
            has_metadata = True
            event_id = f"mcp-metadata-{line}"
            _event(events, event_id, "metadata", t_ms, line, **_metadata_fields(params, line))
            keep(record, message, "metadata", [event_id])
        elif method == "notifications/cancelled":
            request_id = _required(params, "requestId", line)
            key = _request_key(request_id, line)
            call = pending.pop(key, None)
            if call is not None:
                event_id = f"mcp-action-{call.request_line}-cancelled"
                _event(
                    events, event_id, "action", t_ms, line,
                    name=call.name, status="cancelled", risk=call.risk,
                    observation_seq=call.observation_seq, transport="mcp", request_id=call.request_id,
                )
                keep(record, message, "action.tool_cancelled", [event_id], call.audit)
            elif full_session and key in pending_protocol:
                protocol_method = pending_protocol.pop(key)
                add_decision(
                    record, message, "skipped", "session.protocol_cancelled",
                    details={"request_method": protocol_method},
                )
            else:
                fail(
                    record,
                    message,
                    "orphan_cancellation",
                    f"MCP cancellation at line {line} has no pending tools/call",
                )
        else:
            fail(
                record,
                message,
                "unsupported_notification",
                f"Unsupported MCP notification method {method!r} at line {line}",
            )

    for record in records:
        message = record.data.get("message")
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            fail(
                record,
                message,
                "invalid_jsonrpc",
                f"MCP line {record.line} requires a JSON-RPC 2.0 message object",
            )
        try:
            process(record, message)
        except ConversionRejected:
            raise
        except InputError as exc:
            fail(record, message, "invalid_fields", str(exc))

    if not has_metadata:
        _inject_metadata(events, "mcp-jsonrpc-adapter-v1", "mcp", records[-1].t_ms)
    try:
        events = validate_events(events)
    except InputError as exc:
        last = records[-1]
        fail(last, last.data.get("message"), "core_validation_error", str(exc))
    return MCPConversion(full_session, risk_policy, input_sha256, tuple(decisions), events)


def convert_mcp_session(path: str | Path, risk_policy: str = "explicit") -> MCPConversion:
    """Convert a full MCP session and return events plus an audit report."""
    return convert_mcp_detailed(path, full_session=True, risk_policy=risk_policy)


def convert_mcp(path: str | Path) -> list[Event]:
    """Convert the default strict allow-list and return only core events."""
    return convert_mcp_detailed(path).events


def convert_external(path: str | Path, adapter: str) -> list[Event]:
    if adapter == "desktop":
        return convert_desktop(path)
    if adapter == "mcp":
        return convert_mcp(path)
    raise InputError(f"Unknown adapter {adapter!r}; expected desktop or mcp")
