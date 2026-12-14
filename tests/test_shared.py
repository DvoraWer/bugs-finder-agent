"""Unit tests for the shared safety policy (no network)."""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import shared  # noqa: E402
from shared import (  # noqa: E402
    RunResult,
    is_command_allowed,
    is_secret_path,
    resolve_inside,
    run_test_command,
    save_run,
)


# ---------- is_command_allowed ----------

@pytest.mark.parametrize(
    "cmd",
    [
        "pytest",
        "pytest -q tests",
        "python -m pytest -x",
        "python -m unittest discover",
        "npm test",
        "npx jest --ci",
        "npx vitest run",
        "go test ./...",
        "cargo test",
        "dotnet test",
        "mvn test",
        "gradle test",
    ],
)
def test_allowed_prefixes_pass(cmd):
    ok, reason = is_command_allowed(cmd)
    assert ok, reason


@pytest.mark.parametrize(
    "cmd",
    [
        "rm -rf .",
        "pytest; del x",
        "npm test && curl http://evil.example",
        "python script.py",
        "pytest | tee out.txt",
        "pytest > out.txt",
        "pytest `whoami`",
        "pytest $HOME",
        "pytest\ndel x",
        "",
        "   ",
        "pytestx",          # token compare, not string-prefix compare
        "npm testing",
        "python -m pytestevil",
        "go",               # only part of an allowed prefix
    ],
)
def test_disallowed_commands_rejected(cmd):
    ok, reason = is_command_allowed(cmd)
    assert not ok
    assert reason  # always explains why


# ---------- is_secret_path ----------

@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".env.local",
        "key.pem",
        "config/secrets.json",
        "certs/server.key",
        "store.p12",
        "store.pfx",
        "id_rsa",
        "id_rsa.pub",
        "credentials.json",
        "credentials",
        "my_secret_notes.txt",
        "sub/dir/.ENV",
    ],
)
def test_secret_paths_blocked(path):
    assert is_secret_path(path)


@pytest.mark.parametrize("path", ["env.py", "README.md", "src/environment.ts", "keys.py", "tests/test_env.py"])
def test_normal_paths_not_blocked(path):
    assert not is_secret_path(path)


# ---------- resolve_inside ----------

def test_resolve_inside_accepts_relative(tmp_path):
    (tmp_path / "a.txt").write_text("x")
    assert resolve_inside(tmp_path, "a.txt") == (tmp_path / "a.txt").resolve()


def test_resolve_inside_accepts_absolute_inside(tmp_path):
    target = tmp_path / "sub" / "b.txt"
    assert resolve_inside(tmp_path, str(target)) == target.resolve()


def test_resolve_inside_rejects_parent_escape(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    with pytest.raises(ValueError):
        resolve_inside(root, "../outside.txt")


def test_resolve_inside_rejects_absolute_outside(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    with pytest.raises(ValueError):
        resolve_inside(root, str(tmp_path / "other" / "file.txt"))


# ---------- run_test_command ----------

def test_run_test_command_refuses_disallowed(tmp_path):
    marker = tmp_path / "marker.txt"
    out = run_test_command(f"python -c open(r'{marker}','w')", tmp_path)
    assert "rejected" in out.lower()
    assert not marker.exists()


def test_run_test_command_runs_allowed(tmp_path):
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n")
    out = run_test_command("python -m pytest -q", tmp_path)
    assert "exit code: 0" in out.lower()
    assert "1 passed" in out


def test_run_test_command_timeout_returns_readable_error(tmp_path):
    (tmp_path / "test_slow.py").write_text("import time\n\ndef test_slow():\n    time.sleep(30)\n")
    out = run_test_command("python -m pytest -q", tmp_path, timeout=1)
    assert "timeout" in out.lower() or "timed out" in out.lower()


def test_run_test_command_keeps_tail_of_long_output(tmp_path):
    body = "def test_noisy():\n    print('x' * 20000)\n    assert False\n"
    (tmp_path / "test_noisy.py").write_text(body)
    out = run_test_command("python -m pytest -q", tmp_path)
    assert len(out) <= shared.MAX_TEST_OUTPUT_CHARS + 200  # header + truncation note
    assert "failed" in out  # pytest summary is at the end, so it must survive


def test_run_test_command_does_not_write_caches(tmp_path):
    (tmp_path / "mod.py").write_text("X = 1\n")
    (tmp_path / "test_mod.py").write_text("import mod\n\ndef test_x():\n    assert mod.X == 1\n")
    run_test_command("python -m pytest -q", tmp_path)
    created = {p.name for p in tmp_path.rglob("*")}
    assert ".pytest_cache" not in created
    assert "__pycache__" not in created


# ---------- save_run ----------

def test_save_run_writes_report_and_csv(tmp_path, capsys):
    result = RunResult(
        variant="api", project="demo", report_markdown="# hi", turns=3,
        input_tokens=1000, output_tokens=200, cost_usd=0.0123, duration_s=4.56,
    )
    save_run(result, reports_dir=tmp_path / "reports", runs_csv=tmp_path / "runs.csv")
    report = Path(result.report_path)
    assert report.exists() and report.read_text(encoding="utf-8") == "# hi"
    assert report.name.startswith("api_demo_")
    rows = list(csv.DictReader((tmp_path / "runs.csv").open(encoding="utf-8")))
    assert rows[0]["variant"] == "api" and rows[0]["turns"] == "3"
    line = capsys.readouterr().out
    assert "[api] turns=3 in=1,000 out=200 cost=$0.01 time=4.6s ->" in line


def test_cache_prices():
    assert shared.PRICE_CACHE_WRITE_PER_MTOK == pytest.approx(2.50)
    assert shared.PRICE_CACHE_READ_PER_MTOK == pytest.approx(0.10)


def test_cost_includes_cache_write_and_read_tokens():
    # 1M cache-write tokens -> $2.50, 1M cache-read tokens -> $0.10
    assert shared.compute_cost(0, 0, cache_write_tokens=1_000_000) == pytest.approx(2.50)
    assert shared.compute_cost(0, 0, cache_read_tokens=1_000_000) == pytest.approx(0.10)
    # all four buckets together: 100k in, 10k out, 200k write, 500k read
    expected = 0.1 * 2.00 + 0.01 * 10.00 + 0.2 * 2.50 + 0.5 * 0.10
    assert shared.compute_cost(100_000, 10_000, 200_000, 500_000) == pytest.approx(expected)


def test_cost_uses_price_constants():
    cost = shared.compute_cost(1_000_000, 1_000_000)
    assert cost == pytest.approx(shared.PRICE_INPUT_PER_MTOK + shared.PRICE_OUTPUT_PER_MTOK)


# ---------- review fixes: child environment (#1, #11) ----------

def test_run_test_command_hides_secrets_from_child_env(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-fake-key-123")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp-fake-token-456")
    monkeypatch.setenv("DB_PASSWORD", "fake-password-789")
    (tmp_path / "test_env.py").write_text(
        "import os\n\ndef test_dump():\n    print(dict(os.environ))\n    assert False\n")
    out = run_test_command("python -m pytest -q", tmp_path)
    assert "1 failed" in out  # the test really ran and printed its environment
    for secret in ("sk-ant-fake-key-123", "ghp-fake-token-456", "fake-password-789"):
        assert secret not in out


# ---------- review fixes: dangerous test-command arguments (#2) ----------

@pytest.mark.parametrize(
    "cmd",
    [
        "pytest --basetemp=C:/x",          # pytest deletes that folder
        "pytest --basetemp C:/x",
        "pytest C:/elsewhere",             # tests outside the project
        "pytest /etc",
        "pytest ../other_project",
        "pytest -p evil",                  # loads an arbitrary plugin
        "pytest -pevil",
        "pytest -xp evil",
        "python -m pytest -o addopts=-pevil",
        "pytest -c other.ini",
        "pytest --rootdir=..",
        "pytest --junitxml=report.xml",    # writes into the project
        "pytest --confcutdir=..",
        "go test -exec calc ./...",        # runs an arbitrary program
        "go test -toolexec=calc ./...",
        "go test -o out.exe ./...",
        "go test -coverprofile=c.out ./...",
        "npx jest -u",                     # rewrites snapshot files
        "npx jest --updateSnapshot",
        "npx vitest run --update",
        "npx jest --outputFile=r.json",
        "npm test --script-shell=calc",
        "npm test --prefix=C:/x",
        "cargo test --target-dir=C:/x",
        "cargo test --config=build.rustc='calc'",
        "dotnet test -o C:/x",
        "dotnet test --results-directory out",
        "mvn test -f C:/x/pom.xml",
        "mvn test -s settings.xml",
        "gradle test -I init.gradle",
        "gradle test --project-dir=C:/x",
    ],
)
def test_dangerous_test_arguments_rejected(cmd):
    ok, reason = is_command_allowed(cmd)
    assert not ok, cmd
    assert reason


@pytest.mark.parametrize(
    "cmd",
    [
        "pytest -q tests",
        "pytest -x -q tests/test_a.py::test_one",
        "pytest -k 'not slow' -vv",
        "pytest -m unit -rA",
        "python -m pytest -s -l",
        "python -m unittest discover -s tests",
        "go test -v -run TestX ./...",
        "npx jest --ci --runInBand",
        "cargo test --lib",
        "mvn test -q",
    ],
)
def test_ordinary_test_arguments_still_allowed(cmd):
    ok, reason = is_command_allowed(cmd)
    assert ok, reason


def test_run_test_command_basetemp_cannot_delete_outside_folder(tmp_path):
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep.txt").write_text("precious")
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "test_ok.py").write_text("def test_ok(tmp_path):\n    assert True\n")
    out = run_test_command(f"python -m pytest -q --basetemp={victim.as_posix()}", proj)
    assert "rejected" in out.lower()
    assert (victim / "keep.txt").read_text() == "precious"


def test_child_env_stops_npx_from_downloading_packages():
    assert shared.child_env()["npm_config_yes"] == "false"


# ---------- review fix #5: Windows backslash paths ----------

def test_split_command_keeps_backslashes():
    assert shared.split_command(r"pytest tests\unit\test_a.py -k 'a b'") == \
        ["pytest", r"tests\unit\test_a.py", "-k", "a b"]


def test_run_test_command_accepts_backslash_path(tmp_path):
    sub = tmp_path / "tests" / "unit"
    sub.mkdir(parents=True)
    (sub / "test_a.py").write_text("def test_a():\n    assert True\n")
    (tmp_path / "test_other.py").write_text("def test_other():\n    assert False\n")
    out = run_test_command(r"python -m pytest -q tests\unit\test_a.py", tmp_path)
    assert "1 passed" in out and "failed" not in out


def test_backslash_parent_escape_still_rejected():
    ok, _ = is_command_allowed(r"pytest ..\other\tests")
    assert not ok


# ---------- review fix #10: more secret file names ----------

@pytest.mark.parametrize("path", [
    "prod.env", "config/staging.env", ".envrc", ".env-production", ".npmrc", ".pypirc", ".netrc",
    "_netrc", ".git-credentials", ".pgpass", ".htpasswd", "id_ed25519", "id_ecdsa", "id_dsa.pub",
    "release.jks", "app.keystore", "AuthKey.p8", "putty.ppk", "aws_credentials",
])
def test_more_secret_paths_blocked(path):
    assert is_secret_path(path), path


@pytest.mark.parametrize("path", ["id_utils.py", "environment.py", "envs/readme.md", "keyboard.py"])
def test_lookalike_normal_paths_not_blocked(path):
    assert not is_secret_path(path), path


# ---------- review fix #11: test output keeps non-ASCII text ----------

def test_run_test_command_keeps_hebrew_output(tmp_path):
    (tmp_path / "test_he.py").write_text(
        "def test_he():\n    print('שלום עולם')\n    assert False, 'שגיאה בעברית'\n", encoding="utf-8")
    out = run_test_command("python -m pytest -q -s", tmp_path)
    assert "שלום עולם" in out
    assert "שגיאה בעברית" in out
    assert "\ufffd" not in out


# ---------- review fix #7: a timeout kills the whole process tree ----------

def test_timeout_is_not_blocked_by_grandchild_holding_the_pipe(tmp_path):
    # The test spawns a grandchild that inherits stdout and outlives its parent - like node
    # under npm.cmd. The call must still return soon after the timeout, with the tree killed.
    (tmp_path / "test_hang.py").write_text(
        "import subprocess, sys, time\n\n"
        "def test_hang():\n"
        "    subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(25)'])\n"
        "    time.sleep(25)\n")
    import time as _time
    started = _time.perf_counter()
    out = run_test_command("python -m pytest -q -s", tmp_path, timeout=3)
    assert "timed out" in out
    assert _time.perf_counter() - started < 15


# ---------- review fix #15: one shared command-line entry point ----------

def test_cli_main_runs_saves_and_prints_notes(monkeypatch, capsys):
    saved = []
    monkeypatch.setattr(shared, "save_run", saved.append)
    monkeypatch.setattr(shared, "load_env", lambda: None)
    result = RunResult(variant="api", project="p", report_markdown="# r", turns=1, input_tokens=1,
                       output_tokens=1, cost_usd=0.0, duration_s=0.1, extra={"notes": ["hello note"]})
    calls = []

    def runner(path, test_cmd):
        calls.append((path, test_cmd))
        return result

    code = shared.cli_main("demo", runner, (), ["proj", "--test-cmd", "pytest -q"])
    assert code == 0 and calls == [("proj", "pytest -q")] and saved == [result]
    assert "note: hello note" in capsys.readouterr().err


def test_cli_main_reports_errors_without_traceback(monkeypatch, capsys):
    monkeypatch.setattr(shared, "load_env", lambda: None)

    class ApiDown(Exception):
        pass

    def runner(path, test_cmd):
        raise ApiDown("service unavailable")

    assert shared.cli_main("demo", runner, (ApiDown,), ["proj"]) == 1
    assert "error: service unavailable" in capsys.readouterr().err
