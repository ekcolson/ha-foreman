"""Reduce agent-list output to counts.

Only each agent's tool and state survive parsing. Everything else in the
output (working directories, session and pane IDs, terminal titles) is
dropped here and never stored.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from typing import Any

from .const import STATES

GENERIC_FORMAT = "foreman/1"
SESSION_FORMAT = "foreman-session/1"
SESSION_ENDED = "ended"
MAX_SESSION_ID = 64

# Bounds on what a target can make us store or do.
MAX_TOOLS = 20
MAX_TOOL_NAME = 64
OTHER_TOOL = "other"
MAX_DECODE_ATTEMPTS = 20

_HERDR_STATES = {
    "working": "working",
    "blocked": "waiting",
    "idle": "idle",
    "done": "done",
}


class ParseError(Exception):
    """The output was not a recognised agent list."""


@dataclass(frozen=True)
class AgentSummary:
    """Agent counts for one target."""

    counts: dict[str, int]
    by_tool: dict[str, int]

    @property
    def total(self) -> int:
        """Return the number of agents."""
        return sum(self.counts.values())


def _summarise(pairs: list[tuple[str, str]]) -> AgentSummary:
    counts = dict.fromkeys(STATES, 0)
    tools: Counter[str] = Counter()
    for tool, state in pairs:
        counts[state] += 1
        tools[tool[:MAX_TOOL_NAME]] += 1
    by_tool = dict(tools.most_common(MAX_TOOLS))
    rest = sum(tools.values()) - sum(by_tool.values())
    if rest:
        by_tool[OTHER_TOOL] = by_tool.get(OTHER_TOOL, 0) + rest
    return AgentSummary(counts=counts, by_tool=by_tool)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _decode(stdout: str) -> dict[str, Any]:
    """Decode the first JSON object in the output, skipping banner text."""
    decoder = json.JSONDecoder()
    start = stdout.find("{")
    if start < 0:
        raise ParseError("no JSON object in output")
    for _ in range(MAX_DECODE_ATTEMPTS):
        try:
            data, _ = decoder.raw_decode(stdout, start)
        except json.JSONDecodeError, RecursionError:
            data = None
        if isinstance(data, dict):
            return data
        start = stdout.find("{", start + 1)
        if start < 0:
            break
    raise ParseError("no valid JSON object in output")


def _agent_list(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise ParseError("agents is not a list")
    if not all(isinstance(item, dict) for item in value):
        raise ParseError("an agent entry is not an object")
    return value


@dataclass(frozen=True)
class SessionEvent:
    """One session's current state, pushed when it changes (foreman-session/1)."""

    session: str
    tool: str
    state: str  # one of STATES, or SESSION_ENDED
    seq: int


def _session_event(data: dict[str, Any]) -> SessionEvent:
    session = _text(data.get("session"))
    if session is None or len(session) > MAX_SESSION_ID:
        raise ParseError("bad session id")
    seq = data.get("seq")
    if not isinstance(seq, int) or isinstance(seq, bool):
        raise ParseError("bad seq")
    state = _text(data.get("state"))
    if state != SESSION_ENDED and state not in STATES:
        state = "unknown"
    tool = (_text(data.get("tool")) or "unknown")[:MAX_TOOL_NAME]
    return SessionEvent(session=session, tool=tool, state=state, seq=seq)


def parse_push(body: str) -> AgentSummary | SessionEvent:
    """Parse a push body: a whole agent list, or one session's state."""
    data = _decode(body)
    if data.get("format") == SESSION_FORMAT:
        return _session_event(data)
    return _from_data(data)


def parse_output(stdout: str) -> AgentSummary:
    """Parse herdr `agent list` output or the generic foreman/1 format."""
    return _from_data(_decode(stdout))


def summarise_states(pairs: list[tuple[str, str]]) -> AgentSummary:
    """Build a summary from (tool, state) pairs."""
    return _summarise(pairs)


def _from_data(data: dict[str, Any]) -> AgentSummary:
    if "format" in data:
        if data["format"] != GENERIC_FORMAT:
            raise ParseError("unsupported format version")
        pairs = []
        for agent in _agent_list(data.get("agents")):
            state = _text(agent.get("state"))
            pairs.append(
                (_text(agent.get("tool")) or "unknown", state if state in STATES else "unknown")
            )
        return _summarise(pairs)

    result = data.get("result")
    if isinstance(result, dict) and "agents" in result:
        return _summarise(
            [
                (
                    _text(agent.get("agent")) or "unknown",
                    _HERDR_STATES.get(_text(agent.get("agent_status")) or "", "unknown"),
                )
                for agent in _agent_list(result["agents"])
            ]
        )

    error = data.get("error")
    if isinstance(error, dict):
        if error.get("code") == "server_not_running":
            return _summarise([])
        raise ParseError("herdr returned an error")

    raise ParseError("unrecognised output")
