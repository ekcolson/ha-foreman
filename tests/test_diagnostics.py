"""Tests for the diagnostics download."""

import json

from custom_components.foreman.diagnostics import async_get_config_entry_diagnostics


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
