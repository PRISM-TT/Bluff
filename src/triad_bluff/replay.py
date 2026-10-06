"""Explicitly projected public and seat-private replay artifacts."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def public_replay(state: Any) -> dict[str, Any]:
    return {
        "ruleset": state.config.ruleset_version,
        "events": list(state.public_history),
        "outcome": state.outcome.to_dict() if state.outcome else None,
    }


def private_replay(state: Any, seat: int) -> dict[str, Any]:
    return {
        "ruleset": state.config.ruleset_version,
        "seat": seat,
        "events": list(state.public_history) + list(state.private_history[seat]),
        "outcome": state.outcome.to_dict() if state.outcome else None,
    }


def organizer_trace(state: Any) -> dict[str, Any]:
    return {
        "ruleset": state.config.ruleset_version,
        "config": state.config.to_dict(),
        "seed": state.seed,
        "public_events": list(state.public_history),
        "private_events": state.private_history,
        "accepted_actions": list(state.trace),
        "outcome": state.outcome.to_dict() if state.outcome else None,
    }


def atomic_write_json(path: str | Path, payload: dict[str, Any]) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(f".{destination.name}.tmp-{os.getpid()}")
    temp.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    os.replace(temp, destination)
