"""Tests for per-session push events (foreman-session/1)."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from homeassistant.const import STATE_OFF, STATE_ON

from custom_components.foreman.coordinator import ForemanPushCoordinator
from custom_components.foreman.model import (
    MAX_SESSION_ID,
    ParseError,
    SessionEvent,
    parse_output,
    parse_push,
)

from .conftest import FIXTURE_TEXT
from .test_push import _post, _setup, _state, push_entry


def event(session="s1", state="working", seq=1, tool="claude") -> str:
    return json.dumps(
        {
            "format": "foreman-session/1",
            "session": session,
            "tool": tool,
            "state": state,
            "seq": seq,
        }
    )


# --- Parsing -----------------------------------------------------------------


def test_parse_push_session_event():
    ev = parse_push(event(state="waiting", seq=7))
    assert ev == SessionEvent(session="s1", tool="claude", state="waiting", seq=7)


def test_parse_push_snapshot_still_works():
    summary = parse_push(FIXTURE_TEXT)
    assert summary == parse_output(FIXTURE_TEXT)


def test_parse_push_ended():
    assert parse_push(event(state="ended")).state == "ended"


def test_unknown_state_becomes_unknown():
    assert parse_push(event(state="dancing")).state == "unknown"


def test_missing_tool_is_unknown():
    body = '{"format":"foreman-session/1","session":"a","state":"idle","seq":1}'
    assert parse_push(body).tool == "unknown"


@pytest.mark.parametrize(
    "body",
    [
        '{"format":"foreman-session/1","state":"idle","seq":1}',
        '{"format":"foreman-session/1","session":"","state":"idle","seq":1}',
        '{"format":"foreman-session/1","session":5,"state":"idle","seq":1}',
        '{"format":"foreman-session/1","session":"a","state":"idle"}',
        '{"format":"foreman-session/1","session":"a","state":"idle","seq":"1"}',
        '{"format":"foreman-session/1","session":"a","state":"idle","seq":true}',
        '{"format":"foreman-session/2","session":"a","state":"idle","seq":1}',
        json.dumps(
            {"format": "foreman-session/1", "session": "x" * (MAX_SESSION_ID + 1), "seq": 1}
        ),
    ],
)
def test_bad_session_events(body):
    with pytest.raises(ParseError):
        parse_push(body)


# --- Coordinator -------------------------------------------------------------


@pytest.fixture
def coordinator(hass):
    return ForemanPushCoordinator(hass, push_entry(hass))


def ev(session="s1", state="working", seq=1, tool="claude") -> SessionEvent:
    return SessionEvent(session=session, tool=tool, state=state, seq=seq)


async def test_event_counts_sessions(coordinator):
    coordinator.push_event(ev("a", "working"))
    coordinator.push_event(ev("b", "waiting"))
    assert coordinator.last_update_success is True
    assert coordinator.data.counts["working"] == 1
    assert coordinator.data.counts["waiting"] == 1
    assert coordinator.data.by_tool == {"claude": 2}


async def test_event_updates_and_ends(coordinator):
    coordinator.push_event(ev("a", "working", 1))
    coordinator.push_event(ev("a", "done", 2))
    assert coordinator.data.counts["working"] == 0
    assert coordinator.data.counts["done"] == 1
    coordinator.push_event(ev("a", "ended", 3))
    assert coordinator.data.total == 0
    assert coordinator.last_update_success is True


async def test_older_seq_does_not_change_state(coordinator):
    coordinator.push_event(ev("a", "done", 5))
    coordinator.push_event(ev("a", "working", 4))
    assert coordinator.data.counts["done"] == 1
    assert coordinator.data.counts["working"] == 0


async def test_ended_for_unknown_session_is_harmless(coordinator):
    coordinator.push_event(ev("zzz", "ended"))
    assert coordinator.data.total == 0
    assert coordinator.last_update_success is True


async def test_quiet_session_expires(coordinator):
    coordinator.push_event(ev("a", "working"))
    t = coordinator.last_push
    coordinator.push_event(ev("b", "idle"))
    coordinator._sessions["a"].seen = t - timedelta(seconds=200)
    coordinator.check_stale(t + timedelta(seconds=1))
    assert coordinator.data.total == 1
    assert coordinator.data.counts["idle"] == 1
    assert coordinator.last_update_success is True


async def test_session_cap(coordinator):
    from custom_components.foreman.coordinator import MAX_SESSIONS

    for i in range(MAX_SESSIONS):
        assert coordinator.push_event(ev(f"s{i}", "idle")) is True
    assert coordinator.push_event(ev("one-too-many", "idle")) is False
    assert coordinator.data.total == MAX_SESSIONS
    # Known sessions still update.
    assert coordinator.push_event(ev("s0", "working", 2)) is True


async def test_snapshot_clears_sessions(coordinator):
    coordinator.push_event(ev("a", "working"))
    coordinator.push(parse_output('{"result":{"agents":[]}}'))
    assert coordinator.data.total == 0
    coordinator.push_event(ev("b", "idle"))
    assert coordinator.data.total == 1


# --- Webhook -----------------------------------------------------------------


async def test_webhook_session_events(hass, hass_client_no_auth):
    entry = push_entry(hass)
    await _setup(hass, entry)
    client = await hass_client_no_auth()
    assert await _post(client, event("a", "working", 1)) == 200
    await hass.async_block_till_done()
    assert _state(hass, "binary_sensor.laptop_reachable") == STATE_ON
    assert _state(hass, "sensor.laptop_working") == "1"
    assert await _post(client, event("a", "waiting", 2)) == 200
    await hass.async_block_till_done()
    assert _state(hass, "sensor.laptop_working") == "0"
    assert _state(hass, "binary_sensor.laptop_needs_attention") == STATE_ON
    assert await _post(client, event("a", "ended", 3)) == 200
    await hass.async_block_till_done()
    assert _state(hass, "sensor.laptop_agents") == "0"
    assert _state(hass, "binary_sensor.laptop_needs_attention") == STATE_OFF


async def test_webhook_rejects_bad_session_event(hass, hass_client_no_auth, caplog):
    entry = push_entry(hass)
    await _setup(hass, entry)
    client = await hass_client_no_auth()
    body = '{"format":"foreman-session/1","session":"secret-session","seq":"x"}'
    assert await _post(client, body) == 400
    assert "secret-session" not in caplog.text


async def test_webhook_session_cap_answers_400(hass, hass_client_no_auth):
    from custom_components.foreman.coordinator import MAX_SESSIONS

    entry = push_entry(hass)
    await _setup(hass, entry)
    client = await hass_client_no_auth()
    for i in range(MAX_SESSIONS):
        assert await _post(client, event(f"s{i}", "idle")) == 200
    assert await _post(client, event("extra", "idle")) == 400
