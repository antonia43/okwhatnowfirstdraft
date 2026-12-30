import sys
import types

import pytest

from config import prompts
from services import chat_functions as cf
from services import resource_functions as rf
from utils.gemini_key import get_gemini_api_key


class FakeSearch:
    def __init__(self):
        self.ok = True
        self.prompts = []

    def search_web(self, prompt, metadata=None):
        self.prompts.append(prompt)
        if not self.ok:
            raise RuntimeError("no key")
        return {"answer": "Try these", "sources": [{"title": "T", "url": "https://x"}]}


@pytest.fixture
def tools(monkeypatch):
    fake = FakeSearch()
    monkeypatch.setattr(rf, "_model", fake)
    cf.load_all()
    return fake


def call(name, args=None, user="guest-ab12cd34", session=None):
    return cf.call_function(name, args or {}, user, session)


def test_links_work_for_guests(tools):
    assert len(call("get_exam_papers")["result"]["links"]) == 2
    assert [s["name"] for s in call("get_scholarships")["result"]["scholarships"]] == [
        "DGES Scholarships", "FCT Research Grants", "Erasmus+ Mobility"]


def test_the_search_uses_the_prompt_from_config(tools):
    out = call("find_study_resources", {"subject": " Python "})["result"]
    assert out == {"answer": "Try these", "sources": [{"title": "T", "url": "https://x"}]}
    assert tools.prompts == [prompts.study_resources_prompt("Python")]
    assert not call("find_salaries", {"job_title": "Nurse"})["ok"]  # left out on purpose


def test_empty_input_and_search_failure_are_explained(tools):
    out = call("find_study_resources", {"subject": "  "})
    assert not out["ok"] and "which subject" in out["error"]
    tools.ok = False
    out = call("find_study_resources", {"subject": "Python"})
    assert not out["ok"] and "no key" in out["error"]


@pytest.fixture
def db(monkeypatch):
    mod = types.ModuleType("utils.database")
    mod.profile = {"grades_data": None}
    mod.reports = {}
    mod.unis = []
    mod.load_student_profile = lambda uid: dict(mod.profile)
    mod.save_student_profile = lambda uid, data: mod.profile.update(data) or True
    mod.load_reports = lambda uid, t: mod.reports.get(t, [])
    mod.get_saved_universities = lambda uid: mod.unis
    monkeypatch.setitem(sys.modules, "utils.database", mod)
    import utils
    monkeypatch.setattr(utils, "database", mod, raising=False)
    cf.load_all()
    return mod


def test_guest_profile_is_empty_and_cannot_save(db):
    assert call("get_student_profile")["result"]["signed_in"] is False
    assert not call("update_student_profile", {"interests": "art"})["ok"]


def test_profile_remembers_and_clears_details(db):
    out = call("update_student_profile", {"interests": " art ", "school_year": "12th"}, user="ana@x.com")
    assert out["result"]["about"] == {"interests": "art", "school_year": "12th"}
    call("update_student_profile", {"interests": "", "notes": "wants Lisbon"}, user="ana@x.com")
    assert call("get_student_profile", user="ana@x.com")["result"]["about"] == {"school_year": "12th", "notes": "wants Lisbon"}
    assert not call("update_student_profile", {}, user="ana@x.com")["ok"]
    assert not call("update_student_profile", {"favourite_colour": "red"}, user="ana@x.com")["ok"]


def test_profile_summarises_saved_things_and_keeps_grades(db):
    db.reports = {
        "career_quiz": [{"cv_data": {"recommended_sector": "Technology", "recommended_sectors": {"Technology": 100}}}],
        "degree": [{"cv_data": '{"degrees": ["Medicina"], "field": "health"}'}],
    }
    db.unis = [{}, {}]
    db.profile = {"grades_data": {"school": {"x": 1}}}
    out = call("update_student_profile", {"track": "Sciences"}, user="ana@x.com")
    assert db.profile["grades_data"] == {"school": {"x": 1}}  # untouched by profile updates
    profile = call("get_student_profile", user="ana@x.com")["result"]
    assert profile["sector_quiz"]["top_sector"] == "Technology"
    assert profile["degree_quiz"] == {"field": "health", "top_degrees": ["Medicina"]}
    assert profile["saved_universities_count"] == 2 and profile["about"] == {"track": "Sciences"}


def test_gemini_key_accepts_either_name(monkeypatch):
    for name in ("GOOGLE_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(sys.modules, "streamlit", None)
    assert get_gemini_api_key() is None
    monkeypatch.setenv("GEMINI_API_KEY", "g1")
    assert get_gemini_api_key() == "g1"
    monkeypatch.setenv("GOOGLE_API_KEY", "g2")
    assert get_gemini_api_key() == "g2"
