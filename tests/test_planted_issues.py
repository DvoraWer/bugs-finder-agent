"""Unit tests for the e2e grader itself (no network): a planted issue counts only when a row
of the report's issues table names it, and one row can count for at most one issue."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from planted_issues import planted_issues_found  # noqa: E402

HEAD = "# דוח בדיקת פרויקט: x\n\n## סיכום\n{summary}\n\n## בעיות שנמצאו\n" \
       "| # | קובץ | שורה | סוג | חומרה | תיאור | הצעה לתיקון |\n" \
       "|---|------|------|-----|-------|-------|-------------|\n{rows}\n\n## סדר עדיפויות לתיקון\n1. x\n\n## הערות\n-\n"


def _report(rows, summary="-"):
    return HEAD.format(rows="\n".join(rows), summary=summary)


def test_all_four_found_in_a_good_report():
    rows = [
        "| 1 | stats.py | 17 | באג לוגי | גבוהה | median מחזיר ערך שגוי באורך זוגי | ממוצע |",
        "| 2 | text_utils.py | 8 | TODO-FIXME | נמוכה | TODO פתוח | לממש |",
        "| 3 | text_utils.py | 9-22 | קוד כפול | בינונית | normalize_title ו-normalize_heading זהות | לאחד |",
        "| 4 | text_utils.py | 25 | חסר כיסוי בדיקות | נמוכה | slugify ללא בדיקות | להוסיף |",
    ]
    assert planted_issues_found(_report(rows)) == {"median bug", "TODO", "duplicate code", "missing tests"}


def test_one_row_counts_for_one_issue_only():
    # The old grader counted this single row as both "missing tests" and "duplicate code".
    rows = ["| 1 | text_utils.py | 21 | חסר כיסוי בדיקות | נמוכה | normalize_heading כפולה וללא בדיקות | - |"]
    assert planted_issues_found(_report(rows)) == {"missing tests"}


def test_mentions_outside_the_issues_table_do_not_count():
    summary = "הפונקציה median נבדקה, יש TODO אחד וקוד כפול."
    assert planted_issues_found(_report([], summary=summary)) == set()


def test_median_mentioned_without_a_bug_does_not_count():
    rows = ["| 1 | stats.py | 10 | חסר כיסוי בדיקות | נמוכה | median עם רשימה ריקה לא נבדק | - |"]
    assert "median bug" not in planted_issues_found(_report(rows))
