# Okay, now what?

An AI study advisor for students in Portugal who are deciding what to study after secondary school, and where.

A student chats in plain Portuguese or English. The assistant looks up the official DGES data (last-placed grades, entrance exams, weightings, minimum grades), works out the student's admission grade, shows how their chances look for each program (safe, target or reach), suggests safer alternatives, and shows programs on a map. For a few universities it also explains what a degree is about, using the university's own page.

Live app: https://okwhatnowtesting1.streamlit.app/

This is the capstone project of the NOVA IMS Data Science programme. It started as "Career Corner" and is now a student-only chat. <!-- TODO: add the team's names here -->

---

## What a student can do

| Ask about | What the app does |
|---|---|
| "What was the cut-off for Psicologia at ULisboa?" | Gives the 2026 first-phase last-placed grade (0-200 and 0-20) and the change since 2025. |
| "Which exams do I need for Enfermagem at UPorto?" | Lists the exam options, the formula (for example 50% school average, 50% exams) and the minimum grades. |
| "My admission grade is 155. Can I get into IST?" | Compares the grade with the cut-off, colours it green, yellow or red, and says how many points short or above. For a reach it adds what-if scenarios. |
| "What if I can't get in?" | Finds similar programs where the student is safe or on target, worked out with each program's own exams and weights. |
| "Show me Informática in Lisbon" | Shows the programs on a map. The map stays closed behind a "Show on map" button unless the student asks to see it. |
| "What is Geologia about?" | Summarises the degree page of ULisboa, NOVA FCT or UPorto, with the source link. For other universities it says it has no description and gives the school's website. |
| Quizzes | A 10-question career discovery quiz (sector matches in percent) and a degree quiz that ends with the top 3 degrees in a field. Both are optional and only start when the student says yes. |
| Grades file | A student can attach one or more screenshots or PDFs of their grades with the "+" in the chat box, together with the message. The app reads it, asks the student to check it, and only then calculates. |
| Saving | Logged-in students can save grades, quiz results, universities and a profile. Guests can chat but nothing is saved. |

The app answers only from its data and tools. It declines requests outside studies and careers, and it will not predict next year's cut-off.

## Data

| Data | Where | Size |
|---|---|---|
| DGES 2026 first-phase results (programs, last-placed grade, places filled, region, map position) | `data/universities_2026_1f.csv` | 1,170 programs, 171 institutions |
| The same for 2025 (used for trends) | `data/universities_2025_1f.csv` | 1,170 programs |
| Entry requirements per program (exams, weights, minimums, 2023 to 2025 cut-offs, candidates and places) | `data/dges_requirements_2026.csv` | 1,170 programs |
| Degree descriptions copied from university pages | `data/degree_info.json` | 174 pages: ULisboa 92, NOVA FCT 22, UPorto 60 |

All grades are stored on the 0-200 scale. School subject grades are 0-20. Map positions are town-level: a campus is shown at its town, not at the exact building.

## Run it locally

The app lives in `careercorner-main 3/cctesting-main/careercorner2/` (called `careercorner2/` below). You need Python 3.11 to 3.13.

```bash
git clone https://github.com/antonia43/okwhatnowfirstdraft
cd okwhatnowfirstdraft
cp .env.example .env            # then put your Gemini key in .env
uv sync                         # installs the exact versions in uv.lock (or: pip install -r requirements.txt)
cd "careercorner-main 3/cctesting-main/careercorner2"
uv run streamlit run zapp.py    # or: streamlit run zapp.py
```

Every dependency is pinned to an exact version in `pyproject.toml`/`uv.lock` and in `requirements.txt` (which Streamlit Community Cloud reads). To change one, edit `pyproject.toml`, run `uv lock`, then `uv export --no-hashes --no-dev --no-emit-project -o requirements.txt`.

`.env.example` lists every setting. The app reads them from environment variables, a `.env` file or Streamlit secrets:

| Name | Needed? | What for |
|---|---|---|
| `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) | Yes | The Gemini model that writes the answers |
| `DATABASE_URL` | No | Neon Postgres. Without it the app uses a local SQLite file in the system temp folder |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` | No | Tracing on Langfuse Cloud EU (`https://cloud.eu.langfuse.com`, the default). The secret key must have permission to delete traces, or "Delete my data" cannot remove them |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `REDIRECT_URI` | No | "Sign in with Google". Email and password login works without them |

Run the tests from the same folder:

```bash
python -m pytest -q                       # 100+ offline tests, no key needed
python scripts/run_eval.py                # the 30-question evaluation set, against the real model (needs the key)
```

## How well does it work?

These are our own checks, not a formal benchmark.

- **Evaluation set: 30 questions with answers worked out from the DGES data** (`data/eval_set.json`, scored by `scripts/run_eval.py`; it covers cut-offs, trends, exams, chances, alternatives, city search, degree info, not-covered cases and guardrails). Run by hand before the script existed: 28 of 30 correct on the first run. The two misses were a Portuguese answer to an English question and a wrongly labelled year. Both were fixed and re-asked, and both now pass.
- **Degree descriptions:** 15 randomly chosen stored pages were compared with the live university pages: 15 of 15 matched. `scripts/build_degree_info.py verify <school>` repeats this check for every stored page.
- **Reply time:** median 13.6 s over 22 test turns (Langfuse). About a third of turns took longer than 15 s, mostly questions that need two or three lookups.
- **Real students:** <!-- TODO: add the results of the student tests here -->

## Limits

- Only Portugal and only the national first-phase results (CNA). No second phase, no polytechnic-only contests, no postgraduate degrees.
- Degree descriptions exist for ULisboa, NOVA FCT and UPorto only. The sites of Minho, Aveiro and Coimbra do not allow automated access, so those schools show cut-offs and entrance requirements but no description.
- A past cut-off does not guarantee next year's. The "what-if" figures are arithmetic on the latest cut-off, not predictions.
- Replies take about 10 to 15 seconds because the model makes several calls in a row.
- The map shows town-level positions.
- The model can make mistakes. The app tells students to check important details with DGES or the university.

## Deployment

The app is deployed on Streamlit Community Cloud from the `main` branch, entry file `careercorner-main 3/cctesting-main/careercorner2/zapp.py`, with the settings above in the app's Secrets. It redeploys on every push to `main`.

Public address: https://okwhatnowtesting1.streamlit.app/

## Privacy

The app tells students at login and in the chat that they are talking to an AI system. Conversations are traced on Langfuse Cloud (EU) so we can find bad answers: the message, the answer, each model call with its token counts, each function call, and how the request ended. A grades file a student attaches is not recorded as such, but what the model read from it can appear in a trace. Logged-in students get a scrambled id in the logs. Guests get none. Guests have no data in our database. The Privacy page explains what is kept and has a "Delete my account and data" button, which removes the account, profile, grades, quizzes, saved universities and chats, and asks Langfuse to delete the student's traces.

## Project layout

```
.env.example, pyproject.toml, uv.lock, requirements.txt, docs/ (ARCHITECTURE.md, TOOLS.md)
careercorner-main 3/cctesting-main/careercorner2/
  zapp.py            interface: login, guest mode, menu (Chat, Saved, Privacy)
  pages/             interface: chat.py (chat and map), saved.py, privacy.py
  services/          application logic: chat_engine.py (the model loop), chat_functions.py (the tool registry),
                     *_functions.py (the 22 tools), authentication.py
                     AI access: gemini_client.py (transcripts and quizzes) and GeminiAdapter in chat_engine.py
                     tracing.py
  config/            models.py (model names, temperatures), prompts.py (every prompt), schemas.py (structured answers)
  utils/             DGES data and grade maths, database layer, degree_info.py, privacy.py
  data/              the CSV and JSON files above, and eval_set.json
  scripts/           build_dges_universities.py, build_degree_info.py, run_eval.py
  tests/             pytest tests
```

See `docs/ARCHITECTURE.md` for how the pieces fit together and `docs/TOOLS.md` for each tool.

## Credits

- Data: DGES first-phase placement results and entrance requirements (dges.gov.pt); degree descriptions from the public pages of Universidade de Lisboa, NOVA FCT and Universidade do Porto, kept with their source links.
- Libraries and services: Streamlit, Google Gemini through the `google-genai` SDK, Langfuse, Folium, Neon Postgres, and the others pinned in `pyproject.toml`.
- Earlier version: the app grew from our own first draft, "Career Corner".
- <!-- TODO: list any code taken from other projects (name, link, what we used). The guidelines require this. -->
