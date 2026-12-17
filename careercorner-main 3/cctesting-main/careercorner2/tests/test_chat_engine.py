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
