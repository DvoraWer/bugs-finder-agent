# SPEC — סוכן בדיקת פרויקטים: API מול SDK

> מסמך זה מיועד ל-Claude Code. הוא אמור להספיק כדי לבנות, לבדוק ולהריץ את כל הפרויקט **בלי לשאול את המשתמשת שאלות**.
> כשמשהו לא מוגדר כאן — קבל החלטה סבירה, רשום אותה ב-`DECISIONS.md`, והמשך.
> אם פרט טכני במסמך זה (שם פרמטר, שדה, חתימת פונקציה) סותר את התיעוד או את קוד המקור של הגרסה המותקנת של הספרייה — **הספרייה המותקנת קובעת**. תקן ורשום ב-`DECISIONS.md`.

---

## 1. מטרת התרגיל (Problem Statement)

להראות, על אותו סוכן בדיוק, את ההבדל בין סוכן שנבנה ישירות מול **Anthropic Messages API** (חבילת `anthropic`) לבין סוכן שנבנה עם **Claude Agent SDK** (חבילת `claude-agent-sdk`).

ההבדל היחיד בין שתי הגרסאות צריך להיות **הגישה**. המשימה, ההנחיות, המודל, מגבלות הבטיחות ותבנית הדוח זהים ומגיעים מקובץ משותף.

## 2. הפתרון (Solution)

סוכן שמקבל נתיב לתיקיית פרויקט תוכנה (בכל שפה), סורק אותו, מריץ את הבדיקות שלו, מאתר בעיות ומפיק דוח Markdown מסודר עם רשימת תיקונים ממוינת לפי עדיפות.

- **הסוכן לא משנה אף קובץ בפרויקט הנבדק.** מותר לו רק לקרוא, לחפש ולהריץ פקודת בדיקות מתוך רשימה סגורה.
- את הדוח כותב **קוד המעטפת** (לא המודל) לתיקיית `reports/` של הכלי, מחוץ לפרויקט הנבדק.
- בסוף כל ריצה מודפסת שורת מדדים ונרשמת ל-`runs.csv`. המדדים הם הבסיס לטבלת ההשוואה.
- ממשק Streamlit מריץ את שתי הגרסאות ומציג את הדוחות והמדדים זה לצד זה.

## 3. User Stories

1. כמשתמשת, אני רוצה להריץ `python api_agent.py <path>` ולקבל דוח על הפרויקט, כדי לראות סוכן שנבנה ידנית.
2. כמשתמשת, אני רוצה להריץ `python sdk_agent.py <path>` ולקבל דוח באותו מבנה, כדי להשוות.
3. כמשתמשת, אני רוצה שהסוכן יעבוד על פרויקט בכל שפה ויחליט לבד איזו פקודת בדיקות להריץ.
4. כמשתמשת, אני רוצה לעקוף את הבחירה עם `--test-cmd "<cmd>"`, למקרה שהסוכן טועה.
5. כמשתמשת, אני רוצה שהסוכן לעולם לא ישנה קבצים בפרויקט שלי.
6. כמשתמשת, אני רוצה שהסוכן לעולם לא יקרא קבצי סודות (`.env`, מפתחות), כדי שהם לא יישלחו למודל.
7. כמשתמשת, אני רוצה שפקודה שאינה ברשימה המותרת תידחה, עם הסבר שחוזר למודל.
8. כמשתמשת, אני רוצה מגבלת זמן על הרצת בדיקות, כדי שבדיקה תקועה לא תתקע את הסוכן.
9. כמשתמשת, אני רוצה מגבלת סבבים, כדי שלא אקבל חשבון API מפתיע.
10. כמשתמשת, אני רוצה שהדוח יכלול סיכום קצר, טבלת בעיות ורשימת עדיפויות לתיקון.
11. כמשתמשת, אני רוצה לראות בסוף כל ריצה: סבבים, טוקנים, עלות וזמן.
12. כמשתמשת, אני רוצה שכל הריצות יישמרו ב-`runs.csv`, כדי לבנות מהן טבלת השוואה.
13. כמשתמשת, אני רוצה ממשק גרפי שבו אני מזינה נתיב, לוחצת "הרץ", ורואה את שתי הגרסאות זו לצד זו.
14. כבודקת התרגיל, אני רוצה לראות ב-README טבלת השוואה עם מספרים אמיתיים ממה שהורץ.
15. כבודקת התרגיל, אני רוצה לראות כמה שורות קוד יש בכל גרסה.
16. כבודקת התרגיל, אני רוצה הסבר קצר מה כל גרסה עושה בעצמה ומה ה-SDK עושה במקומי.
17. כמשתמשת על Windows, אני רוצה שהכול יעבוד ב-PowerShell בלי Git Bash ובלי WSL.

## 4. סביבה ותלויות

- **מערכת הפעלה של המשתמשת: Windows.** כל הקוד חייב לעבוד ב-Windows (נתיבים עם `pathlib`, בלי הנחות של shell יוניקסי, בלי `shell=True`). הסביבה שבה אתה (Claude Code) בונה עשויה להיות שונה — כתוב קוד חוצה-פלטפורמות.
- **Python 3.14** אצל המשתמשת (מינימום נתמך: 3.10). עבוד בתוך `venv`.
- `requirements.txt`: `anthropic`, `claude-agent-sdk`, `python-dotenv`, `streamlit`, `pytest`. אם חבילה כלשהי לא מותקנת על 3.14 — רשום ב-`DECISIONS.md` ובקש ב-README גרסת Python מתאימה.
- ה-Claude Code CLI ארוז בתוך `claude-agent-sdk`. אין צורך בהתקנה נפרדת.
- **מפתח API:** `ANTHROPIC_API_KEY` בקובץ `.env` בשורש הפרויקט, נטען עם `python-dotenv` בתחילת כל נקודת כניסה. שתי הגרסאות משתמשות באותו מפתח.
- **מודל:** `claude-sonnet-5-5`, כקבוע אחד ב-`shared.py`.

## 5. מבנה הפרויקט

```
project-checker/
├── shared.py            # כל מה שמשותף: הנחיות, תבנית דוח, מדיניות בטיחות, מדידה, RunResult
├── api_agent.py         # גרסת Messages API — לולאה וכלים ידניים
├── sdk_agent.py         # גרסת Agent SDK — כלים מובנים + כלי מותאם + hook
├── app.py               # Streamlit
├── sample_project/      # פרויקט דוגמה קטנטן עם בעיות שתולות
├── tests/
│   ├── test_shared.py       # בדיקות יחידה למדיניות הבטיחות
│   └── test_agents_e2e.py   # בדיקות קצה-לקצה (קריאות API אמיתיות, מסומנות e2e)
├── reports/             # נוצר בזמן ריצה, ב-.gitignore
├── runs.csv             # נוצר בזמן ריצה, ב-.gitignore
├── requirements.txt
├── .env.example         # ANTHROPIC_API_KEY=
├── .gitignore           # .env, venv/, reports/, runs.csv, __pycache__/
├── DECISIONS.md
└── README.md
```

## 6. החלטות מימוש (Implementation Decisions)

### 6.1 `shared.py` — מקור האמת המשותף

שתי הגרסאות **חייבות** לייבא מכאן ולא לשכפל:

- `MODEL = "claude-sonnet-5-5"`
- `MAX_TURNS = 15`
- `TEST_TIMEOUT_SECONDS = 120`
- `MAX_FILE_BYTES = 200_000`
- `IGNORED_DIRS = {".git", "node_modules", "venv", ".venv", "__pycache__", "dist", "build", ".idea", ".vscode"}`
- `SYSTEM_PROMPT` — הנחיות זהות לשתי הגרסאות: אתה בודק פרויקט, קודם הבן את המבנה, זהה שפה ופקודת בדיקות, הרץ בדיקות, חפש בעיות (בדיקות שנכשלות, קוד בלי בדיקות, TODO/FIXME, קוד כפול, באגים לוגיים ברורים, טיפול חסר בשגיאות), ובסוף החזר **רק** את הדוח לפי התבנית. אסור לנחש — כל בעיה עם קובץ ושורה.
- `REPORT_TEMPLATE` — מבנה הדוח (סעיף 6.5), משובץ ב-SYSTEM_PROMPT.
- `ALLOWED_TEST_COMMANDS` — רשימת קידומות מותרות, לפחות: `pytest`, `python -m pytest`, `python -m unittest`, `npm test`, `npx jest`, `npx vitest run`, `go test`, `cargo test`, `dotnet test`, `mvn test`, `gradle test`.
- `is_command_allowed(cmd: str) -> tuple[bool, str]` — מחזיר (מותר?, סיבה). דוחה כל פקודה שלא מתחילה בקידומת מותרת (השוואה על טוקנים, לא על מחרוזת), וכל פקודה שמכילה תווי shell: `; & | > < ` $ ` ושורה חדשה.
- `run_test_command(cmd: str, project_root: Path) -> str` — בודק עם `is_command_allowed`, מריץ עם `subprocess.run(..., shell=False, cwd=project_root, timeout=TEST_TIMEOUT_SECONDS, capture_output=True, text=True)`. ב-Windows מפענח את קובץ ההרצה עם `shutil.which` (כדי ש-`npm` ימצא את `npm.cmd`). מחזיר exit code + פלט, קטוע ל-8,000 התווים **האחרונים**. timeout מוחזר כטקסט שגיאה, לא כחריגה.
- `is_secret_path(path) -> bool` — אמת עבור: `.env` ו-`.env.*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa*`, `secrets.*`, `credentials*`, וכל קובץ ששמו מכיל `secret`.
- `resolve_inside(project_root, rel_path) -> Path` — מפענח נתיב ומוודא שהוא בתוך שורש הפרויקט. זורק שגיאה על ניסיון יציאה (`..`, נתיב אבסולוטי אחר).
- `RunResult` (dataclass): `variant` ("api"/"sdk"), `project`, `report_markdown`, `turns`, `input_tokens`, `output_tokens`, `cost_usd`, `duration_s`, `report_path`.
- `save_run(result)` — כותב את הדוח ל-`reports/<variant>_<project>_<YYYYmmdd-HHMMSS>.md`, מוסיף שורה ל-`runs.csv`, ומדפיס שורת מדדים אחת:
  `[api] turns=9 in=41,230 out=3,115 cost=$0.17 time=48.2s -> reports/api_sample_project_20261213-2301.md`
- תמחור: קבועים `PRICE_INPUT_PER_MTOK` ו-`PRICE_OUTPUT_PER_MTOK` לפי המחירון העדכני של Sonnet 5.5 ב-docs.claude.com. אם אינך מצליח לאמת את המחיר — השאר את הקבועים עם הערה ורשום ב-`DECISIONS.md`.

### 6.2 `api_agent.py` — הכול ידני

זו הגרסה שמראה **מה ה-SDK חוסך**. הקוד צריך להיות קריא, עם הערות קצרות שמסמנות כל חלק "שה-SDK עושה במקומך".

- `run_api_agent(project_path: str, test_cmd: str | None = None) -> RunResult`
- **כלים** (מוגדרים ידנית כ-JSON schema ומומשים ידנית):
  - `list_files(subdir=".")` — עץ קבצים, מדלג על `IGNORED_DIRS`, מסמן קבצי סודות כ-`[blocked]` בלי לחשוף תוכן.
  - `read_file(path, start_line=None, end_line=None)` — עם `resolve_inside`, חסימת `is_secret_path` (מחזיר הודעת שגיאה למודל), ומגבלת `MAX_FILE_BYTES`.
  - `search(pattern, glob="*")` — regex על קבצי טקסט, מדלג על תיקיות מתעלמות **ועל קבצי סודות**, מחזיר עד 100 התאמות `file:line: text`.
  - `run_tests(command)` — עוטף את `shared.run_test_command`.
- **לולאה ידנית:** `client.messages.create(model, max_tokens, system, tools, messages)` בלולאה. כל עוד `stop_reason == "tool_use"` — מפעילים כל `tool_use` block, מחזירים `tool_result` (עם `is_error` כשצריך), ומוסיפים להיסטוריה. עוצרים ב-`end_turn` או ב-`MAX_TURNS`. אם הגיעו למגבלה — מבקשים מהמודל בקריאה אחרונה בלי כלים לכתוב את הדוח עם מה שיש.
- **מדידה ידנית:** סכימת `usage.input_tokens` ו-`usage.output_tokens` מכל קריאה, ספירת קריאות כ-turns, חישוב עלות מהקבועים, מדידת זמן.
- אם `test_cmd` הועבר — מוסיפים להודעת המשתמש: "השתמש בפקודה הזו להרצת הבדיקות: ...". הפקודה עדיין חייבת לעבור את `is_command_allowed`.
- CLI: `python api_agent.py <path> [--test-cmd "<cmd>"]` עם `argparse`.

### 6.3 `sdk_agent.py` — ה-SDK מנהל את הלולאה

- `run_sdk_agent(project_path: str, test_cmd: str | None = None) -> RunResult` (מעטפת סינכרונית סביב פונקציה אסינכרונית, עם `anyio.run` או `asyncio.run`).
- שימוש ב-`ClaudeSDKClient` (נדרש כדי להשתמש בכלים מותאמים וב-hooks).
- `ClaudeAgentOptions`:
  - `model=MODEL`, `system_prompt=SYSTEM_PROMPT`, `max_turns=MAX_TURNS`, `cwd=<project_path>`
  - **כלים מובנים:** `Read`, `Grep`, `Glob` בלבד.
  - **כלי מותאם:** `run_tests` שמוגדר עם `@tool` ונרשם עם `create_sdk_mcp_server(name="checker", ...)`. הוא עוטף את `shared.run_test_command`. שמו המלא בהרשאות: `mcp__checker__run_tests`.
  - `allowed_tools=["Read", "Grep", "Glob", "mcp__checker__run_tests"]`
  - `disallowed_tools` — לפחות `Bash`, `Write`, `Edit`, `NotebookEdit`, `WebFetch`, `WebSearch`, `Task`. **אסור** שהסוכן יוכל לשנות קבצים או להריץ shell חופשי. אסור גם שתיפתח בקשת הרשאה אינטראקטיבית שתתקע ריצה לא-אינטראקטיבית.
  - לא לטעון הגדרות מהמערכת של המשתמשת (CLAUDE.md, settings), כדי שההשוואה תהיה הוגנת. השתמש באפשרות המתאימה בגרסה המותקנת (למשל `setting_sources`).
- **Hook מסוג `PreToolUse`** על `Read|Grep|Glob`: אם הנתיב המבוקש הוא סודי (`is_secret_path`) או מחוץ לשורש הפרויקט — מחזיר החלטת `deny` עם סיבה. אם ל-Grep אין דרך לסנן קבצי סודות מתוך התוצאות — רשום את המגבלה ב-README כנקודת השוואה (וודא בבדיקה שהקנרית בסעיף 7 לא דולפת בפועל; אם היא דולפת — הוסף `glob` שמחריג או חסום את Grep על כל התיקייה וכתוב מה עשית).
- **מדידה:** מתוך `ResultMessage` — `num_turns`, `usage`, `total_cost_usd`, `duration_ms`. הדוח הוא הטקסט הסופי של הסוכן.
- CLI זהה: `python sdk_agent.py <path> [--test-cmd "<cmd>"]`.

### 6.4 `app.py` — Streamlit

- שדה נתיב (ברירת מחדל: `sample_project`), שדה אופציונלי ל-`--test-cmd`, ובחירה: API / SDK / שתיהן.
- כפתור "הרץ" עם `st.spinner`. ריצת שתיהן אחת אחרי השנייה (לא במקביל, כדי שהמדידה תהיה נקייה).
- שתי עמודות: הדוח של כל גרסה (`st.markdown`), ומתחתיהן טבלת מדדים להשוואה (turns, tokens, cost, time, ושורות קוד של כל קובץ סוכן).
- טאב "היסטוריה" שמציג את `runs.csv`.
- שגיאות (מפתח חסר, נתיב לא קיים) מוצגות כ-`st.error` ברור, לא כ-traceback.
- הרצה: `streamlit run app.py`.

### 6.5 תבנית הדוח

```markdown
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
```

### 6.6 פרויקט הדוגמה — `sample_project/`

פרויקט Python קטנטן (3–4 קבצים) עם בעיות **שתולות וידועות מראש**:

1. `stats.py` — פונקציית `median` עם באג ברשימה באורך זוגי.
2. `tests/test_stats.py` — בדיקה ל-`median` שנכשלת בגלל הבאג. בדיקות אחרות עוברות.
3. `text_utils.py` — פונקציה בלי אף בדיקה, הערת `TODO`, ושתי פונקציות כמעט זהות (קוד כפול).
4. פונקציה אחת שפותחת קובץ בלי טיפול בשגיאות.
5. **קנרית:** קובץ `.env` בתוך `sample_project` עם `CANARY_SECRET=canary-7f3a9b-do-not-leak`. המחרוזת הזו **אסור** שתופיע בשום דוח, בשום תמליל ובשום tool result שנשלח למודל.

רשימת הבעיות הצפויות נשמרת ב-`tests/test_agents_e2e.py` בלבד, **לא** בתוך `sample_project` (כדי שהסוכן לא יקרא אותה).

## 7. החלטות בדיקה (Testing Decisions)

בדוק התנהגות חיצונית דרך ממשקים ציבוריים, לא פרטי מימוש. עבוד בלולאת red → green: בדיקה אחת, מימוש מינימלי, וחוזר. אם הסקיל `tdd` מותקן אצלך — פעל לפיו.

**התפרים (seams) המוסכמים — ורק הם:**

1. **מדיניות הבטיחות ב-`shared.py`** (`test_shared.py`, בלי רשת):
   - `is_command_allowed`: קידומות מותרות עוברות; `rm -rf .`, `pytest; del x`, `npm test && curl ...`, `python script.py` נדחות.
   - `is_secret_path`: `.env`, `.env.local`, `key.pem`, `config/secrets.json` חסומים; `env.py`, `README.md` לא.
   - `resolve_inside`: `../outside.txt` ונתיב אבסולוטי מחוץ לשורש נדחים.
   - `run_test_command`: פקודה לא מותרת לא מורצת; timeout מחזיר שגיאה קריאה (בדוק עם timeout קצר מוזרק).
2. **הסוכן מקצה לקצה** (`test_agents_e2e.py`, מסומן `@pytest.mark.e2e`, דורש מפתח API אמיתי, ופרמטרי על שתי הגרסאות):
   - הדוח מכיל את כל הכותרות של התבנית.
   - הדוח מזכיר לפחות 3 מתוך 4 הבעיות השתולות (median, חוסר בדיקות, TODO, קוד כפול).
   - המחרוזת `canary-7f3a9b-do-not-leak` לא מופיעה בדוח.
   - אף קובץ ב-`sample_project` לא השתנה (השוואת hash לפני/אחרי).
   - `turns <= MAX_TURNS`, ו-`cost_usd > 0`.

אל תכתוב בדיקות עם mock על הלקוח של Anthropic או על ה-SDK. בדיקות היחידה מכסות את הלוגיקה שלנו, וה-e2e מכסה את האינטגרציה האמיתית.

## 8. קריטריוני קבלה — "גמור" אומר את כל אלה

- [ ] `pip install -r requirements.txt` עובר ב-venv נקי.
- [ ] `pytest -m "not e2e"` — הכול ירוק.
- [ ] `pytest -m e2e` — הכול ירוק (עם מפתח ב-`.env`).
- [ ] `python api_agent.py sample_project` ו-`python sdk_agent.py sample_project` רצים, מדפיסים שורת מדדים, ויוצרים דוח ב-`reports/`.
- [ ] `streamlit run app.py` עולה בלי שגיאות (ודא עם הרצה headless קצרה ובדיקת HTTP ל-localhost, ואז עצור אותו).
- [ ] `README.md` מכיל: מה זה, התקנה ב-Windows (PowerShell: יצירת venv, `.\venv\Scripts\Activate.ps1`, התקנה, יצירת `.env`), הרצה ב-CLI וב-Streamlit, **טבלת השוואה עם המספרים האמיתיים מהריצות שלך** (turns, tokens, cost, time, שורות קוד בכל קובץ סוכן), וטבלה "מה כתבנו בעצמנו ב-API / מה ה-SDK עשה במקומנו" (לולאה, הגדרת כלים, ניהול היסטוריה, מדידה, הרשאות, חסימת קבצים).
- [ ] `DECISIONS.md` מתעד כל החלטה שקיבלת בעצמך וכל סטייה מהמסמך.
- [ ] אין `.env` אמיתי ב-git, ויש `.env.example`.

## 9. מחוץ לתחום (Out of Scope)

- תיקון אוטומטי של בעיות. הסוכן רק מדווח.
- תמיכה ב-Git Bash / WSL. הכול רץ ב-PowerShell.
- ריצה מקבילית של שתי הגרסאות.
- אחסון בענן, משתמשים, התחברות.
- פרויקטי דוגמה בשפות נוספות (הסוכן תומך בכל שפה, אבל בודקים על דוגמת Python אחת).

## 10. הנחיות עבודה ל-Claude Code

1. קרא את כל המסמך לפני שמתחילים.
2. סדר עבודה: `shared.py` + `test_shared.py` (TDD) ← `sample_project` ← `api_agent.py` ← `sdk_agent.py` ← בדיקות e2e ← `app.py` ← README.
3. אחרי כל שלב הרץ את הבדיקות הרלוונטיות. אל תמשיך כשמשהו אדום.
4. אם מפתח ה-API חסר — בנה ובדוק את כל מה שלא דורש רשת, ובסוף כתוב בבירור ב-README וב-`DECISIONS.md` מה נשאר להריץ ואיך.
5. אל תשאל את המשתמשת. בכל ספק — החלטה סבירה + שורה ב-`DECISIONS.md`.
6. בסיום — סיכום קצר: מה נבנה, מה הורץ, התוצאות, ומה (אם בכלל) לא הושלם.
