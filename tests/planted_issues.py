"""Grader for the e2e tests: which planted issues of sample_project a report found.

Lives under tests/ on purpose - never inside sample_project, so the agent cannot read the answers.
A planted issue counts only when a row of the "issues found" table names it: the row's type
column must be the matching issue type, so one row can count for at most one issue, and
mentions in the summary or notes count for nothing.
"""
from __future__ import annotations

import re

# name -> (type column, file column, row text) patterns; all three must match.
PLANTED_ISSUES = {
    "median bug": (r"באג|נכשל", r"stats\.py", r"median"),
    "TODO": (r"TODO|FIXME", r"text_utils\.py", r"."),
    "duplicate code": (r"כפול|duplicat", r"text_utils\.py", r"normalize_(title|heading)"),
    "missing tests": (r"חסר כיסוי|כיסוי בדיקות", r"stats\.py|text_utils\.py",
                      r"slugify|normalize_heading|normalize_title|load_numbers|word_count"),
}


def issues_table_rows(report: str) -> list[list[str]]:
    """Cells of each data row in the '## בעיות שנמצאו' table."""
    match = re.search(r"^## בעיות שנמצאו\s*$(.*?)(?=^## |\Z)", report, re.MULTILINE | re.DOTALL)
    if not match:
        return []
    rows = []
    for line in match.group(1).splitlines():
        line = line.strip()
        if not line.startswith("|") or re.fullmatch(r"\|[\s|:-]*\|", line):
            continue  # not a table line, or the |---| separator
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) >= 6 and cells[0] != "#":
            rows.append(cells)
    return rows


def planted_issues_found(report: str) -> set[str]:
    found = set()
    for cells in issues_table_rows(report):
        file_cell, type_cell, text = cells[1], cells[3], " ".join(cells)
        for name, (type_rx, file_rx, text_rx) in PLANTED_ISSUES.items():
            if (re.search(type_rx, type_cell, re.IGNORECASE) and re.search(file_rx, file_cell)
                    and re.search(text_rx, text, re.IGNORECASE)):
                found.add(name)
                break  # one row, one issue
    return found
