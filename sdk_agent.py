"""Project checker built with the Claude Agent SDK.

The SDK runs the agent loop, history, built-in file tools (Read/Glob),
permissions, prompt caching and cost accounting. We add only:
  - one custom tool (run_tests) that wraps the shared allow-listed runner,
  - a hook that enforces the shared path policy (no secrets, stay inside the project).

Usage:  python sdk_agent.py <project_path> [--test-cmd "<cmd>"]
"""
from __future__ import annotations

import truststore

truststore.inject_into_ssl()  # [env workaround] trust the Windows certificate store; before any HTTP lib loads

import asyncio
import os
import sys
from pathlib import Path
from typing import Any

from claude_agent_sdk import (
    AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient, ClaudeSDKError, HookMatcher,
    ResultMessage, TextBlock, create_sdk_mcp_server, tool,
)

import shared
import win_tls
from shared import MAX_TURNS, MODEL, SYSTEM_PROMPT, TURN_LIMIT_NOTICE, RunResult, is_secret_path, resolve_inside

BUILTIN_TOOLS = ["Read", "Glob"]
RUN_TESTS_TOOL = "mcp__checker__run_tests"
DISALLOWED = ["Bash", "Grep", "Write", "Edit", "MultiEdit", "NotebookEdit", "WebFetch", "WebSearch", "Task",
              "Agent", "TodoWrite", "Skill"]


def _deny(reason: str) -> dict[str, Any]:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def make_path_guard(root: Path, state: dict):
    """PreToolUse hook for every tool: block secret files and anything outside the project
    root; in the forced-report round, block everything."""

    async def guard(input_data: dict, tool_use_id: str | None, context: Any) -> dict:
        if state.get("report_only"):  # forced-report round: no tool at all, and no extra turn
            return {**_deny(TURN_LIMIT_NOTICE), "continue_": False, "stopReason": "turn limit"}
        args = input_data.get("tool_input") or {}
        # Read uses file_path; Glob uses path (default = cwd = project root) and pattern.
        for key in ("file_path", "path"):
            value = args.get(key)
            if not value:
                continue
            try:
                resolved = resolve_inside(root, value)
            except ValueError as exc:
                return _deny(str(exc))
            if is_secret_path(resolved):
                return _deny(f"Access to '{value}' is blocked: it looks like a secrets file.")
        pattern = str(args.get("pattern") or "")
        if ".." in pattern.replace("\\", "/").split("/") or Path(pattern).is_absolute():
            return _deny(f"'{pattern}' must stay inside the project folder.")
        return {}

    return guard


def make_run_tests_tool(root: Path):
    @tool("run_tests", "Run the project's test command (only allowed test commands such as 'pytest', "
          "'npm test', 'go test ./...'). Returns exit code and output tail.", {"command": str})
    async def run_tests(args: dict) -> dict:
        out = await asyncio.to_thread(shared.run_test_command, args["command"], root)
        return {"content": [{"type": "text", "text": out}], "is_error": out.startswith("ERROR:")}

    return run_tests


def build_options(root: Path, state: dict) -> ClaudeAgentOptions:
    server = create_sdk_mcp_server(name="checker", version="1.0.0", tools=[make_run_tests_tool(root)])
    return ClaudeAgentOptions(
        model=MODEL,
        system_prompt=SYSTEM_PROMPT,
        max_turns=MAX_TURNS - 1,           # last turn is reserved for a forced report (same as api_agent)
        cwd=str(root),
        tools=BUILTIN_TOOLS,               # the only built-in tools that exist in this session
        allowed_tools=[*BUILTIN_TOOLS, RUN_TESTS_TOOL],
        disallowed_tools=DISALLOWED,
        permission_mode="dontAsk",         # anything not pre-approved is denied, never prompted
        setting_sources=[],                # ignore the user's CLAUDE.md / settings for a fair comparison
        mcp_servers={"checker": server},
        hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[make_path_guard(root, state)])]},  # all tools
        # Same API key as api_agent (never a Claude Code login on this machine).
        # [env workaround] help the bundled CLI build the chain through a TLS-inspecting proxy.
        env={**win_tls.cli_proxy_chain_env(), "ANTHROPIC_API_KEY": os.environ["ANTHROPIC_API_KEY"]},
    )


def count_model_calls(messages: list[AssistantMessage]) -> int:
    """Turns, counted like api_agent: one per model call of the main agent. The CLI emits one
    AssistantMessage per content block; blocks of the same API call share its message_id."""
    return len({m.message_id for m in messages if m.parent_tool_use_id is None and m.message_id})


async def _ask(client: ClaudeSDKClient, prompt: str,
               seen: list[AssistantMessage]) -> tuple[str, ResultMessage | None]:
    await client.query(prompt)
    texts: list[str] = []
    result: ResultMessage | None = None
    async for msg in client.receive_response():
        if isinstance(msg, AssistantMessage):
            seen.append(msg)
            text = "".join(b.text for b in msg.content if isinstance(b, TextBlock)).strip()
            if text:
                texts.append(text)
        elif isinstance(msg, ResultMessage):
            result = msg
    final = (result.result if result and result.result else (texts[-1] if texts else "")).strip()
    return final, result


async def run_sdk_agent_async(project_path: str, test_cmd: str | None = None) -> RunResult:
    root = shared.validate_project(project_path)
    shared.check_test_cmd_override(test_cmd)
    shared.require_api_key()
    state: dict = {}
    notes: list[str] = []
    seen: list[AssistantMessage] = []

    async with ClaudeSDKClient(options=build_options(root, state)) as client:
        report, first = await _ask(client, shared.build_user_prompt(root, test_cmd), seen)
        results = [first] if first else []
        if first is not None and first.subtype == "error_max_turns":
            # Same policy as api_agent: one extra turn, every tool denied, write the report now.
            state["report_only"] = True
            notes.append(f"Reached MAX_TURNS={MAX_TURNS}; the final turn was forced to write the report.")
            report, second = await _ask(client, TURN_LIMIT_NOTICE, seen)
            if second:
                results.append(second)

    return build_result(root, report, results, seen, notes)


def build_result(root: Path, report: str, results: list[ResultMessage],
                 seen: list[AssistantMessage], notes: list[str]) -> RunResult:
    if not results:
        raise RuntimeError("The SDK run ended without a result message.")
    last = results[-1]
    if last.is_error and last.api_error_status:
        if not last.total_cost_usd:  # e.g. 401 bad key: nothing spent, the "result" is an error text
            raise RuntimeError(f"API error {last.api_error_status}: {last.result}")
        notes.append(f"API error {last.api_error_status} mid-run; the report is partial and the cost "
                     "covers the calls that succeeded.")
        report = ""  # the result text is the error message, not a report
    elif last.is_error:
        notes.append(f"SDK result subtype={last.subtype} errors={last.errors}")
    if not report:
        report = "# דוח בדיקת פרויקט: (לא הופק)\n\nהסוכן לא החזיר דוח."

    # ResultMessage totals are running totals for the session, so the last one covers the whole run.
    usage = last.usage or {}
    in_tok = (usage.get("input_tokens", 0) + usage.get("cache_creation_input_tokens", 0)
              + usage.get("cache_read_input_tokens", 0))
    return RunResult(
        variant="sdk",
        project=str(root),
        report_markdown=report,
        turns=count_model_calls(seen) or last.num_turns,
        input_tokens=in_tok,
        output_tokens=usage.get("output_tokens", 0),
        cost_usd=last.total_cost_usd or 0.0,
        duration_s=sum(r.duration_ms for r in results) / 1000,
        extra={"notes": notes, "permission_denials": last.permission_denials or [], "session_id": last.session_id},
    )


def run_sdk_agent(project_path: str, test_cmd: str | None = None) -> RunResult:
    return asyncio.run(run_sdk_agent_async(project_path, test_cmd))


def main(argv: list[str] | None = None) -> int:
    return shared.cli_main("Project checker (Claude Agent SDK version)", run_sdk_agent, (ClaudeSDKError,), argv)


if __name__ == "__main__":
    sys.exit(main())
