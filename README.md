# Okay, now what?

An AI study advisor that helps students in Portugal decide what to study after secondary school, and where.

## Overview

Choosing a degree in Portugal means reading cut-off grades, entrance exams and weightings across hundreds of programs on the DGES site. Many students do not know where to start, and a wrong guess about their chances costs them a year.

"Okay, now what?" is a student-only chat. A student writes in Portuguese or English. The assistant looks up the official DGES data (last-placed grades, entrance exams, weightings, minimum grades), works out the student's admission grade, shows how their chances look for each program (safe, target or reach), suggests safer alternatives, and shows programs on a map. For a few universities it also explains what a degree is about, using the university's own page.

The model does not know any Portuguese admission facts itself. It calls 22 Python functions, and those functions read the official data. Every answer is built from what the functions return.

**Live application:** https://okwhatnowtesting1.streamlit.app/

This is the capstone project of the NOVA IMS Data Science programme. It started as "Career Corner" and is now a student-only chat.

## Features

- **Cut-offs and trends:** the 2026 first-phase last-placed grade (0-200 and 0-20) for any program, and the change since 2025.
- **Entry requirements:** the exam options, the formula (for example 50% school average, 50% exams) and the minimum grades.
- **Admission grade and chances:** the app works out the student's admission grade and compares it with the cut-off: green (safe), yellow (target) or red (reach), with the points short or above. For a reach it adds what-if scenarios.
- **Safer alternatives:** similar programs where the student is safe or on target, worked out with each program's own exams and weights.
- **Map:** programs shown on a map. It stays closed behind a "Show on map" button unless the student asks to see it.
- **Degree descriptions:** a summary of the degree page of ULisboa, NOVA FCT or UPorto, with the source link. For other universities the app says it has no description and gives the school's website.
- **Two optional quizzes:** a 10-question career discovery quiz (sector matches in percent) and a degree quiz of 3 to 12 questions that ends with the top 3 degrees in a field and where each is taught. They only start when the student says yes.
- **Grades from a file:** a student can attach one or more screenshots or PDFs of their grades with the "+" in the chat box. The app reads them (including a chosen row of a class results list), asks the student to check, and only then calculates.
- **Saving:** logged-in students can save grades, quiz results, universities and a profile. Guests can chat but nothing is saved.
- **What makes it different:** answers come only from the official data and tools, never from the model's memory. The app declines requests outside studies and careers, and it will not predict next year's cut-off. A student can delete their account and data from the Privacy page.

## Tech Stack

**Backend:**
- Python 3.11 to 3.13
- Google Gemini API (`gemini-3.8-flash`) through the `google-genai` SDK
- pandas for the DGES tables

**Frontend:**
- Streamlit (chat page, saved items page, privacy page)
- Folium for the map

**Database:**
- Neon Postgres when `DATABASE_URL` is set, otherwise a local SQLite file
- Official DGES data kept in CSV and JSON files in `data/`

**AI/ML:**
- Gemini function calling: a registry of 22 functions the model can call, with at most 6 rounds per message
- Structured output (JSON schemas) for reading grade files and for quiz steps
- Langfuse Cloud (EU) for observability: one trace per message, each model call and each function call
- An evaluation set of 30 questions (`scripts/run_eval.py`)

## Architecture

Okay, now what? is a Streamlit app. One chat screen talks to a Gemini model. The model calls functions, the functions read the data, and the answer is built from what they return.

```mermaid
flowchart LR
    S[Student] --> UI[pages/chat.py<br/>Streamlit chat and map]
    UI --> E[services/chat_engine.py<br/>run_turn]
    E <--> G[Gemini<br/>gemini-3.8-flash]
    E --> D[services/chat_functions.py<br/>call_function]
    D --> F[22 functions<br/>services/*_functions.py]
    F --> Q[services/gemini_client.py<br/>transcripts, quizzes, web search]
    Q <--> G
    E --> C[config/<br/>models, prompts, schemas]
    Q --> C
    F --> DATA[(CSV and JSON files<br/>in data/)]
    F --> DB[(Postgres or SQLite<br/>saved items, chats)]
    E -. traces .-> L[Langfuse]
    UI --> DB
```

**Layers**

| Layer | Files | Its one job |
|---|---|---|
| UI | `zapp.py`, `pages/` | Draw the screen and pass the student's message on. It builds no prompt and decides nothing about the answer |
| Service | `services/chat_engine.py`, `services/chat_functions.py`, `services/*_functions.py` | Run the conversation loop, decide which function runs, enforce the rules (guests, user id), build prompts from `config/` |
| AI | `GeminiAdapter` in `services/chat_engine.py`, `services/gemini_client.py` | Talk to Gemini: send, retry, return text and token counts |
| Tools | `services/*_functions.py` over `utils/` | Read and change the data: DGES tables, grades, the database |
| Configuration | `config/models.py`, `config/prompts.py`, `config/schemas.py` | Model names and temperatures, every prompt text, every answer shape |

**Key design decisions**

- **Facts come from functions, not from the model.** The system prompt forbids inventing grades, universities or deadlines. A degree description must come from the stored university pages.
- **The model never chooses who the user is.** The dispatcher sets `user_id` itself and refuses saving functions for guests.
- **The chat engine does not import Streamlit.** The whole loop is tested with a fake model, and the same functions could serve a second front end.
- **Everything configurable is in `config/`.** Changing the model means editing one line.

The full description is in `docs/ARCHITECTURE.md`, and every function is described in `docs/TOOLS.md`.

## Installation & Setup

### Prerequisites
- Python 3.11 to 3.13
- [uv](https://docs.astral.sh/uv/) (or pip)
- A Google Gemini API key from https://aistudio.google.com/ (required)
- Optional: a Neon Postgres connection string, Langfuse keys, Google sign-in credentials

### Installation Steps

1. Clone the repository:
```bash
git clone https://github.com/antonia43/okwhatnowfirstdraft
cd okwhatnowfirstdraft
```

2. Install dependencies:
```bash
uv sync                          # installs the exact versions in uv.lock
# or: pip install -r requirements.txt
```

3. Set up environment variables:
```bash
cp .env.example .env
# Edit .env with your API keys
```

**Required environment variables:**
```
GEMINI_API_KEY=your_gemini_api_key_here      # GOOGLE_API_KEY also works
```

**Optional environment variables:**
```
DATABASE_URL=your_postgres_connection_string  # without it the app uses a local SQLite file
LANGFUSE_PUBLIC_KEY=your_langfuse_public_key
LANGFUSE_SECRET_KEY=your_langfuse_secret_key
LANGFUSE_HOST=https://cloud.langfuse.com
GOOGLE_CLIENT_ID=your_google_client_id        # "Sign in with Google"; email login works without it
GOOGLE_CLIENT_SECRET=your_google_client_secret
REDIRECT_URI=http://localhost:8501
```
Without Langfuse keys the app runs without tracing. On Streamlit Community Cloud, put the same names in the app's Secrets.

4. Run the application:
```bash
cd "careercorner-main 3/cctesting-main/careercorner2"
uv run streamlit run zapp.py      # or: streamlit run zapp.py
```

5. Run the tests (from the same folder, no key needed):
```bash
uv run python -m pytest -q       # with pip: pip install pytest, then python -m pytest -q
uv run python scripts/run_eval.py      # the 30-question evaluation set, against the real model (needs the key)
```

All dependencies are pinned to exact versions: the direct ones in `pyproject.toml`, and every package in `uv.lock` and `requirements.txt`.

## Usage

Open the live app or your local address (http://localhost:8501), and choose "Continue as guest" or sign in with email or Google. Guests can chat but cannot save anything.

1. Navigate to the Chat page. The menu also has Saved and Privacy.
2. Type a question in Portuguese or English, or attach a screenshot or PDF of your grades with the "+" in the chat box.
3. Talk to the assistant. Some examples:
   - "What was the cut-off for Psicologia at ULisboa?"
   - "Which exams do I need for Enfermagem at UPorto?"
   - "My admission grade is 155. Can I get into IST?"
   - "What if I can't get in?"
   - "Show me Informática in Lisbon"
   - "What is Geologia about?"
   - "I'd like to do the degree quiz"
4. View the results: the answer, the sources line, a "Functions used" line that names the functions the assistant called, follow-up buttons and, when asked, the map. Signed-in students can save grades, quiz results and universities, and open them later on the Saved page.
5. To remove your data, use "Delete my account and data" on the Privacy page.

**Screenshots** (the live app):

| Login | Chat |
|---|---|
| ![Login screen with Google, email and guest options](docs/screenshots/1-login.jpg) | ![The chat page with the welcome message](docs/screenshots/2-chat.jpg) |

| Chances for a program | Programs on the map |
|---|---|
| ![An answer with the cut-off, the student's chances (reach or safe) and the sources](docs/screenshots/3-chances.jpg) | ![The map opened from the Show on map button](docs/screenshots/4-map.jpg) |

| Saved page (a signed-in student) | Degree quiz result |
|---|---|
| ![The Saved page with a career quiz result and a degree quiz result](docs/screenshots/5-saved.jpg) | ![The top 3 degrees from the degree quiz](docs/screenshots/6-degree-quiz-results.jpg) |

## Deployment

**Live Application:** https://okwhatnowtesting1.streamlit.app/

**Deployment Platform:** Streamlit Community Cloud

The app is deployed from the `main` branch with the entry file `careercorner-main 3/cctesting-main/careercorner2/zapp.py`. It redeploys on every push to `main`. To deploy your own instance, create an app on Streamlit Community Cloud from your fork, set the entry file above, and put the environment variables of the previous section in the app's Secrets (TOML: `NAME = "value"`). `requirements.txt` at the repository root is what Streamlit reads.

## Project Structure

```
okwhatnowfirstdraft/
├── .env.example                  # Environment variable template
├── README.md                     # This file
├── pyproject.toml, uv.lock       # Pinned dependencies (uv)
├── requirements.txt              # Pinned dependencies (Streamlit Cloud reads this)
├── docs/
│   ├── ARCHITECTURE.md           # Architecture decisions and explanations
│   └── TOOLS.md                  # Each of the 22 functions
└── careercorner-main 3/cctesting-main/careercorner2/
    ├── zapp.py                   # Main application entry point: login, guest mode, menu
    ├── pages/                    # chat.py (chat and map), saved.py, privacy.py
    ├── services/                 # Business logic layer
    │   ├── chat_engine.py        #   the model loop (run_turn) and GeminiAdapter
    │   ├── chat_functions.py     #   the function registry and dispatcher
    │   ├── *_functions.py        #   the 22 function-calling tools
    │   ├── gemini_client.py      #   transcripts, quizzes, web search, structured output, retries
    │   ├── authentication.py     #   email and Google sign-in
    │   └── tracing.py            #   Langfuse
    ├── config/                   # models.py, prompts.py, schemas.py
    ├── utils/                    # DGES data and grade maths, database layer, degree_info.py, privacy.py
    ├── data/                     # DGES CSV and JSON files, eval_set.json
    ├── scripts/                  # build_dges_universities.py, build_degree_info.py, run_eval.py
    └── tests/                    # pytest tests (no key needed)
```

**Note:** `docs/ARCHITECTURE.md` explains how the pieces fit together, and `docs/TOOLS.md` explains each tool.

## Team

- **Antónia Lemos** - Chat page, deployment, Google sign-in, tracing, submission.
- **Matilde Maximiano** - DGES data and 2026 build, curriculum collection and extraction, quiz content, Saved page, database, styling.
- **Both members** - Agent and tool layers (chat engine, dispatcher, functions), prompt writing and tuning, user testing, reports/README and ARCHITECTURE.md writing.

## Data

| Data | Where | Size |
|---|---|---|
| DGES 2026 first-phase results (programs, last-placed grade, places filled, region, map position) | `data/universities_2026_1f.csv` | 1,170 programs, 171 institutions |
| The same for 2025 (used for trends) | `data/universities_2025_1f.csv` | 1,132 programs |
| Entry requirements per program (exams, weights, minimums, 2023 to 2025 cut-offs, candidates and places) | `data/dges_requirements_2026.csv` | 1,170 programs |
| Degree descriptions copied from university pages | `data/degree_info.json` | 174 pages: ULisboa 92, NOVA FCT 22, UPorto 60 |

All grades are stored on the 0-200 scale. School subject grades are 0-20. Map positions are town-level: a campus is shown at its town, not at the exact building. They were entered by hand, one position per institution, in `data/institution_coordinates.csv` (no geocoding service was used), and every program has one. `scripts/build_dges_universities.py` reads that file, so rebuilding the table keeps the positions.

## How well does it work?

These are our own checks, not a formal benchmark.

- **Evaluation set: 30 questions with answers worked out from the DGES data** (`data/eval_set.json`, scored by `scripts/run_eval.py`). Run by hand before the script existed: 28 of 30 correct on the first run. The two misses (a Portuguese answer to an English question and a wrongly labelled year) were fixed and now pass.
- **Degree descriptions:** 15 randomly chosen stored pages were compared with the live university pages: 15 of 15 matched.
- **Reply time:** median 13.6 s over 22 test turns (Langfuse). Quiz questions after the first come back in under 10 s.
- **Real students:** five secondary-school students (one in 11th grade, four in 12th grade) tried the app. Everything they tried worked. This is a small group, so it shows that the app is usable, not how accurate it is.

## Limits

- Only Portugal and only the national first-phase results (CNA). No second phase, no polytechnic-only contests, no postgraduate degrees.
- Degree descriptions exist for ULisboa, NOVA FCT and UPorto only. The sites of Minho, Aveiro and Coimbra do not allow automated access.
- A past cut-off does not guarantee next year's. The "what-if" figures are arithmetic on the latest cut-off, not predictions.
- Replies take about 10 to 15 seconds because the model makes several calls in a row.
- Map pins are approximate: one hand-entered town-level position per institution, not the exact building.
- We do not send a confirmation email at registration, so an email address typed there is not verified. Google sign-in verifies it.
- The model can make mistakes. The app tells students to check important details with DGES or the university.

## Privacy

The app tells students at login and in the chat that they are talking to an AI system. Conversations are traced on Langfuse Cloud (EU) so we can find bad answers. Logged-in students get a scrambled id in the logs and guests get none. Guests have no data in our database. The Privacy page explains what is kept and has a "Delete my account and data" button, which removes the account, profile, grades, quizzes, saved universities and chats, and asks Langfuse to delete the student's traces.

## Credits

- Data: DGES first-phase placement results and entrance requirements (dges.gov.pt); degree descriptions from the public pages of Universidade de Lisboa, NOVA FCT and Universidade do Porto, kept with their source links.
- Libraries and services: Streamlit, Google Gemini through the `google-genai` SDK, Langfuse, Folium, Neon Postgres, and the others pinned in `pyproject.toml`.
- Earlier version: the app grew from our own first draft, "Career Corner".


## Architecture

Okay, now what? is a Streamlit app. One chat screen talks to a Gemini model. The model calls functions, the functions read the data, and the answer is built from what they return.

```mermaid
flowchart LR
    S[Student] --> UI[pages/chat.py<br/>Streamlit chat and map]
    UI --> E[services/chat_engine.py<br/>run_turn]
    E <--> G[Gemini<br/>gemini-3.8-flash]
    E --> D[services/chat_functions.py<br/>call_function]
    D --> F[22 functions<br/>services/*_functions.py]
    F --> Q[services/gemini_client.py<br/>transcripts, quizzes, web search]
    Q <--> G
    E --> C[config/<br/>models, prompts, schemas]
    Q --> C
    F --> DATA[(CSV and JSON files<br/>in data/)]
    F --> DB[(Postgres or SQLite<br/>saved items, chats)]
    E -. traces .-> L[Langfuse]
    UI --> DB
```

**Layers**

| Layer | Files | Its one job |
|---|---|---|
| UI | `zapp.py`, `pages/` | Draw the screen and pass the student's message on. It builds no prompt and decides nothing about the answer |
| Service | `services/chat_engine.py`, `services/chat_functions.py`, `services/*_functions.py` | Run the conversation loop, decide which function runs, enforce the rules (guests, user id), build prompts from `config/` |
| AI | `GeminiAdapter` in `services/chat_engine.py`, `services/gemini_client.py` | Talk to Gemini: send, retry, return text and token counts |
| Tools | `services/*_functions.py` over `utils/` | Read and change the data: DGES tables, grades, the database |
| Configuration | `config/models.py`, `config/prompts.py`, `config/schemas.py` | Model names and temperatures, every prompt text, every answer shape |

**Key design decisions**

- **Facts come from functions, not from the model.** The system prompt forbids inventing grades, universities or deadlines. A degree description must come from the stored university pages.
- **The model never chooses who the user is.** The dispatcher sets `user_id` itself and refuses saving functions for guests.
- **The chat engine does not import Streamlit.** The whole loop is tested with a fake model, and the same functions could serve a second front end.
- **Everything configurable is in `config/`.** Changing the model means editing one line.

The full description is in `docs/ARCHITECTURE.md`, and every function is described in `docs/TOOLS.md`.

## Installation & Setup

### Prerequisites
- Python 3.11 to 3.13
- [uv](https://docs.astral.sh/uv/) (or pip)
- A Google Gemini API key from https://aistudio.google.com/ (required)
- Optional: a Neon Postgres connection string, Langfuse keys, Google sign-in credentials

### Installation Steps

1. Clone the repository:
```bash
git clone https://github.com/antonia43/okwhatnowfirstdraft
cd okwhatnowfirstdraft
```

2. Install dependencies:
```bash
uv sync                          # installs the exact versions in uv.lock
# or: pip install -r requirements.txt
```

3. Set up environment variables:
```bash
cp .env.example .env
# Edit .env with your API keys
```

**Required environment variables:**
```
GEMINI_API_KEY=your_gemini_api_key_here      # GOOGLE_API_KEY also works
```

**Optional environment variables:**
```
DATABASE_URL=your_postgres_connection_string  # without it the app uses a local SQLite file
LANGFUSE_PUBLIC_KEY=your_langfuse_public_key
LANGFUSE_SECRET_KEY=your_langfuse_secret_key
LANGFUSE_HOST=https://cloud.langfuse.com
GOOGLE_CLIENT_ID=your_google_client_id        # "Sign in with Google"; email login works without it
GOOGLE_CLIENT_SECRET=your_google_client_secret
REDIRECT_URI=http://localhost:8501
```
Without Langfuse keys the app runs without tracing. On Streamlit Community Cloud, put the same names in the app's Secrets.

4. Run the application:
```bash
cd "careercorner-main 3/cctesting-main/careercorner2"
uv run streamlit run zapp.py      # or: streamlit run zapp.py
```

5. Run the tests (from the same folder, no key needed):
```bash
uv run python -m pytest -q       # with pip: pip install pytest, then python -m pytest -q
uv run python scripts/run_eval.py      # the 30-question evaluation set, against the real model (needs the key)
```

All dependencies are pinned to exact versions: the direct ones in `pyproject.toml`, and every package in `uv.lock` and `requirements.txt`.

## Usage

Open the live app or your local address (http://localhost:8501), and choose "Continue as guest" or sign in with email or Google. Guests can chat but cannot save anything.

1. Navigate to the Chat page. The menu also has Saved and Privacy.
2. Type a question in Portuguese or English, or attach a screenshot or PDF of your grades with the "+" in the chat box.
3. Talk to the assistant. Some examples:
   - "What was the cut-off for Psicologia at ULisboa?"
   - "Which exams do I need for Enfermagem at UPorto?"
   - "My admission grade is 155. Can I get into IST?"
   - "What if I can't get in?"
   - "Show me Informática in Lisbon"
   - "What is Geologia about?"
   - "I'd like to do the degree quiz"
4. View the results: the answer, the sources line, a "Functions used" line that names the functions the assistant called, follow-up buttons and, when asked, the map. Signed-in students can save grades, quiz results and universities, and open them later on the Saved page.
5. To remove your data, use "Delete my account and data" on the Privacy page.
- No code was taken from other projects. The code is our own, apart from the libraries above.

## License

MIT, see `careercorner-main 3/cctesting-main/LICENSE`. This is a university capstone project, shared for assessment.
