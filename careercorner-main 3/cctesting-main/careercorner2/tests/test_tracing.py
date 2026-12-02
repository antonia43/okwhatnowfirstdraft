"""Tracing is optional and must never change an answer (fake Langfuse client, no network)."""
import contextlib

from services import chat_engine, tracing


class FakeAdapter:
    model = "fake"

    def __init__(self):
        self.round = 0

    def generate(self, messages, system, decls):
        self.round += 1
        if self.round == 1:
            return {"text": "", "calls": [{"name": "get_saved_grades", "args": {}}], "raw": None}
        return {"text": "done", "calls": [], "raw": None}


class FakeObservation:
    def __init__(self, log, name, kwargs):
        self.log, self.name, self.kwargs = log, name, kwargs

    def update(self, **fields):
        self.log.append(("update", self.name, fields))


class FakeClient:
    def __init__(self):
        self.log = []

    @contextlib.contextmanager
    def start_as_current_observation(self, as_type, name, **kwargs):
        self.log.append(("start", name, as_type))
        yield FakeObservation(self.log, name, kwargs)
        self.log.append(("end", name, as_type))

    def update_current_trace(self, **fields):
        self.log.append(("trace", fields))

    def flush(self):
        self.log.append(("flush",))


def _use(monkeypatch, client):
    monkeypatch.setattr(tracing, "_client", client)
    monkeypatch.setattr(tracing, "_tried", True)


def test_no_keys_means_no_tracing_and_same_answer(monkeypatch):
    _use(monkeypatch, None)
    out = chat_engine.run_turn(FakeAdapter(), [], "hi", "guest-1", {})
    assert out["text"] == "done" and out["events"][0]["name"] == "get_saved_grades"


def test_one_trace_per_message_with_model_and_function_steps(monkeypatch):
    fake = FakeClient()
    _use(monkeypatch, fake)
    out = chat_engine.run_turn(FakeAdapter(), [], "hi", "guest-1", {"trace_session": "s1"})
    names = [(e[1], e[2]) for e in fake.log if e[0] == "start"]
    assert names[0] == ("chat_turn", "span")
    assert names.count(("model_call", "generation")) == 2 and ("get_saved_grades", "span") in names
    trace = [e[1] for e in fake.log if e[0] == "trace"][0]
    assert trace["user_id"] == "guest-1" and trace["session_id"] == "s1" and "guest" in trace["tags"]
    assert fake.log[-1] == ("flush",) and out["text"] == "done"


def test_a_tracing_error_never_changes_the_answer(monkeypatch):
    class Broken(FakeClient):
        def start_as_current_observation(self, *a, **k):
            raise RuntimeError("langfuse down")

        def update_current_trace(self, **f):
            raise RuntimeError("langfuse down")

        def flush(self):
            raise RuntimeError("langfuse down")

    _use(monkeypatch, Broken())
    assert chat_engine.run_turn(FakeAdapter(), [], "hi", "guest-1", {})["text"] == "done"


def test_prompt_version_is_stable():
    assert tracing.prompt_version("a") == tracing.prompt_version("a") != tracing.prompt_version("b")
