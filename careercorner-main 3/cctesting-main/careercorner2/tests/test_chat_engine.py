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
