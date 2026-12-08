"""Tests for setup, the coordinator and the host-key repair issue."""

from datetime import timedelta

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import issue_registry as ir

from custom_components.foreman.const import CONF_SCAN_INTERVAL, DOMAIN
from custom_components.foreman.model import ParseError
from custom_components.foreman.ssh import CommandFailed, ConnectFailed, HostKeyMismatch

from .conftest import FIXTURE_TEXT


async def _setup(hass, entry):
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_setup_and_first_refresh(hass, entry, mock_run):
    await _setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.data.total == 3


async def test_runs_configured_command(hass, entry, mock_run):
    await _setup(hass, entry)
    kwargs = mock_run.call_args.kwargs
    assert kwargs["command"] == "herdr agent list"
    assert kwargs["host"] == "127.0.0.1"
    assert kwargs["host_key"] == entry.data["host_key"]


async def test_connect_failed_marks_update_failed(hass, entry, mock_run):
    await _setup(hass, entry)
    mock_run.side_effect = ConnectFailed("connection failed: OSError")
    await entry.runtime_data.async_refresh()
    assert entry.runtime_data.last_update_success is False


async def test_command_failed_logs_status_only(hass, entry, mock_run, caplog):
    await _setup(hass, entry)
    mock_run.side_effect = CommandFailed(127)
    await entry.runtime_data.async_refresh()
    assert entry.runtime_data.last_update_success is False
    assert "127" in caplog.text
    assert "not found" not in caplog.text


async def test_parse_error_marks_update_failed(hass, entry, mock_run):
    await _setup(hass, entry)
    mock_run.return_value = "garbage"
    await entry.runtime_data.async_refresh()
    assert entry.runtime_data.last_update_success is False


async def test_parse_error_from_parser_is_caught(hass, entry, mock_run):
    await _setup(hass, entry)
    mock_run.side_effect = ParseError("x")
    await entry.runtime_data.async_refresh()
    assert entry.runtime_data.last_update_success is False


async def test_host_key_mismatch_creates_issue(hass, entry, mock_run):
    await _setup(hass, entry)
    mock_run.side_effect = HostKeyMismatch("mismatch")
    await entry.runtime_data.async_refresh()
    registry = ir.async_get(hass)
    assert registry.async_get_issue(DOMAIN, f"host_key_mismatch_{entry.entry_id}") is not None


async def test_issue_cleared_after_success(hass, entry, mock_run):
    await _setup(hass, entry)
    mock_run.side_effect = HostKeyMismatch("mismatch")
    await entry.runtime_data.async_refresh()
    mock_run.side_effect = None
    mock_run.return_value = FIXTURE_TEXT
    await entry.runtime_data.async_refresh()
    registry = ir.async_get(hass)
    assert registry.async_get_issue(DOMAIN, f"host_key_mismatch_{entry.entry_id}") is None


async def test_issue_removed_when_entry_deleted(hass, entry, mock_run):
    await _setup(hass, entry)
    mock_run.side_effect = HostKeyMismatch("mismatch")
    await entry.runtime_data.async_refresh()
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    registry = ir.async_get(hass)
    assert registry.async_get_issue(DOMAIN, f"host_key_mismatch_{entry.entry_id}") is None


async def test_unload(hass, entry, mock_run):
    await _setup(hass, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_default_interval(hass, entry, mock_run):
    await _setup(hass, entry)
    assert entry.runtime_data.update_interval == timedelta(seconds=30)


async def test_options_change_sets_interval(hass, entry, mock_run):
    await _setup(hass, entry)
    hass.config_entries.async_update_entry(entry, options={CONF_SCAN_INTERVAL: 60})
    await hass.async_block_till_done()
    assert entry.runtime_data.update_interval == timedelta(seconds=60)
