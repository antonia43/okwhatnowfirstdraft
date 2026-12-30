import json

import pandas as pd
import pytest

from services import grade_tools as gt


def old_calculate_admission_average(grades_data, weights):
    """The page's original calculation, copied unchanged, for comparison."""
    grades = grades_data.get("grades", {})
    current_year = grades_data.get("current_year", "12th Grade (Completed)")
    all_grades = []
    for year in ["10th", "11th", "12th"]:
        all_grades.extend([g for g in grades.get(year, {}).values() if g > 0])
    secondary_avg = sum(all_grades) / len(all_grades) if all_grades else 0
    exams = grades.get("exams", {})
    exam_avg = sum(exams.values()) / len(exams) if exams else 0
    secondary_200 = secondary_avg * 10
    if "10th" in current_year:
        return secondary_200
    if exam_avg > 0:
        return secondary_200 * weights["secondary"] + exam_avg * weights["exam"]
    return secondary_200


def student(year="12th Grade (Completed)"):
    return {
        "current_year": year,
        "track": "Ciências e Tecnologias",
        "grades": {
            "10th": {"Português": 15, "Matemática A": 17, "Inglês": 16},
            "11th": {"Português": 16, "Matemática A": 18, "Inglês": 15},
            "12th": {"Português": 17, "Matemática A": 19},
            "exams": {"Português (639)": 150, "Matemática A (635)": 170},
        },
    }


PRESETS = {
    "standard": {"secondary": 0.65, "exam": 0.35},
    "equal": {"secondary": 0.5, "exam": 0.5},
    "exam_heavy": {"secondary": 0.4, "exam": 0.6},
    "secondary_heavy": {"secondary": 0.7, "exam": 0.3},
}


@pytest.mark.parametrize("year", ["10th Grade", "11th Grade", "12th Grade (In Progress)", "12th Grade (Completed)"])
@pytest.mark.parametrize("name", PRESETS)
def test_same_cif_as_the_old_page(year, name):
    data = student(year)
    assert gt.calculate_admission_average(data, name) == pytest.approx(
        old_calculate_admission_average(data, PRESETS[name]), abs=0.01)


def test_custom_weights_and_default():
    data = student()
    assert gt.calculate_admission_average(data, {"secondary": 0.6, "exam": 0.4}) == pytest.approx(
        old_calculate_admission_average(data, {"secondary": 0.6, "exam": 0.4}), abs=0.01)
    assert gt.calculate_admission_average(data) == pytest.approx(
        old_calculate_admission_average(data, PRESETS["standard"]), abs=0.01)


def test_no_exams_uses_school_grades_only():
    data = student()
    data["grades"]["exams"] = {}
    assert gt.calculate_admission_average(data, "equal") == pytest.approx(
        old_calculate_admission_average(data, PRESETS["equal"]), abs=0.01)


def test_missing_year_defaults_like_the_old_page_but_10th_is_kept():
    data = student()
    del data["current_year"]
    assert gt.calculate_admission_average(data) == pytest.approx(
        old_calculate_admission_average(data, PRESETS["standard"]), abs=0.01)
    tenth = student("10th Grade")
    secondary_only = sum([15, 17, 16, 16, 18, 15, 17, 19]) / 8 * 10
    assert gt.calculate_admission_average(tenth, "equal") == pytest.approx(secondary_only, abs=0.01)


def test_report_text_matches_the_old_format():
    data = student("11th Grade")
    text = gt.generate_grade_report(data, 160.5, PRESETS["standard"])
    assert text.startswith("# Grades Analysis Report\n\n## Final Admission Average\n**CIF Score:** 160.50")
    assert "**Calculation Method:** 65% Secondary + 35% Exams" in text
    assert "**10th Grade:** 16.00\n - Português: 15" in text
    assert "- Matemática A (635): 170" in text
    none = gt.generate_grade_report({"current_year": "10th Grade", "grades": {}}, 0, {"secondary": 1.0, "exam": 0.0})
    assert "100% Secondary School Grades (No exams yet)" in none
    assert "*No exams - 10th grade student*" in none
    assert "**11th Grade:** No grades entered yet" in none


class FakeDb:
    def __init__(self, monkeypatch):
        self.saved = []
        import sys, types
        mod = types.ModuleType("utils.database")
        mod.save_report = lambda **kw: self.saved.append(kw) or len(self.saved)
        monkeypatch.setitem(sys.modules, "utils.database", mod)


def test_save_uses_the_old_title_and_content(monkeypatch):
    db = FakeDb(monkeypatch)
    out = gt.calculate_and_save_grade("ana@x.com", student(), "standard")
    assert out["saved"] and out["report_id"] == 1
    kw = db.saved[0]
    assert kw["report_type"] == "grades" and kw["cv_data"] is None and kw["user_id"] == "ana@x.com"
    assert kw["title"].startswith(f"Grades - CIF {out['cif_200']:.1f}/200 ({out['cif_200'] / 10:.2f}/20) - ")
    content = json.loads(kw["content"])
    assert set(content) == {"student_grades_data", "final_cif", "weights_used", "summary"}
    assert content["weights_used"] == PRESETS["standard"]


def test_guests_are_never_saved(monkeypatch):
    db = FakeDb(monkeypatch)
    out = gt.calculate_and_save_grade("guest-ab12cd34", student(), "standard")
    assert not out["saved"] and db.saved == [] and out["cif_200"] > 0
    assert not gt.save_international_grades("guest-ab12cd34", {"subjects": []})["saved"]


def test_international_save_format(monkeypatch):
    db = FakeDb(monkeypatch)
    data = {"country": "UK", "grade_scale": "A-F", "subjects": [{"name": "Maths", "grade": "A", "year": "12th"}]}
    gt.save_international_grades("ana@x.com", data)
    kw = db.saved[0]
    assert kw["title"].startswith("International Grades - UK - ")
    content = json.loads(kw["content"])
    assert content["student_type"] == "international" and content["grades_data"] == data and "saved_at" in content


DF = pd.DataFrame({
    "course_code": ["1", "2", "3", "4"],
    "institution_name": ["A", "B", "C", "D"],
    "course_name": ["Medicina", "Medicina", "Engenharia Informática", "Medicina Dentária"],
    "last_grade": [180.0, 160.0, 150.0, 0.0],
})


def test_course_range_like_the_old_page():
    r = gt.check_course_grade_range("medicina", 170, DF)
    assert r["found"] == 3 and r["lowest_entry"] == 160 and r["highest_entry"] == 180
    assert r["above_minimum"] and not r["competitive_everywhere"]
    assert r["position_percent"] == pytest.approx(50) and r["status"].startswith("Moderate")
    assert gt.check_course_grade_range("Medicina", 150, DF)["status"].startswith("Below minimum")
    assert gt.check_course_grade_range("Medicina", 150, DF)["points_needed_for_minimum"] == 10
    assert gt.check_course_grade_range("Medicina", 185, DF)["status"].startswith("Excellent")
    assert gt.check_course_grade_range("Medicina", 163, DF)["status"].startswith("Borderline")
    assert gt.check_course_grade_range("Medicina", 177, DF)["status"].startswith("Strong")
    assert gt.check_course_grade_range("direito", 170, DF)["found"] == 0
    assert "valid entry grades" in gt.check_course_grade_range("Dentária", 170, DF)["message"]


class FakeModel:
    def __init__(self, answer): self.answer, self.calls = answer, []
    def generate_content_multimodal(self, **kw): self.calls.append(kw); return self.answer
    def generate_content(self, **kw): self.calls.append(kw); return self.answer


def test_extraction_portuguese_and_fence():
    answer = '```json\n{"student_type":"portuguese","current_year":"11th Grade","track":"Artes Visuais","grades":{"10th":{"Português":15}}}\n```'
    m = FakeModel(answer)
    out = gt.extract_grades_from_file(b"img", "image/png", "portuguese", model=m)
    assert out == {"student_type": "portuguese", "current_year": "11th Grade", "track": "Artes Visuais",
                   "grades": {"10th": {"Português": 15}}, "input_method": "upload",
                   "many_students": False, "matched_name": "", "year_shown": True, "track_shown": True}
    assert m.calls[0]["temperature"] == 0.1 and m.calls[0]["mime_type"] == "image/png"
    assert "Portuguese student" in m.calls[0]["prompt"]
    assert m.calls[0]["response_schema"]["properties"]["student_type"]["enum"] == ["portuguese"]


def test_extraction_reads_the_structured_list_form():
    answer = ('{"student_type":"portuguese","current_year":"12th Grade (Completed)","track":"Ciências e Tecnologias",'
              '"grades":{"10th":[{"subject":"Português","grade":15}],"11th":[],"12th":[],'
              '"exams":[{"subject":"Matemática A (635)","grade":170}]}}')
    out = gt.extract_grades_from_file(b"img", "image/png", "portuguese", model=FakeModel(answer))
    assert out["grades"]["10th"] == {"Português": 15}
    assert out["grades"]["exams"] == {"Matemática A (635)": 170}


def test_extraction_international_and_errors():
    m = FakeModel('{"student_type":"international","subjects":[{"name":"Maths","grade":"A","year":"12th"}]}')
    out = gt.extract_grades_from_file(b"x", "application/pdf", "international", model=m)
    assert out["country"] == "Unknown" and out["subjects"][0]["name"] == "Maths" and "INTERNATIONAL" in m.calls[0]["prompt"]
    with pytest.raises(gt.GradeExtractionError):
        gt.extract_grades_from_file(b"x", "image/png", "portuguese", model=FakeModel("not json"))


def test_overview_prompt_and_call():
    m = FakeModel("overview")
    data = {"country": "UK", "grade_scale": "A-F", "subjects": [{"name": "Maths", "grade": "A", "year": "12th"}]}
    assert gt.generate_international_overview(data, model=m) == "overview"
    assert "- Maths: A (12th)" in m.calls[0]["prompt"] and m.calls[0]["temperature"] == 0.7


# ---- a photo of a class results list (pauta): only the student's own row ------------------

PAUTA_NAME = "AFONSO JOSÉ RODRIGUES ALEXANDRE"


def _pauta_answer(matched, points):
    import json

    exams = [{"subject": "Matemática A (635)", "grade": points}] if points else []
    return json.dumps({"student_type": "portuguese", "current_year": "", "track": "",
                       "grades": {"10th": [], "11th": [], "12th": [], "exams": exams},
                       "many_students": True, "matched_name": matched})


def test_names_match_needs_first_and_last_name_and_ignores_accents():
    assert gt.names_match("afonso alexandre", PAUTA_NAME)
    assert gt.names_match("Afonso José Rodrigues Alexandre", "afonso jose rodrigues alexandre")
    assert not gt.names_match("afonso alexandre", "ANDRE MARIANO RODRIGUES ALEXANDRE")
    assert not gt.names_match("afonso", PAUTA_NAME)  # one word is not enough to pick a row
    assert not gt.names_match("afonso alexandre", "")


def test_the_prompt_names_the_student_and_forbids_the_first_row():
    with_name = gt.prompts.portuguese_grades_prompt("afonso alexandre")
    assert "afonso alexandre" in with_name and "ONLY the row of this student" in with_name
    assert "first row" in with_name and "Do not guess" in with_name
    assert "not told the student's name" in gt.prompts.portuguese_grades_prompt("")


def _read(session_answer, name):
    from services import grade_functions as gf

    class Model:
        def generate_content_multimodal(self, **kw):
            self.prompt = kw["prompt"]
            return session_answer

    model = Model()
    original = gt.extract_grades_from_file

    def fake(file_bytes, mime, student_type="portuguese", **kw):
        return original(file_bytes, mime, student_type, model=model, **kw)

    gf.grade_tools.extract_grades_from_file = fake
    try:
        return gf.read_uploaded_grades("ana@example.com", {"upload": {"bytes": b"x", "mime": "image/jpeg"}}, name), model
    finally:
        gf.grade_tools.extract_grades_from_file = original


def test_a_list_of_many_students_needs_the_students_name():
    out, _ = _read(_pauta_answer("", 0), "")
    assert "full name" in out["error"] and "entries" not in out


def test_the_right_row_is_read_and_shown_to_the_student():
    out, model = _read(_pauta_answer(PAUTA_NAME, 145), "afonso alexandre")
    assert out["entries"] and out["row_read"] == PAUTA_NAME
    assert "afonso alexandre" in model.prompt
    assert "current_year" not in out and "track" not in out  # the list does not show them, so nothing is guessed


def test_another_students_row_is_refused():
    out, _ = _read(_pauta_answer("ADRIAN ROTAR", 137), "afonso alexandre")
    assert "Could not find afonso alexandre" in out["error"] and "entries" not in out


# ---- a list without names: the student gives the line number ------------------------------

def test_a_list_without_names_is_read_by_line_number():
    from services import grade_functions as gf

    out, model = _read(_pauta_answer("", 12), "")
    assert "number of their line" in out["error"]  # no name and no line: ask for one of them
    original = gf.grade_tools.extract_grades_from_file
    seen = {}

    def fake(file_bytes, mime, student_type="portuguese", **kw):
        seen.update(kw)
        return original(file_bytes, mime, student_type, model=model, **kw)

    gf.grade_tools.extract_grades_from_file = fake
    try:
        out = gf.read_uploaded_grades("ana@example.com", {"upload": {"bytes": b"x", "mime": "image/jpeg"}}, "",
                                      row_number=12, school_year="12th")
    finally:
        gf.grade_tools.extract_grades_from_file = original
    assert out["row_read"] == "line 12" and out["entries"]
    assert seen["row_number"] == 12 and "row number 12" in model.prompt and '"12th"' in model.prompt
    assert "EVERY row" in model.prompt and "CF column" in model.prompt


def test_the_last_row_of_a_list_can_be_read_without_a_name():
    from services import grade_functions as gf

    out, model = _read(_pauta_answer("", 12), "")
    original = gf.grade_tools.extract_grades_from_file

    def fake(file_bytes, mime, student_type="portuguese", **kw):
        return original(file_bytes, mime, student_type, model=model, **kw)

    gf.grade_tools.extract_grades_from_file = fake
    try:
        out = gf.read_uploaded_grades("ana@example.com", {"upload": {"bytes": b"x", "mime": "image/jpeg"}}, "",
                                      row_number=-1, school_year="12th")
    finally:
        gf.grade_tools.extract_grades_from_file = original
    assert "error" not in out and out["row_read"] == "the last line" and out["entries"]
    assert "LAST row" in model.prompt and "bottom" in model.prompt and '"12th"' in model.prompt


def _read_files(answers, file_number):
    from services import grade_functions as gf
    seen, asked = [], []

    class Model:
        def generate_content_multimodal(self, **kw):
            asked.append(kw)
            return answers[len(asked) - 1]

    original = gt.extract_grades_from_file

    def fake(file_bytes, mime, student_type="portuguese", **kw):
        seen.append(file_bytes)
        return original(file_bytes, mime, student_type, model=Model(), **kw)

    gf.grade_tools.extract_grades_from_file = fake
    session = {"uploads": [{"bytes": b"1", "mime": "image/jpeg"}, {"bytes": b"2", "mime": "image/png"}]}
    try:
        return gf.read_uploaded_grades("ana@example.com", session, file_number=file_number), seen
    finally:
        gf.grade_tools.extract_grades_from_file = original


def test_several_files_can_be_read_one_by_one():
    answer = json.dumps({"student_type": "portuguese", "current_year": "", "track": "",
                         "grades": {"10th": [{"subject": "Português", "grade": 15}], "11th": [], "12th": [], "exams": []}})
    out, seen = _read_files([answer], 2)
    assert out["file_number"] == 2 and seen[0] == b"2"  # the second file was the one sent to the model


def test_a_file_number_that_does_not_exist_is_refused():
    out, seen = _read_files([], 3)
    assert "2 attached file" in out["error"] and not seen


def test_a_year_average_without_subjects_is_saved_and_counted():
    from services import grade_functions as gf
    from utils.grades import calculate_cif, merge_grades_data

    twelfth = [{"name": s, "grade": 16, "period": "12th"} for s in ("A", "B", "C", "D", "E")]
    years = [
        {"name": "Average of the year", "grade": 13, "period": "10th", "year_average": True},
        {"name": "Average of the year", "grade": 14, "period": "11th", "year_average": True},
    ]
    data = gf.entries_to_grades_data(twelfth + years)
    assert data["grades"]["year_averages"] == {"10th": 13.0, "11th": 14.0}
    assert data["grades"]["10th"] == {}  # not stored as a subject
    cif = calculate_cif(data)
    # 5 subjects at 16, plus each year average counted as 5 subjects: (80 + 65 + 70) / 15
    assert cif["secondary_average_20"] == round(215 / 15, 2)
    # saved grades keep the year averages when more grades are merged in later
    merged = merge_grades_data(data, gf.entries_to_grades_data([{"name": "F", "grade": 18, "period": "12th"}]))
    assert merged["grades"]["year_averages"] == {"10th": 13.0, "11th": 14.0}


def test_year_averages_alone_are_a_plain_mean_and_subjects_win_over_them():
    from utils.grades import calculate_cif

    only = {"grades": {"year_averages": {"10th": 13, "11th": 14}}}
    assert calculate_cif(only)["secondary_average_20"] == 13.5
    both = {"grades": {"10th": {"M": 10}, "year_averages": {"10th": 18}}}
    assert calculate_cif(both)["secondary_average_20"] == 10.0
