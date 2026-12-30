"""Shapes the model must answer in when our code acts on the answer (structured output).

Each constant is a JSON schema passed to the model as `response_schema`, so the reply is JSON that matches it
and is never free text we have to parse. Types use the lowercase names of JSON Schema.
"""

_STR = {"type": "string"}
_NUM = {"type": "number"}


def _object(properties, required=None):
    return {"type": "object", "properties": properties, "required": required or list(properties)}


def _array(items):
    return {"type": "array", "items": items}


_SUBJECT_GRADE = _object({"subject": _STR, "grade": _NUM})

PORTUGUESE_GRADES = _object({
    "student_type": {"type": "string", "enum": ["portuguese"]},
    "current_year": _STR,
    "track": _STR,
    "grades": _object({
        "10th": _array(_SUBJECT_GRADE),
        "11th": _array(_SUBJECT_GRADE),
        "12th": _array(_SUBJECT_GRADE),
        "exams": _array(_SUBJECT_GRADE),
    }),
    "many_students": {"type": "boolean"},
    "matched_name": _STR,
})

INTERNATIONAL_GRADES = _object({
    "student_type": {"type": "string", "enum": ["international"]},
    "country": _STR,
    "grade_scale": _STR,
    "subjects": _array(_object({"name": _STR, "grade": _STR, "year": _STR})),
    "current_year": _STR,
    "school_type": _STR,
})

# Career Discovery report: code reads the sectors and percentages, so they come as fields, not as text.
SECTOR_REPORT = _object({
    "sectors": _array(_object({
        "name": _STR,
        "percent": {"type": "integer"},
        "why": _STR,
        "careers": _array(_object({"title": _STR, "why": _STR})),
        "degrees": _array(_STR),
    })),
    "hidden_strengths": _array(_object({"skill": _STR, "evidence": _STR})),
    "next_steps": _array(_STR),
    "profile_summary": _STR,
})

DEGREE_CANDIDATES = _array(_STR)
DEGREE_QUESTION = _object({"dimension": _STR, "question": _STR})
DEGREE_ELIMINATE = _object({"eliminate": _array(_STR)})
DEGREE_FINAL = _object({"top": _array(_object({"degree": _STR, "reason": _STR}))})
