# Architecture

Okay, now what? is a Streamlit app. One chat screen talks to a Gemini model. The model does not know any Portuguese admission facts itself: it calls 22 Python functions, and those functions read the official DGES data. The answer is built from what the functions return.

## The idea in one picture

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

## Layers

| Layer | Files | Its one job |
|---|---|---|
| Interface | `zapp.py`, `pages/` | Draw the screen and pass the student's message on. It builds no prompt and makes no decision about the answer |
| Application logic | `services/chat_engine.py`, `services/chat_functions.py`, `services/*_functions.py` | Run the conversation loop, decide which function runs, enforce the rules (guests, user id), build prompts from `config/` |
| AI access | `GeminiAdapter` in `services/chat_engine.py` (the agent, with function calling), `services/gemini_client.py` (transcripts, quizzes, the web search for study resources, structured output, and `with_retry`, which both use) | Talk to Gemini: send, retry, return text and token counts |
| Tools | `services/*_functions.py` over `utils/` | Read and change the data: DGES tables, grades, the database |
| Configuration | `config/models.py`, `config/prompts.py`, `config/schemas.py` | Model names and temperatures, every prompt text, every answer shape. Changing a model means editing one line in `config/models.py` (`CHAT_MODEL`, `GRADES_MODEL` or `SEARCH_MODEL`) |

`services/chat_engine.py` never imports Streamlit, so the loop is tested with a fake model.

## One student message, step by step

1. `pages/chat.py` receives the message (and an optional PNG, JPG or PDF of grades) and calls `chat_engine.run_turn`.
2. `run_turn` builds the conversation: the earlier turns, the system prompt, and one extra line saying whether the student is a guest or signed in. For a signed-in student it also adds their saved profile, so the model does not need to ask for it.
3. The model replies either with text or with one or more function calls. This repeats for at most 6 rounds (`MAX_ROUNDS` in `config/models.py`). Temperature is 0.4. If the model returns a temporary server error (500 or 503), the call is tried once more after a short wait. If it still fails, up to two other Gemini Flash models are tried, and the trace shows the model that really answered. One shortcut: when a round is a single successful function call whose result has a `direct_reply` (the next question of a quiz), that text is shown as it is and the model is not called again, which saves one model call (about 9 seconds in the traces) per quiz question. Because the question is shown without the model rewording it, the quiz functions take a `language` argument and write the question in the student's language.
4. Every function call goes through `chat_functions.call_function`, which:
   - always sets `user_id` itself. A `user_id` coming from the model is thrown away;
   - refuses functions that save anything when the user is a guest (their id starts with `guest-`);
   - checks the required arguments and drops any argument the function does not declare;
   - catches every exception and returns `{"ok": false, "error": ...}`, so the model can explain the problem in plain words.
5. When the model answers without a function call, `run_turn` returns the text and the list of events (which functions ran and what they returned).
6. `pages/chat.py` shows the answer, adds the sources line (only for functions that succeeded), follow-up buttons, and the map when a result carries program positions. Then it stores the turn in the database.

`chat_engine.py` never imports Streamlit, so the whole loop is tested with a fake model.

## Why it is built this way

- **Facts come from functions, not from the model.** The system prompt forbids inventing grades, universities or deadlines, and forbids describing a degree from memory. A degree description must come from `search_degree_info`, and if a school is not covered the model must say so and give the school's website.
- **The model never chooses who the user is.** The id is injected by the dispatcher.
- **Saving needs a signed-in student and the student's agreement.** The dispatcher enforces the first rule even if the model forgets it.
- **The chat engine is separate from the screen.** That makes it testable and lets the same functions serve a future second front end.

## The 22 functions

| Group | Function | Saves? | What it does |
|---|---|---|---|
| Grades | `calculate_admission_grade` | | Admission average (CIF, 0-200) from school and exam grades |
| | `save_grades` | yes | Stores grades in the student's account |
| | `get_saved_grades` | | Reads them back |
| | `read_uploaded_grades` | | Reads grades from an uploaded screenshot or PDF, for the student to check |
| | `check_chances_for_degree` | | Range of last-placed grades for a degree and where the student's grade falls |
| | `compare_saved_universities` | | Safe, target or reach for each saved university |
| Universities | `search_universities` | | Finds programs by degree, region, institution and sends map pins |
| | `save_university` / `remove_saved_university` | yes | Edit the saved list |
| | `get_saved_universities` | | The saved list with a chance colour |
| Requirements | `check_program_requirements` | | For one program: exams, weights, minimums, trend, competition, and the grade worked out with that program's own weights, plus what-if scenarios |
| | `find_safer_alternatives` | | Similar programs where the student is safe or on target |
| Profile | `get_student_profile` / `update_student_profile` | update: yes | School year, track, interests, preferred regions |
| Quizzes | `sector_quiz` / `save_sector_result` | save: yes | 10-question career discovery quiz |
| | `degree_quiz` / `save_degree_results` | save: yes | Asks 3 to 12 adaptive questions about a named field (can end early after 3; no theme is asked twice) and ends with the top 3 degrees, each with the universities that teach it and their last admitted grades from the DGES table |
| Degree text | `search_degree_info` | | Keyword (BM25) search over the stored university pages |
| Resources | `get_exam_papers`, `get_scholarships`, `find_study_resources` | | Links to IAVE exam papers, scholarships, free study resources |

Each function is registered with the `@chat_function` decorator: a name, a description and typed parameters. The registry produces the declarations that Gemini needs. Adding a tool means writing one function with the decorator in a `services/*_functions.py` file and listing that file in `load_all()`.

## Chances: the rule

All comparisons are on the 0-200 scale (`utils/grades.py`). The reference is the 2026 first-phase last-placed grade. A grade more than 10 points above it is **safe** (green). A grade within 10 points either side is a **target** (yellow). More than 10 points below is a **reach** (red). Each program also carries its 2025 value and a trend (a rising cut-off means it is harder to get in). For a reach, the app reports how many points short the student is and which exam average would get there.

## Data

| File | Built how | Used by |
|---|---|---|
| `universities_2026_1f.csv`, `universities_2025_1f.csv` | DGES first-phase results (`scripts/build_dges_universities.py` builds the 2025 table from the DGES results file; the 2026 table is made by `_build_2026` in `utils/dges.py` and kept as a CSV) | `utils/dges.py`, university and requirement functions |
| `dges_requirements_2026.csv` | Collected once from the DGES course pages for the 2026 applications | `utils/dges_requirements.py` |
| `degree_info.json` | University pages, see below | `utils/degree_info.py` |

The program table has one row per program: `course_code`, `institution_name`, `course_name`, `degree_type`, `placed`, `last_grade`, `last_grade_2025`, `region`, `type`, `lat`, `lon`. A program is identified by `course_code` plus `institution_name`. Every row has a map position, and the position is town-level.

### Degree descriptions

`degree_info.json` holds: `records` (title, school, campus, source link, text), `index` (from `course_code|institution_name` to a record), `covered` (the universities that have text), and the website of every institution in the DGES table. Only covered universities have text. For the others `search_degree_info` returns "not covered" and the school's website.

`scripts/build_degree_info.py` collects the pages and can check them again:

```bash
python scripts/build_degree_info.py verify uporto      # also: nova-fct, ulisboa
python scripts/build_degree_info.py refresh uporto     # re-scrape and rewrite that school's records
```

`verify` compares the stored title, school and text with the live page. At the time of writing all 174 stored pages match (ULisboa 92, NOVA FCT 22, UPorto 60). UPorto and NOVA FCT courses are discovered from the school's own course list. The ULisboa script starts from the course URLs already stored, because the ULisboa portal has no list a script can read. Minho, Aveiro and Coimbra are not included: their sites refuse automated requests. The collector reads only public pages.

## Structured output

When our code acts on a model answer, the model must answer in a JSON schema (`response_schema`, shapes in `config/schemas.py`), so we never parse free text:

| Where | Schema | Used for |
|---|---|---|
| `services/grade_tools.py` | `PORTUGUESE_GRADES`, `INTERNATIONAL_GRADES` | Grades read from a transcript image or PDF |
| `services/quiz_functions.py` | `SECTOR_REPORT` | The Career Discovery result: sectors with percentages. The report text is rendered from these fields by our code |
| `services/quiz_functions.py` | `DEGREE_CANDIDATES`, `DEGREE_QUESTION`, `DEGREE_ELIMINATE`, `DEGREE_FINAL` | Which degrees belong to a field, the next question, which degrees an answer rules out, the final three |

Text the student reads (the chat answers, the adaptive quiz questions) stays text.

## Database

`utils/db.py` opens Neon Postgres when `DATABASE_URL` is set and a SQLite file in the system temp folder otherwise. The rest of the code writes SQL with `?` placeholders and the layer translates.

| Table | Holds |
|---|---|
| `users` | Account: username (the lowercase email), display name, email, password hash (werkzeug) |
| `conversations`, `messages` | Chat history for signed-in students |
| `saved_universities` | Saved programs |
| `user_quizzes` | Saved quiz results |
| `student_profile` | The profile the model reads at the start of each turn. Saved grades live here too (`grades_data`) |
| `user_cvs`, `professional_reports` | Left over from the earlier professional version; not used by the chat |

A read that fails raises `DatabaseReadError` and is never turned into an empty result: the student is told to try again, and nothing is saved on top of data that could not be read. Search still works without the saved grades.

Every table except `users` has a `user_id` column. The id of a signed-in student is the lowercase email. Guests get a random `guest-xxxxxxxx` id, are never written to the database and cannot save.

## Login

`zapp.py` shows a login window first: email and password (`services/authentication.py`), Sign in with Google (OAuth, `zapp.py`), or "Continue as guest". Passwords need at least 8 characters and are stored as werkzeug hashes. An account made with Google has no password, so the email form can never open it. After login the sidebar has three pages: Chat, Saved, and Privacy.

## Privacy and tracing

- `services/tracing.py` sends one Langfuse trace per student message ("chat_turn"), with one generation per model call (model, input, output, token counts, errors) and one span per function call. Failed function calls are marked as errors with their message, and the trace ends with a status: `answered`, `round_limit` (the model kept calling functions) or `error` (a model call failed, and the exception is recorded). The trace carries the conversation id (`session_id`), the prompt version, the functions that ran and the ones that failed. Tracing is optional: with no keys, or on any error, it does nothing and never changes an answer.
- **What is recorded:** the student's message, the model's answer and function inputs and outputs are recorded in full, because that is how we find bad answers. A grades file is not stored in the trace, only what the model read from it. Students are told this at login, in the chat and on the Privacy page.
- **How long:** we use Langfuse Cloud (EU, `https://cloud.langfuse.com`) on the free plan, which shows the last 30 days of traces and does not delete them by itself. We delete a student's traces when the student presses "Delete my account and data". We have not set an automatic retention time.
- Traces of signed-in students carry a scrambled id (`u_` plus the first 24 characters of a SHA-256 of the email). Guest traces carry no id.
- `utils/privacy.py` holds the notice texts and `delete_account_data`, which deletes the student's rows from every table with a `user_id`, deletes the user row, and then asks Langfuse to delete the student's traces (it finds them by the scrambled id). The Langfuse API key must have the `traces:delete` permission.
- Langfuse's free plan shows the last 30 days and does not delete automatically or let us set a retention time. The Privacy page says so.
- Gemini reads each message and any attached grades file. The logging notice tells students that attached files may be logged.

## Deployment

The app runs on Streamlit Community Cloud from the `main` branch and redeploys about a minute after each commit. Secrets are set in the Streamlit app settings. The database is a Neon Postgres project, and tracing is a Langfuse cloud project.

## Evaluation

`data/eval_set.json` holds 30 questions with answers worked out from the DGES data and the checks that decide a pass (numbers that must appear, words that must not, functions that must or must not run). `python scripts/run_eval.py` runs them against the real model and prints a pass or fail for each. It is meant to be run again after every change to a prompt or model. A first hand-run of these questions scored 28 of 30; the two misses were fixed in the system prompt.

## Tests

Offline pytest tests in `tests/` (186), run from the `careercorner2` folder. They cover the grade maths, every function group, the chat engine with a fake model, the dispatcher's guest and argument rules, the tracing and the delete-my-data flow, the data files (map coverage, campus positions, UPorto links), and the degree-page collectors on saved pages, the account rules, the retries, and what happens when the database fails. Nothing in the tests calls Gemini or a university site.

## Known limits and loose ends

- Reply time is dominated by sequential model calls: median 13.6 s on our test turns. Running independent function calls in parallel would be the next speed-up.
- Map positions are per town, not per building.
- The script that made the requirements table is not in the repository. The 2026 results table can be rebuilt by `utils/dges.py` when the file is missing.
- Email addresses typed at registration are not verified; Google sign-in verifies them.
