"""Tracing with Langfuse for the chat engine. Optional: with no keys, or on any error, everything here does nothing.

One trace per student message ("chat_turn"), with one generation per model call and one span per function call.
A tracing problem must never change the answer or repeat a model call, so every call is guarded.
"""
import contextlib
import hashlib
import os

# Langfuse Cloud, EU region (where the course asks us to keep traces). LANGFUSE_HOST overrides it.
DEFAULT_HOST = "https://cloud.eu.langfuse.com"

_client = None
_tried = False


def _secret(name):
    value = os.getenv(name)
    if value:
        return value
    try:
        import streamlit as st

        return st.secrets.get(name)
    except Exception:
        return None


def client():
    """The Langfuse client, or None when keys are not set or it cannot start."""
    global _client, _tried
    if _tried:
        return _client
    _tried = True
    public, secret = _secret("LANGFUSE_PUBLIC_KEY"), _secret("LANGFUSE_SECRET_KEY")
    if not (public and secret):
        return None
    try:
        from langfuse import Langfuse

        _client = Langfuse(public_key=public, secret_key=secret,
                           host=_secret("LANGFUSE_HOST") or DEFAULT_HOST)
    except Exception:
        _client = None
    return _client


class _Off:
    def update(self, **kwargs):
        pass


@contextlib.contextmanager
def span(name, as_type="span", **kwargs):
    """A traced step. Yields an object with .update(**fields); a no-op when tracing is off."""
    lf = client()
    manager = None
    if lf is not None:
        try:
            manager = lf.start_as_current_observation(as_type=as_type, name=name, **kwargs)
            observation = manager.__enter__()
        except Exception:
            manager, observation = None, _Off()
    else:
        observation = _Off()
    try:
        yield _Safe(observation)
    except BaseException as exc:
        if manager is not None:
            try:
                manager.__exit__(type(exc), exc, exc.__traceback__)
            except Exception:
                pass
        raise
    else:
        if manager is not None:
            try:
                manager.__exit__(None, None, None)
            except Exception:
                pass


class _Safe:
    def __init__(self, observation):
        self._observation = observation

    def update(self, **fields):
        try:
            self._observation.update(**fields)
        except Exception:
            pass


def update_trace(**fields):
    """Older Langfuse (v3) only. Newer versions have no update_current_trace; use attributes() for both."""
    lf = client()
    if lf is not None and hasattr(lf, "update_current_trace"):
        try:
            lf.update_current_trace(**fields)
        except Exception:
            pass


def pseudonym(user_id):
    """The id Langfuse sees for a student: a hash, so traces never hold the email. None for guests and unknown ids."""
    uid = str(user_id or "").strip().lower()
    if not uid or uid in ("anonymous", "none") or uid.startswith("guest"):
        return None
    return "u_" + hashlib.sha256(uid.encode("utf-8")).hexdigest()[:24]


@contextlib.contextmanager
def attributes(user_id=None, session_id=None, tags=None):
    """Put the student (as a pseudonym), the chat session and tags on the current trace and everything under it.

    Works with both Langfuse generations: propagate_attributes (v4 and later) or update_current_trace (v3).
    Never raises and never changes the answer. Guests have user_id None, so their traces carry no id.
    """
    cm = None
    if client() is not None:
        try:
            try:
                import langfuse
            except ImportError:
                langfuse = None

            if langfuse is not None and hasattr(langfuse, "propagate_attributes"):
                fields = {}
                if user_id:
                    fields["user_id"] = user_id
                if session_id:
                    fields["session_id"] = session_id
                if tags:
                    fields["tags"] = list(tags)
                cm = langfuse.propagate_attributes(**fields)
                cm.__enter__()
            else:
                update_trace(user_id=user_id, session_id=session_id, tags=tags)
        except Exception:
            cm = None
    try:
        yield
    except BaseException as exc:
        if cm is not None:
            try:
                cm.__exit__(type(exc), exc, exc.__traceback__)
            except Exception:
                pass
        raise
    else:
        if cm is not None:
            try:
                cm.__exit__(None, None, None)
            except Exception:
                pass


def delete_user_traces(user_id):
    """Delete every Langfuse trace of one student. Returns {"ok": bool, "deleted": int, "detail": str}.

    Looks traces up by the student's pseudonym, then deletes them in batches. Tracing off means nothing to delete.
    """
    lf = client()
    if lf is None:
        return {"ok": True, "deleted": 0, "detail": "tracing is off"}
    pid = pseudonym(user_id)
    if pid is None:
        return {"ok": True, "deleted": 0, "detail": "no traces are kept for this kind of account"}
    stage = "lookup"
    try:
        trace_ids = set()
        if hasattr(lf.api.trace, "list"):  # Langfuse v3
            page = 1
            while True:
                res = lf.api.trace.list(user_id=pid, page=page, limit=100)
                rows = list(getattr(res, "data", []) or [])
                trace_ids.update(r.id for r in rows)
                if len(rows) < 100:
                    break
                page += 1
        else:  # Langfuse v4 and later: traces are found through their observations
            cursor = None
            while True:
                res = lf.api.observations.get_many(user_id=pid, limit=1000, cursor=cursor, fields="core")
                trace_ids.update(o.trace_id for o in (res.data or []) if getattr(o, "trace_id", None))
                cursor = getattr(getattr(res, "meta", None), "cursor", None)
                if not cursor:
                    break
        ids = sorted(trace_ids)
        stage = "delete"
        for i in range(0, len(ids), 100):
            lf.api.trace.delete_multiple(trace_ids=ids[i:i + 100])
        return {"ok": True, "deleted": len(ids), "detail": ""}
    except Exception as exc:
        body = getattr(exc, "body", None)
        status = getattr(exc, "status_code", "")
        return {"ok": False, "deleted": 0, "detail": f"{stage} step, {type(exc).__name__} {status}: {body if body else exc}"[:220]}


def flush():
    lf = client()
    if lf is not None:
        try:
            lf.flush()
        except Exception:
            pass


def prompt_version(text):
    """A short fingerprint of the system prompt, so a trace shows which version answered."""
    return hashlib.sha1((text or "").encode("utf-8")).hexdigest()[:8]
