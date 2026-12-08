"""Tests for push targets: the coordinator, the webhook and staleness."""

from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant.const import CONF_NAME
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.foreman.const import (
    CONF_STALE_AFTER,
    CONF_TYPE,
    CONF_WEBHOOK_ID,
    DOMAIN,
    TYPE_PUSH,
)
from custom_components.foreman.coordinator import ForemanPushCoordinator, empty_summary
from custom_components.foreman.model import parse_output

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
