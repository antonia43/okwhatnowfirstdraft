"""AI access for everything except the chat agent: reading transcripts and running the quizzes.

One class, GeminiClient, with two calls (text, and text plus a file). Both:
- pass the model a JSON schema when the caller gives one (structured output), so the answer is JSON
  that matches the schema and is not text we have to parse;
- are traced as one generation (model, input, output, token counts, errors) inside the current trace;
- run exactly once. A tracing problem never repeats the model call.

The chat agent has its own adapter, GeminiAdapter in services/chat_engine.py, because it needs function calling.
"""
from services import tracing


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
        meta = {"temperature": temperature, "structured": schema is not None, **(metadata or {})}
        with tracing.span(name, as_type="generation", model=self.model, input=shown_input, metadata=meta) as step:
            try:
                response = self.client.models.generate_content(
                    model=self.model, contents=contents,
                    config=self._config(system_instruction, temperature, schema))
            except Exception as exc:
                step.update(level="ERROR", status_message=f"{type(exc).__name__}: {exc}"[:300])
                raise
            text = response.text or ""
            fields = {"output": text}
            usage = _usage(response)
            if usage:
                fields["usage_details"] = usage
            step.update(**fields)
            return text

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
