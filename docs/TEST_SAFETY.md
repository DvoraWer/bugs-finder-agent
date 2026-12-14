# מדיניות הבטיחות של הרצת הבדיקות

- **רק פקודות בדיקה מרשימה סגורה** (`pytest`, `npm test`, `go test` ועוד, ב-`shared.ALLOWED_TEST_COMMANDS`), בלי תווי shell, ובלי shell בכלל.
- **גם הארגומנטים נבדקים:** נתיב מוחלט, `~` או `..` נדחים. לכל כלי חסומות אפשרויות שמריצות תוכנה אחרת, טוענות קוד נוסף או כותבות קבצים (למשל `pytest -p`/`--basetemp`, `go test -exec`, `jest -u`).
- **הסביבה של הבדיקות לא כוללת סודות:** `ANTHROPIC_API_KEY` וכל משתנה שנראה כמו מפתח, טוקן או סיסמה מוסרים לפני ההרצה. `npx` לא מוריד חבילות.
- **timeout של 120 שניות**, שהורג את כל עץ התהליכים.
- **מה שנשאר:** הרצת בדיקות היא הרצת הקוד של הפרויקט. `conftest.py` או סקריפט npm יכולים לעשות כל דבר, וכלי build כותבים תוצרים בתוך הפרויקט. פרויקט שאת לא סומכת עליו צריך לרוץ בסביבה מבודדת. הפירוט ב-[DECISIONS.md](DECISIONS.md), סעיפים 46–48.
- **קבצי סודות** נחסמים לפי שם (`shared.is_secret_path`): `.env*`, `*.env`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.jks`, `*.keystore`, `*.p8`, `*.ppk`, `.npmrc`, `.pypirc`, `.netrc`, `.git-credentials`, `.pgpass`, `.htpasswd`, מפתחות SSH (`id_rsa` ודומיו), וכל שם שמכיל `credentials` או `secret`. נבדק גם היעד של קישור, וגרסת ה-API לא נכנסת ל-junctions. קישור קשיח (hardlink) לא נתפס, כי המדיניות מבוססת על שמות.
- **הקוד:** [`shared.py`](../shared.py) (`is_command_allowed`, `child_env`, `run_test_command`, `is_secret_path`, `resolve_inside`). הבדיקות: [`tests/test_shared.py`](../tests/test_shared.py), [`tests/test_api_tools.py`](../tests/test_api_tools.py), [`tests/test_sdk_agent.py`](../tests/test_sdk_agent.py).

