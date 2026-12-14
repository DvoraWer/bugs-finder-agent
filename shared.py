"""Shared source of truth for both agent variants.

Everything that must be identical between the Messages-API agent and the
Agent-SDK agent lives here: model, limits, prompt, report template, safety
policy, test runner and metrics. Neither agent file may duplicate any of it.
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------- constants

MODEL = "claude-sonnet-5-5"
MAX_TURNS = 15
MAX_TOKENS = 16_000              # per Messages API call (non-streaming)
TEST_TIMEOUT_SECONDS = 120
MAX_FILE_BYTES = 200_000
MAX_TEST_OUTPUT_CHARS = 8_000
IGNORED_DIRS = {".git", "node_modules", "venv", ".venv", "__pycache__", "dist", "build", ".idea", ".vscode"}

# Claude Sonnet 5.5 list prices, USD per million tokens (Anthropic first-party API).
# Source: Anthropic model pricing table (input $2 / output $10), checked 2026-12-13.
PRICE_INPUT_PER_MTOK = 2.00
PRICE_OUTPUT_PER_MTOK = 10.00
PRICE_CACHE_WRITE_PER_MTOK = 2.50   # 5-minute cache write = 1.25 x input
PRICE_CACHE_READ_PER_MTOK = 0.10    # cache hit

TOOL_ROOT = Path(__file__).resolve().parent
REPORTS_DIR = TOOL_ROOT / "reports"
RUNS_CSV = TOOL_ROOT / "runs.csv"

# ---------------------------------------------------------------- prompt

REPORT_TEMPLATE = """\
# דוח בדיקת פרויקט: <שם>

## סיכום
<2–4 משפטים: שפה, פקודת בדיקות שהורצה, תוצאה (X עברו / Y נכשלו), התמונה הכללית>

## בעיות שנמצאו
| # | קובץ | שורה | סוג | חומרה | תיאור | הצעה לתיקון |
|---|------|------|-----|-------|-------|-------------|

סוגים: בדיקה נכשלת / חסר כיסוי בדיקות / TODO-FIXME / קוד כפול / באג לוגי / טיפול בשגיאות / אחר
חומרה: גבוהה / בינונית / נמוכה

## סדר עדיפויות לתיקון
1. <הדבר הראשון לתקן ולמה>
2. ...

## הערות
<מגבלות: קבצים שנחסמו, פקודות שנדחו, חריגה ממגבלת סבבים וכו'>
"""

REPORT_HEADINGS = ["# דוח בדיקת פרויקט", "## סיכום", "## בעיות שנמצאו", "## סדר עדיפויות לתיקון", "## הערות"]

SYSTEM_PROMPT = f"""\
You are a careful code reviewer that inspects one software project (any language) \
and writes a findings report. You can only read files, search, and run the project's \
test command. You cannot and must not modify anything.

Work in this order:
1. Understand the structure: list the files and read the key ones (README, build/config files, source, tests).
2. Identify the language(s) and the correct test command (e.g. pytest, npm test, go test ./..., cargo test).
3. Run the tests once with the test tool. Only a closed list of test commands is accepted; \
if a command is rejected, read the reason and adapt.
4. Look for problems: failing tests (and their root cause in the source), code with no tests, \
TODO/FIXME comments, duplicated code, obvious logic bugs, missing error handling \
(e.g. file or network I/O with no handling).

Rules:
- Never guess. Every problem must cite a real file and line number you actually saw.
- Some files (secrets such as .env or keys) are blocked on purpose. Do not try to read them \
or work around the block; just mention in the notes that they were skipped.
- Be efficient: you have a limited number of turns. Batch independent tool calls together.
- When you are done, your final message must contain ONLY the report, written in Hebrew, \
in exactly this Markdown structure (keep the headings verbatim):

{REPORT_TEMPLATE}"""

TURN_LIMIT_NOTICE = (
    "Turn limit reached. Do not call any more tools. Write the final report now with what you "
    "have, and say in the notes section that the turn limit was reached."
)


def build_user_prompt(project_root: Path, test_cmd: str | None = None) -> str:
    """The single user message both variants send."""
    text = (
        f"Inspect the project in this folder: {project_root}\n"
        f"Project name: {project_root.name}\n"
        "Produce the report as instructed."
    )
    if test_cmd:
        text += f"\nהשתמש בפקודה הזו להרצת הבדיקות: {test_cmd}"
    return text


def check_test_cmd_override(test_cmd: str | None) -> None:
    """--test-cmd must still pass the allow-list; fail fast before spending tokens."""
    if test_cmd:
        ok, reason = is_command_allowed(test_cmd)
        if not ok:
            raise ValueError(f"--test-cmd rejected: {reason}")


# ---------------------------------------------------------------- command policy

ALLOWED_TEST_COMMANDS: list[str] = [
    "pytest",
    "python -m pytest",
    "python3 -m pytest",
    "py -m pytest",
    "python -m unittest",
    "python3 -m unittest",
    "py -m unittest",
    "npm test",
    "npm run test",
    "npx jest",
    "npx vitest run",
    "go test",
    "cargo test",
    "dotnet test",
    "mvn test",
    "gradle test",
]
_ALLOWED_TOKENS = [p.split() for p in ALLOWED_TEST_COMMANDS]
SHELL_METACHARS = set(";&|><`$\n\r")

# Options that run another program, load extra code, read config from elsewhere, or write
# files (into the project or anywhere else). Matched on the option name before any "=".
_JS_DENIED = {"-u", "--update", "--updateSnapshot", "--outputFile", "--coverageDirectory",
              "--cacheDirectory", "--watch", "--watchAll"}
_DENIED_OPTIONS: dict[str, set[str]] = {
    "pytest": {"-p", "-o", "-c", "--basetemp", "--rootdir", "--override-ini", "--config-file",
               "--confcutdir", "--junitxml", "--junit-xml", "--result-log", "--report-log",
               "--log-file", "--debug", "--pastebin", "--cov", "--cov-report", "--lf", "--sw"},
    "unittest": set(),
    "npm": {"--script-shell", "--prefix", "-C", "--userconfig", "--globalconfig", "--cache",
            "--node-options", "--call", "-c", *_JS_DENIED},
    "js": _JS_DENIED,
    "go": {"-exec", "-toolexec", "-o", "-c", "-coverprofile", "-cpuprofile", "-memprofile",
           "-blockprofile", "-mutexprofile", "-trace", "-outputdir", "-modfile", "-overlay",
           "-pkgdir", "-fuzz", "-json"},
    "cargo": {"--target-dir", "--config", "-Z", "--manifest-path", "--artifact-dir"},
    "dotnet": {"-o", "--output", "--results-directory", "-d", "--diag", "-l", "--logger",
               "--collect", "-s", "--settings"},
    "mvn": {"-f", "--file", "-s", "--settings", "-gs", "--global-settings", "-t", "--toolchains",
            "-l", "--log-file"},
    "gradle": {"-p", "--project-dir", "-c", "--settings-file", "-b", "--build-file", "-I",
               "--init-script", "-g", "--gradle-user-home"},
}
# pytest short flags that take no value, so "-xq" is a cluster; any other letter starts a value.
_PYTEST_NOARG_FLAGS = set("xqvslh")


def _family(prefix: list[str]) -> str:
    head = prefix[-1] if prefix[-1] in ("pytest", "unittest") else prefix[0]
    if prefix[0] == "npx":
        return "js"
    return {"python": "pytest", "python3": "pytest", "py": "pytest"}.get(head, head)


def _outside_project(value: str) -> bool:
    """Absolute, home-relative or parent-relative paths point outside the project."""
    if re.match(r"^([A-Za-z]:|[\\/]|~)", value):
        return True
    return ".." in re.split(r"[\\/]", value)


def _check_arguments(family: str, args: list[str]) -> str | None:
    """Return why the arguments are refused, or None when they are fine."""
    denied = _DENIED_OPTIONS.get(family, set())
    for tok in args:
        name, _, value = tok.partition("=") if tok.startswith("-") else ("", "", tok)
        if name:
            canonical = "-" + name.lstrip("-") if family == "go" else name
            if canonical in denied:
                return f"option '{name}' is not allowed (it runs other programs, loads extra code or writes files)."
            if family == "pytest" and not name.startswith("--"):
                for ch in name[1:]:
                    if "-" + ch in denied:
                        return f"option '-{ch}' is not allowed (it loads extra code or reads config from elsewhere)."
                    if ch not in _PYTEST_NOARG_FLAGS:
                        break
        if value and _outside_project(value):
            return f"argument '{tok}' points outside the project folder. Use paths relative to the project root."
    return None


def split_command(cmd: str) -> list[str]:
    """Split like a POSIX shell (quotes group words) but keep backslashes literal, so Windows
    paths such as tests\\unit\\test_a.py survive. Raises ValueError on unbalanced quotes."""
    lexer = shlex.shlex(cmd, posix=True)
    lexer.whitespace_split = True
    lexer.escape = ""
    lexer.commenters = ""
    return list(lexer)


def is_command_allowed(cmd: str) -> tuple[bool, str]:
    """Return (allowed?, reason). Token-based prefix match, no shell syntax at all."""
    if not cmd or not cmd.strip():
        return False, "Empty command."
    bad = sorted(SHELL_METACHARS.intersection(cmd))
    if bad:
        shown = ", ".join(repr(c) for c in bad)
        return False, f"Command contains forbidden shell characters ({shown}). Only a single plain test command is allowed."
    try:
        tokens = split_command(cmd)
    except ValueError as exc:
        return False, f"Could not parse command: {exc}"
    for prefix in _ALLOWED_TOKENS:
        if tokens[: len(prefix)] == prefix:
            problem = _check_arguments(_family(prefix), tokens[len(prefix):])
            if problem:
                return False, f"Command '{cmd}' rejected: {problem}"
            return True, f"Allowed (matches '{' '.join(prefix)}')."
    return False, (
        f"Command '{cmd}' is not an allowed test command. Allowed prefixes: "
        + ", ".join(ALLOWED_TEST_COMMANDS)
    )


def _resolve_executable(name: str) -> str | None:
    """Find the program to run without a shell (npm -> npm.cmd on Windows)."""
    if name in ("python", "python3", "py"):
        return sys.executable  # run with the tool's own interpreter (deterministic, venv-aware)
    found = shutil.which(name)
    if found:
        return found
    # Fallback: scripts installed next to the current interpreter (venv not activated).
    scripts = Path(sys.executable).parent
    for cand in (name, name + ".exe", name + ".cmd"):
        if (scripts / cand).exists():
            return str(scripts / cand)
    return None


_SECRET_ENV_WORDS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD", "CREDENTIAL", "AUTH")


def child_env() -> dict[str, str]:
    """Environment for the inspected project's tests: ours minus anything secret-looking.

    The project's tests are code we do not trust; their output goes back to the model, so
    our ANTHROPIC_API_KEY (and similar) must never be visible to them."""
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith("ANTHROPIC_")
           and not any(word in k.upper() for word in _SECRET_ENV_WORDS)}
    # Keep the inspected project untouched: no .pyc files, no .pytest_cache.
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTEST_ADDOPTS"] = (env.get("PYTEST_ADDOPTS", "") + " -p no:cacheprovider").strip()
    env["PYTHONUTF8"] = "1"            # we decode the output as UTF-8, so Python children
    env["PYTHONIOENCODING"] = "utf-8"  # must write UTF-8 too (not the Windows ANSI code page)
    env["npm_config_yes"] = "false"  # npx must not download a package that is not installed
    return env


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill the test process and everything it started (npm.cmd -> node, mvn.cmd -> java ...).
    Killing only the direct child leaves grandchildren holding our pipes open."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        import signal
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    proc.kill()
    try:
        proc.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        pass  # give up on the leftover output; the processes are gone


def run_test_command(cmd: str, project_root: Path | str, timeout: float = TEST_TIMEOUT_SECONDS) -> str:
    """Run an allowed test command inside the project. Never raises; returns text for the model."""
    ok, reason = is_command_allowed(cmd)
    if not ok:
        return f"ERROR: command rejected. {reason}"
    tokens = split_command(cmd)
    exe = _resolve_executable(tokens[0])
    if exe is None:
        return f"ERROR: executable '{tokens[0]}' was not found on PATH."
    argv = [exe, *tokens[1:]]

    env = child_env()
    try:
        proc = subprocess.Popen(
            argv, shell=False, cwd=str(project_root), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0,
            start_new_session=sys.platform != "win32",
        )
    except OSError as exc:
        return f"ERROR: could not start test command: {exc}"
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        return f"ERROR: test command timed out after {timeout} seconds (timeout). The tests may hang."

    output = (stdout or "") + (stderr or "")
    note = ""
    if len(output) > MAX_TEST_OUTPUT_CHARS:
        output = output[-MAX_TEST_OUTPUT_CHARS:]
        note = f"[output truncated: showing last {MAX_TEST_OUTPUT_CHARS} chars]\n"
    return f"exit code: {proc.returncode}\n{note}{output}"


# ---------------------------------------------------------------- path policy

_SECRET_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".env", ".jks", ".keystore", ".p8", ".ppk"}
_SECRET_NAMES = {".npmrc", ".pypirc", ".netrc", "_netrc", ".git-credentials", ".pgpass", ".htpasswd"}
_SSH_KEY_PREFIXES = ("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519")


def is_secret_path(path: str | Path) -> bool:
    """Name-based policy: env files, keys, keystores, tool credential files."""
    name = Path(str(path)).name.lower()
    return (
        name.startswith(".env")                     # .env, .env.local, .envrc, .env-prod
        or Path(name).suffix in _SECRET_SUFFIXES    # prod.env, key.pem, app.jks ...
        or name in _SECRET_NAMES
        or name.startswith(_SSH_KEY_PREFIXES)
        or "credentials" in name
        or "secret" in name
    )


def resolve_inside(project_root: str | Path, rel_path: str | Path) -> Path:
    """Resolve rel_path against project_root; raise ValueError if it escapes the root."""
    root = Path(project_root).resolve()
    p = Path(str(rel_path))
    candidate = p if p.is_absolute() else root / p
    resolved = candidate.resolve()
    try:
        resolved.relative_to(root)
    except ValueError:
        raise ValueError(f"Path '{rel_path}' is outside the project root.") from None
    return resolved


# ---------------------------------------------------------------- metrics

def compute_cost(input_tokens: int, output_tokens: int,
                 cache_write_tokens: int = 0, cache_read_tokens: int = 0) -> float:
    """input_tokens here = uncached input only (as reported by usage.input_tokens)."""
    return (input_tokens * PRICE_INPUT_PER_MTOK
            + output_tokens * PRICE_OUTPUT_PER_MTOK
            + cache_write_tokens * PRICE_CACHE_WRITE_PER_MTOK
            + cache_read_tokens * PRICE_CACHE_READ_PER_MTOK) / 1e6


@dataclass
class RunResult:
    variant: str              # "api" | "sdk"
    project: str
    report_markdown: str
    turns: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    duration_s: float
    report_path: str = ""
    extra: dict = field(default_factory=dict)  # variant-specific notes (not in CSV)


CSV_FIELDS = ["timestamp", "variant", "project", "turns", "input_tokens", "output_tokens",
              "cost_usd", "duration_s", "report_path"]


def save_run(result: RunResult, reports_dir: Path = REPORTS_DIR, runs_csv: Path = RUNS_CSV) -> RunResult:
    """Write the report, append to runs.csv, print one metrics line."""
    now = datetime.now()
    project_name = Path(result.project).name or "project"
    reports_dir.mkdir(parents=True, exist_ok=True)
    report_path = reports_dir / f"{result.variant}_{project_name}_{now:%Y%m%d-%H%M%S}.md"
    report_path.write_text(result.report_markdown, encoding="utf-8")
    try:
        result.report_path = str(report_path.relative_to(TOOL_ROOT))
    except ValueError:
        result.report_path = str(report_path)

    new_file = not runs_csv.exists()
    with runs_csv.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        if new_file:
            writer.writeheader()
        row = {k: v for k, v in asdict(result).items() if k in CSV_FIELDS}
        row["project"] = project_name
        row["cost_usd"] = f"{result.cost_usd:.4f}"
        row["duration_s"] = f"{result.duration_s:.1f}"
        row["timestamp"] = now.isoformat(timespec="seconds")
        writer.writerow(row)

    print(format_metrics(result))
    return result


def format_metrics(r: RunResult) -> str:
    return (f"[{r.variant}] turns={r.turns} in={r.input_tokens:,} out={r.output_tokens:,} "
            f"cost=${r.cost_usd:.2f} time={r.duration_s:.1f}s -> {r.report_path}")


def count_code_lines(path: str | Path) -> int:
    """Non-blank, non-comment lines of a Python file."""
    n = 0
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            n += 1
    return n


def load_env() -> None:
    """Load ANTHROPIC_API_KEY from the tool's .env (not from the inspected project)."""
    from dotenv import load_dotenv
    load_dotenv(TOOL_ROOT / ".env")


def require_api_key() -> None:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError(
            "ANTHROPIC_API_KEY is missing. Create a .env file next to shared.py with "
            "ANTHROPIC_API_KEY=sk-ant-... (see .env.example)."
        )


def validate_project(project_path: str | Path) -> Path:
    p = Path(project_path).expanduser().resolve()
    if not p.is_dir():
        raise FileNotFoundError(f"Project folder not found: {project_path}")
    return p


def cli_main(description: str, runner, extra_errors: tuple = (), argv: list[str] | None = None) -> int:
    """The command-line entry point both agents share: parse, run, print notes, save."""
    load_env()
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("project_path")
    parser.add_argument("--test-cmd", default=None, help="Override the test command (must be on the allow-list)")
    args = parser.parse_args(argv)
    try:
        result = runner(args.project_path, args.test_cmd)
    except (FileNotFoundError, ValueError, RuntimeError, *extra_errors) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for note in result.extra.get("notes", []):
        print(f"note: {note}", file=sys.stderr)
    save_run(result)
    return 0
