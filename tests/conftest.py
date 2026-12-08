"""Shared test fixtures."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from unittest.mock import AsyncMock, patch

import asyncssh
import pytest
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT, CONF_USERNAME
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.foreman.const import (
    CONF_COMMAND,
    CONF_HOST_KEY,
    CONF_PRIVATE_KEY,
    DEFAULT_COMMAND,
    DOMAIN,
)


@dataclass
class ServerControls:
    """What the fake SSH server replies with, and what it saw."""

    stdout: str = '{"result":{"agents":[]}}'
    exit_status: int = 0
    delay: float = 0.0
    commands: list[str] = field(default_factory=list)


@dataclass
class SSHServerInfo:
    port: int
    host_key: str
    client_key: str
    controls: ServerControls


def make_key_text() -> str:
    """Return a new unencrypted OpenSSH ed25519 private key."""
    return asyncssh.generate_private_key("ssh-ed25519").export_private_key().decode()


def make_public_key_line() -> str:
    """Return a new OpenSSH public key line."""
    key = asyncssh.generate_private_key("ssh-ed25519")
    return key.export_public_key().decode().strip()


FIXTURE_TEXT = (Path(__file__).parent / "fixtures" / "herdr_list.json").read_text()


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load custom_components/ in every test."""
    return


@pytest.fixture
def entry_data() -> dict:
    """Config entry data for one target."""
    return {
        CONF_NAME: "Work 1",
        CONF_HOST: "127.0.0.1",
        CONF_PORT: 22,
        CONF_USERNAME: "agent",
        CONF_PRIVATE_KEY: make_key_text(),
        CONF_HOST_KEY: make_public_key_line(),
        CONF_COMMAND: DEFAULT_COMMAND,
    }


@pytest.fixture
def entry(hass, entry_data) -> MockConfigEntry:
    """A Foreman config entry added to hass (not yet set up)."""
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Work 1",
        data=entry_data,
        unique_id="127.0.0.1:22:agent:herdr agent list",
    )
    config_entry.add_to_hass(hass)
    return config_entry


@pytest.fixture
def mock_run():
    """Patch the coordinator's run_command; returns the AsyncMock."""
    with patch(
        "custom_components.foreman.coordinator.run_command",
        new=AsyncMock(return_value=FIXTURE_TEXT),
    ) as mock:
        yield mock


@pytest.fixture
async def ssh_server(socket_enabled):
    """Run an in-process SSH server on 127.0.0.1 that answers one canned command."""
    host_key = asyncssh.generate_private_key("ssh-ed25519")
    client_key = asyncssh.generate_private_key("ssh-ed25519")
    controls = ServerControls()
    handlers: set[asyncio.Task] = set()

    async def handle(process: asyncssh.SSHServerProcess) -> None:
        handlers.add(asyncio.current_task())
        controls.commands.append(process.command or "")
        if controls.delay:
            await asyncio.sleep(controls.delay)
        process.stdout.write(controls.stdout)
        process.exit(controls.exit_status)

    server = await asyncssh.listen(
        "127.0.0.1",
        0,
        server_host_keys=[host_key],
        authorized_client_keys=asyncssh.import_authorized_keys(
            client_key.export_public_key().decode()
        ),
        process_factory=handle,
    )
    port = server.sockets[0].getsockname()[1]
    try:
        yield SSHServerInfo(
            port=port,
            host_key=host_key.export_public_key().decode().strip(),
            client_key=client_key.export_private_key().decode(),
            controls=controls,
        )
    finally:
        for task in handlers:
            task.cancel()
        await asyncio.gather(*handlers, return_exceptions=True)
        server.close()
        await server.wait_closed()
