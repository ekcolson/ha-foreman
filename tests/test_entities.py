"""Tests for sensor and binary_sensor entities."""

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE

from custom_components.foreman.ssh import ConnectFailed

COUNTS = {"working": "1", "waiting": "1", "idle": "1", "done": "0", "agents": "3"}


async def _setup(hass, entry):
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _refresh(hass, entry):
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_counts(hass, entry, mock_run):
    await _setup(hass, entry)
    for key, value in COUNTS.items():
        assert hass.states.get(f"sensor.work_1_{key}").state == value, key


async def test_by_tool_attribute(hass, entry, mock_run):
    await _setup(hass, entry)
    attrs = hass.states.get("sensor.work_1_agents").attributes
    assert attrs["by_tool"] == {"claude": 2, "codex": 1}


async def test_no_leaky_attributes(hass, entry, mock_run):
    await _setup(hass, entry)
    states = [s for s in hass.states.async_all() if "work_1" in s.entity_id]
    assert len(states) == 7
    text = repr([(s.state, dict(s.attributes)) for s in states])
    for leak in ("/home/you", "w1:p1", "0000", "secret-title", "127.0.0.1"):
        assert leak not in text


async def test_needs_attention_on(hass, entry, mock_run):
    await _setup(hass, entry)
    assert hass.states.get("binary_sensor.work_1_needs_attention").state == STATE_ON


async def test_needs_attention_off(hass, entry, mock_run):
    mock_run.return_value = '{"result":{"agents":[{"agent":"claude","agent_status":"idle"}]}}'
    await _setup(hass, entry)
    assert hass.states.get("binary_sensor.work_1_needs_attention").state == STATE_OFF


async def test_unavailable_on_failure(hass, entry, mock_run):
    await _setup(hass, entry)
    mock_run.side_effect = ConnectFailed("x")
    await _refresh(hass, entry)
    for key in COUNTS:
        assert hass.states.get(f"sensor.work_1_{key}").state == STATE_UNAVAILABLE
    assert hass.states.get("binary_sensor.work_1_needs_attention").state == STATE_UNAVAILABLE
    assert hass.states.get("binary_sensor.work_1_reachable").state == STATE_OFF


async def test_reachable_on(hass, entry, mock_run):
    await _setup(hass, entry)
    assert hass.states.get("binary_sensor.work_1_reachable").state == STATE_ON


async def test_zero_when_server_not_running(hass, entry, mock_run):
    mock_run.return_value = '{"error":{"code":"server_not_running","message":"x"}}'
    await _setup(hass, entry)
    for key in COUNTS:
        assert hass.states.get(f"sensor.work_1_{key}").state == "0"
    assert hass.states.get("binary_sensor.work_1_reachable").state == STATE_ON


async def test_device_info(hass, entry, mock_run):
    from homeassistant.helpers import device_registry as dr

    await _setup(hass, entry)
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 1
    device = devices[0]
    assert ("foreman", entry.entry_id) in device.identifiers
    assert device.name == "Work 1"
    assert device.manufacturer == "Foreman"
