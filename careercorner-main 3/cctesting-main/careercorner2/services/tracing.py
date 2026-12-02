"""Tracing with Langfuse for the chat engine. Optional: with no keys, or on any error, everything here does nothing.

One trace per student message ("chat_turn"), with one generation per model call and one span per function call.
A tracing problem must never change the answer or repeat a model call, so every call is guarded.
"""
import contextlib
import hashlib
import os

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
                           host=_secret("LANGFUSE_HOST") or "https://cloud.langfuse.com")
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
    lf = client()
    if lf is not None:
        try:
            lf.update_current_trace(**fields)
        except Exception:
            pass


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
