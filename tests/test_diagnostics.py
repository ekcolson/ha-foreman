"""Tests for the diagnostics download."""

import json

from custom_components.foreman.diagnostics import async_get_config_entry_diagnostics


async def test_diagnostics_redacts_key_file(hass, entry_data, mock_run, tmp_path):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    key_path = tmp_path / "client-secret-name"
    key_path.write_text(entry_data.pop("private_key"))
    entry_data["private_key_file"] = str(key_path)
    entry = MockConfigEntry(domain="foreman", title="Work 1", data=entry_data, unique_id="u")
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    text = json.dumps(await async_get_config_entry_diagnostics(hass, entry))
    assert "client-secret-name" not in text


async def test_diagnostics_redacted(hass, entry, mock_run):
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    diag = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(diag)

    for secret in (
        entry.data["private_key"].strip().splitlines()[1],
        entry.data["host_key"].split()[1],
        "127.0.0.1",
        '"agent"',
        "herdr agent list",
        "Work 1",
    ):
        assert secret not in text, secret
    assert diag["last_update_success"] is True
    assert diag["summary"]["counts"]["working"] == 1
    assert diag["summary"]["by_tool"] == {"claude": 2, "codex": 1}


async def test_diagnostics_redact_webhook_id(hass):
    from homeassistant.const import CONF_NAME
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.foreman.const import CONF_TYPE, CONF_WEBHOOK_ID, TYPE_PUSH

    hook = "secret-webhook-id-0123456789abcdef"
    entry = MockConfigEntry(
        domain="foreman",
        title="Laptop",
        unique_id=hook,
        data={CONF_NAME: "Laptop", CONF_TYPE: TYPE_PUSH, CONF_WEBHOOK_ID: hook},
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    text = json.dumps(await async_get_config_entry_diagnostics(hass, entry))
    assert hook not in text
