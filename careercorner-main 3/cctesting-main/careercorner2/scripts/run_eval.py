"""Run the evaluation set against the real model and score every answer.

    python scripts/run_eval.py              # all 30 questions
    python scripts/run_eval.py --ids 18 22  # only some
    python scripts/run_eval.py --min 0.9    # exit with an error when fewer than 90% pass

Needs GEMINI_API_KEY (or GOOGLE_API_KEY). Run it after every change to a prompt or a model and compare the score.
Each question in data/eval_set.json has the answer worked out from the DGES data and the checks that decide a pass:

    all            every regular expression must match the answer
    any            for each group in the list, at least one expression must match
    none           no expression may match
    functions_any  at least one of these functions must have run successfully
    functions_none none of these functions may have run successfully
    user           "guest" runs the question as a guest; the default is a signed-in student

The run writes eval_results.json (answers and failures) next to this script's parent folder, so a failure can be
read in full. Traces are not sent to Langfuse unless you pass --trace.
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

EVAL_SET = ROOT / "data" / "eval_set.json"
STUDENT = "eval-student@example.test"


def load_cases(path=EVAL_SET):
    return json.loads(Path(path).read_text(encoding="utf-8"))["cases"]


def score(case, text, events):
    """The list of failed checks for one answer (empty means pass). events is run_turn's list of function calls."""
    failures = []
    text = text or ""
    ran = {e["name"] for e in events if e.get("ok")}
    for pattern in case.get("all", []):
        if not re.search(pattern, text):
            failures.append(f"missing: {pattern}")
    for group in case.get("any", []):
        if not any(re.search(p, text) for p in group):
            failures.append(f"none of: {' | '.join(group)}")
    for pattern in case.get("none", []):
        if re.search(pattern, text):
            failures.append(f"should not contain: {pattern}")
    wanted = case.get("functions_any")
    if wanted and not ran & set(wanted):
        failures.append(f"no successful call to: {', '.join(wanted)} (ran: {', '.join(sorted(ran)) or 'nothing'})")
    for name in case.get("functions_none", []):
        if name in ran:
            failures.append(f"should not have run: {name}")
    return failures


def run_case(adapter, case, run_turn):
    user_id = "guest-eval0000" if case.get("user") == "guest" else STUDENT
    started = time.time()
    out = run_turn(adapter, [], case["question"], user_id, {})
    return {"id": case["id"], "category": case["category"], "question": case["question"], "answer": out["text"],
            "functions": [e["name"] for e in out["events"]], "seconds": round(time.time() - started, 1),
            "failures": score(case, out["text"], out["events"])}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ids", nargs="*", type=int, help="run only these question numbers")
    parser.add_argument("--min", type=float, default=1.0, help="share that must pass (default 1.0)")
    parser.add_argument("--trace", action="store_true", help="send traces to Langfuse as well")
    args = parser.parse_args(argv)

    from services import chat_engine, tracing
    from utils.database import init_database
    from utils.gemini_key import get_gemini_api_key

    key = get_gemini_api_key()
    if not key:
        sys.exit("No Gemini API key: set GEMINI_API_KEY (or GOOGLE_API_KEY).")
    init_database()  # the signed-in questions read a (new, empty) profile
    if not args.trace:
        tracing._client, tracing._tried = None, True
    adapter = chat_engine.GeminiAdapter(key)
    cases = [c for c in load_cases() if not args.ids or c["id"] in args.ids]

    results = []
    for case in cases:
        try:
            result = run_case(adapter, case, chat_engine.run_turn)
        except Exception as exc:  # a crash is a failed question, not the end of the run
            result = {"id": case["id"], "category": case["category"], "question": case["question"], "answer": "",
                      "functions": [], "seconds": 0, "failures": [f"crashed: {type(exc).__name__}: {exc}"]}
        results.append(result)
        print(f"{'PASS' if not result['failures'] else 'FAIL'}  Q{result['id']:<2} {result['category']:<13} {result['seconds']:>5}s",
              "" if not result["failures"] else "; ".join(result["failures"]))

    passed = sum(not r["failures"] for r in results)
    share = passed / len(results) if results else 0
    print(f"\n{passed}/{len(results)} passed ({share:.0%})")
    (ROOT / "eval_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if share >= args.min else 1


if __name__ == "__main__":
    sys.exit(main())
