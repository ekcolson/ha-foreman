"""Tests for the config and options flows."""

from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_NAME
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.foreman.const import (
    CONF_SCAN_INTERVAL,
    CONF_STALE_AFTER,
    CONF_TYPE,
    CONF_WEBHOOK_ID,
    DOMAIN,
    TYPE_PUSH,
)
from custom_components.foreman.model import ParseError
from custom_components.foreman.ssh import CommandFailed, ConnectFailed

from .conftest import FIXTURE_TEXT, make_key_text, make_public_key_line

HOST_KEY = make_public_key_line()
FINGERPRINT = "SHA256:abc123"


def _user_input(
    command: str = "herdr agent list",
    key: str | None = None,
    key_file: str | None = None,
    pasted: bool = True,
    name: str = "Work 1",
) -> dict:
    data = {
        "name": name,
        "host": "192.0.2.10",
        "port": 22,
        "username": "agent",
        "advanced": {"command": command},
    }
    if pasted:
        data["private_key"] = key or make_key_text()
    if key_file is not None:
        data["private_key_file"] = key_file
    return data


@pytest.fixture
def flow_ssh():
    """Patch the flow's SSH calls."""
    with (
        patch(
            "custom_components.foreman.config_flow.fetch_host_key",
            new=AsyncMock(return_value=(HOST_KEY, FINGERPRINT)),
        ) as fetch,
        patch(
            "custom_components.foreman.config_flow.run_command",
            new=AsyncMock(return_value=FIXTURE_TEXT),
        ) as run,
    ):
        yield fetch, run


async def _start(hass, user_input):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "ssh"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "ssh"
    return await hass.config_entries.flow.async_configure(result["flow_id"], user_input)


async def test_menu_offers_ssh_and_push(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["ssh", "push"]


async def _push_flow(hass, name="Laptop"):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "push"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "push"
    return await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_NAME: name})


async def test_push_flow_creates_entry(hass):
    result = await _push_flow(hass)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Laptop"
    data = result["data"]
    assert data[CONF_TYPE] == TYPE_PUSH
    hook = data[CONF_WEBHOOK_ID]
    assert len(hook) >= 32
    await hass.async_block_till_done()
    notes = hass.states.async_all("persistent_notification")
    messages = [n.attributes.get("message", "") for n in notes]
    if not messages:  # persistent notifications live outside the state machine
        from homeassistant.components.persistent_notification import (
            _async_get_or_create_notifications,
        )

        messages = [n["message"] for n in _async_get_or_create_notifications(hass).values()]
    assert any(f"/api/webhook/{hook}" in m for m in messages)


async def test_push_options_stale_after(hass):
    result = await _push_flow(hass)
    entry = result["result"]
    await hass.async_block_till_done()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert CONF_STALE_AFTER in result["data_schema"].schema
    assert (
        f"/api/webhook/{entry.data[CONF_WEBHOOK_ID]}" in result["description_placeholders"]["path"]
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_STALE_AFTER: 600}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {CONF_STALE_AFTER: 600}


async def test_push_options_out_of_range_rejected(hass):
    entry = (await _push_flow(hass))["result"]
    await hass.async_block_till_done()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(result["flow_id"], {CONF_STALE_AFTER: 30})


async def test_options_reload_keeps_webhook(hass, hass_client_no_auth, caplog, freezer):
    entry = (await _push_flow(hass))["result"]
    await hass.async_block_till_done()
    old_coordinator = entry.runtime_data
    result = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(result["flow_id"], {CONF_STALE_AFTER: 600})
    await hass.async_block_till_done()
    assert entry.runtime_data is not old_coordinator
    client = await hass_client_no_auth()
    resp = await client.post(f"/api/webhook/{entry.data[CONF_WEBHOOK_ID]}", data=FIXTURE_TEXT)
    assert resp.status == 200
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.laptop_reachable").state == "on"
    assert "already" not in caplog.text.lower()
    # The new stale time is in force: still reachable at 300 s, gone at 601 s.
    freezer.tick(timedelta(seconds=300))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.laptop_reachable").state == "on"
    freezer.tick(timedelta(seconds=301))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.laptop_reachable").state == "off"


async def test_happy_path_creates_entry(hass, flow_ssh, mock_run):
    result = await _start(hass, _user_input())
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "host_key"
    assert result["description_placeholders"]["fingerprint"] == FINGERPRINT
    assert result["description_placeholders"]["key_file"] == "ssh_host_ed25519_key.pub"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Work 1"
    assert result["data"]["host_key"] == HOST_KEY
    assert result["data"]["command"] == "herdr agent list"
    assert result["data"]["host"] == "192.0.2.10"
    assert "advanced" not in result["data"]
    await hass.async_block_till_done()


async def test_confirm_runs_with_pinned_key(hass, flow_ssh, mock_run):
    _, run = flow_ssh
    result = await _start(hass, _user_input())
    await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert run.call_args.kwargs["host_key"] == HOST_KEY
    await hass.async_block_till_done()


async def test_invalid_key(hass, flow_ssh):
    result = await _start(hass, _user_input(key="not a key"))
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"private_key": "invalid_key"}
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_cannot_connect_on_fetch(hass, flow_ssh):
    fetch, _ = flow_ssh
    fetch.side_effect = ConnectFailed("x")
    result = await _start(hass, _user_input())
    assert result["errors"] == {"base": "cannot_connect"}


async def _confirm_error(hass, flow_ssh, exc):
    _, run = flow_ssh
    run.side_effect = exc
    result = await _start(hass, _user_input())
    return await hass.config_entries.flow.async_configure(result["flow_id"], {})


async def test_cannot_connect_on_confirm(hass, flow_ssh):
    result = await _confirm_error(hass, flow_ssh, ConnectFailed("x"))
    assert result["errors"] == {"base": "cannot_connect"}


async def test_command_failed_on_confirm(hass, flow_ssh):
    result = await _confirm_error(hass, flow_ssh, CommandFailed(127))
    assert result["errors"] == {"base": "command_failed"}


async def test_bad_output_on_confirm(hass, flow_ssh):
    _, run = flow_ssh
    run.return_value = "garbage"
    result = await _start(hass, _user_input())
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["errors"] == {"base": "bad_output"}


async def test_parse_error_on_confirm(hass, flow_ssh):
    result = await _confirm_error(hass, flow_ssh, ParseError("x"))
    assert result["errors"] == {"base": "bad_output"}


async def _create(hass, command="herdr agent list"):
    result = await _start(hass, _user_input(command=command))
    return await hass.config_entries.flow.async_configure(result["flow_id"], {})


async def test_duplicate_aborts(hass, flow_ssh, mock_run):
    await _create(hass)
    await hass.async_block_till_done()
    result = await _start(hass, _user_input())
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_same_host_different_command_ok(hass, flow_ssh, mock_run):
    first = await _create(hass, command="container-a")
    await hass.async_block_till_done()
    second = await _create(hass, command="container-b")
    await hass.async_block_till_done()
    assert first["type"] is FlowResultType.CREATE_ENTRY
    assert second["type"] is FlowResultType.CREATE_ENTRY
    assert len(hass.config_entries.async_entries(DOMAIN)) == 2


async def test_options_flow(hass, entry, mock_run):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL: 60}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {CONF_SCAN_INTERVAL: 60}


async def test_options_out_of_range_rejected(hass, entry, mock_run):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_SCAN_INTERVAL: 5}
        )


def _write_key(tmp_path, text: str | None = None) -> str:
    path = tmp_path / "foreman"
    path.write_text(text if text is not None else make_key_text())
    return str(path)


async def test_key_file_creates_entry_with_path(hass, flow_ssh, mock_run, tmp_path):
    _, run = flow_ssh
    key_path = _write_key(tmp_path)
    result = await _start(hass, _user_input(key_file=key_path, pasted=False))
    assert result["step_id"] == "host_key"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["private_key_file"] == key_path
    assert "private_key" not in result["data"]
    assert run.call_args.kwargs["private_key"] == (tmp_path / "foreman").read_text()
    await hass.async_block_till_done()


async def test_no_key_given(hass, flow_ssh):
    result = await _start(hass, _user_input(pasted=False))
    assert result["errors"] == {"base": "key_required"}


async def test_both_keys_given(hass, flow_ssh, tmp_path):
    result = await _start(hass, _user_input(key_file=_write_key(tmp_path)))
    assert result["errors"] == {"base": "key_conflict"}


async def test_key_file_missing(hass, flow_ssh, tmp_path):
    result = await _start(hass, _user_input(key_file=str(tmp_path / "nope"), pasted=False))
    assert result["errors"] == {"private_key_file": "key_file_unreadable"}


async def test_key_file_relative_path_rejected(hass, flow_ssh, tmp_path):
    _write_key(tmp_path)
    result = await _start(hass, _user_input(key_file="foreman", pasted=False))
    assert result["errors"] == {"private_key_file": "key_file_unreadable"}


async def test_key_file_invalid_content(hass, flow_ssh, tmp_path):
    path = _write_key(tmp_path, "not a key")
    result = await _start(hass, _user_input(key_file=path, pasted=False))
    assert result["errors"] == {"private_key_file": "invalid_key"}


async def test_push_blank_name_refused(hass):
    result = await _push_flow(hass, name="   ")
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_NAME: "name_required"}
    assert hass.config_entries.async_entries(DOMAIN) == []


async def test_ssh_blank_name_refused(hass, flow_ssh):
    fetch, run = flow_ssh
    result = await _start(hass, _user_input(name="  "))
    assert result["type"] is FlowResultType.FORM
    assert result["errors"][CONF_NAME] == "name_required"
    fetch.assert_not_called()
    run.assert_not_called()
