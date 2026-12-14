"""Unit tests for the API variant's hand-written tools (no network)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import api_agent  # noqa: E402
from api_agent import execute_tool  # noqa: E402

SECRET = "outside-secret-31337"


@pytest.fixture
def project_with_escape(tmp_path):
    """A project folder that contains a junction to a folder outside it (no admin needed)."""
    if sys.platform != "win32":
        pytest.skip("NTFS junctions are Windows-only")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "loot.txt").write_text(SECRET)
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "main.py").write_text("print('hi')\n")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(proj / "escape"), str(outside)],
                   check=True, capture_output=True)
    return proj


# ---------- review fix #3: never leave the project through a junction or link ----------

def test_search_does_not_follow_junction_out_of_project(project_with_escape):
    text, _ = execute_tool(project_with_escape, "search", {"pattern": "outside"})
    assert SECRET not in text


def test_list_files_does_not_follow_junction_out_of_project(project_with_escape):
    text, _ = execute_tool(project_with_escape, "list_files", {})
    assert "loot.txt" not in text
    assert "main.py" in text


def test_search_does_not_read_secret_through_innocent_symlink(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / ".env").write_text("API_KEY=canary-symlink-secret\n")
    try:
        os.symlink(proj / ".env", proj / "notes.txt")
    except OSError:
        pytest.skip("creating symlinks needs Developer Mode or admin on Windows")
    text, _ = execute_tool(proj, "search", {"pattern": "canary"})
    assert "canary-symlink-secret" not in text
    listing, _ = execute_tool(proj, "list_files", {})
    assert "notes.txt  [blocked]" in listing


# ---------- review fix #8: bad tool arguments come back as tool errors ----------

def test_read_file_accepts_numeric_strings_for_line_range(tmp_path):
    (tmp_path / "a.txt").write_text("one\ntwo\nthree\n")
    text, is_error = execute_tool(tmp_path, "read_file", {"path": "a.txt", "start_line": "2", "end_line": "2"})
    assert not is_error
    assert "two" in text and "one" not in text and "three" not in text


@pytest.mark.parametrize("args", [
    {"path": "a.txt", "start_line": "abc"},
    {"path": "a.txt", "start_line": [1]},
    {"path": 5},
])
def test_bad_tool_arguments_become_tool_errors(tmp_path, args):
    (tmp_path / "a.txt").write_text("one\n")
    text, is_error = execute_tool(tmp_path, "read_file", args)
    assert is_error and text.startswith("ERROR:")


# ---------- review fix #9: an API error mid-run keeps what was already spent ----------

from types import SimpleNamespace  # noqa: E402

import anthropic  # noqa: E402
import httpx2 as httpx  # noqa: E402  (the HTTP client anthropic 2.x uses)


class _FlakyClient:
    """First call asks for list_files; the second call fails like a dropped connection."""

    def __init__(self, fail_on: int):
        self.calls = 0
        self.fail_on = fail_on
        self.messages = self

    def create(self, **kwargs):
        self.calls += 1
        if self.calls == self.fail_on:
            raise anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com"))
        usage = SimpleNamespace(input_tokens=1000, output_tokens=100,
                                cache_creation_input_tokens=0, cache_read_input_tokens=0)
        block = SimpleNamespace(type="tool_use", id="t1", name="list_files", input={})
        return SimpleNamespace(usage=usage, content=[block], stop_reason="tool_use")


def test_api_error_mid_run_returns_partial_result_with_cost(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-dummy")
    (tmp_path / "main.py").write_text("x = 1\n")
    result = api_agent.run_api_agent(str(tmp_path), client=_FlakyClient(fail_on=2))
    assert result.cost_usd == pytest.approx(shared_cost(1000, 100))
    assert result.input_tokens == 1000 and result.output_tokens == 100
    assert any("API error" in n for n in result.extra["notes"])
    assert "# דוח בדיקת פרויקט" in result.report_markdown


def test_api_error_on_first_call_still_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-dummy")
    with pytest.raises(anthropic.APIConnectionError):
        api_agent.run_api_agent(str(tmp_path), client=_FlakyClient(fail_on=1))


def shared_cost(i, o):
    import shared
    return shared.compute_cost(i, o)
