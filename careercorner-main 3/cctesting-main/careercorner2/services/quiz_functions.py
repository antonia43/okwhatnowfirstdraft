"""The two quizzes the chat can run. Both are optional and independent.

- sector_quiz: 10 abstract, indirect questions that point to broad career sectors
  (for students who don't know their sector yet). Prompts are the Career Corner originals.
- degree_quiz: for a student who names a field. Starts from the real DGES degree names,
  and each answer rules some of them out until 3 are left (3 to 12 questions).

The chat asks each question and passes the student's answer back. Progress is kept in the
chat's session scratch space, so guests can take the quizzes too. Saving needs a login.
"""
import json
import re
from datetime import datetime

from config import models, prompts, schemas
from services.chat_functions import chat_function
from utils.dges import load_dges_df

# ---- shared helpers -----------------------------------------------------------

_model = None  # tests put a fake here


def _get_model():
    if _model is not None:
        return _model
    from services.grade_tools import _default_model

    return _default_model()


def _ask(prompt, system_instruction, kind, user_id=None, schema=None):
    """One model call. The temperature comes from config.models.TEMPERATURES; with a schema the answer is JSON."""
    return _get_model().generate_content(
        prompt=prompt,
        system_instruction=system_instruction,
        temperature=models.TEMPERATURES[kind],
        user_id=user_id,
        session_id=None,
        response_schema=schema,
        metadata={"type": kind},
    )


def _parse_json(text):
    """JSON from a model answer, even when wrapped in a code fence or extra words."""
    text = (text or "").strip()
    text = re.sub(r"^\x60\x60\x60(?:json)?|\x60\x60\x60$", "", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"(\[.*\]|\{.*\})", text, re.DOTALL)
        if not match:
            raise ValueError("The AI answer was not valid JSON")
        return json.loads(match.group(1))


# ---- sector quiz --------------------------------------------------------------

SECTOR_QUESTIONS = 10
SECTOR_MIN_TO_FINISH = 3
SECTORS = ("Technology, Healthcare, Business, Engineering, Creative Arts, Education, Science, Law, "
           "Social Services, Media & Communications, Hospitality, Sports & Fitness, Environment, Public Service")
FALLBACK_QUESTIONS = [
    "You are building a city that exists only in your mind. What stands in its centre?",
    "A drawer holds one object that explains you to a stranger. What is in it?",
    "What does a perfect afternoon sound like, and what colour is it?",
    "A door appears in the middle of a field. Describe what you hope is behind it.",
    "You may add one new law to the world. What does it protect?",
    "If your curiosity were a weather system, what would it be doing today?",
    "Someone writes a story with you as a minor character. What is that character quietly doing?",
    "A map shows a place nobody has named yet. What do you call it, and why?",
    "What would a museum of your attention contain, room by room?",
    "A river runs through your imagination. Where does it start and where does it go?",
]
_SECTOR_HEADING = re.compile(r"###\s*\d+\.\s*([A-Za-z\s&]+)\s*\((\d+)%\)")


def _language(value):
    """'Portuguese' when the model says the student writes Portuguese (pt, PT, Português...), otherwise 'English'."""
    return "Portuguese" if str(value or "").strip().lower().startswith(("pt", "port")) else "English"


def _next_sector_question(answers, user_id, language="English"):
    """The next question and whether the model wrote it in the student's language (a fixed fallback is English only)."""
    q_num = len(answers)
    context = ""
    if answers:
        context = "Previous answers:\n" + "\n".join(
            f"Q{a['number']}: {a['question']}\nA: {a['answer'][:100]}..." for a in answers[-3:])
    try:
        question = _ask(prompts.sector_question_prompt(q_num + 1, SECTOR_QUESTIONS, context, language),
                        prompts.SECTOR_QUESTION_SYSTEM, "adaptive_career_question", user_id).strip()
        if question:
            return question, True
    except Exception:
        pass
    return FALLBACK_QUESTIONS[q_num % len(FALLBACK_QUESTIONS)], language == "English"


def _render_sector_report(data):
    """The report students read, written from the model's structured answer."""
    lines = ["# Your Career Discovery Results", "", "## Top Career Sectors & Paths", ""]
    for i, sector in enumerate(data.get("sectors", []), 1):
        lines += [f"### {i}. {sector['name']} ({int(sector['percent'])}%)", "", "**Why this sector:**", sector.get("why", ""), "",
                  f"**Specific career paths within {sector['name']}:**"]
        lines += [f"- **{c['title']}**: {c.get('why', '')}" for c in sector.get("careers", [])]
        lines += ["", "**Degrees to explore:**"] + [f"- {d}" for d in sector.get("degrees", [])] + ["", "---", ""]
    lines += ["## Your Hidden Strengths", ""]
    lines += [f"{n}. **{h['skill']}**: {h.get('evidence', '')}" for n, h in enumerate(data.get("hidden_strengths", []), 1)]
    lines += ["", "## Next Steps", ""]
    lines += [f"{n}. {step}" for n, step in enumerate(data.get("next_steps", []), 1)]
    lines += ["", "## Your Profile Summary", data.get("profile_summary", ""), "", "---",
              f"*Report generated {datetime.now().strftime('%Y-%m-%d')}*"]
    return "\n".join(lines)


def _sector_report(answers, user_id):
    qa_text = "\n\n".join(f"Q{a['number']}: {a['question']}\nAnswer: {a['answer']}" for a in answers)
    answer = _ask(prompts.sector_report_prompt(qa_text, SECTORS), prompts.SECTOR_REPORT_SYSTEM,
                  "career_discovery_report", user_id, schema=schemas.SECTOR_REPORT)
    try:
        data = _parse_json(answer)
    except ValueError:
        return answer  # not JSON: already a written report
    if not isinstance(data, dict) or not data.get("sectors"):
        return answer
    return _render_sector_report(data)


def parse_sectors(report):
    """{'Healthcare': 60, 'Education': 40} from the report headings, and the biggest one."""
    sectors = {name.strip(): int(pct) for name, pct in _SECTOR_HEADING.findall(report or "")}
    primary = max(sectors, key=sectors.get) if sectors else None
    return sectors, primary


def _sector_question_result(state):
    return {
        "done": False,
        "question_number": len(state["answers"]) + 1,
        "total_questions": SECTOR_QUESTIONS,
        "question": state["current"],
        "next_step": "Ask the student exactly this question, then call sector_quiz with their answer.",
    }


@chat_function(
    "sector_quiz",
    "Run the Career Discovery quiz: abstract, imaginative questions that never mention careers or school, ending with the "
    "student's best-fit career sectors (with percentages) and hidden strengths. Call with no arguments to "
    "start, then once per answer. Always pass language (the language the student writes in). Ask the student each question exactly as returned.",
    {"properties": {
        "answer": {"type": "string", "description": "The student's answer to the current question"},
        "finish_now": {"type": "boolean", "description": f"End early and get results (needs at least {SECTOR_MIN_TO_FINISH} answers)"},
        "restart": {"type": "boolean", "description": "Throw away progress and start again"},
        "language": {"type": "string", "description": "The language the student writes in: English or Portuguese. Always pass it"}}},
    uses_session=True,
)
def sector_quiz(user_id, session, answer=None, finish_now=False, restart=False, language=None):
    state = session.get("sector_quiz")
    if restart or state is None or state.get("done"):
        state = {"answers": [], "current": None, "done": False, "language": _language(language)}
        session["sector_quiz"] = state
        state["current"], _ = _next_sector_question(state["answers"], user_id, state["language"])
        return _sector_question_result(state)
    if language:
        state["language"] = _language(language)

    if answer is None or not str(answer).strip():
        return _sector_question_result(state)

    state["answers"].append({"number": len(state["answers"]) + 1, "question": state["current"],
                             "answer": str(answer).strip()})
    count = len(state["answers"])
    if count >= SECTOR_QUESTIONS or (finish_now and count >= SECTOR_MIN_TO_FINISH):
        report = _sector_report(state["answers"], user_id)
        sectors, primary = parse_sectors(report)
        state["done"] = True
        result = {"done": True, "questions_answered": count, "sectors": sectors, "primary_sector": primary,
                  "report_markdown": report}
        session["last_sector_result"] = result
        return result
    state["current"], in_language = _next_sector_question(state["answers"], user_id, state.get("language", "English"))
    result = _sector_question_result(state)
    if in_language:  # mid-quiz: the engine shows the question as it is, with no relay call
        result["direct_reply"] = state["current"]
    return result


@chat_function(
    "save_sector_result",
    "Save the student's finished Career Discovery quiz result to their account.",
    saves=True,
    uses_session=True,
)
def save_sector_result(user_id, session):
    from utils import database

    result = session.get("last_sector_result")
    if not result:
        return {"saved": False, "error": "There is no finished sector quiz to save. Run the sector quiz first."}
    sector = result["primary_sector"] or "Career Discovery"
    sectors = result["sectors"]
    report_id = database.save_report(
        user_id=user_id,
        report_type="career_quiz",
        title=f"Career Quiz - {sector} - {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        content=result["report_markdown"],
        cv_data={
            "recommended_sector": result["primary_sector"],
            "recommended_sectors": sectors,
            "sectors_display": ", ".join(f"{s} ({p}%)" for s, p in sectors.items()),
        },
    )
    if report_id is None:
        raise RuntimeError("Could not save the quiz result")
    return {"saved": True, "primary_sector": result["primary_sector"]}


# ---- degree quiz --------------------------------------------------------------

DEGREE_MIN_QUESTIONS = 3
DEGREE_MAX_QUESTIONS = 12  # the question themes run out after about 12, so a longer quiz would start to repeat
DEGREE_RESULTS = 3
DEGREE_MIN_TO_FINISH = 3  # "finish now" works once this many questions are answered
WHERE_TAUGHT_MAX = 8  # universities listed per degree in the result
_TRAILING_PARENS = re.compile(r"\s*\([^)]*\)\s*$")


def degree_names(df=None):
    """Distinct degree names in the DGES table (variants like '(Ensino em Inglês)' folded in)."""
    df = load_dges_df() if df is None else df
    if df is None or df.empty:
        return []
    names = {_TRAILING_PARENS.sub("", str(n)).strip() for n in df["course_name"].dropna()}
    return sorted(n for n in names if n)


def _pick_candidates(field, names, user_id):
    picked = _parse_json(_ask(prompts.degree_candidates_prompt(field, names), prompts.JSON_ARRAY_SYSTEM,
                              "degree_quiz_candidates", user_id, schema=schemas.DEGREE_CANDIDATES))
    valid = set(names)
    out = []
    for name in picked if isinstance(picked, list) else []:
        if name in valid and name not in out:
            out.append(name)
    return out


def _history(state):
    return "\n".join(f"Q{i}: {h['question']}\nA: {h['answer']}" for i, h in enumerate(state["history"], 1)) or "(none yet)"


_WORD = re.compile(r"[^\W\d_]{4,}")
_FILLER = {"prefer", "would", "rather", "enjoy", "like", "more", "what", "which", "with", "work", "working", "your",
           "than", "that", "this", "about", "into", "from", "other", "does", "have", "being"}


def _content_words(text):
    """The words that carry a question's topic (lower case, crude plural folding, no filler)."""
    return {w.lower().rstrip("s") for w in _WORD.findall(text) if w.lower() not in _FILLER}


def _too_similar(question, earlier):
    """True when most of the question's topic words already appear in an earlier question (a rephrase)."""
    words = _content_words(question)
    for old in earlier:
        old_words = _content_words(old)
        if min(len(words), len(old_words)) >= 3 and len(words & old_words) / min(len(words), len(old_words)) >= 0.5:
            return True
    return False


def _allowed_dimensions(state):
    """The question dimensions not used up yet (each is asked once; the sub-area one twice)."""
    used = [h.get("dimension") for h in state["history"]]
    return [d for d, (_, limit) in prompts.DEGREE_DIMENSIONS.items() if used.count(d) < limit]


def _next_degree_question(state, user_id):
    """(question, dimension) for the next question, or None when no question is left that would not repeat.

    The dimension must be one that is still unused, and the wording must not rephrase an earlier question. A draft
    that breaks either rule is thrown away and the model is asked again (up to 3 tries in all)."""
    allowed = _allowed_dimensions(state)
    earlier = [h["question"] for h in state["history"]]
    covered = [prompts.DEGREE_DIMENSIONS[h["dimension"]][0] for h in state["history"] if h.get("dimension") in prompts.DEGREE_DIMENSIONS]
    rejected = []
    for attempt in range(3):
        if not allowed:
            return None
        data = _parse_json(_ask(prompts.degree_question_prompt(state["field"], state["remaining"], _history(state),
                                                               state.get("language", "English"), rejected,
                                                               allowed if attempt < 2 else allowed[:1], covered),
                                prompts.JSON_SYSTEM, "degree_quiz_question", user_id, schema=schemas.DEGREE_QUESTION))
        question = str(data.get("question", "")).strip() if isinstance(data, dict) else ""
        dimension = str(data.get("dimension", "")).strip() if isinstance(data, dict) else ""
        if not question:
            raise ValueError("No question came back")
        if dimension in (allowed if attempt < 2 else allowed[:1]) and not _too_similar(question, earlier):
            return question, dimension
        rejected.append(question)
    return None


def _eliminate(state, answer, user_id):
    """Rule out degrees the answer makes unlikely, always keeping at least 3."""
    try:
        data = _parse_json(_ask(prompts.degree_eliminate_prompt(state["field"], state["remaining"], state["current"], answer),
                                prompts.JSON_SYSTEM, "degree_quiz_eliminate", user_id, schema=schemas.DEGREE_ELIMINATE))
        names = data.get("eliminate", []) if isinstance(data, dict) else []
    except Exception:
        names = []
    remaining = set(state["remaining"])
    out = []
    for n in names:
        if n in remaining and n not in out:
            out.append(n)
    out = out[: max(0, len(state["remaining"]) - DEGREE_RESULTS)]
    state["remaining"] = [d for d in state["remaining"] if d not in out]
    return out


def _final_picks(state, user_id):
    remaining = state["remaining"]
    picks = []
    try:
        data = _parse_json(_ask(prompts.degree_final_prompt(state["field"], remaining, _history(state), DEGREE_RESULTS),
                                prompts.JSON_SYSTEM, "degree_quiz_final", user_id, schema=schemas.DEGREE_FINAL))
        for item in data.get("top", []) if isinstance(data, dict) else []:
            name = item.get("degree") if isinstance(item, dict) else None
            if name in remaining and name not in [p["degree"] for p in picks]:
                picks.append({"degree": name, "reason": str(item.get("reason", "")).strip()})
    except Exception:
        pass
    for name in remaining:  # pad if the AI gave fewer than 3 valid ones
        if len(picks) >= DEGREE_RESULTS:
            break
        if name not in [p["degree"] for p in picks]:
            picks.append({"degree": name, "reason": ""})
    return picks[:DEGREE_RESULTS]


def _where_taught(name, df):
    """Where a degree is taught, from the DGES table: highest cut-off first, at most WHERE_TAUGHT_MAX places."""
    if df is None or df.empty or "institution_name" not in df:
        return []
    wanted = name.strip().lower()
    rows = df[df["course_name"].map(lambda n: _TRAILING_PARENS.sub("", str(n)).strip().lower() == wanted)]
    places = {}
    for _, row in rows.iterrows():
        place = {"institution": str(row["institution_name"])}
        for key, column in (("cutoff_2026", "last_grade"), ("cutoff_2025", "last_grade_2025")):
            value = row.get(column)
            if value is not None and value == value:  # not missing
                place[key] = round(float(value), 1)
        old = places.setdefault(place["institution"], place)  # variants at one university merge, best grade each year
        for key in ("cutoff_2026", "cutoff_2025"):
            if key in place:
                old[key] = max(old.get(key, 0), place[key])
    ranked = sorted(places.values(), key=lambda p: -p.get("cutoff_2026", 0))
    return ranked[:WHERE_TAUGHT_MAX]


def _degree_question_result(state, excluded=None):
    asked = len(state["history"])
    out = {
        "done": False,
        "question_number": asked + 1,
        "max_questions": DEGREE_MAX_QUESTIONS,
        "degrees_still_possible": len(state["remaining"]),
        "question": state["current"],
        "next_step": "Ask the student exactly this question, then call degree_quiz with their answer.",
    }
    if asked >= DEGREE_MIN_TO_FINISH:
        out["can_finish_now"] = True
        out["next_step"] += " If the student wants to stop and see results, call degree_quiz with finish_now=true."
    if excluded:
        out["just_ruled_out"] = excluded
    return out


def _degree_finish(state, session, user_id, excluded=None):
    picks = _final_picks(state, user_id)
    df = load_dges_df()
    for pick in picks:
        pick["offered_at"] = _where_taught(pick["degree"], df)
    state["done"] = True
    result = {"done": True, "field": state["field"], "questions_asked": len(state["history"]),
              "top_degrees": picks,
              "next_step": "Show the 3 degrees with their reasons. Under each, list where it is taught (offered_at: "
                           "university and last admitted grade), highest first, and say the grades are from the DGES first phase."}
    if excluded:
        result["just_ruled_out"] = excluded
    session["last_degree_result"] = result
    return result


@chat_function(
    "degree_quiz",
    "Run the degree quiz for a field the student names (e.g. 'computer science'). It asks 3 to 12 questions, "
    "each answer rules out some degrees offered in Portugal, and it ends with the 3 best-fitting degrees. "
    "Call with field to start, then once per answer with ONLY the answer (leave field out). Always pass language (the language the student writes in). Ask each question exactly as returned. "
    "If the student wants to stop early, call with finish_now=true (works after 3 answers).",
    {"properties": {
        "field": {"type": "string", "description": "The field or sector to explore; needed to start"},
        "answer": {"type": "string", "description": "The student's answer to the current question"},
        "restart": {"type": "boolean", "description": "Throw away progress and start again"},
        "finish_now": {"type": "boolean", "description": f"End early and get results (needs at least {DEGREE_MIN_TO_FINISH} answers)"},
        "language": {"type": "string", "description": "The language the student writes in: English or Portuguese. Always pass it"}}},
    uses_session=True,
)
def degree_quiz(user_id, session, field=None, answer=None, restart=False, language=None, finish_now=False):
    state = session.get("degree_quiz")
    answering = state is not None and not state.get("done") and answer is not None and str(answer).strip()
    wants_new = restart or state is None or state.get("done") or (
        not answering and field and state["field"].strip().lower() != field.strip().lower())
    if wants_new:
        if not field or not field.strip():
            return {"done": False, "error": "Ask the student which field they want to explore, then call again with field."}
        names = degree_names()
        candidates = _pick_candidates(field.strip(), names, user_id)
        if len(candidates) < DEGREE_RESULTS:
            return {"done": False, "error": f"Only {len(candidates)} degree(s) matched '{field}'. "
                                            "Try a broader field, or search those degrees directly."}
        state = {"field": field.strip(), "remaining": candidates, "history": [], "current": None, "done": False,
                 "language": _language(language)}
        session["degree_quiz"] = state
        if len(candidates) <= DEGREE_RESULTS:
            return _degree_finish(state, session, user_id)
        state["current"], state["dimension"] = _next_degree_question(state, user_id)
        return _degree_question_result(state)

    if language:
        state["language"] = _language(language)
    if answer is None or not str(answer).strip():
        if finish_now and len(state["history"]) >= DEGREE_MIN_TO_FINISH and not state.get("done"):
            return _degree_finish(state, session, user_id)
        return _degree_question_result(state)

    answer = str(answer).strip()
    excluded = _eliminate(state, answer, user_id)
    state["history"].append({"question": state["current"], "answer": answer, "dimension": state.get("dimension")})
    asked = len(state["history"])
    if (len(state["remaining"]) <= DEGREE_RESULTS or asked >= DEGREE_MAX_QUESTIONS
            or (finish_now and asked >= DEGREE_MIN_TO_FINISH)):
        return _degree_finish(state, session, user_id, excluded)
    following = _next_degree_question(state, user_id)
    if following is None:  # every way of asking is used up: end here rather than repeat a question
        return _degree_finish(state, session, user_id, excluded)
    state["current"], state["dimension"] = following
    result = _degree_question_result(state, excluded)
    result["direct_reply"] = state["current"]  # mid-quiz: the engine shows the question as it is, with no relay call
    return result


@chat_function(
    "save_degree_results",
    "Save the student's finished degree quiz result (their top 3 degrees) to their account.",
    saves=True,
    uses_session=True,
)
def save_degree_results(user_id, session):
    from utils import database

    result = session.get("last_degree_result")
    if not result:
        return {"saved": False, "error": "There is no finished degree quiz to save. Run the degree quiz first."}
    degrees = [p["degree"] for p in result["top_degrees"]]
    lines = ["# Degree Quiz Results", "", f"Field: {result['field']}", ""]
    for i, p in enumerate(result["top_degrees"], 1):
        lines += [f"### {i}. {p['degree']} (Top match)", "", p["reason"], ""]
    report_id = database.save_report(
        user_id=user_id,
        report_type="degree",
        title=f"Degree Quiz - {result['field']} - {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        content="\n".join(lines),
        cv_data={"degrees": degrees, "field": result["field"]},
    )
    if report_id is None:
        raise RuntimeError("Could not save the quiz result")
    return {"saved": True, "degrees": degrees}
