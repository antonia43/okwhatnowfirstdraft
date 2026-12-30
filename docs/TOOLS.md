# Tools

The chat agent ("Okay, now what?") can call 22 functions. They are registered in `services/chat_functions.py` with the `@chat_function` decorator and live in these files:

| File | Functions |
|---|---|
| `services/grade_functions.py` | `calculate_admission_grade`, `save_grades`, `get_saved_grades`, `check_chances_for_degree`, `compare_saved_universities`, `read_uploaded_grades` |
| `services/university_functions.py` | `search_universities`, `save_university`, `get_saved_universities`, `remove_saved_university` |
| `services/requirement_functions.py` | `check_program_requirements`, `find_safer_alternatives` |
| `services/profile_functions.py` | `get_student_profile`, `update_student_profile` |
| `services/quiz_functions.py` | `sector_quiz`, `save_sector_result`, `degree_quiz`, `save_degree_results` |
| `services/degree_info_functions.py` | `search_degree_info` |
| `services/resource_functions.py` | `get_exam_papers`, `get_scholarships`, `find_study_resources` |

## How every call works

The agent never runs a function directly. `call_function(name, arguments, user_id, session)` does the following, in this order:

1. Unknown function name: returns `{"ok": false, "error": "Unknown function ..."}`.
2. A function marked **saves** is called by a guest (no id, or an id starting with `guest-`): returns `{"ok": false, "error": "Guests can't save anything. ..."}`. Nothing runs.
3. Removes any `user_id` argument from the model, because the signed-in student's id is always supplied by the code.
4. A required argument is missing: returns `{"ok": false, "error": "Missing required argument(s): ..."}`.
5. Drops arguments the function does not declare.
6. Runs the function. Success returns `{"ok": true, "result": {...}}`. Any exception returns `{"ok": false, "error": "<ExceptionType>: <message>"}`, so a failing tool never crashes the conversation. The model reads the error and explains it to the student.

Two kinds of failure appear below:
- **Error result.** The function returns a normal result that contains an `error` field (for example "No grades known yet"). The call counts as `ok: true`, and the message tells the model what to ask the student next.
- **Exception.** The function raises, and the dispatcher returns `ok: false`.

**Saves** means the function writes to the student's account, so guests cannot use it. **Session** means the function keeps progress in the chat's scratch space (`session`), which lasts for one conversation.

**Scales.** School grades are 0-20. Exam grades and admission grades are 0-200. A "chance" is **safe**, **target** or **reach** relative to the 2026 first-phase last-placed grade, with a margin of 10 points on the 0-200 scale.

**Overwriting and deleting.** `save_grades` adds to or corrects what is saved, and its description tells the model to call it only after the student has confirmed the grades. `remove_saved_university` deletes one saved program without a confirmation step, because the student can save it again. `update_student_profile` with an empty string clears a field.

**Retries.** Every model call is tried once more, after a short wait, on a temporary 500 or 503 error (`with_retry` in `services/gemini_client.py`). That covers the chat, the quizzes, reading a grades file and the web search of `find_study_resources`. All of these are safe to repeat because they change nothing. Tools that read local files or the database are not retried: a failed call is returned to the model as `ok: false`, and the model tells the student.

**Database problems.** When saved data cannot be read, the tool fails with `Could not read the saved ... just now` instead of answering that nothing is saved. `search_universities` still answers, without the student's grade.

**Deleting.** The only deletion a tool can do is `remove_saved_university`, which the student can undo by saving it again. Deleting the whole account is not a tool: it is the Privacy page, which asks the student to type DELETE first.

---

## Grades

### `calculate_admission_grade`
Works out the admission average (CIF) from grades. Uses the saved grades plus any given here. Saves nothing.

| Parameter | Type | Notes |
|---|---|---|
| `entries` | array | Optional. List of grades, each with `name`, `grade` and `period` (`10th`, `11th`, `12th` or `exam`): school subjects 0-20, national exams 0-200. An entry with `year_average: true` is the overall average of that school year, for a student who does not give grades by subject |
| `current_year` | string | `10th Grade`, `11th Grade`, `12th Grade (In Progress)` or `12th Grade (Completed)` |
| `weights` | string | `standard` (65/35, default), `equal` (50/50), `exam_heavy` (40/60), `secondary_heavy` (70/30) |

Returns: the average on both scales, with the per-year and exam parts that went into it (`_cif_summary`).
Failures: error result `No grades yet. Ask the student for their grades or a screenshot of them.`

### `save_grades` (saves)
Saves the grades to the student's account (adds or corrects) and returns the admission average.

| Parameter | Type | Notes |
|---|---|---|
| `entries` | array, **required** | Same format as above |
| `current_year` | string | As above |
| `track` | string | For example `Ciências e Tecnologias` |

Returns: `{saved: true, grades_data, ...average summary}`.
Failures: guest, error `Guests can't save anything`; exception `RuntimeError: Could not save the grades` when the database write fails.

### `get_saved_grades`
No parameters. Returns `{has_grades: false}`, or `{has_grades: true, grades_data, ...average summary}`.

### `read_uploaded_grades` (session)
Reads grades from a screenshot or PDF the student attached in this chat (with the "+" in the chat box; several files can be attached to one message): a Portuguese school transcript, or a national exam results list (a "pauta"). It only reads: nothing is calculated or saved. The agent shows the result to the student for checking, and then calls `calculate_admission_grade` or `save_grades`. Uses the Gemini model in `services/grade_tools.py`.

| Parameter | Type | Notes |
|---|---|---|
| `student_name` | string | The student's name as they gave it. Needed when the file lists many students (a class list). Only the row of that student is read |
| `row_number` | integer | For a list without names: the student's line, counted from the first line of grades (every line counts, also "MT", "TR", "AM") |
| `school_year` | string | `10th`, `11th` or `12th`: the year the grades on the list belong to |
| `file_number` | integer | Which attached file to read, from 1. Only needed when several files were attached: the agent calls the function once for each (`file_number` is returned then) |

A list of many students: the model is told to read only the row whose name contains the first and the last name given, and to return the name on that row (`matched_name`). The code checks it (`names_match` in `services/grade_tools.py`) and refuses another student's row. The row used is returned as `row_read`, so the student can see it. In an exam list the "Pontos" column (0-200) is used.

On a list without names the CF column (final grade) is read, and `row_read` is "line N". The student must check the grades shown, because counting lines on a photo can go wrong.

Returns: `{entries, count, skipped, row_read?, current_year?, track?}`. `current_year` and `track` are returned only when the document shows them; they are never guessed.
Failures (error results): no file uploaded; a `file_number` that does not exist; a non-Portuguese transcript; the file lists many students and no name was given; the name is not on the list, or more than one row could match; no grades could be read.

### `check_chances_for_degree`
For a degree name, shows the range of last-placed grades in Portugal and where the student's grade sits. Works without a grade (range only).

| Parameter | Type | Notes |
|---|---|---|
| `degree_name` | string, **required** | For example `Engenharia Informática` |
| `grade_200` | number | Uses the saved admission average when omitted |

Returns: the range of 2026 last-placed grades, and the chance colour when a grade is known.
Failures: unknown degree name returns a result with no matching programs. Exceptions are reported by the dispatcher.

### `compare_saved_universities`
Compares the student's saved programs with their grade (safe, target or reach for each).

| Parameter | Type | Notes |
|---|---|---|
| `grade_200` | number | Uses the saved admission average when omitted |

Returns: one entry per saved program with its last-placed grade and chance. With saved exam grades the chance uses each program's own exams and weights, as in the chat and on the map.
Failures: error result `No grade known yet. Ask for the student's grades first.`

---

## Universities

### `search_universities`
Finds programs for a degree. Each result carries the last-placed grade (and last year's) and, when the student's grade is known, a colour. It also sends map pins to the screen when `show_map` is true.

| Parameter | Type | Notes |
|---|---|---|
| `degree_name` | string, **required** | For example `Engenharia Informática` |
| `grade_200` | number | Uses the saved admission average when omitted |
| `region` | string | City or region, such as Lisbon. Always set when the student names a place |
| `institution` | string | One school, written as university and faculty |
| `show_map` | boolean | `true` only when the student asks to see, browse, compare or map |
| `limit` | integer | Default 30, maximum 60 |

Returns: the matching programs (`course_code`, `institution_name`, `program_name`, grades, chance, position) and a `map_open` flag.
Failures: no match returns a `message` (`No programs found for ...`) and the list of regions in the data.

### `save_university` (saves)

| Parameter | Type | Notes |
|---|---|---|
| `course_code` | string, **required** | As returned by `search_universities` |
| `institution_name` | string, **required** | As returned by `search_universities` |

Returns: `{saved: true, program_name, institution_name}`, or `{saved: false, already_saved: true, ...}` when it is already in the list.
Failures: guest; exception `RuntimeError: Could not save the university` when the database write fails; error result `That program was not found. Search again and use the exact course_code and institution_name.`

### `get_saved_universities`
No parameters. Returns `{count, grade_used_200, universities: [...]}` with a chance when a grade is known, worked out with each program's own exams and weights when the exam grades allow it.

### `remove_saved_university` (saves)

| Parameter | Type | Notes |
|---|---|---|
| `institution_name` | string, **required** | |
| `program_name` | string, **required** | |

Returns: `{removed: true|false}`. `false` means nothing matched.
Failures: guest.

---

## Entry requirements

### `check_program_requirements`
For one program: the required entrance exams, the minimum grades, how school grades and exams are weighted for that program, the student's admission grade for that program and the chance (safe, target or reach). It also gives the points short or above the last cut-off, the exam average needed to reach it, last year's change, competition (candidates and places) and ready-made what-if scenarios. Saves nothing.

| Parameter | Type | Notes |
|---|---|---|
| `course_code` | string, **required** | As returned by `search_universities` |
| `institution_name` | string, **required** | As returned by `search_universities` |
| `entries` | array | Grades given in the chat, added to the saved ones |
| `exam_boost_200` | number | What-if: add points (0-200 scale) to every exam grade |
| `school_boost_20` | number | What-if: add points (0-20 scale) to the school average |

Failures: error result when the program is not found; a `message` when the requirements are not available for the program, when no grades are known (requirements only), or when no accepted exam grade is known.

### `find_safer_alternatives`
When a program is a reach, finds similar programs (same DGES field or a similar name, same degree level) where the student is safe or on target, using each program's own exams and weights. Results are shown on the map. Saves nothing.

| Parameter | Type | Notes |
|---|---|---|
| `course_code` | string, **required** | The program the student missed |
| `institution_name` | string, **required** | |
| `region` | string | Optional city or region to stay in, in Portuguese or English (`Lisboa` or `Lisbon`) |
| `entries` | array | Grades given in the chat |
| `limit` | integer | Default 6, maximum 12 |

Failures: error results for program not found and for no grades known; a `message` when no safe or target alternatives exist.

---

## Profile

### `get_student_profile`
No parameters. Returns what is known: whether grades are saved and the average, the latest quiz results, saved universities, and the details the student shared (school year, track, interests, preferred regions, notes). For a guest it returns `{signed_in: false, note: ...}`. The profile is also placed in the prompt at the start of each turn, so the agent rarely needs this call.

### `update_student_profile` (saves)

| Parameter | Type | Notes |
|---|---|---|
| `school_year` | string | `10th`, `11th`, `12th`, `finished school` |
| `track` | string | School track or course |
| `interests` | string | Subjects, hobbies, topics |
| `preferred_regions` | string | Where in Portugal they want to study |
| `notes` | string | Anything else worth remembering |

At least one field is needed. An empty string clears the field.
Returns: `{saved: true, about: {...}}`.
Failures: guest; exceptions `ValueError: No profile details were given` and `RuntimeError: Could not save the profile`.

---

## Quizzes

### `sector_quiz` (session)
The Career Discovery quiz: 10 abstract, imaginative questions (an image, a place, an object, a metaphor; never an either/or choice or a question about habits) that do not mention school or careers, ending with the best-fit career sectors in percent and hidden strengths. Call with no arguments to start, then once per answer.

| Parameter | Type | Notes |
|---|---|---|
| `answer` | string | The student's answer to the current question |
| `finish_now` | boolean | End early (needs at least 3 answers) |
| `restart` | boolean | Throw away progress and start again |
| `language` | string | `English` or `Portuguese`: the language the student writes in. The model passes it, and the questions are written in it |

Returns: the next question with its number (`total_questions` is 10), or the final result when done. The questions are written by the model; if that fails, a fixed list of fallback questions is used. The final result is requested as structured output (`SECTOR_REPORT` in `config/schemas.py`) and the report is rendered from it.

A question that follows an answer also carries `direct_reply` (the same text). When a round has only this one successful function call and the result has `direct_reply`, the engine shows that text to the student as it is and does not make another model call to repeat it. The first question (the model introduces the quiz) and the final result (the model presents it) have no `direct_reply`. The fixed fallback questions are English only, so for a Portuguese student they carry no `direct_reply` and the model translates them.

### `save_sector_result` (saves, session)
No parameters. Saves the finished quiz result. Returns `{saved: true, primary_sector}`.
Failures: guest; error result `There is no finished sector quiz to save`; exception `RuntimeError: Could not save the quiz result`.

### `degree_quiz` (session)

| Parameter | Type | Notes |
|---|---|---|
| `field` | string | Field to explore (for example `computer science`). Needed to start |
| `answer` | string | The answer to the current question. Send only this once the quiz has started |
| `restart` | boolean | Start again |
| `finish_now` | boolean | End early and get the results (needs at least 3 answers). It can be sent with the last answer or alone |
| `language` | string | `English` or `Portuguese`: the language the student writes in. The questions are written in it (degree names stay in Portuguese) |

Asks 3 to 12 questions. Each answer rules out some of the degrees offered in Portugal for that field, and it ends with the 3 best-fitting degrees. From the third answer on, each question result has `can_finish_now: true` and the model may offer to stop.

As in `sector_quiz`, each question that follows an answer carries `direct_reply` and is shown as it is. Questions never repeat a theme: each question must be about one dimension from a fixed list (`DEGREE_DIMENSIONS` in `config/prompts.py`: theory or practice, alone or in a team, research or industry, and so on), and each dimension is used once (the sub-area one twice, because narrowing a field takes a couple of questions). The dimensions are chosen so that they do not overlap, and the prompt lists the themes already covered. The model names the dimension it chose with each question. A draft that uses a used-up dimension, or rewords an earlier question, is thrown away and the model is asked again (3 tries in all). If nothing acceptable comes back, the quiz ends and gives results from the degrees left, instead of asking a repeat.

The final result lists, for each of the 3 degrees, `offered_at`: up to 8 universities that teach it, best last admitted grade first (`cutoff_2026`, `cutoff_2025` when known), read from the DGES table in `data/universities_2026_1f.csv` (not written by the model). Variants of a degree at one university (for example the English-taught one) are merged, keeping the best grade of each year.
Failures (error results): no field given; too few degrees match the field.

### `save_degree_results` (saves, session)
No parameters. Saves the top 3 degrees of the finished quiz. Returns `{saved: true, degrees}`.
Failures: guest; error result `There is no finished degree quiz to save`; exception `RuntimeError: Could not save the quiz result`.

---

## Degree descriptions

### `search_degree_info`
What a degree is about (objectives, what is studied, career outlook), taken from the university's own page, with the source link. Covers ULisboa, NOVA FCT and UPorto (174 stored pages in `data/degree_info.json`).

| Parameter | Type | Notes |
|---|---|---|
| `question` | string, **required** | What the student wants to know, written in Portuguese because the pages are in Portuguese |
| `course_code` | string | For one program, with `institution_name` |
| `institution_name` | string | As returned by `search_universities` |

With a program: returns `{covered: true, passages, coverage}` for that program's page. Without one, the search runs across all covered degrees (BM25 ranking in `utils/degree_info.py`).
For a school that is not covered: `{covered: false, institution_name, institution_website, message}`. The message tells the model not to describe the degree from its own knowledge, and to give the link.
Other results: `{covered: true, passages: [], message: "Nothing matched in the covered degrees."}`.

---

## Resources

### `get_exam_papers`
No parameters. Returns `{links, tip}`: links to the official IAVE national exam papers, current year and the archive.

### `get_scholarships`
No parameters. Returns `{scholarships}`: links to DGES, FCT and Erasmus+ aid.

### `find_study_resources`

| Parameter | Type | Notes |
|---|---|---|
| `subject` | string, **required** | For example `Python`, `Biology` |

Searches the web for free courses, videos, practice sites and guides, and returns `{answer, sources}` with direct links. The prompt is `study_resources_prompt` in `config/prompts.py`, and the search is Gemini with Google Search (`search_web` in `services/gemini_client.py`).
Failures (exceptions): an empty subject, an empty answer, or a failed search.

---

## Adding a tool

1. Write a function `handler(user_id, **arguments)` that returns something JSON-friendly.
2. Register it with `@chat_function(name, description, parameters, saves=..., uses_session=...)` in the matching `services/*_functions.py` file. The description is what the model reads, so say when to call it and when not to.
3. If it is a new file, import it in `load_all()` in `services/chat_functions.py`.
4. Add a test in `tests/` and a section in this file.
