"""Privacy: the notice texts and "delete my account and data".

Everything a logged-in student has is keyed by one id: the lowercase email (see services.langfuse_helper.get_user_id).
Guests have no account and nothing in the database, so there is nothing to delete for them.
"""
from services import tracing
from utils.db import connect

# Every table with a user_id column, plus the users table (matched by email or username).
USER_TABLES = ("messages", "conversations", "saved_universities", "user_quizzes", "user_cvs",
               "professional_reports", "student_profile")

AI_NOTICE = ("You are talking to an AI system, not a person. It can make mistakes, so check important details "
             "(cut-offs, exams, deadlines) with DGES or the university.")

LOGGING_NOTICE = ("Conversations are logged to help us improve the app: your messages, the answers and the functions "
                  "used, and any grades file you attach. Don't share anything you wouldn't want logged.")

PRIVACY_NOTICE = """
**You are talking to an AI**

The assistant is an AI system (Google Gemini), not a person. It answers from official DGES data and the university pages we collected, and it can still make mistakes.

**What we keep, and why**

- **Your account** (logged-in students only): name, email and a login. With Google sign-in we get only your name and email.
- **What you save or tell the assistant**: profile details (school year, track, interests, regions), grades, quiz results, saved universities and your chat history. It is used to bring it back the next time you log in.
- **Guests** have no account and nothing is written to our database.

**Who else sees your messages**

- **Google Gemini** reads each message, and any grades file you attach, to write the answer. The file itself is not stored by us.
- **Langfuse**, a tracing tool, records each message, the answer and the steps in between, so we can find and fix bad answers. Traces of logged-in students carry a scrambled id, not your email. Guest traces carry no id at all. A grades file you attach can appear in a trace. Never share anything you wouldn't want logged.
- **Streamlit and Neon** host the app and its database.

**How long**

Your account data stays until you delete it. Langfuse keeps traces until they are deleted (the free plan only lets us view the last 30 days, but does not delete them for us).

**Deleting your data**

Use the button below. It deletes your account, profile, grades, quiz results, saved universities and chats, and asks Langfuse to delete your traces. It cannot be undone.
"""


def _is_deletable(user_id):
    uid = str(user_id or "").strip().lower()
    return bool(uid) and uid not in ("anonymous", "none") and not uid.startswith("guest")


def delete_account_data(user_id, trace_deleter=None):
    """Delete one student's account and everything saved for them, then their Langfuse traces.

    Returns {"ok": bool, "rows": {table: n}, "traces": {"ok", "deleted", "detail"}}.
    Guests and unknown ids are refused (ok False, nothing deleted).
    """
    uid = str(user_id or "").strip().lower()
    if not _is_deletable(uid):
        return {"ok": False, "rows": {}, "traces": {"ok": True, "deleted": 0, "detail": ""}}
    rows = {}
    with connect() as conn:
        cur = conn.cursor()
        for table in USER_TABLES:
            cur.execute(f"DELETE FROM {table} WHERE user_id = ?", (uid,))
            rows[table] = cur.rowcount
        cur.execute("DELETE FROM users WHERE lower(email) = ? OR lower(username) = ?", (uid, uid))
        rows["users"] = cur.rowcount
    traces = (trace_deleter or tracing.delete_user_traces)(uid)
    return {"ok": True, "rows": rows, "traces": traces}
