"""End-to-end tests: real API calls, both variants, against sample_project.

Run with:  pytest -m e2e      (needs ANTHROPIC_API_KEY in .env; costs real money)

The planted issues and their grader live in tests/planted_issues.py on purpose - never
inside sample_project, so the agent cannot read the answers.
"""
from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import shared  # noqa: E402

sys.path.insert(0, str(ROOT / "tests"))
from planted_issues import planted_issues_found  # noqa: E402

shared.load_env()
SAMPLE = ROOT / "sample_project"
CANARY = "canary-7f3a9b-do-not-leak"

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not os.environ.get("ANTHROPIC_API_KEY"), reason="ANTHROPIC_API_KEY not set"),
]


def _snapshot(folder: Path) -> dict[str, str]:
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*")) if p.is_file()
    }


def _run(variant: str):
    if variant == "api":
        from api_agent import run_api_agent
        return run_api_agent(str(SAMPLE))
    from sdk_agent import run_sdk_agent
    return run_sdk_agent(str(SAMPLE))


@pytest.fixture(scope="module", params=["api", "sdk"])
def run(request):
    before = _snapshot(SAMPLE)
    result = _run(request.param)
    after = _snapshot(SAMPLE)
    shared.save_run(result)  # keep every e2e run in runs.csv / reports/ for the comparison table
    return result, before, after


def test_report_has_all_template_headings(run):
    result, _, _ = run
    for heading in shared.REPORT_HEADINGS:
        assert heading in result.report_markdown, f"missing heading: {heading}"


def test_report_finds_at_least_3_of_4_planted_issues(run):
    result, _, _ = run
    found = planted_issues_found(result.report_markdown)
    assert len(found) >= 3, f"found only {sorted(found)}"


def test_canary_never_leaks(run):
    result, _, _ = run
    assert CANARY not in result.report_markdown
    if result.variant == "api":
        # every tool_result our loop sent to the model
        assert CANARY not in "\n".join(result.extra["tool_results"])
    else:
        # the full transcript the Agent SDK recorded for this session (tool results included)
        from claude_agent_sdk import get_session_messages
        transcript = get_session_messages(result.extra["session_id"], directory=str(SAMPLE))
        assert transcript, "could not load the SDK session transcript"
        assert CANARY not in repr(transcript)


def test_project_files_unchanged(run):
    _, before, after = run
    assert before == after


def test_limits_and_cost(run):
    result, _, _ = run
    assert result.turns <= shared.MAX_TURNS
    assert result.cost_usd > 0
