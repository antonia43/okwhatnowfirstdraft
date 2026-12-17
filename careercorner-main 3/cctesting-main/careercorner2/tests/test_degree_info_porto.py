"""UPorto degree descriptions are collected, linked to the right DGES rows and point at up.pt."""
from pathlib import Path
import sys
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from utils.degree_info import covered_universities, record_for, search  # noqa: E402


def _uporto_rows():
    u = pd.read_csv(ROOT / "data" / "universities_2026_1f.csv")
    return u[u["institution_name"].str.startswith("Universidade do Porto")]


def test_uporto_is_listed_as_covered():
    assert "Universidade do Porto" in covered_universities()


def test_most_uporto_programs_have_a_description_from_up_pt():
    rows = _uporto_rows()
    records = [record_for(r.course_code, r.institution_name) for r in rows.itertuples()]
    found = [r for r in records if r is not None]
    assert len(found) >= 55
    assert all(r["source_url"].startswith("https://www.up.pt/") for r in found)
    assert all(r["text"].startswith("Objetivos") and len(r["text"]) > 150 for r in found)


def test_description_belongs_to_the_right_course():
    rows = _uporto_rows()
    row = rows[(rows["course_name"] == "Psicologia")].iloc[0]
    record = record_for(row.course_code, row.institution_name)
    assert record["title"] == "Psicologia"
    assert "Psicologia" in record["text"]


def test_search_finds_a_uporto_degree():
    hits = search("o que se estuda em medicina dentária")
    assert any("Medicina Dentária" in h["degree"] and "up.pt" in h["source_url"] for h in hits)
