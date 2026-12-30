"""University abilities for the chat: search DGES programs, save, list, remove.

Programs come from the DGES table (data/universities_2026_1f.csv). Grades are on
the 0-200 scale. When the student's grade is known each program gets a colour
for the map: green (safe), yellow (target), red (reach), grey (no cut-off known).
Searching needs no grade and no login; saving needs a login.
"""
import math

from services.chat_functions import chat_function
from services.grade_functions import _grade_to_use
from utils.dges import find_programs, load_dges_df, normalize_text
from utils.grades import compare_with_cutoff

DEGREE_LEVELS = {
    "L1": "Licenciatura (1st cycle)",
    "MI": "Integrated Master's",
    "PL": "Post-work Licenciatura",
    "PM": "Master's preparatory",
}
COLORS = {"safe": "green", "target": "yellow", "reach": "red", "unknown": "grey"}
DEFAULT_LIMIT = 30
MAX_LIMIT = 60
REGION_ALIASES = {"lisboa": "lisbon", "greater lisbon": "lisbon", "lisbon area": "lisbon", "oporto": "porto"}
REGIONS_TEXT = "Lisbon, Porto, Coimbra, Braga, Aveiro, Leiria, Faro, Evora, Covilha, Setubal, Other"


def _number(value):
    """A float, or None for missing / NaN values."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(value) else value


def _text(value):
    return "" if value is None or (isinstance(value, float) and math.isnan(value)) else str(value)


def program_from_row(row, grade_200=None):
    """One DGES row as a program the chat and the map can show."""
    last = _number(row.get("last_grade"))
    last = last if last and last > 0 else None
    lat, lon = _number(row.get("lat")), _number(row.get("lon"))
    before = _number(row.get("last_grade_2025"))
    before = before if before and before > 0 else None
    year = int(_number(row.get("year")) or 2026)
    program = {
        "course_code": _text(row.get("course_code")),
        "institution_name": _text(row.get("institution_name")),
        "program_name": _text(row.get("course_name")),
        "degree_level": DEGREE_LEVELS.get(_text(row.get("degree_type")), _text(row.get("degree_type"))),
        "region": _text(row.get("region")),
        "type": _text(row.get("type")),
        "last_grade_200": last,
        "last_grade_20": round(last / 10, 2) if last else None,
        "coordinates": {"lat": lat, "lon": lon} if lat is not None and lon is not None else None,
        "data_year": year,
        "previous_year": 2025 if before else None,
        "previous_grade_200": before,
        "trend_change_200": round(last - before, 1) if last and before else None,
        "trend": ("up" if last > before + 0.05 else "down" if last < before - 0.05 else "stable") if last and before else None,
    }
    if grade_200 is not None:
        comparison = compare_with_cutoff(grade_200, last)
        program["chance"] = comparison["status"]
        program["margin_200"] = comparison["margin_200"]
    else:
        program["chance"] = "unknown"
        program["margin_200"] = None
    program["map_color"] = COLORS[program["chance"]]
    return program


INSTITUTION_ALIASES = {"ulisboa": "universidade de lisboa", "uporto": "universidade do porto", "ucoimbra": "universidade de coimbra",
                       "uminho": "universidade do minho", "uaveiro": "universidade de aveiro", "ist": "instituto superior tecnico"}
_STOP_WORDS = {"de", "do", "da", "dos", "das", "e", "a", "o"}


def _narrow_institution(matches, institution):
    """Programs of the named school. The whole name is tried first; if that finds nothing, every word must appear."""
    query = normalize_text(institution).strip()
    query = " ".join(INSTITUTION_ALIASES.get(word, word) for word in query.split())
    names = matches["institution_name"].apply(normalize_text)
    hit = matches[names.str.contains(query, regex=False)]
    if not hit.empty:
        return hit
    words = [w for w in query.split() if w not in _STOP_WORDS]
    if not words:
        return matches.iloc[0:0]
    return matches[names.apply(lambda n: all(w in n.split() or w in n for w in words))]


def region_key(region):
    """A region as the table writes it, without accents: "Lisboa" and "Greater Lisbon" both become "lisbon"."""
    wanted = normalize_text(region or "").strip()
    return REGION_ALIASES.get(wanted, wanted)


def search_programs(degree_name, grade_200=None, region=None, limit=DEFAULT_LIMIT, df=None, institution=None):
    """Programs for a degree name, highest last-placed grade first."""
    df = load_dges_df() if df is None else df
    matches = find_programs(degree_name, df)
    if region and not matches.empty:
        matches = matches[matches["region"].apply(normalize_text).str.contains(region_key(region), regex=False)]
    institution_matched = None
    other_programs = []
    if institution and not matches.empty:
        narrowed = _narrow_institution(matches, institution)
        institution_matched = not narrowed.empty
        if institution_matched:  # when the name matches nothing, keep all programs rather than show an empty map
            matches = narrowed
            wanted_name = normalize_text(degree_name).strip()
            exact = matches[matches["course_name"].apply(lambda v: normalize_text(v).strip()) == wanted_name]
            if not exact.empty and len(exact) < len(matches):  # the exact degree, not its variants (evening, English...)
                other_programs = sorted(set(matches.drop(exact.index)["course_name"]))[:5]
                matches = exact
    total = len(matches)
    if total:
        matches = matches.assign(_g=matches["last_grade"].apply(lambda v: _number(v) or -1))
        matches = matches.sort_values("_g", ascending=False)
    limit = max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))
    programs = [program_from_row(row, grade_200) for _, row in matches.head(limit).iterrows()]
    return {
        "degree_name": degree_name,
        "grade_used_200": grade_200,
        "total_found": total,
        "shown": len(programs),
        "without_map_pin": sum(1 for p in programs if p["coordinates"] is None),
        "universities": programs,
        "display": "map",  # the chat shows these as pins on a map of Portugal
        **({"institution_filter_matched": institution_matched} if institution_matched is not None else {}),
        **({"other_matching_programs": other_programs} if other_programs else {}),
    }


def find_program(course_code, institution_name, df=None):
    """The one DGES row for this course code at this institution, or None."""
    df = load_dges_df() if df is None else df
    if df is None or df.empty:
        return None
    same_code = df["course_code"].astype(str).str.strip() == str(course_code).strip()
    same_inst = df["institution_name"].apply(normalize_text) == normalize_text(institution_name)
    rows = df[same_code & same_inst]
    return None if rows.empty else rows.iloc[0]


def saved_record(program):
    """The dict stored in saved_universities (keeps the old keys the other code reads)."""
    last = program["last_grade_200"]
    return {
        "name": program["institution_name"],
        "program_name": program["program_name"],
        "location": program["region"],
        "type": program["type"],
        "degree_level": program["degree_level"],
        "course_code": program["course_code"],
        "last_grade_200": last,
        "average_grade_required": f"{last / 10:.2f}/20" if last else "N/A",
        "coordinates": program["coordinates"],
    }


def _apply_program_formulas(programs, user_id):
    """With saved exam grades, judge each program by its own formula: accepted exams, weights, minimums."""
    from services.grade_functions import _has_grades, _stored
    from utils.dges_requirements import admission_for, requirements_for
    from utils.grades import secondary_average

    data = _stored(user_id)
    exams = data["grades"].get("exams")
    if not _has_grades(data) or not exams:
        return
    school = secondary_average(data["grades"]) * 10
    for program in programs:
        req = requirements_for(program["course_code"], program["institution_name"])
        result = admission_for(req, school, exams) if req else None
        if not result or result["status"] != "ok":
            continue
        program["admission_grade_200"] = result["admission_grade_200"]
        if not result["meets_minimums"]:
            program["chance"], program["margin_200"] = "reach", None
            program["not_eligible"] = "; ".join(result["problems"])
        elif program["last_grade_200"]:
            comparison = compare_with_cutoff(result["admission_grade_200"], program["last_grade_200"])
            program["chance"], program["margin_200"] = comparison["status"], comparison["margin_200"]
        program["map_color"] = COLORS[program["chance"]]


@chat_function(
    "search_universities",
    "Find Portuguese university programs for a degree, shown as pins on a map with the last-placed grade. "
    "Works without a grade (no colours) and without a login. With a grade each pin is green (high chance), "
    "yellow (possible) or red (low chance). Uses the saved admission average unless a grade is given.",
    {"properties": {
        "degree_name": {"type": "string", "description": "Degree name, e.g. 'Engenharia Informática'"},
        "grade_200": {"type": "number", "description": "Student's grade on the 0-200 scale, if known"},
        "region": {"type": "string", "description": "Region or city. ALWAYS set this when the student names a city or area (e.g. Lisbon). One of: " + REGIONS_TEXT},
        "institution": {"type": "string", "description": "Set this when the student names ONE school. Give the university AND the faculty, as in 'Universidade de Lisboa - Faculdade de Psicologia' or 'Instituto Superior Técnico', so only that school's programs come back. Leave it out when they want to compare schools."},
        "show_map": {"type": "boolean", "description": "true ONLY when the student asks to see, browse, compare or map programs (e.g. 'show me', 'which universities', 'where'). false (default) for a question about one program's grade, trend or requirements: the map then stays behind a button."},
        "limit": {"type": "integer", "description": f"How many programs to return (default {DEFAULT_LIMIT}, max {MAX_LIMIT})"}},
     "required": ["degree_name"]},
)
def search_universities(user_id, degree_name, grade_200=None, region=None, limit=DEFAULT_LIMIT, institution=None, show_map=False):
    try:
        grade = _grade_to_use(user_id, grade_200)
    except Exception:  # the saved grades cannot be read: still show the programs, without colours
        grade = None
    result = search_programs(degree_name, grade, region, limit, institution=institution)
    result["map_open"] = bool(show_map)
    try:
        _apply_program_formulas(result["universities"], user_id)
    except Exception:
        pass  # the general colour stays if the exam data cannot be used
    if not result["total_found"]:
        result["message"] = (f"No programs found for '{degree_name}' in {region}. Regions in the data: {REGIONS_TEXT}." if region else f"No programs found for '{degree_name}'. Try a different name.")
    return result


@chat_function(
    "save_university",
    "Save a university program to the student's list. Use the course_code and institution_name exactly as "
    "returned by search_universities.",
    {"properties": {
        "course_code": {"type": "string", "description": "DGES course code from search_universities"},
        "institution_name": {"type": "string", "description": "Institution name from search_universities"}},
     "required": ["course_code", "institution_name"]},
    saves=True,
)
def save_university(user_id, course_code, institution_name):
    from utils import database

    row = find_program(course_code, institution_name)
    if row is None:
        return {"saved": False, "error": "That program was not found. Search again and use the exact course_code and institution_name."}
    program = program_from_row(row)
    if database.save_university(user_id, saved_record(program)):
        return {"saved": True, "program_name": program["program_name"], "institution_name": program["institution_name"]}
    return {"saved": False, "already_saved": True, "program_name": program["program_name"],
            "institution_name": program["institution_name"]}


@chat_function(
    "get_saved_universities",
    "List the universities the student saved, with a chance colour when their grade is known.",
)
def get_saved_universities(user_id):
    from utils import database

    grade = _grade_to_use(user_id, None)
    out = []
    for uni in database.get_saved_universities(user_id):
        last = uni.get("last_grade_200")
        item = {
            "course_code": uni.get("course_code", ""),
            "institution_name": uni.get("name", ""),
            "program_name": uni.get("program_name", ""),
            "region": uni.get("location", ""),
            "last_grade_200": last,
            "saved_at": uni.get("saved_at"),
        }
        if grade is not None:
            item["chance"] = compare_with_cutoff(grade, last)["status"]
        out.append(item)
    if grade is not None:
        _apply_program_formulas(out, user_id)  # the same rule as the chat, so both places show the same chance
    return {"count": len(out), "grade_used_200": grade, "universities": out}


@chat_function(
    "remove_saved_university",
    "Remove a university program from the student's saved list.",
    {"properties": {
        "institution_name": {"type": "string"},
        "program_name": {"type": "string"}},
     "required": ["institution_name", "program_name"]},
    saves=True,
)
def remove_saved_university(user_id, institution_name, program_name):
    from utils import database

    return {"removed": bool(database.remove_saved_university(user_id, institution_name, program_name))}
