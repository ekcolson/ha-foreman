"""Tests for the SSH layer, against a real in-process SSH server."""

import socket

import asyncssh
import pytest

from custom_components.foreman.ssh import (
    MAX_OUTPUT,
    CommandFailed,
    ConnectFailed,
    HostKeyMismatch,
    InvalidKey,
    KeyFileUnreadable,
    fetch_host_key,
    load_private_key,
    read_key_file,
    run_command,
)

from .conftest import make_key_text, make_public_key_line

COMMAND = "herdr agent list"

# These tests talk to a real SSH server on 127.0.0.1.
pytestmark = pytest.mark.usefixtures("socket_enabled")


async def _run(info, **overrides):
    args = {
        "host": "127.0.0.1",
        "port": info.port,
        "username": "agent",
        "private_key": info.client_key,
        "host_key": info.host_key,
        "command": COMMAND,
    }
    args.update(overrides)
    return await run_command(**args)


async def test_run_command_returns_stdout(ssh_server):
    ssh_server.controls.stdout = '{"result":{"agents":[]}}'
    assert await _run(ssh_server) == '{"result":{"agents":[]}}'


async def test_command_received_is_configured_one(ssh_server):
    await _run(ssh_server, command="container-a")
    assert ssh_server.controls.commands == ["container-a"]


async def test_nonzero_exit_raises_command_failed(ssh_server):
    ssh_server.controls.stdout = "sh: herdr: not found"
    ssh_server.controls.exit_status = 127
    with pytest.raises(CommandFailed) as err:
        await _run(ssh_server)
    assert err.value.exit_status == 127
    assert "not found" not in str(err.value)


async def test_oversized_output_raises_command_failed(ssh_server):
    ssh_server.controls.stdout = "x" * (MAX_OUTPUT + 10)
    with pytest.raises(CommandFailed) as err:
        await _run(ssh_server)
    assert "x" * 10 not in str(err.value)


async def test_output_at_limit_is_returned(ssh_server):
    ssh_server.controls.stdout = "y" * MAX_OUTPUT
    assert len(await _run(ssh_server)) == MAX_OUTPUT


async def test_wrong_host_key_raises_mismatch(ssh_server):
    with pytest.raises(HostKeyMismatch):
        await _run(ssh_server, host_key=make_public_key_line())


async def test_unreachable_raises_connect_failed():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    with pytest.raises(ConnectFailed):
        await run_command(
            "127.0.0.1", port, "agent", make_key_text(), make_public_key_line(), COMMAND
        )


async def test_timeout_raises_connect_failed(ssh_server):
    ssh_server.controls.delay = 2
    with pytest.raises(ConnectFailed):
        await _run(ssh_server, timeout=0.5)


async def test_wrong_client_key_raises_connect_failed(ssh_server):
    with pytest.raises(ConnectFailed):
        await _run(ssh_server, private_key=make_key_text())


async def test_fetch_host_key_matches(ssh_server):
    key_line, fingerprint = await fetch_host_key("127.0.0.1", ssh_server.port)
    assert key_line == ssh_server.host_key
    assert fingerprint.startswith("SHA256:")


async def test_fetch_host_key_prefers_ed25519():
    keys = [
        asyncssh.generate_private_key("ssh-rsa", key_size=2048),
        asyncssh.generate_private_key("ecdsa-sha2-nistp256"),
        asyncssh.generate_private_key("ssh-ed25519"),
    ]
    server = await asyncssh.listen("127.0.0.1", 0, server_host_keys=keys)
    try:
        port = server.sockets[0].getsockname()[1]
        key_line, fingerprint = await fetch_host_key("127.0.0.1", port)
    finally:
        server.close()
        await server.wait_closed()
    assert key_line.startswith("ssh-ed25519 ")
    assert fingerprint == keys[2].get_fingerprint("sha256")


async def test_fetch_host_key_unreachable_raises_connect_failed():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    with pytest.raises(ConnectFailed):
        await fetch_host_key("127.0.0.1", port)


def test_load_private_key_accepts_openssh_key():
    assert load_private_key(make_key_text()) is not None


def test_load_private_key_rejects_garbage():
    with pytest.raises(InvalidKey):
        load_private_key("not a key")


def test_load_private_key_rejects_passphrase():
    key = asyncssh.generate_private_key("ssh-ed25519")
    text = key.export_private_key(passphrase="hunter2").decode()
    with pytest.raises(InvalidKey):
        load_private_key(text)


def test_read_key_file_returns_text(tmp_path):
    path = tmp_path / "k"
    path.write_text("abc")
    assert read_key_file(str(path)) == "abc"


def test_read_key_file_rejects_oversized(tmp_path):
    path = tmp_path / "k"
    path.write_text("x" * (64 * 1024 + 1))
    with pytest.raises(KeyFileUnreadable):
        read_key_file(str(path))


def test_read_key_file_rejects_directory(tmp_path):
    with pytest.raises(KeyFileUnreadable):
        read_key_file(str(tmp_path))
