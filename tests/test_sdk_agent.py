"""Unit tests for the SDK variant's own code: the hook policy and turn counting (no network)."""
from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

import pytest
from claude_agent_sdk import AssistantMessage, TextBlock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sdk_agent  # noqa: E402


def _guard(tmp_path, state):
    return sdk_agent.make_path_guard(tmp_path, state)


def _call(guard, tool_name, tool_input):
    return asyncio.run(guard({"tool_name": tool_name, "tool_input": tool_input}, "id1", None))


# ---------- review fix #4: the forced-report round really forbids every tool ----------

def test_hook_matcher_covers_run_tests(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-dummy")
    monkeypatch.setattr(sdk_agent.win_tls, "cli_proxy_chain_env", lambda: {})
    options = sdk_agent.build_options(tmp_path, {})
    matchers = [m.matcher for m in options.hooks["PreToolUse"]]
    assert any(m is None or re.fullmatch(m, sdk_agent.RUN_TESTS_TOOL) for m in matchers)


@pytest.mark.parametrize("tool_name, tool_input", [
    (sdk_agent.RUN_TESTS_TOOL, {"command": "pytest"}),
    ("Read", {"file_path": "main.py"}),
    ("Glob", {"pattern": "*.py"}),
])
def test_report_only_denies_every_tool_and_stops(tmp_path, tool_name, tool_input):
    out = _call(_guard(tmp_path, {"report_only": True}), tool_name, tool_input)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert out.get("continue_") is False  # no extra turn: the session ends here


def test_guard_allows_run_tests_in_normal_rounds(tmp_path):
    assert _call(_guard(tmp_path, {}), sdk_agent.RUN_TESTS_TOOL, {"command": "pytest"}) == {}


def test_turns_are_counted_as_model_calls():
    def msg(mid, parent=None):
        return AssistantMessage(content=[TextBlock("x")], model="m", message_id=mid, parent_tool_use_id=parent)
    # the CLI emits one AssistantMessage per content block; blocks of one API call share its id
    msgs = [msg("a"), msg("a"), msg("b"), msg("sub", parent="tool1"), msg("c")]
    assert sdk_agent.count_model_calls(msgs) == 3


# ---------- review fix #9: an API error mid-run keeps what was already spent ----------

from types import SimpleNamespace  # noqa: E402


def _result_msg(**kw):
    base = dict(is_error=False, api_error_status=None, subtype="success", errors=None, usage={},
                total_cost_usd=0.0, num_turns=1, duration_ms=1000, session_id="s1", result="",
                permission_denials=None)
    return SimpleNamespace(**{**base, **kw})


def test_api_error_mid_run_returns_partial_result_with_cost(tmp_path):
    last = _result_msg(is_error=True, api_error_status=529, subtype="error_during_execution",
                       usage={"input_tokens": 500, "output_tokens": 50}, total_cost_usd=0.012,
                       result="API Error: 529 overloaded")
    r = sdk_agent.build_result(tmp_path, "", [last], [], [])
    assert r.cost_usd == pytest.approx(0.012)
    assert any("API error 529" in n for n in r.extra["notes"])
    assert "# דוח בדיקת פרויקט" in r.report_markdown


def test_api_error_before_any_spend_still_raises(tmp_path):
    last = _result_msg(is_error=True, api_error_status=401, result="Invalid API key")
    with pytest.raises(RuntimeError, match="401"):
        sdk_agent.build_result(tmp_path, "", [last], [], [])
