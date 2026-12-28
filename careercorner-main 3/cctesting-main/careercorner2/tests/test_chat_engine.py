from services import chat_engine as engine




def test_saved_profile_is_given_in_the_prompt_not_fetched_by_the_model(monkeypatch):
    seen = {}

    class Fake:
        model = "fake"

        def generate(self, messages, system, decls):
            seen["system"] = system
            return {"text": "ok", "calls": [], "raw": None}

    monkeypatch.setattr(engine.chat_functions, "call_function",
                        lambda name, args, uid, sess: {"ok": True, "result": {"about": {"school_year": "12th"}}})
    engine.run_turn(Fake(), [], "hi", "ana@x.com", {})
    assert "SAVED PROFILE" in seen["system"] and "12th" in seen["system"]
    assert "SIGNED IN" in seen["system"]
    engine.run_turn(Fake(), [], "hi", "guest-1", {})
    assert "none (guest)" in seen["system"]


def test_prompt_pins_language_and_year_labels():
    from services.chat_engine import SYSTEM_PROMPT
    assert "Never switch language" in SYSTEM_PROMPT
    assert "this year's" in SYSTEM_PROMPT


def test_several_attached_files_are_kept_and_the_model_is_told_how_many():
    seen = {}

    class Fake:
        model = "fake"

        def generate(self, messages, system, decls):
            seen["last"] = messages[-1]["parts"]
            return {"text": "ok", "calls": [], "raw": None}

    session = {}
    files = [{"bytes": b"1", "mime": "image/png"}, {"bytes": b"2", "mime": "image/jpeg"}]
    engine.run_turn(Fake(), [], "here", "guest-1", session, images=files)
    assert [f["bytes"] for f in session["uploads"]] == [b"1", b"2"] and session["upload"]["bytes"] == b"1"
    assert "2 files" in seen["last"][1]["text"] and "file_number" in seen["last"][1]["text"]
    engine.run_turn(Fake(), [], "here", "guest-1", session, image=files[0])
    assert len(session["uploads"]) == 1 and "attached a file" in seen["last"][1]["text"]


def _quiz_engine(monkeypatch, result, extra_calls=0):
    """A fake model that calls sector_quiz (and `extra_calls` more functions) once, then answers in text."""
    state = {"model_calls": 0}

    class Fake:
        model = "fake"

        def generate(self, messages, system, decls):
            state["model_calls"] += 1
            if state["model_calls"] == 1:
                calls = [{"name": "sector_quiz", "args": {"answer": "a moss"}}] + \
                        [{"name": "get_scholarships", "args": {}}] * extra_calls
                return {"text": "", "calls": calls, "raw": None}
            return {"text": "model rewrote it", "calls": [], "raw": None}

    monkeypatch.setattr(engine.chat_functions, "call_function", lambda name, args, uid, sess:
                        result if name == "sector_quiz" else {"ok": True, "result": {}})
    return Fake(), state


def test_a_quiz_question_is_shown_as_it_is_without_another_model_call(monkeypatch):
    fake, state = _quiz_engine(monkeypatch, {"ok": True, "result": {"question": "Q2?", "direct_reply": "Q2?"}})
    out = engine.run_turn(fake, [], "a moss", "guest-1", {})
    assert out["text"] == "Q2?" and out["status"] == "answered" and state["model_calls"] == 1


def test_the_model_still_writes_the_reply_when_there_is_no_ready_made_one(monkeypatch):
    fake, state = _quiz_engine(monkeypatch, {"ok": True, "result": {"question": "Q1?"}})  # the start of a quiz
    out = engine.run_turn(fake, [], "start", "guest-1", {})
    assert out["text"] == "model rewrote it" and state["model_calls"] == 2


def test_a_failed_quiz_call_or_a_round_with_several_functions_goes_back_to_the_model(monkeypatch):
    fake, state = _quiz_engine(monkeypatch, {"ok": False, "error": "boom"})
    assert engine.run_turn(fake, [], "x", "guest-1", {})["text"] == "model rewrote it"
    fake, state = _quiz_engine(monkeypatch, {"ok": True, "result": {"direct_reply": "Q2?"}}, extra_calls=1)
    assert engine.run_turn(fake, [], "x", "guest-1", {})["text"] == "model rewrote it" and state["model_calls"] == 2
