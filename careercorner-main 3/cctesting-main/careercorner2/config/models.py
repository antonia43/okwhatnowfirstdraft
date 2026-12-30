"""Model names and settings. To change a model or a temperature, edit this file only."""

CHAT_MODEL = "gemini-3.8-flash"      # the agent the student talks to
GRADES_MODEL = "gemini-3.8-flash"    # reading transcripts and running the quizzes
SEARCH_MODEL = "gemini-3.8-flash"    # the web search for study resources

CHAT_TEMPERATURE = 0.4
MAX_ROUNDS = 6                       # most model calls for one student message
MODEL_RETRIES = 2                    # tries per model call on a temporary server error (500 or 503)
RETRY_WAIT = (2, 5, 10)              # seconds to wait before a retry

# One temperature per kind of model call outside the chat.
TEMPERATURES = {
    "grades_extraction": 0.1,        # reading numbers: as exact as possible
    "adaptive_career_question": 0.8,
    "career_discovery_report": 0.6,
    "degree_quiz_candidates": 0.2,
    "degree_quiz_question": 0.6,
    "degree_quiz_eliminate": 0.2,
    "degree_quiz_final": 0.3,
}
