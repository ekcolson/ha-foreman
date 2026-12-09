"""Tests for the Claude Code plugin's hook script, against a local fake webhook."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest

from custom_components.foreman.model import SessionEvent, parse_push

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "claude-plugin" / "bin" / "foreman-hook"
SESSION = "11111111-2222-3333-4444-555555555555"
HASHED = hashlib.sha256(SESSION.encode()).hexdigest()[:16]


def _load():
    loader = SourceFileLoader("foreman_hook", str(SCRIPT))
    module = module_from_spec(spec_from_loader("foreman_hook", loader))
    loader.exec_module(module)
    return module


hook = _load()

pytestmark = pytest.mark.usefixtures("socket_enabled")


class _Sink(HTTPServer):
    bodies: list[bytes]


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        self.server.bodies.append(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def sink():
    server = _Sink(("127.0.0.1", 0), _Handler)
    server.bodies = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()


@pytest.fixture
def env(tmp_path, sink):
    url = f"http://127.0.0.1:{sink.server_port}/api/webhook/x"
    return {
        "PATH": "/usr/bin:/bin",
        "HOME": str(tmp_path),
        "FOREMAN_HOOK_STATE_DIR": str(tmp_path / "state"),
        "CLAUDE_PLUGIN_OPTION_WEBHOOK_URL": url,
        "FOREMAN_HOOK_HEARTBEAT": "0.2",
        # These tests run under Claude Code: never attach a watcher to the real session.
        "FOREMAN_HOOK_CLAUDE_PID": "0",
    }


def run(env, event: dict, **extra) -> subprocess.CompletedProcess:
    payload = {"session_id": SESSION, "cwd": "/secret/project", "prompt": "secret prompt"}
    payload.update(event)
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=json.dumps(payload),
        env={**env, **extra},
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )


def events(sink) -> list[SessionEvent]:
    return [parse_push(b.decode()) for b in sink.bodies]


def wait_for(predicate, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return False


# --- Mapping -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("event", "state"),
    [
        ({"hook_event_name": "UserPromptSubmit"}, "working"),
        ({"hook_event_name": "PreToolUse"}, "working"),
        ({"hook_event_name": "PostToolUse"}, "working"),
        ({"hook_event_name": "PostToolUseFailure"}, "working"),
        ({"hook_event_name": "PermissionRequest"}, "waiting"),
        ({"hook_event_name": "Notification", "notification_type": "permission_prompt"}, "waiting"),
        ({"hook_event_name": "Notification", "notification_type": "elicitation_dialog"}, "waiting"),
        ({"hook_event_name": "Notification", "notification_type": "idle_prompt"}, "idle"),
        ({"hook_event_name": "Notification", "notification_type": "auth_success"}, None),
        ({"hook_event_name": "Stop"}, "done"),
        ({"hook_event_name": "StopFailure"}, "done"),
        ({"hook_event_name": "SessionStart", "source": "startup"}, "idle"),
        ({"hook_event_name": "SessionStart", "source": "compact"}, None),
        ({"hook_event_name": "SessionEnd"}, "ended"),
        ({"hook_event_name": "CwdChanged"}, None),
    ],
)
def test_state_for(event, state):
    assert hook.state_for(event) == state


# --- Script, end to end ------------------------------------------------------


def test_posts_only_state_and_hash(env, sink):
    # No Claude process to find: no watcher, just the post.
    assert run(env, {"hook_event_name": "UserPromptSubmit"}).returncode == 0
    assert len(sink.bodies) == 1
    body = sink.bodies[0].decode()
    assert "secret" not in body and SESSION not in body
    data = json.loads(body)
    assert set(data) == {"format", "session", "tool", "state", "seq"}
    assert events(sink)[0].session == HASHED
    assert events(sink)[0].state == "working"
    assert events(sink)[0].tool == "claude"


def test_posts_only_on_change(env, sink):
    run(env, {"hook_event_name": "UserPromptSubmit"})
    run(env, {"hook_event_name": "PreToolUse"})
    run(env, {"hook_event_name": "PostToolUse"})
    run(env, {"hook_event_name": "PermissionRequest"})
    run(env, {"hook_event_name": "PostToolUse"})
    run(env, {"hook_event_name": "Stop"})
    assert [e.state for e in events(sink)] == ["working", "waiting", "working", "done"]
    seqs = [e.seq for e in events(sink)]
    assert seqs == sorted(seqs)


def test_session_end_posts_ended_and_clears_state(env, sink, tmp_path):
    run(env, {"hook_event_name": "Stop"})
    run(env, {"hook_event_name": "SessionEnd", "reason": "prompt_input_exit"})
    assert [e.state for e in events(sink)] == ["done", "ended"]
    assert not (tmp_path / "state" / f"{HASHED}.json").exists()


def test_subagent_events_ignored(env, sink):
    run(env, {"hook_event_name": "Stop", "agent_id": "sub-1"})
    assert sink.bodies == []


def test_url_file_fallback(env, sink, tmp_path):
    url = env.pop("CLAUDE_PLUGIN_OPTION_WEBHOOK_URL")
    url_file = tmp_path / ".config" / "foreman-push" / "url"
    url_file.parent.mkdir(parents=True)
    url_file.write_text(url + "\n")
    run(env, {"hook_event_name": "Stop"})
    assert len(sink.bodies) == 1


def test_no_url_is_silent(env, sink):
    env.pop("CLAUDE_PLUGIN_OPTION_WEBHOOK_URL")
    result = run(env, {"hook_event_name": "Stop"})
    assert result.returncode == 0 and result.stderr == ""
    assert sink.bodies == []


def test_unreachable_webhook_is_silent(env):
    env["CLAUDE_PLUGIN_OPTION_WEBHOOK_URL"] = "http://127.0.0.1:9/api/webhook/x"
    result = run(env, {"hook_event_name": "Stop"})
    assert result.returncode == 0 and result.stderr == ""


@pytest.mark.parametrize("stdin", ["", "not json", "[]", '{"hook_event_name":"Stop"}'])
def test_bad_input_is_silent(env, sink, stdin):
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=stdin,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0 and result.stderr == ""
    assert sink.bodies == []


def test_watcher_heartbeats_then_ends_when_claude_dies(env, sink):
    claude = subprocess.Popen(["sleep", "30"])
    try:
        run(env, {"hook_event_name": "Stop"}, FOREMAN_HOOK_CLAUDE_PID=str(claude.pid))
        # Heartbeats repeat the saved state with the same seq.
        assert wait_for(lambda: len(sink.bodies) >= 3)
        first = events(sink)
        assert all(e.state == "done" and e.seq == first[0].seq for e in first[:3])
    finally:
        claude.kill()
        claude.wait()
    assert wait_for(lambda: events(sink)[-1].state == "ended")


def test_watcher_exits_after_session_end(env, sink, tmp_path):
    claude = subprocess.Popen(["sleep", "30"])
    try:
        extra = {"FOREMAN_HOOK_CLAUDE_PID": str(claude.pid)}
        run(env, {"hook_event_name": "Stop"}, **extra)
        run(env, {"hook_event_name": "SessionEnd"}, **extra)
        assert wait_for(lambda: not (tmp_path / "state" / f"{HASHED}.watch").exists())
        count = len(sink.bodies)
        time.sleep(0.6)
        assert len(sink.bodies) == count
    finally:
        claude.kill()
        claude.wait()


def test_one_watcher_per_session(env, sink, tmp_path):
    claude = subprocess.Popen(["sleep", "30"])
    try:
        extra = {"FOREMAN_HOOK_CLAUDE_PID": str(claude.pid), "FOREMAN_HOOK_HEARTBEAT": "1"}
        for name in ("UserPromptSubmit", "PreToolUse", "Stop"):
            run(env, {"hook_event_name": name}, **extra)
        time.sleep(0.3)
        out = subprocess.run(["ps", "-ww", "-eo", "args"], capture_output=True, text=True).stdout
        assert out.count(f"--watch {HASHED}") == 1
    finally:
        claude.kill()
        claude.wait()
