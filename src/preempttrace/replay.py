"""Schedule-only counterfactual timing shifts."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from .models import Event, InputError, canonical_trace_text, validate_events


def shift_stop(events: list[Event], event_id: str, delta_ms: int) -> list[Event]:
    """Return a new event list with one stop timestamp shifted.

    This changes only the recorded schedule. It does not rerun a model or infer
    what an agent would have done under the new timing.
    """
    if not isinstance(delta_ms, int) or isinstance(delta_ms, bool):
        raise InputError("delta_ms must be an integer")
    matches = [event for event in events if event.event_id == event_id]
    if not matches:
        raise InputError(f"No event has event_id {event_id!r}")
    target = matches[0]
    if target.event_type != "interrupt" or target.data.get("kind") != "stop":
        raise InputError(f"Event {event_id!r} is not a stop interrupt")
    new_t_ms = target.t_ms + delta_ms
    if new_t_ms < 0:
        raise InputError(f"Shift would produce negative t_ms {new_t_ms}")

    shifted: list[Event] = []
    for event in events:
        if event.event_id == event_id:
            data = deepcopy(event.data)
            data["t_ms"] = new_t_ms
            shifted.append(Event(event.event_id, event.event_type, new_t_ms, data, event.line_number))
        else:
            shifted.append(Event(event.event_id, event.event_type, event.t_ms, deepcopy(event.data), event.line_number))

    # Moving a stop across another event is the point of a counterfactual
    # shift. Stable sorting keeps the emitted JSONL valid and deterministic.
    shifted.sort(key=lambda event: event.t_ms)
    # A shifted schedule must still be a valid trace: explicit stop_ack/resume
    # references and metadata ordering cannot silently become inconsistent.
    return validate_events(shifted)


def write_trace(events: list[Event], path: str | Path) -> None:
    output = Path(path)
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(canonical_trace_text(events), encoding="utf-8", newline="\n")
    except OSError as exc:
        raise InputError(f"Cannot write shifted trace {path}: {exc}") from exc
