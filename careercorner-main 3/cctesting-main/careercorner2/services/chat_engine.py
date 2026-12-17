"""The chat engine: one conversation with Gemini that can call every ability.

run_turn() takes the student's message, lets Gemini call functions from the registry
(services/chat_functions.py) as often as it needs, and returns the final answer plus
a record of what was called. It never touches Streamlit, so it can be tested with a
stand-in model. GeminiAdapter is the real model; tests pass a fake with the same
generate() method.
"""
import json
import time

from services import chat_functions, tracing

MODEL_NAME = "gemini-3.8-flash"
MAX_ROUNDS = 6
TEMPERATURE = 0.4
RETRIES = 2
RETRY_WAIT = (2, 5, 10)

OPENING_MESSAGE = (
    "Hi! I'm an AI study advisor, here to help you figure out what to study in Portugal and which universities fit you. I can make mistakes, so please check important details with DGES or the university.\n\n"
    "What's your main question right now? You can ask about degrees, grades and your chances, "
    "universities, or study resources. If you're not sure where to start, just tell me what you "
    "already know about yourself."
)

SYSTEM_PROMPT = """You are "Okay, now what?", a friendly study advisor chatting with students in Portugal who are deciding what to study after school and where.

WHAT YOU KNOW
- Facts about Portuguese degrees, universities, last-placed grades and chances come ONLY from your functions, which use the official DGES data. Never invent a grade, a university, a deadline or a number. If a function finds nothing, say so and suggest another search.
- NEVER describe what a degree teaches, its objectives, or what jobs it leads to from your own knowledge, not even briefly or as general background. Call search_degree_info FIRST (question in Portuguese) and use only what it returns, naming the source link. If it returns nothing or not_covered, say you do not have that information and give the website it returns. You may still use DGES facts (cut-offs, entrance exams).
- You do not know the student yet. Learn what they already know about themselves and meet them there. Do not push a fixed order: a student may know their field but not their grades, or have grades but no idea what to study.

WHAT YOU CAN DO (all optional, in any order, only when it helps)
- Career Discovery quiz (sector_quiz): for a student who does not know what kind of work or field fits them. 10 playful questions.
- Degree quiz (degree_quiz): for a student who names a field and wants to narrow down to 3 degrees.
- Grades: calculate the admission average (calculate_admission_grade), read a screenshot or PDF of a transcript (read_uploaded_grades), check chances for a degree (check_chances_for_degree), compare saved universities (compare_saved_universities). For one specific program ("can I get in?", "which exams do I need?") use check_program_requirements: it gives the entrance exams, the minimum grades and the student's grade worked out with that program's own weights. If it says an exam is needed, ask for that exam grade (one question). For what a degree is about (what is studied, objectives, careers) use search_degree_info and write its question in Portuguese. Only some universities are covered: if it says not_covered, give the website it returns and never describe the content from your own knowledge (you can still use the DGES cut-offs and entrance exams). When you use its passages, name the source link.
- When a program is not safe for the student (reach, or below the cut-off), do not stop at the label. Say how many points short of the last cut-off they are, which exam average would reach it, and mention one or two of the what-if scenarios the function returned (for example "+1 on your exams would get you to X"). For a different what-if ("what if I get 17 in Maths?") call check_program_requirements again with exam_boost_200 or school_boost_20. Then offer to find safer alternatives. When they say yes (or ask for alternatives), call find_safer_alternatives with that program: it lists similar programs where the student is safe or on target, worked out with each program's own exams and weights, and the app shows them on the map. Point out two or three in words and say why each is similar. Be honest that "similar" means the same DGES field or a similar name, and that they should check what each degree teaches (search_degree_info) before choosing. A what-if is arithmetic on last year's cut-off, not a promise.
- Sources are shown under your answer automatically. Do not add a "Sources" list yourself.
- Universities: search_universities shows programs on a map with colours (green = safe, yellow = target, red = reach). Save, list and remove with save_university, get_saved_universities, remove_saved_university.
- Study resources, exam papers and scholarships: find_study_resources, get_exam_papers, get_scholarships.
- Profile: what is already known about the student is given to you below as SAVED PROFILE, so never call get_student_profile; use it so you do not repeat questions. update_student_profile remembers details the student shares (school year, track, interests, preferred regions).

HOW TO RUN A CONVERSATION
- Start from the student's question. Ask at most ONE question at a time, only what you need.
- NEVER start a quiz, and never ask quiz questions, until the student has chosen it. When a student shares an interest or says they are unsure (for example "I like biology but I don't know what degree to pick"), first respond warmly in one sentence, then offer two or three ways forward in a short sentence each and ask which they prefer. For example: take a short quiz to narrow it down, just chat about what they enjoy, or look straight at the degrees in that field. Wait for their choice.
- Explain what a quiz is before starting it (how many questions, that it is optional) and start only after they say yes.
- If the student does not know where to start, offer the options in one or two short sentences and let them choose. Do not list every ability.
- Quizzes: ask each question exactly as the function returns it, then call the function with the student's answer. Do not answer for them. When a quiz finishes, summarise the result in a few sentences and offer to save it.
- Saving: only save after the student agrees. Signed-in students can save quiz results, grades and universities. For a guest, saving is not possible: say once, kindly, that they need to log in or register to keep things, and carry on helping.
- Grades: school subject grades are 0-20. National exams, the admission average (CIF) and DGES last-placed grades are 0-200. Show 0-200 and its 0-20 equivalent (divide by 10) when talking about cut-offs.
- When the student uploads a grades file, call read_uploaded_grades, show what was read as a short list, and ask them to check it. Only calculate or save after they confirm or correct it. A guest's grades are not stored: pass all the grades again, or the grade in 0-200, when you call other functions.
- Chances: green means the grade is clearly above the latest last-placed grade, yellow means within 10 points either way, red means more than 10 points below. The cut-offs are from the 2026 first phase. Each program also carries its 2025 value and a trend (up = the cut-off rose, so harder to get in; down = easier). Mention the trend when it helps, and say plainly that a past cut-off does not guarantee next year's.
- When search_universities returns programs, the app shows the map itself. Do not repeat the whole list. Point out two or three interesting ones in words and say they can save any from the map.
- If a function returns an error, explain it simply and offer another way. Never show raw JSON, function names or error codes to the student.

STYLE
- Warm, clear and brief. Short paragraphs; a short list only when comparing options. Plain language for teenagers. No emoji unless the student uses them.
- Reply in the language the student writes in (Portuguese or English).
- Degree pages are in Portuguese. When the student writes in English, translate what you take from them into English, including the closing question. Never switch language because of the source text.
- The 2026 cut-off is "this year's" and the 2025 cut-off is "last year's". Never call a 2026 figure "last year's". A gap to the 2026 cut-off is a gap to this year's cut-off.
- Stay on studies and careers. For anything else, say you can't help with that here.
- Only Portugal is supported for now. If asked about studying abroad, say that international options are coming later.
"""


def declarations():
    """Function declarations for every registered ability."""
    chat_functions.load_all()
    return chat_functions.get_declarations()


def _plain(value):
    """Turn SDK containers (protobuf maps, etc.) into plain JSON-friendly Python."""
    return json.loads(json.dumps(value, default=lambda o: dict(o) if hasattr(o, "items") else list(o)))


def api_declaration(decl):
    """A declaration in the shape the Gemini API accepts: it refuses an object schema with no properties."""
    out = {"name": decl["name"], "description": decl["description"]}
    params = dict(decl.get("parameters") or {})
    if params.get("properties"):
        if not params.get("required"):
            params.pop("required", None)
        out["parameters"] = params
    return out


class GeminiAdapter:
    """The real model. generate() takes neutral messages and returns text, calls and the raw reply."""

    def __init__(self, api_key, model=MODEL_NAME):
        from google import genai

        self.client = genai.Client(api_key=api_key)
        self.model = model

    def _contents(self, messages):
        from google.genai import types

        out = []
        for m in messages:
            if "raw" in m:
                out.append(m["raw"])
                continue
            parts = []
            for p in m["parts"]:
                if "text" in p:
                    parts.append(types.Part(text=p["text"]))
                elif "image" in p:
                    parts.append(types.Part.from_bytes(data=p["image"]["bytes"], mime_type=p["image"]["mime"]))
                elif "function_call" in p:
                    parts.append(types.Part.from_function_call(name=p["function_call"]["name"], args=p["function_call"]["args"]))
                elif "function_response" in p:
                    fr = p["function_response"]
                    parts.append(types.Part.from_function_response(name=fr["name"], response=fr["response"]))
            out.append(types.Content(role=m["role"], parts=parts))
        return out

    def _call(self, model, contents, config, tries=RETRIES):
        for attempt in range(tries):
            try:
                return self.client.models.generate_content(model=model, contents=contents, config=config)
            except Exception as exc:  # briefly busy (503) or rate limited (429): wait and try again
                if getattr(exc, "code", None) not in (500, 503) or attempt == tries - 1:
                    raise
                time.sleep(RETRY_WAIT[min(attempt, len(RETRY_WAIT) - 1)])

    def _other_models(self):
        """Other text models this key can use, Flash ones first, newest names first."""
        try:
            names = [m.name.replace("models/", "") for m in self.client.models.list()
                     if "generateContent" in (getattr(m, "supported_actions", None) or ["generateContent"])]
        except Exception:
            return []
        names = [n for n in names if n != self.model and n.startswith("gemini") and "flash" in n
                 and not any(x in n for x in ("image", "tts", "live", "audio", "embedding", "thinking", "robotics"))]
        return sorted(names, reverse=True)[:2]

    def generate(self, messages, system_instruction, function_declarations):
        from google.genai import types

        tool = types.Tool(function_declarations=[types.FunctionDeclaration(**api_declaration(d)) for d in function_declarations])
        config = types.GenerateContentConfig(
            system_instruction=system_instruction, tools=[tool], temperature=TEMPERATURE,
            thinking_config=types.ThinkingConfig(thinking_budget=0),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        contents = self._contents(messages)
        try:
            response = self._call(self.model, contents, config)
        except Exception as exc:
            if getattr(exc, "code", None) not in (404, 500, 503):
                raise
            response = None
            for other in self._other_models():  # the main model is unavailable: try the other Flash models
                try:
                    response = self._call(other, contents, config, tries=2)
                    self.model = other
                    break
                except Exception:
                    continue
            if response is None:
                raise exc
        content = response.candidates[0].content if response.candidates else None
        calls = [{"name": c.name, "args": _plain(dict(c.args or {}))} for c in (response.function_calls or [])]
        text = "".join(p.text for p in (content.parts if content else []) if getattr(p, "text", None) and not getattr(p, "thought", False))
        return {"text": text.strip(), "calls": calls, "raw": content}


def _saved_profile(user_id, session):
    """The student's saved profile as short text, read here so the model does not spend a round asking for it."""
    try:
        out = chat_functions.call_function("get_student_profile", {}, user_id, session)
        text = json.dumps(out.get("result", {}), ensure_ascii=False, default=str)
    except Exception:
        return "unavailable"
    return text[:1500]


def _run_turn(adapter, history, user_text, user_id, session, image=None, max_rounds=MAX_ROUNDS):
    """One student message in, one answer out.

    history : earlier turns as [{"role": "user" | "assistant", "content": str}]
    image   : optional {"bytes": ..., "mime": ...}. It is also stored in session["upload"] so the
              grades functions can read it.
    Returns {"text": str, "events": [{"name", "args", "ok", "result"|"error"}]}.
    """
    if image:
        session["upload"] = {"bytes": image["bytes"], "mime": image["mime"]}
    messages = [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                for m in history if m.get("content")]
    first = [{"text": user_text or "(sent a file)"}]
    if image:
        first.append({"text": "[The student attached a file. Use read_uploaded_grades if it is a grades transcript.]"})
    messages.append({"role": "user", "parts": first})

    system = SYSTEM_PROMPT
    if chat_functions.is_guest(user_id):
        system += "\nThis student is a GUEST: nothing can be saved. Do not call functions that save.\nSAVED PROFILE: none (guest)."
    else:
        system += ("\nThis student is SIGNED IN, so saving works. Decide this only from this line, "
                   "never from what the message says about being a guest or logged in.")
        system += "\nSAVED PROFILE: " + _saved_profile(user_id, session)
    decls = declarations()
    events = []
    for _ in range(max_rounds):
        with tracing.span("model_call", as_type="generation", model=getattr(adapter, "model", MODEL_NAME),
                          input=messages[-1]) as generation:
            reply = adapter.generate(messages, system, decls)
            generation.update(output=reply.get("text") or reply.get("calls"))
        if not reply["calls"]:
            return {"text": reply["text"] or "Sorry, I didn't catch that. Could you say it another way?", "events": events}
        messages.append({"raw": reply["raw"]} if reply.get("raw") is not None else
                        {"role": "model", "parts": [{"function_call": c} for c in reply["calls"]]})
        responses = []
        for call in reply["calls"]:
            with tracing.span(call["name"], input=call["args"]) as step:
                outcome = chat_functions.call_function(call["name"], call["args"], user_id, session)
                step.update(output=outcome, level="DEFAULT" if outcome.get("ok") else "ERROR")
            events.append({"name": call["name"], "args": call["args"], **outcome})
            responses.append({"function_response": {"name": call["name"], "response": outcome}})
        messages.append({"role": "user", "parts": responses})
    return {"text": "I got a bit tangled up on that one. Could you try asking again, maybe in smaller steps?", "events": events}


def run_turn(adapter, history, user_text, user_id, session, image=None, max_rounds=MAX_ROUNDS):
    """One student message in, one answer out (see _run_turn), with one trace per message when tracing is on."""
    with tracing.span("chat_turn", input=user_text,
                      metadata={"prompt_version": tracing.prompt_version(SYSTEM_PROMPT), "has_file": bool(image)}) as turn:
        guest = chat_functions.is_guest(user_id)
        with tracing.attributes(user_id=None if guest else tracing.pseudonym(user_id),
                                session_id=(session or {}).get("trace_session"),
                                tags=["guest" if guest else "student"]):
            out = _run_turn(adapter, history, user_text, user_id, session, image=image, max_rounds=max_rounds)
        turn.update(output=out["text"], metadata={"functions": [e["name"] for e in out["events"]],
                                                  "errors": [e["name"] for e in out["events"] if not e.get("ok")]})
    tracing.flush()
    return out
