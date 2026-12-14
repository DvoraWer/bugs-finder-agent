"""Project checker built directly on the Anthropic Messages API.

Everything here is hand-written on purpose: tool schemas, tool implementations,
the agent loop, conversation history, turn limit, permissions and metrics.
Lines marked  # [SDK does this]  are the parts the Claude Agent SDK gives you for free.

Usage:  python api_agent.py <project_path> [--test-cmd "<cmd>"]
"""
from __future__ import annotations

import truststore

truststore.inject_into_ssl()  # trust the Windows certificate store (inspection proxies); before httpx/anthropic load

import fnmatch
import os
import re
import sys
import time
from pathlib import Path

import anthropic

import shared
from shared import (
    IGNORED_DIRS, MAX_FILE_BYTES, MAX_TOKENS, MAX_TURNS, MODEL, SYSTEM_PROMPT, TURN_LIMIT_NOTICE,
    RunResult, is_secret_path, resolve_inside, run_test_command,
)

MAX_SEARCH_MATCHES = 100
MAX_LIST_ENTRIES = 1000

# ------------------------------------------------------------------ tool schemas
# [SDK does this] The SDK ships Read/Grep/Glob with their schemas already defined.
TOOLS = [
    {
        "name": "list_files",
        "description": "List files under a folder of the project (recursive). Secret files are shown as [blocked].",
        "input_schema": {
            "type": "object",
            "properties": {"subdir": {"type": "string", "description": "Folder relative to the project root. Default '.'"}},
        },
    },
    {
        "name": "read_file",
        "description": "Read a text file of the project, with line numbers. Optionally only a line range (1-based, inclusive).",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path relative to the project root."},
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "search",
        "description": f"Regex search over the project's text files. Returns up to {MAX_SEARCH_MATCHES} matches as 'file:line: text'.",
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Python regular expression."},
                "glob": {"type": "string", "description": "File-name glob filter, e.g. '*.py'. Default '*'."},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "run_tests",
        "description": "Run the project's test command (only allowed test commands such as 'pytest', 'npm test', 'go test ./...'). Returns exit code and output tail.",
        "input_schema": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
    },
]


class ToolError(Exception):
    """An error that is returned to the model as a tool_result with is_error=True."""


# ------------------------------------------------------------------ tool implementations
# [SDK does this] The SDK implements the file tools; we only add the policy via hooks.

def _is_link(p: Path) -> bool:
    return p.is_symlink() or p.is_junction()


def _walk_files(root: Path, start: Path):
    """Yield (path, real_path, blocked) for files under start that really live inside root.

    Junctions and symlinked folders are never entered (they can point anywhere). A file link
    is followed only if its target is inside root; blocked = the name or the target is a secret."""
    for dirpath, dirnames, filenames in os.walk(start):
        dirnames[:] = sorted(d for d in dirnames
                             if d not in IGNORED_DIRS and not _is_link(Path(dirpath) / d))
        for name in sorted(filenames):
            p = Path(dirpath) / name
            try:
                real = resolve_inside(root, p)
            except (ValueError, OSError):
                continue  # a link that leads out of the project
            yield p, real, is_secret_path(p) or is_secret_path(real)


def _rel(root: Path, p: Path) -> str:
    return p.relative_to(root).as_posix()


def tool_list_files(root: Path, subdir: str = ".") -> str:
    start = resolve_inside(root, subdir)
    if not start.is_dir():
        raise ToolError(f"Not a folder: {subdir}")
    lines = []
    for p, real, blocked in _walk_files(root, start):
        if len(lines) >= MAX_LIST_ENTRIES:
            lines.append(f"... (stopped after {MAX_LIST_ENTRIES} entries)")
            break
        if blocked:
            lines.append(f"{_rel(root, p)}  [blocked]")  # never reveal size/content
        else:
            lines.append(f"{_rel(root, p)}  ({real.stat().st_size} bytes)")
    return "\n".join(lines) or "(no files)"


def _line_arg(value, name: str) -> int | None:
    """The model sometimes sends numbers as strings; accept "12", refuse anything else."""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ToolError(f"{name} must be a whole number, got {value!r}.") from None


def tool_read_file(root: Path, path: str, start_line: int | None = None, end_line: int | None = None) -> str:
    start_line, end_line = _line_arg(start_line, "start_line"), _line_arg(end_line, "end_line")
    target = resolve_inside(root, path)
    if is_secret_path(target):
        raise ToolError(f"Access to '{path}' is blocked: it looks like a secrets file.")
    if not target.is_file():
        raise ToolError(f"File not found: {path}")
    with target.open("rb") as fh:
        data = fh.read(MAX_FILE_BYTES + 1)
    truncated = len(data) > MAX_FILE_BYTES
    data = data[:MAX_FILE_BYTES]
    if b"\0" in data:
        raise ToolError(f"'{path}' looks like a binary file.")
    lines = data.decode("utf-8", errors="replace").splitlines()
    first = max(1, start_line or 1)
    last = min(len(lines), end_line or len(lines))
    body = "\n".join(f"{i:>5}\t{lines[i - 1]}" for i in range(first, last + 1))
    if truncated:
        body += f"\n[file truncated at {MAX_FILE_BYTES} bytes]"
    return body or "(empty file)"


def tool_search(root: Path, pattern: str, glob: str = "*") -> str:
    try:
        rx = re.compile(pattern)
    except re.error as exc:
        raise ToolError(f"Invalid regex: {exc}") from None
    matches = []
    for p, real, blocked in _walk_files(root, root):
        if blocked or not fnmatch.fnmatch(p.name, glob or "*"):
            continue
        try:
            if real.stat().st_size > MAX_FILE_BYTES:
                continue
            raw = real.read_bytes()
        except OSError:
            continue
        if b"\0" in raw:
            continue
        for i, line in enumerate(raw.decode("utf-8", errors="replace").splitlines(), 1):
            if rx.search(line):
                matches.append(f"{_rel(root, p)}:{i}: {line.strip()[:300]}")
                if len(matches) >= MAX_SEARCH_MATCHES:
                    return "\n".join(matches) + f"\n[stopped at {MAX_SEARCH_MATCHES} matches]"
    return "\n".join(matches) or "(no matches)"


def execute_tool(root: Path, name: str, args: dict) -> tuple[str, bool]:
    """Dispatch one tool call. Returns (text, is_error)."""
    # [SDK does this] routing tool calls to implementations + turning errors into tool results
    try:
        if name == "list_files":
            return tool_list_files(root, args.get("subdir") or "."), False
        if name == "read_file":
            return tool_read_file(root, args["path"], args.get("start_line"), args.get("end_line")), False
        if name == "search":
            return tool_search(root, args["pattern"], args.get("glob") or "*"), False
        if name == "run_tests":
            out = run_test_command(args["command"], root)
            return out, out.startswith("ERROR:")
        return f"Unknown tool: {name}", True
    except (ToolError, ValueError, KeyError, TypeError, OSError) as exc:  # bad arguments too
        return f"ERROR: {exc}", True


# ------------------------------------------------------------------ agent loop

def _final_text(message) -> str:
    return "\n".join(b.text for b in message.content if b.type == "text").strip()


def run_api_agent(project_path: str, test_cmd: str | None = None, client=None) -> RunResult:
    """client: injectable for unit tests; defaults to a real anthropic.Anthropic()."""
    root = shared.validate_project(project_path)
    shared.check_test_cmd_override(test_cmd)
    shared.require_api_key()
    client = client or anthropic.Anthropic()

    # [SDK does this] conversation history management
    messages: list[dict] = [{"role": "user", "content": shared.build_user_prompt(root, test_cmd)}]
    # [SDK does this] usage / cost / time accounting
    usage = {"input": 0, "output": 0, "cache_write": 0, "cache_read": 0}
    turns = 0
    notes: list[str] = []
    sent_tool_results: list[str] = []  # everything our tools sent to the model (audited by e2e tests)
    started = time.perf_counter()
    response = None
    force_report = False

    # [SDK does this] the agent loop itself, with a turn limit
    while turns < MAX_TURNS:
        turns += 1
        extra = {"tool_choice": {"type": "none"}} if force_report else {}
        try:
            response = client.messages.create(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                system=SYSTEM_PROMPT,
                tools=TOOLS,
                messages=messages,
                cache_control={"type": "ephemeral"},  # [SDK does this] prompt caching
                **extra,
            )
        except anthropic.APIError as exc:
            if response is None:
                raise  # nothing spent yet (e.g. bad key): a plain error is clearer
            turns -= 1  # this call never happened
            notes.append(f"API error mid-run ({type(exc).__name__}: {exc}); the report is partial "
                         "and the cost covers the calls that succeeded.")
            response = None
            break
        u = response.usage
        usage["input"] += u.input_tokens
        usage["output"] += u.output_tokens
        usage["cache_write"] += u.cache_creation_input_tokens or 0
        usage["cache_read"] += u.cache_read_input_tokens or 0

        # Append the full content (incl. thinking blocks) unchanged, as the API requires.
        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "refusal":
            notes.append("The model declined the request (stop_reason=refusal).")
            break
        if response.stop_reason != "tool_use" or force_report:
            break

        # [SDK does this] executing every tool_use block and returning tool_result blocks
        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            text, is_error = execute_tool(root, block.name, dict(block.input or {}))
            sent_tool_results.append(text)
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": text, "is_error": is_error})

        # The last allowed call must produce the report: forbid tools and say so.
        if turns == MAX_TURNS - 1:
            force_report = True
            results.append({"type": "text", "text": TURN_LIMIT_NOTICE})
            notes.append(f"Reached MAX_TURNS={MAX_TURNS}; the final call was forced to write the report.")
        messages.append({"role": "user", "content": results})

    report = _final_text(response) if response else ""  # None after a mid-run API error
    if not report:
        report = "# דוח בדיקת פרויקט: (לא הופק)\n\nהסוכן לא החזיר דוח."
    if response is not None and response.stop_reason == "max_tokens":
        notes.append("The final answer hit max_tokens and may be cut off.")

    total_in = usage["input"] + usage["cache_write"] + usage["cache_read"]
    return RunResult(
        variant="api",
        project=str(root),
        report_markdown=report,
        turns=turns,
        input_tokens=total_in,
        output_tokens=usage["output"],
        cost_usd=shared.compute_cost(usage["input"], usage["output"], usage["cache_write"], usage["cache_read"]),
        duration_s=time.perf_counter() - started,
        extra={"notes": notes, "tool_results": sent_tool_results, "cache_read_tokens": usage["cache_read"], "cache_write_tokens": usage["cache_write"]},
    )


def main(argv: list[str] | None = None) -> int:
    return shared.cli_main("Project checker (Messages API version)", run_api_agent, (anthropic.APIError,), argv)


if __name__ == "__main__":
    sys.exit(main())
