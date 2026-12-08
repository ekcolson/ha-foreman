"""Tests for the output parser."""

from pathlib import Path

import pytest

from custom_components.foreman.const import STATES
from custom_components.foreman.model import ParseError, parse_output

FIXTURE_TEXT = (Path(__file__).parent / "fixtures" / "herdr_list.json").read_text()


def test_herdr_native():
    s = parse_output(FIXTURE_TEXT)
    assert s.counts == {"working": 1, "waiting": 1, "idle": 1, "done": 0, "unknown": 0}
    assert s.by_tool == {"claude": 2, "codex": 1}
    assert s.total == 3


def test_done_maps_to_done():
    s = parse_output('{"result":{"agents":[{"agent":"claude","agent_status":"done"}]}}')
    assert s.counts["done"] == 1


def test_server_not_running_is_zero():
    s = parse_output('{"id":"cli:agent:list","error":{"code":"server_not_running","message":"x"}}')
    assert s.total == 0
    assert set(s.counts) == set(STATES)


def test_other_herdr_error_raises():
    with pytest.raises(ParseError):
        parse_output('{"error":{"code":"boom","message":"x"}}')


def test_generic_format():
    s = parse_output(
        '{"format":"foreman/1","agents":[{"tool":"claude","state":"waiting"},'
        '{"state":"working","extra":1}]}'
    )
    assert s.counts["waiting"] == 1
    assert s.counts["working"] == 1
    assert s.by_tool == {"claude": 1, "unknown": 1}


def test_generic_unknown_state_is_unknown():
    s = parse_output('{"format":"foreman/1","agents":[{"tool":"x","state":"napping"}]}')
    assert s.counts["unknown"] == 1


def test_generic_unknown_format_version_raises():
    with pytest.raises(ParseError):
        parse_output('{"format":"foreman/2","agents":[]}')


def test_unknown_status_and_missing_tool():
    s = parse_output('{"result":{"agents":[{"agent_status":"paused"},{"agent":"claude"}]}}')
    assert s.counts["unknown"] == 2
    assert s.by_tool == {"unknown": 1, "claude": 1}


def test_unhashable_status_is_unknown():
    s = parse_output('{"result":{"agents":[{"agent_status":["x"],"agent":{"a":1}}]}}')
    assert s.counts["unknown"] == 1
    assert s.by_tool == {"unknown": 1}


def test_deeply_nested_json_raises_parse_error():
    with pytest.raises(ParseError):
        parse_output("[" * 100000 + "]" * 100000)
    with pytest.raises(ParseError):
        parse_output('{"a":' * 100000 + "1" + "}" * 100000)


def test_brace_in_banner_before_json():
    s = parse_output("motd {beware}\n" + FIXTURE_TEXT)
    assert s.total == 3


def test_by_tool_is_capped():
    agents = ",".join(f'{{"tool":"t{i}{"x" * 200}","state":"idle"}}' for i in range(100))
    s = parse_output(f'{{"format":"foreman/1","agents":[{agents}]}}')
    assert s.total == 100
    assert len(s.by_tool) <= 21
    assert all(len(name) <= 64 for name in s.by_tool)
    assert sum(s.by_tool.values()) == 100
    assert "other" in s.by_tool


def test_agents_not_a_list_raises():
    with pytest.raises(ParseError):
        parse_output('{"result":{"agents":"nope"}}')


def test_agent_not_an_object_raises():
    with pytest.raises(ParseError):
        parse_output('{"result":{"agents":["nope"]}}')


def test_noise_before_json():
    s = parse_output("Welcome to the server\n" + FIXTURE_TEXT)
    assert s.total == 3


def test_garbage_raises():
    with pytest.raises(ParseError):
        parse_output("sh: herdr: not found")


def test_empty_raises():
    with pytest.raises(ParseError):
        parse_output("")


def test_parse_error_message_has_no_payload():
    with pytest.raises(ParseError) as e:
        parse_output('{"result":{"agents":"/home/you/secret-client"}}')
    assert "secret-client" not in str(e.value)


def test_summary_keeps_no_identifying_data():
    s = parse_output(FIXTURE_TEXT)
    text = repr(s)
    for leak in ("/home/you", "w1:p1", "0000", "secret-title"):
        assert leak not in text
