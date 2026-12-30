"""Delete-my-data removes one student's rows everywhere and nobody else's (local SQLite, no network)."""
import pytest

from utils import database, db, privacy


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(db, "get_database_url", lambda: None)
    database.init_database()
    return tmp_path


def _seed(uid, name):
    with db.connect() as conn:
        conn.execute("INSERT INTO users (username, display_name, email, password_hash, created_at) VALUES (?,?,?,?,?)",
                     (uid, name, uid, "x", "now"))
    database.save_university(uid, {"institution_name": "I", "program_name": "P", "location": "L"})
    database.save_student_profile(uid, {"year": 12})
    with db.connect() as conn:
        conn.execute("INSERT INTO user_cvs (user_id, parsed_data) VALUES (?, ?)", (uid, "{}"))
        conn.execute("INSERT INTO user_quizzes (user_id, quiz_data) VALUES (?, ?)", (uid, "{}"))
        conn.execute("INSERT INTO professional_reports (user_id, report_type, title, content) VALUES (?,?,?,?)",
                     (uid, "degree", "t", "c"))
    cid = database.create_conversation(uid, "hello")
    database.add_message(cid, uid, "user", "hi")
    database.add_message(cid, uid, "assistant", "hey")
    return cid


def _count(table, uid):
    with db.connect() as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id = ?", (uid,)).fetchone()[0]


def test_deletes_everything_of_one_student_and_nothing_else(fresh_db):
    _seed("ana@example.com", "Ana")
    _seed("rui@example.com", "Rui")
    result = privacy.delete_account_data("Ana@Example.com", trace_deleter=lambda uid: {"ok": True, "deleted": 3, "detail": ""})
    assert result["ok"] and result["traces"]["deleted"] == 3
    assert result["rows"]["messages"] == 2 and result["rows"]["users"] == 1 and result["rows"]["saved_universities"] == 1
    for table in privacy.USER_TABLES:
        assert _count(table, "ana@example.com") == 0, table
        assert _count(table, "rui@example.com") > 0, table
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1


def test_data_is_deleted_even_when_trace_deletion_fails(fresh_db):
    _seed("ana@example.com", "Ana")
    result = privacy.delete_account_data("ana@example.com",
                                         trace_deleter=lambda uid: {"ok": False, "deleted": 0, "detail": "down"})
    assert result["ok"] and result["traces"]["ok"] is False
    assert _count("messages", "ana@example.com") == 0


@pytest.mark.parametrize("uid", ["", None, "anonymous", "guest-ab12cd34"])
def test_guests_and_unknown_ids_are_refused(fresh_db, uid):
    _seed("ana@example.com", "Ana")
    called = []
    result = privacy.delete_account_data(uid, trace_deleter=lambda u: called.append(u))
    assert result["ok"] is False and not called
    assert _count("messages", "ana@example.com") == 2


def test_users_are_told_they_talk_to_an_ai():
    from utils.privacy import AI_NOTICE, PRIVACY_NOTICE

    assert "AI system" in AI_NOTICE and "AI system" in PRIVACY_NOTICE
