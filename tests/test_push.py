"""Tests for push targets: the coordinator, the webhook and staleness."""

from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_NAME, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.foreman.const import (
    CONF_STALE_AFTER,
    CONF_TYPE,
    CONF_WEBHOOK_ID,
    DOMAIN,
    TYPE_PUSH,
)
from custom_components.foreman.coordinator import ForemanPushCoordinator, empty_summary
from custom_components.foreman.model import parse_output
from custom_components.foreman.ssh import MAX_OUTPUT

from .conftest import FIXTURE_TEXT


def push_entry(hass, name: str = "Laptop", hook: str = "test-hook", options=None):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=name,
        unique_id=hook,
        data={CONF_NAME: name, CONF_TYPE: TYPE_PUSH, CONF_WEBHOOK_ID: hook},
        options=options or {},
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def push(hass):
    return push_entry(hass)


async def test_push_coordinator_starts_stale(hass, push):
    coordinator = ForemanPushCoordinator(hass, push)
    assert coordinator.last_update_success is False
    assert coordinator.data == empty_summary()


async def test_push_marks_fresh(hass, push):
    coordinator = ForemanPushCoordinator(hass, push)
    coordinator.push(parse_output(FIXTURE_TEXT))
    assert coordinator.last_update_success is True
    assert coordinator.data.counts["working"] == 1
    assert coordinator.data.counts["waiting"] == 1


async def test_check_stale(hass, push):
    coordinator = ForemanPushCoordinator(hass, push)
    coordinator.push(parse_output(FIXTURE_TEXT))
    t = coordinator.last_push
    coordinator.check_stale(t + timedelta(seconds=179))
    assert coordinator.last_update_success is True
    coordinator.check_stale(t + timedelta(seconds=181))
    assert coordinator.last_update_success is False
    coordinator.push(parse_output(FIXTURE_TEXT))
    assert coordinator.last_update_success is True


async def test_stale_after_option(hass):
    entry = push_entry(hass, options={CONF_STALE_AFTER: 60})
    coordinator = ForemanPushCoordinator(hass, entry)
    assert coordinator.stale_after == 60
    coordinator.push(parse_output(FIXTURE_TEXT))
    coordinator.check_stale(coordinator.last_push + timedelta(seconds=61))
    assert coordinator.last_update_success is False


async def test_check_stale_before_any_push_stays_stale(hass, push):
    coordinator = ForemanPushCoordinator(hass, push)
    coordinator.check_stale(dt_util.utcnow())
    assert coordinator.last_update_success is False


# --- Webhook and entry setup -------------------------------------------------

EMPTY_HERDR = '{"id":1,"result":{"type":"agent_list","agents":[]}}'


async def _setup(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _post(client, body: bytes | str, hook: str = "test-hook") -> int:
    data = body.encode() if isinstance(body, str) else body
    resp = await client.post(f"/api/webhook/{hook}", data=data)
    return resp.status


def _state(hass, entity_id: str) -> str:
    return hass.states.get(entity_id).state


async def test_stale_after_setup_until_first_post(hass, push, hass_client_no_auth):
    await _setup(hass, push)
    assert _state(hass, "binary_sensor.laptop_reachable") == STATE_OFF
    assert _state(hass, "sensor.laptop_working") == STATE_UNAVAILABLE
    client = await hass_client_no_auth()
    assert await _post(client, FIXTURE_TEXT) == 200
    await hass.async_block_till_done()
    assert _state(hass, "binary_sensor.laptop_reachable") == STATE_ON
    assert _state(hass, "sensor.laptop_working") == "1"


async def test_foreman1_body_accepted(hass, push, hass_client_no_auth):
    await _setup(hass, push)
    client = await hass_client_no_auth()
    body = '{"format": "foreman/1", "agents": [{"tool": "x", "state": "waiting"}]}'
    assert await _post(client, body) == 200
    await hass.async_block_till_done()
    assert _state(hass, "sensor.laptop_waiting") == "1"
    assert _state(hass, "binary_sensor.laptop_needs_attention") == STATE_ON


async def test_empty_agent_list_is_reachable(hass, push, hass_client_no_auth):
    await _setup(hass, push)
    client = await hass_client_no_auth()
    assert await _post(client, EMPTY_HERDR) == 200
    await hass.async_block_till_done()
    assert _state(hass, "binary_sensor.laptop_reachable") == STATE_ON
    for key in ("working", "waiting", "idle", "done", "agents"):
        assert _state(hass, f"sensor.laptop_{key}") == "0", key


async def test_bad_bodies_rejected(hass, push, hass_client_no_auth, caplog):
    await _setup(hass, push)
    client = await hass_client_no_auth()
    assert await _post(client, FIXTURE_TEXT) == 200
    await hass.async_block_till_done()
    caplog.clear()
    for body in (b"", b"not json secret-body", b"\xff\xfe", b"x" * (MAX_OUTPUT + 1)):
        assert await _post(client, body) == 400, body[:20]
    await hass.async_block_till_done()
    assert _state(hass, "sensor.laptop_working") == "1"
    assert _state(hass, "binary_sensor.laptop_reachable") == STATE_ON
    assert not [r for r in caplog.records if r.levelname == "ERROR"]
    assert "secret-body" not in caplog.text


async def test_goes_stale_without_posts(hass, push, hass_client_no_auth, freezer):
    await _setup(hass, push)
    client = await hass_client_no_auth()
    assert await _post(client, FIXTURE_TEXT) == 200
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=181))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert _state(hass, "binary_sensor.laptop_reachable") == STATE_OFF
    assert _state(hass, "sensor.laptop_working") == STATE_UNAVAILABLE


async def test_unload_unregisters_webhook(hass, push, hass_client_no_auth):
    await _setup(hass, push)
    coordinator = push.runtime_data
    assert await hass.config_entries.async_unload(push.entry_id)
    await hass.async_block_till_done()
    client = await hass_client_no_auth()
    await _post(client, FIXTURE_TEXT)
    await hass.async_block_till_done()
    assert coordinator.last_push is None


async def test_two_push_targets_independent(hass, hass_client_no_auth):
    a = push_entry(hass, "Laptop", "hook-a")
    b = push_entry(hass, "Spare", "hook-b")
    await _setup(hass, a)  # loading the integration sets up every Foreman entry
    assert b.state is ConfigEntryState.LOADED
    client = await hass_client_no_auth()
    assert await _post(client, FIXTURE_TEXT, "hook-a") == 200
    await hass.async_block_till_done()
    assert _state(hass, "sensor.laptop_working") == "1"
    assert _state(hass, "sensor.spare_working") == STATE_UNAVAILABLE
