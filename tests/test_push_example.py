"""Tests for examples/foreman-push/foreman-push, with fake herdr and curl on PATH."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "examples" / "foreman-push" / "foreman-push"
HERDR_OUT = '{"id":1,"result":{"type":"agent_list","agents":[]}}'
URL = "http://ha.invalid:8123/api/webhook/test-hook"


@pytest.fixture
def bin_dir(tmp_path):
    """A PATH dir with a fake herdr (prints HERDR_OUT) and a fake curl that records calls."""
    (tmp_path / "herdr").write_text(f"#!/bin/sh\nprintf '%s' '{HERDR_OUT}'\n")
    (tmp_path / "curl").write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{tmp_path}/curl.args"\n'
        # Keep a copy of any -K/--config file (process substitution vanishes after).
        'prev=""\nfor a in "$@"; do\n'
        f'  case "$prev" in -K|--config) cat "$a" > "{tmp_path}/curl.config";; esac\n'
        '  prev="$a"\ndone\n'
        f'cat > "{tmp_path}/curl.stdin"\nexit "${{CURL_EXIT:-0}}"\n'
    )
    for name in ("herdr", "curl"):
        (tmp_path / name).chmod(0o755)
    url_file = tmp_path / "url"
    url_file.write_text(URL + "\n")
    return tmp_path


def _run(bin_dir, **env_extra):
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(bin_dir),
        "FOREMAN_PUSH_URL_FILE": str(bin_dir / "url"),
        **env_extra,
    }
    return subprocess.run(
        ["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=20, check=False
    )


def _curl_calls(bin_dir):
    args = bin_dir / "curl.args"
    return args.read_text().splitlines() if args.exists() else []


def test_script_is_executable():
    assert os.access(SCRIPT, os.X_OK)


def test_posts_herdr_output(bin_dir):
    proc = _run(bin_dir)
    assert proc.returncode == 0
    calls = _curl_calls(bin_dir)
    assert len(calls) == 1
    assert "--data-binary @-" in calls[0]
    assert f'url = "{URL}"' in (bin_dir / "curl.config").read_text()
    assert (bin_dir / "curl.stdin").read_text() == HERDR_OUT


def test_url_not_in_process_args(bin_dir):
    """Anyone on the machine can read argv (ps); the webhook URL is a secret."""
    _run(bin_dir)
    calls = _curl_calls(bin_dir)
    assert len(calls) == 1
    assert URL not in calls[0]
    assert "-K" in calls[0].split() or "--config" in calls[0].split()


@pytest.mark.parametrize("bad", ['http://ha.invalid/a"b', "http://ha.invalid/a\\b"])
def test_url_with_quote_or_backslash_posts_nothing(bin_dir, bad):
    (bin_dir / "url").write_text(bad + "\n")
    proc = _run(bin_dir)
    assert proc.returncode == 0
    assert _curl_calls(bin_dir) == []


def test_herdr_failure_posts_nothing(bin_dir):
    (bin_dir / "herdr").write_text("#!/bin/sh\nexit 1\n")
    proc = _run(bin_dir)
    assert proc.returncode == 0
    assert _curl_calls(bin_dir) == []


def test_empty_herdr_output_posts_nothing(bin_dir):
    (bin_dir / "herdr").write_text("#!/bin/sh\nexit 0\n")
    proc = _run(bin_dir)
    assert proc.returncode == 0
    assert _curl_calls(bin_dir) == []


def test_missing_url_file_is_quiet(bin_dir):
    (bin_dir / "url").unlink()
    proc = _run(bin_dir)
    assert proc.returncode == 0
    assert proc.stderr == ""
    assert _curl_calls(bin_dir) == []


def test_curl_failure_exits_zero(bin_dir):
    proc = _run(bin_dir, CURL_EXIT="7")
    assert proc.returncode == 0
    assert len(_curl_calls(bin_dir)) == 1
