"""Tests for examples/foreman-docker, using a fake docker on PATH."""

import json
import os
import subprocess
from pathlib import Path

import pytest

WRAPPER = Path(__file__).parent.parent / "examples" / "foreman-docker"


@pytest.fixture
def fake_docker(tmp_path):
    """A fake docker that records its argv to a file."""
    log = tmp_path / "docker.log"
    docker = tmp_path / "docker"
    docker.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{log}"\necho \'{{"result":{{"agents":[]}}}}\'\n'
    )
    docker.chmod(0o755)
    return tmp_path, log


def _run(fake_docker, original_command):
    bindir, log = fake_docker
    env = {"PATH": f"{bindir}:/usr/bin:/bin"}
    if original_command is not None:
        env["SSH_ORIGINAL_COMMAND"] = original_command
    proc = subprocess.run(
        ["sh", str(WRAPPER)], env=env, capture_output=True, text=True, timeout=10, check=False
    )
    calls = log.read_text().splitlines() if log.exists() else []
    return proc, calls


def test_wrapper_is_executable():
    assert os.access(WRAPPER, os.X_OK)


def test_allowed_container_runs_docker_exec(fake_docker):
    proc, calls = _run(fake_docker, "container-a")
    assert proc.returncode == 0
    assert calls == ["exec -u agent container-a herdr agent list"]
    assert json.loads(proc.stdout) == {"result": {"agents": []}}


def test_not_allowed_container(fake_docker):
    proc, calls = _run(fake_docker, "container-z")
    assert proc.returncode == 2
    assert json.loads(proc.stdout)["error"]["code"] == "not_allowed"
    assert calls == []


@pytest.mark.parametrize(
    "command",
    ["container-a; id", "container-a herdr", "$(id)", "", "container-a\nid", "container-*", None],
)
def test_injection_rejected(fake_docker, command):
    proc, calls = _run(fake_docker, command)
    assert proc.returncode == 2
    assert calls == []
