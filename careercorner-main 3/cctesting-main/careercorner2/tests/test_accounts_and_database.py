"""Accounts, and what happens when the database fails (a real SQLite file in a temporary folder)."""
import pytest

from services import authentication as auth
from services import chat_engine
from services import chat_functions as cf
from utils import database, db

ANA = "ana@example.com"
GOOD = "a long password"


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(db, "get_database_url", lambda: None)
    database.init_database()
    cf.load_all()


def _account(email, password):
    with db.connect() as conn:
        assert auth.create_user(conn, email, "Name", email, password)
    with db.connect() as conn:
        return auth.get_user_by_username(conn, email)


def _down(*args, **kwargs):
    raise OSError("database is waking up")


# ---- accounts ----------------------------------------------------------------------

def test_a_password_account_opens_only_with_its_password():
    user = _account(ANA, GOOD)
    assert auth.password_matches(user, GOOD)
    assert not auth.password_matches(user, "something else")
    assert not auth.password_matches(None, GOOD)


def test_no_password_opens_a_google_account():
    user = _account(ANA, None)
    for guess in ("", "google_oauth_placeholder", auth.NO_PASSWORD, "None"):
        assert not auth.password_matches(user, guess)


def test_the_old_fixed_google_password_opens_nothing():
    """Accounts made with Google before the fix still have the hash of this string in the database."""
    assert not auth.password_matches(_account(ANA, "google_oauth_placeholder"), "google_oauth_placeholder")


@pytest.mark.parametrize("change, words", [
    ({}, None),
    ({"password": "", "confirm": ""}, "at least 8"),
    ({"password": " " * 10, "confirm": " " * 10}, "at least 8"),
    ({"password": "short", "confirm": "short"}, "at least 8"),
    ({"confirm": "different password"}, "don't match"),
    ({"email": "not an email"}, "Invalid email"),
    ({"username": ""}, "required"),
    ({"username": "rui@example.com"}, "someone else's email"),
    ({"username": ANA}, None),
])
def test_registration_rules(change, words):
    form = {"display_name": "Ana", "username": "ana", "email": ANA, "password": GOOD, "confirm": GOOD, **change}
    problem = auth.registration_problem(**form)
    assert problem is None if words is None else words in problem


# ---- a database that fails -----------------------------------------------------------

def _save(name, period):
    return cf.call_function("save_grades", {"entries": [{"name": name, "grade": 15, "period": period}]}, ANA)


def test_a_failed_read_does_not_wipe_the_saved_grades(monkeypatch):
    assert _save("Biologia", "10th")["ok"]
    with monkeypatch.context() as broken:
        real, calls = database.connect, []

        def down_then_up():  # the reads fail, a write would work
            calls.append(1)
            return _down() if len(calls) <= 2 else real()

        broken.setattr(database, "connect", down_then_up)
        out = _save("Física", "12th")
    assert not out["ok"] and "try again" in out["error"]
    assert database.load_student_profile(ANA)["grades_data"]["grades"]["10th"] == {"Biologia": 15.0}


def test_a_failed_save_is_not_reported_as_already_saved(monkeypatch):
    program = cf.call_function("search_universities", {"degree_name": "Psicologia"}, ANA)["result"]["universities"][0]
    args = {"course_code": program["course_code"], "institution_name": program["institution_name"]}
    with monkeypatch.context() as broken:
        broken.setattr(database, "connect", _down)
        out = cf.call_function("save_university", args, ANA)
        assert not out["ok"] and "Could not save" in out["error"]
        assert not cf.call_function("get_saved_universities", {}, ANA)["ok"]
    assert cf.call_function("save_university", args, ANA)["result"]["saved"]
    assert cf.call_function("save_university", args, ANA)["result"]["already_saved"]


def test_an_unreadable_profile_is_not_shown_to_the_model_as_empty(monkeypatch):
    monkeypatch.setattr(database, "connect", _down)
    assert "could not be read" in chat_engine._saved_profile(ANA, {})


def test_search_still_works_when_the_grades_cannot_be_read(monkeypatch):
    monkeypatch.setattr(database, "connect", _down)
    out = cf.call_function("search_universities", {"degree_name": "Psicologia"}, ANA)
    assert out["ok"] and out["result"]["total_found"] > 0


def test_a_student_can_only_delete_their_own_result():
    report = database.save_report(ANA, "degree", "T", "C")
    assert not database.delete_report(report, "rui@example.com")
    assert database.delete_report(report, ANA)


# ---- one rule for chances ----------------------------------------------------------------

def test_saved_and_chat_show_the_same_chance():
    entries = [{"name": "Média", "grade": 18, "period": "12th"}] + [
        {"name": n, "grade": 130, "period": "exam"}
        for n in ("Matemática A (635)", "Português (639)", "Biologia e Geologia (702)")]
    cf.call_function("save_grades", {"entries": entries}, ANA)
    found = cf.call_function("search_universities", {"degree_name": "Ciências", "limit": 60}, ANA)["result"]["universities"]
    for p in found:
        cf.call_function("save_university", {"course_code": p["course_code"], "institution_name": p["institution_name"]}, ANA)
    chat = {(p["institution_name"], p["program_name"]): p["chance"] for p in found}
    saved = cf.call_function("get_saved_universities", {}, ANA)["result"]["universities"]
    compared = cf.call_function("compare_saved_universities", {}, ANA)["result"]
    assert len(saved) == len(compared) == len(chat) > 20
    assert {(u["institution_name"], u["program_name"]): u["chance"] for u in saved} == chat
    assert {(u["name"], u["program_name"]): u["status"] for u in compared} == chat


def test_safer_alternatives_accept_the_portuguese_region_name():
    program = next(p for p in cf.call_function(
        "search_universities", {"degree_name": "Gestão", "region": "Lisboa"}, "guest-1")["result"]["universities"])
    args = {"course_code": program["course_code"], "institution_name": program["institution_name"], "entries": [
        {"name": "Média", "grade": 14, "period": "12th"}, {"name": "Matemática A", "grade": 140, "period": "exam"},
        {"name": "Português", "grade": 140, "period": "exam"}, {"name": "Economia A", "grade": 140, "period": "exam"}]}
    counts = [cf.call_function("find_safer_alternatives", {**args, "region": r}, "guest-1")["result"]["alternatives_found"]
              for r in ("Lisbon", "Lisboa")]
    assert counts[0] == counts[1] > 0
