"""Streamlit UI: run the API and/or SDK project checker and compare them side by side.

Run:  streamlit run app.py
"""
from __future__ import annotations

import truststore

truststore.inject_into_ssl()  # [env workaround] trust the Windows certificate store; before any HTTP lib loads

import pandas as pd
import streamlit as st

import shared

shared.load_env()

st.set_page_config(page_title="בדיקת פרויקטים: API מול SDK", layout="wide")

# =============================================================================================
# RTL STYLES (one block). Hebrew UI: everything RTL and right-aligned, except code, paths and
# shell commands, which stay LTR so `pytest` and C:\paths don't flip. Local fonts only.
# =============================================================================================
RTL_CSS = """
<style>
:root {
  --rtl-font: "Segoe UI", "Rubik", "Assistant", "Heebo", Arial, sans-serif;
  --ltr-mono: Consolas, "Cascadia Mono", "Courier New", monospace;
}

/* 1. Whole app RTL: main area, sidebar, headings, markdown, labels, widgets, tabs, alerts, tables */
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"], [data-testid="stSidebar"],
[data-testid="stHeading"], [data-testid="stMarkdown"], [data-testid="stMarkdownContainer"],
[data-testid="stCaptionContainer"], [data-testid="stWidgetLabel"], [data-testid="stRadio"],
[data-testid="stButton"], [data-testid="stTabs"], [data-baseweb="tab-list"],
[data-testid="stAlert"], [data-testid="stAlertContainer"], [data-testid="stSpinner"],
[data-testid="stTable"], [data-testid="stDataFrame"], [data-testid="stHorizontalBlock"] {
  direction: rtl;
  text-align: right;
  font-family: var(--rtl-font);
}
h1, h2, h3, h4, h5, h6, label, button, input, textarea, [role="tab"], [role="radiogroup"] {
  font-family: var(--rtl-font) !important;
}
[data-testid="stButton"] button, [role="tab"] { direction: rtl; }

/* 4. Mixed Hebrew/English lines: each paragraph/list item takes its direction from its own text */
[data-testid="stMarkdownContainer"] p,
[data-testid="stMarkdownContainer"] li,
[data-testid="stAlert"] p { unicode-bidi: plaintext; text-align: right; }
[data-testid="stMarkdownContainer"] ul,
[data-testid="stMarkdownContainer"] ol { padding-right: 1.5em; padding-left: 0; }

/* 3. Markdown tables in the reports (and st.table): RTL, right-aligned cells */
[data-testid="stMarkdownContainer"] table, [data-testid="stTable"] table {
  direction: rtl;
  width: 100%;
  border-collapse: collapse;
}
[data-testid="stMarkdownContainer"] th, [data-testid="stMarkdownContainer"] td,
[data-testid="stTable"] th, [data-testid="stTable"] td {
  text-align: right !important;
  unicode-bidi: plaintext;
  vertical-align: top;
}

/* 2. Code, paths and commands stay LTR, also inside RTL paragraphs and table cells */
code, pre, kbd, samp, .ltr,
[data-testid="stCode"] {
  direction: ltr !important;
  unicode-bidi: embed;
  text-align: left !important;
  font-family: var(--ltr-mono) !important;
}
pre, [data-testid="stCode"] pre { unicode-bidi: isolate; }
td code, th code, li code, p code { white-space: nowrap; }

/* Path and test-command fields always hold a path or a shell command: LTR input, RTL label */
[data-testid="stTextInput"] input {
  direction: ltr;
  unicode-bidi: embed;
  text-align: left;
  font-family: var(--ltr-mono) !important;
}
</style>
"""
st.markdown(RTL_CSS, unsafe_allow_html=True)
# ============================================================================ end RTL STYLES

st.title("סוכן בדיקת פרויקטים: API מול SDK")

LOC = {
    "api_agent.py": shared.count_code_lines(shared.TOOL_ROOT / "api_agent.py"),
    "sdk_agent.py": shared.count_code_lines(shared.TOOL_ROOT / "sdk_agent.py"),
}

VARIANT_NAME = {"api": "API", "sdk": "SDK"}

HISTORY_COLUMNS = {
    "timestamp": "זמן הריצה",
    "variant": "גרסה",
    "project": "פרויקט",
    "turns": "סבבים",
    "input_tokens": "טוקני קלט",
    "output_tokens": "טוקני פלט",
    "cost_usd": "עלות (USD)",
    "duration_s": "משך (שניות)",
    "report_path": "קובץ הדוח",
}


def _hebrew_note(note: str) -> str:
    """The agents write their run notes in English; show them in Hebrew in the UI."""
    if note.startswith("Reached MAX_TURNS"):
        return f"הסוכן הגיע למגבלת הסבבים ({shared.MAX_TURNS}), והסבב האחרון נוצל לכתיבת הדוח."
    if "refusal" in note:
        return "המודל סירב לבקשה (stop_reason=refusal)."
    if "max_tokens" in note:
        return "התשובה הסופית הגיעה למגבלת max_tokens ועלולה להיות קטועה."
    if "API error" in note:
        return "שגיאת API באמצע הריצה: הדוח חלקי, והעלות כוללת רק את הקריאות שהצליחו."
    if note.startswith("SDK result"):
        return f"ה-SDK דיווח על תוצאה חריגה: `{note}`"
    return note


def _hebrew_error(exc: Exception) -> str:
    if isinstance(exc, RuntimeError) and "ANTHROPIC_API_KEY" in str(exc):
        return "חסר מפתח API. צרי קובץ `.env` ליד `shared.py` עם השורה `ANTHROPIC_API_KEY=sk-ant-...` (ראי `.env.example`)."
    if isinstance(exc, FileNotFoundError):
        return "תיקיית הפרויקט לא נמצאה. בדקי את הנתיב."
    if isinstance(exc, ValueError) and "--test-cmd" in str(exc):
        return ("פקודת הבדיקות נדחתה: היא לא ברשימת הפקודות המותרות, או שיש בה תווי shell. "
                "דוגמאות לפקודות מותרות: `pytest`, `npm test`, `go test ./...`.")
    return f"שגיאה: `{type(exc).__name__}: {exc}`"


def _run_variant(variant: str, path: str, test_cmd: str | None) -> shared.RunResult:
    if variant == "api":
        from api_agent import run_api_agent
        result = run_api_agent(path, test_cmd)
    else:
        from sdk_agent import run_sdk_agent
        result = run_sdk_agent(path, test_cmd)
    return shared.save_run(result)


tab_run, tab_history = st.tabs(["הרצה", "היסטוריה"])

with tab_run:
    path = st.text_input("נתיב לתיקיית הפרויקט", value=str(shared.TOOL_ROOT / "sample_project"))
    test_cmd = st.text_input("פקודת בדיקות (לא חובה, במקום הבחירה של הסוכן)", value="").strip() or None
    choice = st.radio("איזו גרסה להריץ?", ["שתיהן", "API", "SDK"], horizontal=True)

    if st.button("הרץ", type="primary"):
        variants = {"API": ["api"], "SDK": ["sdk"], "שתיהן": ["api", "sdk"]}[choice]
        st.session_state["results"] = {}
        try:
            shared.require_api_key()
            shared.validate_project(path)
            shared.check_test_cmd_override(test_cmd)
        except (RuntimeError, FileNotFoundError, ValueError) as exc:
            st.error(_hebrew_error(exc))
        else:
            for v in variants:  # one after the other, never in parallel, so timings stay clean
                with st.spinner(f"מריץ את גרסת {VARIANT_NAME[v]}..."):
                    try:
                        st.session_state["results"][v] = _run_variant(v, path, test_cmd)
                    except Exception as exc:  # show a clear message, not a traceback
                        st.error(f"גרסת {VARIANT_NAME[v]} נכשלה. {_hebrew_error(exc)}")

    results: dict = st.session_state.get("results", {})
    if results:
        # In the RTL layout the first column is on the right: API right, SDK left.
        ordered = [(v, results[v]) for v in ("api", "sdk") if v in results]
        cols = st.columns(len(ordered))
        for col, (v, r) in zip(cols, ordered):
            with col:
                st.subheader(f"גרסת {VARIANT_NAME[v]}")
                st.caption(f"הדוח נשמר ב: `{r.report_path}`")
                for note in r.extra.get("notes", []):
                    st.warning(_hebrew_note(note))
                st.markdown(r.report_markdown)

        st.subheader("השוואת מדדים")
        table = pd.DataFrame({
            VARIANT_NAME[v]: {
                "סבבים": r.turns,
                "טוקני קלט": f"{r.input_tokens:,}",
                "טוקני פלט": f"{r.output_tokens:,}",
                "עלות (USD)": f"${r.cost_usd:.4f}",
                "משך (שניות)": f"{r.duration_s:.1f}",
                "שורות קוד בקובץ הסוכן": LOC[f"{v}_agent.py"],
            }
            for v, r in ordered
        })
        st.table(table)
    else:
        st.info(f"שורות קוד בקובצי הסוכנים: `api_agent.py` = {LOC['api_agent.py']}, "
                f"`sdk_agent.py` = {LOC['sdk_agent.py']}")

with tab_history:
    if shared.RUNS_CSV.exists():
        history = pd.read_csv(shared.RUNS_CSV).rename(columns=HISTORY_COLUMNS)
        history["גרסה"] = history["גרסה"].str.upper()
        st.table(history.iloc[::-1].reset_index(drop=True))  # newest first; HTML table so RTL applies
    else:
        st.info("עדיין אין ריצות. הקובץ `runs.csv` ייווצר אחרי הריצה הראשונה.")
