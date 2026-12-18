"""Tracing is optional and must never change an answer (fake Langfuse client, no network)."""
import contextlib
import sys
import types

import pytest

from services import chat_engine, tracing


@pytest.fixture(autouse=True)
def _old_langfuse_api(monkeypatch):
    """Whatever Langfuse version is installed, these tests use the fake client. The propagate_attributes test sets its own."""
    monkeypatch.setitem(sys.modules, "langfuse", types.SimpleNamespace())


class FakeAdapter:
    model = "fake"

    def __init__(self):
        self.round = 0

    def generate(self, messages, system, decls):
        self.round += 1
        usage = {"input": 100, "output": 20, "total": 120}
        if self.round == 1:
            return {"text": "", "calls": [{"name": "get_saved_grades", "args": {}}], "raw": None, "usage": usage}
        return {"text": "done", "calls": [], "raw": None, "usage": usage}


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
    assert trace["user_id"] is None and trace["session_id"] == "s1" and "guest" in trace["tags"]  # guests carry no id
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


def test_students_are_traced_by_a_pseudonym_never_the_email(monkeypatch):
    fake = FakeClient()
    _use(monkeypatch, fake)
    chat_engine.run_turn(FakeAdapter(), [], "hi", "ana@example.com", {"trace_session": "s2"})
    trace = [e[1] for e in fake.log if e[0] == "trace"][0]
    assert trace["user_id"] == tracing.pseudonym("ana@example.com") and "ana" not in trace["user_id"]
    assert tracing.pseudonym("ANA@example.com ") == trace["user_id"]
    assert tracing.pseudonym("guest-1") is None and tracing.pseudonym("") is None


def test_newer_langfuse_uses_propagate_attributes(monkeypatch):
    import sys, types
    seen = []

    @contextlib.contextmanager
    def propagate_attributes(**fields):
        seen.append(fields)
        yield

    class NoUpdate(FakeClient):
        update_current_trace = None  # v4+ has no such method

    fake_module = types.SimpleNamespace(propagate_attributes=propagate_attributes)
    monkeypatch.setitem(sys.modules, "langfuse", fake_module)
    client = NoUpdate()
    del NoUpdate.update_current_trace
    _use(monkeypatch, client)
    out = chat_engine.run_turn(FakeAdapter(), [], "hi", "ana@example.com", {"trace_session": "s3"})
    assert out["text"] == "done"
    assert seen == [{"user_id": tracing.pseudonym("ana@example.com"), "session_id": "s3", "tags": ["student"]}]


class _Api:
    def __init__(self, ids, listing):
        self.deleted = []
        self.trace = types_ns(delete_multiple=lambda trace_ids: self.deleted.append(list(trace_ids)))
        if listing == "v3":
            self.trace.list = lambda user_id, page, limit: types_ns(
                data=[types_ns(id=i) for i in (ids if page == 1 else [])])
        else:
            self.observations = types_ns(get_many=lambda **kw: types_ns(
                data=[types_ns(trace_id=i) for i in ids] + [types_ns(trace_id=ids[0])], meta=types_ns(cursor=None)))


def types_ns(**kw):
    import types
    return types.SimpleNamespace(**kw)


def test_deleting_a_students_traces_works_on_both_langfuse_generations(monkeypatch):
    for gen in ("v3", "v5"):
        api = _Api(["t1", "t2"], gen)
        _use(monkeypatch, types_ns(api=api))
        res = tracing.delete_user_traces("ana@example.com")
        assert res == {"ok": True, "deleted": 2, "detail": ""}, gen
        assert api.deleted == [["t1", "t2"]]


def test_deleting_traces_reports_failure_and_skips_guests(monkeypatch):
    class Boom:
        trace = types_ns(delete_multiple=lambda trace_ids: (_ for _ in ()).throw(RuntimeError("down")))
        observations = types_ns(get_many=lambda **kw: types_ns(data=[types_ns(trace_id="t1")], meta=types_ns(cursor=None)))

    _use(monkeypatch, types_ns(api=Boom()))
    assert tracing.delete_user_traces("ana@example.com")["ok"] is False
    assert tracing.delete_user_traces("guest-1")["deleted"] == 0
    _use(monkeypatch, None)
    assert tracing.delete_user_traces("ana@example.com")["ok"] is True


def test_trace_records_tokens_and_how_the_request_ended(monkeypatch):
    fake = FakeClient()
    _use(monkeypatch, fake)
    chat_engine.run_turn(FakeAdapter(), [], "hi", "guest-1", {})
    updates = [e for e in fake.log if e[0] == "update"]
    assert any(e[1] == "model_call" and e[2].get("usage_details") == {"input": 100, "output": 20, "total": 120} for e in updates)
    final = [e[2] for e in updates if e[1] == "chat_turn"][-1]
    assert final["status_message"] == "answered" and final["metadata"]["status"] == "answered"


def test_a_failed_model_call_is_marked_on_the_trace_and_still_raises(monkeypatch):
    class Down:
        model = "fake"

        def generate(self, *a):
            raise RuntimeError("model down")

    fake = FakeClient()
    _use(monkeypatch, fake)
    with pytest.raises(RuntimeError):
        chat_engine.run_turn(Down(), [], "hi", "guest-1", {})
    turn = [e[2] for e in fake.log if e[0] == "update" and e[1] == "chat_turn"][-1]
    assert turn["level"] == "ERROR" and "model down" in turn["status_message"]


def test_a_tool_error_the_code_handled_is_marked(monkeypatch):
    class Asks:
        model = "fake"

        def __init__(self):
            self.n = 0

        def generate(self, *a):
            self.n += 1
            if self.n == 1:
                return {"text": "", "calls": [{"name": "save_grades", "args": {"entries": []}}], "raw": None}
            return {"text": "ok", "calls": [], "raw": None}

    fake = FakeClient()
    _use(monkeypatch, fake)
    chat_engine.run_turn(Asks(), [], "hi", "guest-1", {})
    step = [e[2] for e in fake.log if e[0] == "update" and e[1] == "save_grades"][-1]
    assert step["level"] == "ERROR" and "Guests can't save" in step["status_message"]


def test_default_host_is_the_eu_cloud():
    assert tracing.DEFAULT_HOST == "https://cloud.eu.langfuse.com"
