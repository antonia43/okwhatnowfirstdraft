"""AI access for everything except the chat agent: reading transcripts, running the quizzes and the study-resources search.

One class, GeminiClient, with three calls (text, text plus a file, and a web search). All of them:
- pass the model a JSON schema when the caller gives one (structured output), so the answer is JSON
  that matches the schema and is not text we have to parse;
- are traced as one generation (model, input, output, token counts, errors) inside the current trace;
- are tried again after a temporary server error (with_retry, also used by the chat agent). A tracing problem never
  repeats the model call.

The chat agent has its own adapter, GeminiAdapter in services/chat_engine.py, because it needs function calling.
"""
import time

from config.models import MODEL_RETRIES, RETRY_WAIT
from services import tracing

TEMPORARY_ERRORS = (500, 503)  # the server is briefly busy; asking again is safe because a model call changes nothing


def with_retry(call, tries=MODEL_RETRIES):
    """call(), tried again after a short wait when Gemini has a temporary server error. Other errors are raised at once."""
    for attempt in range(tries):
        try:
            return call()
        except Exception as exc:
            if getattr(exc, "code", None) not in TEMPORARY_ERRORS or attempt == tries - 1:
                raise
            time.sleep(RETRY_WAIT[min(attempt, len(RETRY_WAIT) - 1)])


def _usage(response):
    """Token counts of a reply in Langfuse's shape, or None."""
    meta = getattr(response, "usage_metadata", None)
    if meta is None:
        return None
    out = {"input": meta.prompt_token_count or 0, "output": meta.candidates_token_count or 0,
           "total": meta.total_token_count or 0}
    return out


class GeminiClient:
    def __init__(self, api_key, model):
        from google import genai

        self.client = genai.Client(api_key=api_key)
        self.model = model

    def _config(self, system_instruction, temperature, schema):
        from google.genai import types

        fields = {"system_instruction": system_instruction, "temperature": temperature,
                  "thinking_config": types.ThinkingConfig(thinking_budget=0)}
        if schema is not None:
            fields.update(response_mime_type="application/json", response_schema=schema)
        return types.GenerateContentConfig(**fields)

    def _generate(self, name, contents, shown_input, system_instruction, temperature, schema, metadata):
        """One traced model call; returns the text."""
        meta = {"temperature": temperature, "structured": schema is not None, **(metadata or {})}
        config = self._config(system_instruction, temperature, schema)
        return self._traced_call(name, contents, shown_input, config, meta).text or ""

    def _traced_call(self, name, contents, shown_input, config, meta):
        with tracing.span(name, as_type="generation", model=self.model, input=shown_input, metadata=meta) as step:
            try:
                response = with_retry(lambda: self.client.models.generate_content(
                    model=self.model, contents=contents, config=config))
            except Exception as exc:
                step.update(level="ERROR", status_message=f"{type(exc).__name__}: {exc}"[:300])
                raise
            fields = {"output": response.text or ""}
            usage = _usage(response)
            if usage:
                fields["usage_details"] = usage
            step.update(**fields)
            return response

    def generate_content(self, prompt, system_instruction=None, temperature=0.3, user_id=None,
                         session_id=None, metadata=None, response_schema=None):
        """The answer as text. With response_schema it is JSON that matches the schema."""
        return self._generate("gemini_generate_content", prompt, prompt, system_instruction,
                              temperature, response_schema, metadata)

    def generate_content_multimodal(self, prompt, file_data, mime_type, system_instruction=None, temperature=0.3,
                                    user_id=None, session_id=None, metadata=None, response_schema=None):
        """Like generate_content, with a PDF or image next to the prompt. The file itself is not logged."""
        from google.genai import types

        contents = [types.Part.from_bytes(data=file_data, mime_type=mime_type), prompt]
        return self._generate("gemini_generate_content_multimodal", contents,
                              {"prompt": prompt, "mime_type": mime_type, "file_bytes": len(file_data)},
                              system_instruction, temperature, response_schema, metadata)

    def search_web(self, prompt, metadata=None):
        """An answer written from a Google search: {"answer": text, "sources": [{"title", "url"}]}."""
        from google.genai import types

        config = types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())])
        response = self._traced_call("gemini_web_search", prompt, prompt, config, metadata or {})
        found = getattr(response.candidates[0], "grounding_metadata", None) if response.candidates else None
        sources = [{"title": c.web.title, "url": c.web.uri}
                   for c in (getattr(found, "grounding_chunks", None) or []) if getattr(c, "web", None)]
        return {"answer": response.text or "", "sources": sources}
