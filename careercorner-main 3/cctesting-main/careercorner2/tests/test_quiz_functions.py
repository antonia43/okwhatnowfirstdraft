import json
import sys
import types

import pandas as pd
import pytest

from services import chat_functions as cf
from services import quiz_functions as qf

DF = pd.DataFrame({"course_name": [
    "Engenharia Informática", "Engenharia Informática (Ensino em Inglês)", "Engenharia Informática e de Computadores",
    "Engenharia de Sistemas Informáticos", "Ciência de Dados", "Design de Comunicação", "Medicina", "Direito",
    "Gestão de Sistemas de Informação",
]})
TECH = ["Engenharia Informática", "Engenharia Informática e de Computadores", "Engenharia de Sistemas Informáticos",
        "Ciência de Dados", "Gestão de Sistemas de Informação"]

REPORT = """# Your Career Discovery Results

## Top Career Sectors & Paths

### 1. Technology (70%)

**Why this sector:** curious.

### 2. Creative Arts (30%)

**Why this sector:** playful.

## Your Hidden Strengths
1. **Curiosity**: opened the door
"""


WORDS = ["Painting", "Gardening", "Cooking", "Sailing", "Dancing", "Climbing", "Singing", "Writing", "Cycling",
         "Fishing", "Baking", "Hiking", "Reading", "Sketching", "Skating", "Weaving"]


class FakeModel:
    """Answers each kind of request the quizzes make."""

    def __init__(self):
        self.calls = []
        self.prompts = {}
        self.fail = set()
        self.eliminate = {}
        self.repeat_first = False
        self.first_question = None
        self.first_dimension = None
        self.dimension_override = None

    def generate_content(self, prompt, system_instruction=None, temperature=None, user_id=None, session_id=None, metadata=None, response_schema=None):
        kind = metadata["type"]
        self.calls.append(kind)
        self.prompts[kind] = prompt
        if kind in self.fail:
            raise RuntimeError("model down")
        if kind == "adaptive_career_question":
            return f"Sector question {prompt.count('Q')}?"
        if kind == "career_discovery_report":
            return REPORT
        if kind == "degree_quiz_candidates":
            return "Here you go: " + json.dumps(TECH + ["Not a real degree"])
        if kind == "degree_quiz_question":
            self.questions = getattr(self, "questions", 0) + 1
            n = self.questions
            listed = prompt.split("(only these are still unused), then write a question about exactly that dimension:\n")[1]
            allowed = [l[2:].split(":")[0] for l in listed.split("\n\n")[0].split("\n")]
            if self.repeat_first and n == 2:
                return json.dumps({"dimension": self.first_dimension, "question": self.first_question})  # repeats itself once
            question = f"Would you rather {WORDS[n % 16]} or {WORDS[(n + 5) % 16]} or {WORDS[(n + 9) % 16]}?"
            self.first_question = self.first_question or question
            self.first_dimension = self.first_dimension or allowed[0]
            return json.dumps({"dimension": self.dimension_override or allowed[0], "question": question})
        if kind == "degree_quiz_eliminate":
            answer = prompt.split("Student's answer:")[1].split("\n")[0].strip()
            return json.dumps({"eliminate": self.eliminate.get(answer, [])})
        if kind == "degree_quiz_final":
            names = [l for l in prompt.split("Degrees left:\n")[1].split("\n\n")[0].split("\n")]
            return "```json\n" + json.dumps({"top": [{"degree": n, "reason": f"Fits {n}"} for n in names[:3]]}) + "\n```"
        raise AssertionError(kind)


@pytest.fixture
def env(monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(qf, "_model", model)
    monkeypatch.setattr(qf, "load_dges_df", lambda: DF.copy())
    reports = []
    mod = types.ModuleType("utils.database")
    mod.save_report = lambda **kw: reports.append(kw) or len(reports)
    monkeypatch.setitem(sys.modules, "utils.database", mod)
    import utils
    monkeypatch.setattr(utils, "database", mod, raising=False)
    cf.load_all()
    return types.SimpleNamespace(model=model, reports=reports, session={})


def call(env, name, args=None, user="guest-ab12cd34"):
    out = cf.call_function(name, args or {}, user, env.session)
    assert out["ok"], out
    return out["result"]


def test_degree_names_fold_variants():
    assert qf.degree_names(DF)[:3] == ["Ciência de Dados", "Design de Comunicação", "Direito"]
    assert qf.degree_names(DF).count("Engenharia Informática") == 1


def test_sector_quiz_full_run(env):
    out = call(env, "sector_quiz")
    assert not out["done"] and out["question_number"] == 1 and out["total_questions"] == 10 and out["question"]
    assert call(env, "sector_quiz")["question_number"] == 1  # asking again doesn't advance
    for i in range(9):
        out = call(env, "sector_quiz", {"answer": f"answer {i}"})
        assert not out["done"] and out["question_number"] == i + 2
    out = call(env, "sector_quiz", {"answer": "last"})
    assert out["done"] and out["sectors"] == {"Technology": 70, "Creative Arts": 30}
    assert out["primary_sector"] == "Technology" and out["questions_answered"] == 10
    assert env.model.calls.count("adaptive_career_question") == 10


def test_sector_quiz_finish_early_and_restart(env):
    call(env, "sector_quiz")
    call(env, "sector_quiz", {"answer": "a"})
    early = call(env, "sector_quiz", {"answer": "b", "finish_now": True})
    assert not early["done"]  # needs 3 answers
    done = call(env, "sector_quiz", {"answer": "c", "finish_now": True})
    assert done["done"] and done["questions_answered"] == 3
    again = call(env, "sector_quiz")
    assert not again["done"] and again["question_number"] == 1


def test_sector_question_falls_back_when_model_fails(env):
    env.model.fail.add("adaptive_career_question")
    out = call(env, "sector_quiz")
    assert out["question"] == qf.FALLBACK_QUESTIONS[0]


def test_sector_save_needs_login_and_a_result(env):
    assert not cf.call_function("save_sector_result", {}, "guest-ab12cd34", env.session)["ok"]
    assert not call(env, "save_sector_result", user="ana@x.com")["saved"]
    call(env, "sector_quiz")
    for i in range(10):
        call(env, "sector_quiz", {"answer": f"a{i}"})
    assert call(env, "save_sector_result", user="ana@x.com")["saved"]
    kw = env.reports[0]
    assert kw["report_type"] == "career_quiz" and kw["title"].startswith("Career Quiz - Technology - ")
    assert kw["cv_data"]["recommended_sectors"] == {"Technology": 70, "Creative Arts": 30}
    assert kw["cv_data"]["sectors_display"] == "Technology (70%), Creative Arts (30%)"


def test_degree_quiz_needs_a_field(env):
    out = call(env, "degree_quiz")
    assert not out["done"] and "which field" in out["error"]


def test_degree_quiz_eliminates_down_to_three(env):
    env.model.eliminate = {"back end": ["Ciência de Dados"], "coding": ["Gestão de Sistemas de Informação"]}
    out = call(env, "degree_quiz", {"field": "computer science"})
    assert not out["done"] and out["question_number"] == 1 and out["degrees_still_possible"] == 5
    assert "direct_reply" not in out  # the model introduces the quiz
    out = call(env, "degree_quiz", {"answer": "back end"})
    assert out["degrees_still_possible"] == 4 and out["just_ruled_out"] == ["Ciência de Dados"] and out["question_number"] == 2
    assert out["direct_reply"] == out["question"]
    out = call(env, "degree_quiz", {"answer": "coding"})
    assert out["done"] and out["questions_asked"] == 2 and "direct_reply" not in out
    assert [p["degree"] for p in out["top_degrees"]] == [
        "Engenharia Informática", "Engenharia Informática e de Computadores", "Engenharia de Sistemas Informáticos"]
    assert out["top_degrees"][0]["reason"] == "Fits Engenharia Informática"
    assert "Not a real degree" not in str(out)


def test_degree_quiz_never_goes_below_three_and_stops_at_fifteen(env):
    env.model.eliminate = {"drop all": TECH}
    call(env, "degree_quiz", {"field": "tech"})
    out = call(env, "degree_quiz", {"answer": "drop all"})
    assert out["done"] and len(out["top_degrees"]) == 3  # eliminations were capped at 5 - 3 = 2

    env2 = types.SimpleNamespace(model=env.model, session={})
    env.model.eliminate = {}
    call(env2, "degree_quiz", {"field": "tech"})
    for i in range(14):
        out = call(env2, "degree_quiz", {"answer": f"meh {i}"})
        assert not out["done"]
    out = call(env2, "degree_quiz", {"answer": "last"})
    assert out["done"] and out["questions_asked"] == 15 and len(out["top_degrees"]) == 3


def test_degree_quiz_survives_a_bad_elimination_answer(env):
    original = env.model.generate_content

    def flaky(**kw):
        if kw["metadata"]["type"] == "degree_quiz_eliminate":
            return "not json at all"
        return original(**kw)

    env.model.generate_content = lambda prompt, **kw: flaky(prompt=prompt, **kw)
    call(env, "degree_quiz", {"field": "tech"})
    out = call(env, "degree_quiz", {"answer": "anything"})
    assert not out["done"] and out["degrees_still_possible"] == 5


def test_degree_quiz_too_few_matches_and_new_field_restarts(env):
    real = env.model.generate_content

    def few(prompt, **kw):
        if kw["metadata"]["type"] == "degree_quiz_candidates":
            return json.dumps(["Medicina"])
        return real(prompt, **kw)

    env.model.generate_content = few
    out = call(env, "degree_quiz", {"field": "medicine"})
    assert "Only 1 degree" in out["error"]
    env.model.generate_content = real
    first = call(env, "degree_quiz", {"field": "tech"})
    again = call(env, "degree_quiz", {"field": "tech"})
    assert again["question_number"] == first["question_number"] == 1  # same field: no restart
    assert call(env, "degree_quiz", {"field": "computing"})["question_number"] == 1  # new field restarts


def test_degree_save_matches_the_old_degree_report_format(env):
    call(env, "degree_quiz", {"field": "tech"})
    env.model.eliminate = {"x": ["Ciência de Dados", "Gestão de Sistemas de Informação"]}
    call(env, "degree_quiz", {"answer": "x"})
    assert call(env, "save_degree_results", user="ana@x.com")["saved"]
    kw = env.reports[0]
    assert kw["report_type"] == "degree" and kw["title"].startswith("Degree Quiz - tech - ")
    assert kw["cv_data"]["degrees"] == ["Engenharia Informática", "Engenharia Informática e de Computadores", "Engenharia de Sistemas Informáticos"]
    from utils.saved_data import extract_degree_names
    assert extract_degree_names(kw["content"]) == kw["cv_data"]["degrees"]
    assert not cf.call_function("save_degree_results", {}, "guest-ab12cd34", env.session)["ok"]



def test_quiz_save_reports_a_failed_database_write(env):
    env.reports.clear()
    import utils.database as db
    db.save_report = lambda **kw: None
    call(env, "sector_quiz")
    for i in range(10):
        call(env, "sector_quiz", {"answer": f"a{i}"})
    out = cf.call_function("save_sector_result", {}, "ana@x.com", env.session)
    assert not out["ok"] and "Could not save" in out["error"]


def test_sector_report_comes_as_structured_data_and_is_rendered(monkeypatch):
    import json

    seen = {}

    class Model:
        def generate_content(self, prompt, system_instruction=None, temperature=None, user_id=None, session_id=None,
                            metadata=None, response_schema=None):
            seen["schema"] = response_schema
            return json.dumps({
                "sectors": [{"name": "Healthcare", "percent": 60, "why": "You like helping.",
                             "careers": [{"title": "Nursing", "why": "Hands-on care"}], "degrees": ["Nursing"]},
                            {"name": "Education", "percent": 40, "why": "You explain well.",
                             "careers": [{"title": "Teacher", "why": "Patience"}], "degrees": ["Education"]}],
                "hidden_strengths": [{"skill": "Empathy", "evidence": "Q2"}],
                "next_steps": ["Explore nursing"], "profile_summary": "Caring."})

    monkeypatch.setattr(qf, "_model", Model())
    report = qf._sector_report([{"number": 1, "question": "q", "answer": "a"}], "ana@example.com")
    sectors, primary = qf.parse_sectors(report)
    assert sectors == {"Healthcare": 60, "Education": 40} and primary == "Healthcare"
    assert "## Your Hidden Strengths" in report and seen["schema"]["required"][0] == "sectors"


def test_degree_quiz_asks_for_structured_answers(monkeypatch):
    seen = []

    class Model:
        def generate_content(self, prompt, system_instruction=None, temperature=None, user_id=None, session_id=None,
                            metadata=None, response_schema=None):
            seen.append((metadata["type"], response_schema is not None, temperature))
            return '["Medicina"]'

    monkeypatch.setattr(qf, "_model", Model())
    qf._pick_candidates("health", ["Medicina", "Direito"], "u")
    assert seen == [("degree_quiz_candidates", True, 0.2)]


def test_only_a_question_that_follows_an_answer_is_a_ready_made_reply(env):
    start = call(env, "sector_quiz")
    assert "direct_reply" not in start  # the model introduces the quiz
    nxt = call(env, "sector_quiz", {"answer": "a moss"})
    assert nxt["direct_reply"] == nxt["question"]
    for i in range(8):
        call(env, "sector_quiz", {"answer": f"a{i}"})
    done = call(env, "sector_quiz", {"answer": "last"})
    assert done["done"] and "direct_reply" not in done  # the model presents the results


def test_questions_are_written_in_the_language_the_student_writes_in(env):
    call(env, "sector_quiz", {"language": "Portuguese"})
    assert "Write the question in Portuguese" in env.model.prompts["adaptive_career_question"]
    assert "European Portuguese" in env.model.prompts["adaptive_career_question"]  # Portugal, not Brazil
    call(env, "sector_quiz", {"restart": True})  # no language given: English
    assert "Write the question in English" in env.model.prompts["adaptive_career_question"]
    call(env, "degree_quiz", {"field": "computer science", "language": "pt"})
    assert "written in Portuguese" in env.model.prompts["degree_quiz_question"]
    call(env, "degree_quiz", {"answer": "back end", "language": "English"})  # the student switched language
    assert "written in English" in env.model.prompts["degree_quiz_question"]


def test_an_english_fallback_question_is_not_shown_as_it_is_to_a_portuguese_student(env):
    env.model.fail.add("adaptive_career_question")
    call(env, "sector_quiz", {"language": "Portuguese"})
    out = call(env, "sector_quiz", {"answer": "uma ilha", "language": "Portuguese"})
    assert out["question"] in qf.FALLBACK_QUESTIONS and "direct_reply" not in out  # the model translates it
    call(env, "sector_quiz", {"restart": True, "language": "English"})
    out = call(env, "sector_quiz", {"answer": "an island", "language": "English"})
    assert out["direct_reply"] == out["question"]


def test_degree_quiz_can_be_finished_early_after_three_answers(env):
    call(env, "degree_quiz", {"field": "tech"})
    out = call(env, "degree_quiz", {"answer": "a"})
    assert not out["done"] and "can_finish_now" not in out
    out = call(env, "degree_quiz", {"answer": "b", "finish_now": True})  # too early: only 2 answers
    assert not out["done"] and "can_finish_now" not in out
    out = call(env, "degree_quiz", {"answer": "c"})
    assert not out["done"] and out["can_finish_now"] is True and "finish_now" in out["next_step"]
    out = call(env, "degree_quiz", {"finish_now": True})  # no answer needed to stop
    assert out["done"] and out["questions_asked"] == 3 and len(out["top_degrees"]) == 3


def test_finish_now_with_a_last_answer_counts_that_answer(env):
    call(env, "degree_quiz", {"field": "tech"})
    call(env, "degree_quiz", {"answer": "a"})
    call(env, "degree_quiz", {"answer": "b"})
    out = call(env, "degree_quiz", {"answer": "c", "finish_now": True})
    assert out["done"] and out["questions_asked"] == 3


def test_a_rephrased_question_is_asked_for_again_once(env):
    env.model.repeat_first = True
    first = call(env, "degree_quiz", {"field": "tech"})["question"]
    out = call(env, "degree_quiz", {"answer": "x"})
    assert out["question_number"] == 2 and out["question"] != first  # the repeat was thrown away
    assert first in env.model.prompts["degree_quiz_question"] and "were not accepted" in env.model.prompts["degree_quiz_question"]
    assert env.model.calls.count("degree_quiz_question") == 3  # first question, the repeat, the retry


def test_too_similar_detects_a_rephrase_but_not_a_new_topic():
    assert qf._too_similar("Do you prefer data analytics or building neural networks?",
                           ["Do you prefer data analytics or developing neural network models?"])
    assert qf._too_similar("Do you prefer data extraction and analytics, or developing core software infrastructure?",
                           ["Do you prefer data analytics and extraction, or developing neural network models?"])
    assert not qf._too_similar("Would you rather work alone or in a team?",
                               ["Do you prefer data analytics or building neural networks?"])


def test_result_says_where_each_degree_is_taught_best_cutoff_first(env, monkeypatch):
    df = pd.DataFrame({
        "course_name": ["Engenharia Informática", "Engenharia Informática (Ensino em Inglês)", "Engenharia Informática",
                        "Engenharia Informática e de Computadores", "Engenharia de Sistemas Informáticos", "Ciência de Dados"],
        "institution_name": ["Uni A", "Uni A", "Uni B", "Uni C", "Uni D", "Uni E"],
        "last_grade": [150.0, 160.0, 170.04, None, 120.0, 130.0],
        "last_grade_2025": [140.0, None, 168.0, 100.0, None, None],
    })
    monkeypatch.setattr(qf, "load_dges_df", lambda: df.copy())
    call(env, "degree_quiz", {"field": "tech"})
    out = call(env, "degree_quiz", {"answer": "x", "finish_now": True})
    assert not out["done"]
    out = call(env, "degree_quiz", {"answer": "y"})
    out = call(env, "degree_quiz", {"answer": "z", "finish_now": True})
    first = out["top_degrees"][0]
    assert first["degree"] == "Engenharia Informática"
    assert first["offered_at"] == [
        {"institution": "Uni B", "cutoff_2026": 170.0, "cutoff_2025": 168.0},
        {"institution": "Uni A", "cutoff_2026": 160.0, "cutoff_2025": 140.0},  # the English-taught variant counts, best grade kept
    ]
    assert out["top_degrees"][1]["offered_at"] == [{"institution": "Uni C", "cutoff_2025": 100.0}]  # a missing grade is left out
    assert "offered_at" in out["next_step"]


def test_where_taught_is_empty_when_the_table_has_no_institutions():
    assert qf._where_taught("Direito", DF) == []
    assert qf._where_taught("Direito", None) == []


def test_the_chat_prompt_tells_the_model_to_list_where_each_degree_is_taught():
    from config import prompts
    text = prompts.SYSTEM_PROMPT
    assert "offered_at" in text and "never from your own knowledge" in text


def test_no_question_dimension_is_used_twice_in_a_full_quiz(env):
    env.model.eliminate = {}
    call(env, "degree_quiz", {"field": "tech"})
    for i in range(14):
        call(env, "degree_quiz", {"answer": f"a{i}"})
    dims = [h["dimension"] for h in env.session["degree_quiz"]["history"]]
    assert len(dims) == 14
    for d, (_, limit) in prompts_dims().items():
        assert dims.count(d) <= limit
    assert dims.count("subfield") == 2 and len(set(dims)) == 13


def prompts_dims():
    from config import prompts
    return prompts.DEGREE_DIMENSIONS


def test_the_quiz_ends_rather_than_repeat_a_dimension(env):
    env.model.dimension_override = "subfield"  # the model keeps asking about the sub-area
    call(env, "degree_quiz", {"field": "tech"})
    call(env, "degree_quiz", {"answer": "a"})
    out = call(env, "degree_quiz", {"answer": "b"})  # a third sub-area question is not allowed, and nothing else came back
    assert out["done"] and out["questions_asked"] == 2 and len(out["top_degrees"]) == 3
    assert env.model.calls.count("degree_quiz_question") == 2 + 3  # two questions, then three refused tries


def test_a_used_dimension_is_not_offered_again_in_the_prompt(env):
    call(env, "degree_quiz", {"field": "tech"})
    for a in "abc":
        call(env, "degree_quiz", {"answer": a})  # the sub-area dimension is now used up
    listed = env.model.prompts["degree_quiz_question"].split("exactly that dimension:\n")[1].split("\n\n")[0]
    assert "- subfield:" not in listed and "- theory_vs_practice:" not in listed and "- people_vs_things:" in listed


def test_the_prompt_lists_the_themes_already_covered(env):
    call(env, "degree_quiz", {"field": "tech"})
    call(env, "degree_quiz", {"answer": "a"})
    call(env, "degree_quiz", {"answer": "b"})
    prompt = env.model.prompts["degree_quiz_question"]
    assert "ALREADY COVERED" in prompt and "which part of the field attracts them most" in prompt
    assert "understanding why things work" not in prompt.split("ALREADY COVERED")[1].split("Write the NEXT")[0]
