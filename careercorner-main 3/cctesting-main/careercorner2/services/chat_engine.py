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

from config.models import CHAT_MODEL as MODEL_NAME, CHAT_TEMPERATURE as TEMPERATURE
from config.models import MAX_ROUNDS, MODEL_RETRIES as RETRIES, RETRY_WAIT
from config.prompts import OPENING_MESSAGE, SYSTEM_PROMPT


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
        usage = None
        meta = getattr(response, "usage_metadata", None)
        if meta is not None:
            usage = {"input": meta.prompt_token_count or 0, "output": meta.candidates_token_count or 0,
                     "total": meta.total_token_count or 0}
        return {"text": text.strip(), "calls": calls, "raw": content, "usage": usage, "model": self.model}


def _saved_profile(user_id, session):
    """The student's saved profile as short text, read here so the model does not spend a round asking for it."""
    try:
        out = chat_functions.call_function("get_student_profile", {}, user_id, session)
        text = json.dumps(out.get("result", {}), ensure_ascii=False, default=str)
    except Exception:
        return "unavailable"
    return text[:1500]


def _direct_reply(round_events):
    """The text to show as it is when this round was one function that returned a ready-made reply, else None."""
    if len(round_events) != 1 or not round_events[0].get("ok"):
        return None
    result = round_events[0].get("result")
    text = result.get("direct_reply") if isinstance(result, dict) else None
    return text.strip() if isinstance(text, str) and text.strip() else None


def _run_turn(adapter, history, user_text, user_id, session, image=None, max_rounds=MAX_ROUNDS, images=None):
    """One student message in, one answer out.

    history : earlier turns as [{"role": "user" | "assistant", "content": str}]
    image   : optional {"bytes": ..., "mime": ...}. It is also stored in session["upload"] so the
              grades functions can read it.
    images  : optional list of such files, when the student attached several. They are stored in
              session["uploads"] (the first one also in session["upload"]).
    Returns {"text": str, "events": [{"name", "args", "ok", "result"|"error"}]}.
    """
    files = list(images or ([image] if image else []))
    if files:
        session["uploads"] = [{"bytes": f["bytes"], "mime": f["mime"]} for f in files]
        session["upload"] = session["uploads"][0]
    messages = [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                for m in history if m.get("content")]
    first = [{"text": user_text or "(sent a file)"}]
    if len(files) == 1:
        first.append({"text": "[The student attached a file. Use read_uploaded_grades if it is a grades transcript.]"})
    elif files:
        first.append({"text": f"[The student attached {len(files)} files. Use read_uploaded_grades with file_number "
                              f"1 to {len(files)} to read each one that is a grades transcript.]"})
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
            fields = {"output": reply.get("text") or reply.get("calls")}
            if reply.get("usage"):
                fields["usage_details"] = reply["usage"]
            if reply.get("model"):
                fields["model"] = reply["model"]  # the model that really answered (it can fall back to another)
            generation.update(**fields)
        if not reply["calls"]:
            return {"text": reply["text"] or "Sorry, I didn't catch that. Could you say it another way?", "events": events,
                    "status": "answered"}
        messages.append({"raw": reply["raw"]} if reply.get("raw") is not None else
                        {"role": "model", "parts": [{"function_call": c} for c in reply["calls"]]})
        responses = []
        for call in reply["calls"]:
            with tracing.span(call["name"], input=call["args"]) as step:
                outcome = chat_functions.call_function(call["name"], call["args"], user_id, session)
                step.update(output=outcome, level="DEFAULT" if outcome.get("ok") else "ERROR",
                            status_message=None if outcome.get("ok") else str(outcome.get("error"))[:300])
            events.append({"name": call["name"], "args": call["args"], **outcome})
            responses.append({"function_response": {"name": call["name"], "response": outcome}})
        direct = _direct_reply(events[-len(reply["calls"]):])
        if direct:  # a quiz question that needs no rewording: skip the model call that would only repeat it
            return {"text": direct, "events": events, "status": "answered"}
        messages.append({"role": "user", "parts": responses})
    return {"text": "I got a bit tangled up on that one. Could you try asking again, maybe in smaller steps?", "events": events,
            "status": "round_limit"}


def run_turn(adapter, history, user_text, user_id, session, image=None, max_rounds=MAX_ROUNDS, images=None):
    """One student message in, one answer out (see _run_turn), with one trace per message when tracing is on."""
    with tracing.span("chat_turn", input=user_text,
                      metadata={"prompt_version": tracing.prompt_version(SYSTEM_PROMPT), "has_file": bool(image or images)}) as turn:
        guest = chat_functions.is_guest(user_id)
        with tracing.attributes(user_id=None if guest else tracing.pseudonym(user_id),
                                session_id=(session or {}).get("trace_session"),
                                tags=["guest" if guest else "student"]):
            try:
                out = _run_turn(adapter, history, user_text, user_id, session, image=image, max_rounds=max_rounds,
                                images=images)
            except Exception as exc:  # the student sees an error message; the trace says how the request ended
                turn.update(level="ERROR", status_message=f"{type(exc).__name__}: {exc}"[:300],
                            metadata={"status": "error"})
                tracing.flush()
                raise
        handled = [e["name"] for e in out["events"] if not e.get("ok")]  # failures the code handled
        turn.update(output=out["text"], level="WARNING" if out["status"] == "round_limit" else "DEFAULT",
                    status_message=out["status"],
                    metadata={"status": out["status"], "functions": [e["name"] for e in out["events"]],
                              "errors": handled})
    tracing.flush()
    return out
