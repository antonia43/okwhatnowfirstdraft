"""Resource abilities: exam papers, scholarships and study-resource search.

Only the web search needs Gemini; it is loaded when used. Its prompt and model name are in config/.
Career options, salaries and city guides were left out on purpose.
"""
from config import models, prompts
from services.chat_functions import chat_function

EXAM_PAPER_LINKS = [
    {"name": "IAVE current national exams", "description": "The latest national exams",
     "url": "https://iave.pt/provas-e-exames/provas-e-exames/provas-e-exames-finais-nacionais-es/"},
    {"name": "IAVE exam archive", "description": "Past papers from all previous years",
     "url": "https://iave.pt/provas-e-exames/arquivo/arquivo-provas-e-exames-finais-nacionais-es/"},
]

SCHOLARSHIPS = [
    {"name": "DGES Scholarships", "description": "Portuguese government scholarships for higher education",
     "url": "https://www.dges.gov.pt/pt/pagina/bolsas-de-estudo"},
    {"name": "FCT Research Grants", "description": "Funding for research and postgraduate studies",
     "url": "https://www.fct.pt/apoios/bolsas/"},
    {"name": "Erasmus+ Mobility", "description": "Study abroad opportunities in Europe",
     "url": "https://erasmus-plus.ec.europa.eu/opportunities/opportunities-for-individuals/students"},
]

_model = None  # tests put a fake here


def _search_model():
    if _model is not None:
        return _model
    from services.gemini_client import GeminiClient
    from utils.gemini_key import get_gemini_api_key

    return GeminiClient(api_key=get_gemini_api_key(), model=models.SEARCH_MODEL)


def _required(value, what):
    value = (value or "").strip()
    if not value:
        raise ValueError(f"Please tell me {what}.")
    return value


@chat_function(
    "get_exam_papers",
    "Links to the official IAVE national exam papers, current year and the full archive of past years.",
)
def get_exam_papers(user_id):
    return {"links": EXAM_PAPER_LINKS, "tip": "Practising with past papers helps with exam technique."}


@chat_function(
    "get_scholarships",
    "Links to scholarships and financial aid: DGES, FCT and Erasmus+.",
)
def get_scholarships(user_id):
    return {"scholarships": SCHOLARSHIPS}


@chat_function(
    "find_study_resources",
    "Search the web for free study resources (courses, videos, practice sites, communities, guides) "
    "for any subject, with direct links.",
    {"properties": {"subject": {"type": "string", "description": "e.g. Python, Biology, Calculus"}},
     "required": ["subject"]},
)
def find_study_resources(user_id, subject):
    prompt = prompts.study_resources_prompt(_required(subject, "which subject to study"))
    result = _search_model().search_web(prompt, metadata={"type": "study_resources"})
    if not result["answer"].strip():
        raise RuntimeError("The web search came back empty")
    return result

