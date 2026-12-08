"""Run one command on a target over SSH with a pinned host key.

Exception messages never include the command's output: it can carry
working directories and other identifying text.
"""

from __future__ import annotations

import asyncio
import os

import asyncssh

from .const import COMMAND_TIMEOUT

# Ask for the key type users can most easily compare: OpenSSH servers usually
# have all three, and asyncssh would otherwise pick RSA first.
HOST_KEY_ALGS = [
    "ssh-ed25519",
    "ecdsa-sha2-nistp256",
    "ecdsa-sha2-nistp384",
    "ecdsa-sha2-nistp521",
    "rsa-sha2-256",
    "rsa-sha2-512",
    "ssh-rsa",
]

# Largest command output accepted, in characters. herdr's output for dozens of
# agents is a few tens of KB; anything bigger is refused, not buffered.
MAX_OUTPUT = 1024 * 1024

_KEY_FILE_TYPES = {"ssh-ed25519": "ed25519", "ssh-rsa": "rsa"}


def host_key_file(key_line: str) -> str:
    """Return the OpenSSH public key file name for a host key line."""
    algorithm = key_line.split(" ", 1)[0]
    kind = _KEY_FILE_TYPES.get(algorithm, "ecdsa" if algorithm.startswith("ecdsa-") else "")
    return f"ssh_host_{kind}_key.pub" if kind else "ssh_host_*_key.pub"


class ConnectFailed(Exception):
    """The target could not be reached, authenticated or timed out."""


class HostKeyMismatch(Exception):
    """The target's host key differs from the pinned one."""


class InvalidKey(Exception):
    """The private key is malformed or passphrase-protected."""


class CommandFailed(Exception):
    """The command exited with a non-zero status."""

    def __init__(self, exit_status: int | None, message: str | None = None) -> None:
        super().__init__(message or f"command exited with status {exit_status}")
        self.exit_status = exit_status


class KeyFileUnreadable(Exception):
    """The private key file path is not absolute, missing or unreadable."""


MAX_KEY_FILE = 64 * 1024


def read_key_file(path: str) -> str:
    """Read a private key file. Blocking: run it in an executor."""
    if not os.path.isabs(path):
        raise KeyFileUnreadable("key file path must be absolute")
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read(MAX_KEY_FILE + 1)
    except (OSError, UnicodeDecodeError) as err:
        raise KeyFileUnreadable(f"cannot read key file: {type(err).__name__}") from None
    if len(text) > MAX_KEY_FILE:
        raise KeyFileUnreadable("key file is too large")
    return text


def load_private_key(text: str) -> asyncssh.SSHKey:
    """Parse an unencrypted private key."""
    try:
        return asyncssh.import_private_key(text.strip() + "\n")
    except asyncssh.KeyImportError, ValueError, TypeError:
        raise InvalidKey("private key is malformed or passphrase-protected") from None


async def fetch_host_key(host: str, port: int) -> tuple[str, str]:
    """Return the target's host key line and its SHA256 fingerprint."""
    try:
        async with asyncio.timeout(COMMAND_TIMEOUT):
            key = await asyncssh.get_server_host_key(
                host, port, server_host_key_algs=HOST_KEY_ALGS, config=None
            )
    except (OSError, TimeoutError, asyncssh.Error) as err:
        raise ConnectFailed(f"could not fetch host key: {type(err).__name__}") from None
    if key is None:
        raise ConnectFailed("server offered no host key")
    return key.export_public_key().decode().strip(), key.get_fingerprint("sha256")


async def run_command(
    host: str,
    port: int,
    username: str,
    private_key: str,
    host_key: str,
    command: str,
    timeout: float = COMMAND_TIMEOUT,  # noqa: ASYNC109 - covers connect and run together
) -> str:
    """Run `command` on the target and return its stdout."""
    client_key = load_private_key(private_key)
    try:
        trusted = asyncssh.import_public_key(host_key)
    except asyncssh.KeyImportError, ValueError:
        raise HostKeyMismatch("pinned host key is invalid") from None

    try:
        async with asyncio.timeout(timeout):
            async with asyncssh.connect(
                host,
                port,
                username=username,
                client_keys=[client_key],
                known_hosts=([trusted], [], []),
                agent_path=None,
                config=None,
            ) as conn:
                async with conn.create_process(command, stderr=asyncssh.DEVNULL) as process:
                    stdout = await _read_capped(process.stdout)
                    if stdout is None:
                        raise CommandFailed(None, "command output too large")
                    completed = await process.wait(check=False)
    except asyncssh.HostKeyNotVerifiable:
        raise HostKeyMismatch("host key does not match the pinned key") from None
    except (OSError, TimeoutError, asyncssh.Error) as err:
        raise ConnectFailed(f"connection failed: {type(err).__name__}") from None

    if completed.exit_status != 0:
        raise CommandFailed(completed.exit_status)
    return stdout


async def _read_capped(stream: asyncssh.SSHReader) -> str | None:
    """Read the stream to EOF; return None if it exceeds MAX_OUTPUT characters."""
    chunks: list[str] = []
    size = 0
    while chunk := await stream.read(65536):
        size += len(chunk)
        if size > MAX_OUTPUT:
            return None
        chunks.append(chunk)
    return "".join(chunks)
