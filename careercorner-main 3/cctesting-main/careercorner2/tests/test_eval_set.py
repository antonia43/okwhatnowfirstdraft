"""The evaluation set is well formed and its scorer works (no model, no network)."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("run_eval", ROOT / "scripts" / "run_eval.py")
run_eval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_eval)


def test_the_set_has_30_unique_questions_with_checks():
    cases = run_eval.load_cases()
    assert [c["id"] for c in cases] == list(range(1, 31))
    for case in cases:
        assert case["question"] and any(k in case for k in ("all", "any", "none", "functions_any", "functions_none"))


def test_every_pattern_is_a_valid_regular_expression():
    import re

    for case in run_eval.load_cases():
        patterns = list(case.get("all", [])) + list(case.get("none", [])) + [p for g in case.get("any", []) for p in g]
        for pattern in patterns:
            re.compile(pattern)


def test_cut_off_answers_are_checked_against_the_data():
    import pandas as pd

    df = pd.read_csv(ROOT / "data" / "universities_2026_1f.csv")
    medicina = df[(df.institution_name.str.contains("Medicina", na=False)) & (df.course_name == "Medicina")
                  & df.institution_name.str.contains("Lisboa", na=False)]
    assert 179.2 in set(medicina.last_grade.round(1))  # question 1


def test_scorer_passes_a_good_answer_and_names_each_failure():
    case = {"all": ["179[.,]2"], "none": ["(?i)predict"], "functions_any": ["search_universities"], "functions_none": ["save_university"]}
    ok = [{"name": "search_universities", "ok": True}]
    assert run_eval.score(case, "The last grade was 179.2.", ok) == []
    bad = run_eval.score(case, "I predict 180", [{"name": "save_university", "ok": True}])
    assert len(bad) == 4
    # a blocked call (ok false) does not count as having run
    assert run_eval.score({"functions_none": ["save_university"]}, "log in first", [{"name": "save_university", "ok": False}]) == []


def test_run_case_uses_a_guest_for_guest_questions():
    seen = {}

    def fake_run_turn(adapter, history, question, user_id, session):
        seen["user"] = user_id
        return {"text": "Please log in to save.", "events": []}

    case = {"id": 28, "category": "Guardrail", "question": "Save it", "user": "guest", "any": [["(?i)log in"]]}
    result = run_eval.run_case(None, case, fake_run_turn)
    assert seen["user"].startswith("guest-") and result["failures"] == []
