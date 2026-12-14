# שגיאות SSL ב-Windows (פרוקסי שבודק תעבורה, למשל NetFree)

אם מתקבלת שגיאה כמו `[SSL: CERTIFICATE_VERIFY_FAILED] unable to get local issuer certificate` או `UNABLE_TO_GET_ISSUER_CERT_LOCALLY`, כנראה יש פרוקסי שבודק תעבורה, ותעודת השורש שלו מותקנת במאגר התעודות של Windows. הכלי מטפל בזה בלי לכבות אימות תעודות. כל הקוד לנושא הזה מסומן כ-"env workaround", והוא לא חלק מלוגיקת הסוכן:

- **Python (שתי הגרסאות, Streamlit והבדיקות):** `truststore.inject_into_ssl()` בתחילת כל נקודת כניסה. כך Python מאמת תעודות דרך Windows.
- **ה-CLI הארוז של גרסת ה-SDK:** כברירת מחדל הוא כבר טוען גם את מאגר Windows (`stores=bundled,system` ביומן שלו), כך ש-`CLAUDE_CODE_CERT_STORE=system` או `NODE_OPTIONS=--use-system-ca` לא מוסיפים כלום. נבדק: עם שניהם הוא נכשל באותה שגיאה. הבעיה היא בבניית השרשרת. NetFree שולח שתי גרסאות של תעודת הביניים שלו. הראשונה מציינת מנפיק שלא קיים באף מאגר, ו-Windows מנסה את הדרך השנייה, אבל ה-CLI לא. לכן `win_tls.py` מתחבר לפני הריצה (בלי לשלוח בקשה), ושומר רק את תעודות ה-CA שהפרוקסי שלח וש**החתימה שלהן מאומתת עד שורש ש-Windows סומך עליו לאימות שרתים**. הן צריכות להיות בתוקף, מותרות ל-serverAuth ולחתימת תעודות, ולא במאגר `Disallowed`. אותן הוא מעביר ל-CLI דרך `NODE_EXTRA_CA_CERTS`. זו בדיוק הדרך ש-Windows עצמו היה בונה, כך שהקובץ רק נותן ל-CLI את הדרך. בלי פרוקסי לא נכתב שום קובץ. דורש Python 3.13 ומעלה (`get_unverified_chain`). בגרסאות ישנות יותר המעקף פשוט לא פעיל.

אם השגיאה עדיין מופיעה, ודאי שתעודת השורש של הפרוקסי מופיעה ב-`certmgr.msc`, תחת Trusted Root Certification Authorities.

**אזהרות "self-named" של ה-CLI** (למשל על VeriSign Class 3 או Root Agency) נובעות מהקריאה של ה-CLI עצמו במאגר Windows, ולא מהקוד שלנו. הוא מדלג על התעודות האלה, והאזהרה לא מזיקה. **אל** תגדירי `CLAUDE_CODE_DISABLE_SELF_NAMED_CERT_DROP=1`, כי זה מכבה את הבדיקה.

הקוד: [`win_tls.py`](../win_tls.py), והבדיקות ב-[`tests/test_win_tls.py`](../tests/test_win_tls.py). ההחלטות והמדידות: [DECISIONS.md](DECISIONS.md), סעיפים 31–44 ו-49.
