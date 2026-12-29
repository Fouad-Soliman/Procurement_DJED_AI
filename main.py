"""Run everything: the rule engine, then the AI steps, from recordings.

python main.py                                 replay offline and write outputs/
python main.py --record                        call a model for any answer not yet recorded
python main.py challenge PR-015 "question"     ask about a decision (needs a model for a new question)
"""
import argparse
import json
import sys

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

import engine
import evaluate
import review
from ai import policy_graph, prompts, request_graph, schemas
from ai.llm import LLM, BadOutput, MissingRecording, ModelUnavailable

EXPLAINED = ("PR-006", "PR-011", "PR-015", "PR-016", "PR-017", "PR-018", "PR-025", "PR-026")
CHALLENGES = (
    ("PR-015", "Why can't this go ahead with only the Line Manager's approval? The memo says so."),
    ("PR-016", "The Alexandria exception covers urgent spare parts. Why is the Depot Manager not simply the answer?"),
    ("PR-006", "Which supplier was chosen, and was it the cheapest?"),
)
BATCH = 9  # requests per question in the comparison without the engine


def read_json(name):
    return json.loads((engine.DATA / name).read_text(encoding="utf-8"))


def import_policies(llm):
    """Draft rules for every inbox policy. Approve only drafts equal to the handwritten reference."""
    reference = read_json("rules.json") + read_json("edits/r3-rules.json")["rules"]
    demo = read_json("approvals.json")["policies"]
    graph = policy_graph.build(llm, checkpointer=InMemorySaver())
    results = []
    for path in sorted((engine.DATA / "inbox/policies").glob("*.json")):
        doc_id = path.stem
        document, text = policy_graph.load_pair(path.parent, doc_id)
        config = {"configurable": {"thread_id": doc_id}}
        state = graph.invoke({"document": document, "text": text}, config)
        differences = None
        if state["__interrupt__"][0].value["kind"] == "review_draft":
            differences = policy_graph.checks.rule_differences(state["rules"], [r for r in reference if r["doc_id"] == doc_id])
            if not differences and not state["problems"]:
                state = graph.invoke(Command(resume={"decision": "approve", "by": demo["approved_by"]}), config)
        keep = ("rules", "skipped", "problems", "first_problems", "tries", "calls", "mismatches", "approval")
        results.append({"doc_id": doc_id, "status": state.get("status", "waiting for a person"),
                        "differences_from_reference": differences, **{k: state.get(k) for k in keep}})
    return results


def review_requests(llm, data, folder, requests, explained=(), **settings):
    """Run the request graph on many pairs. Nobody is there to answer, so open facts stay open."""
    graph = request_graph.build(data, llm, checkpointer=InMemorySaver(), **settings)
    records = []
    for request in requests:
        request_id = request["request_id"]
        config = {"configurable": {"thread_id": request_id}}
        text = engine.read_text(folder / f"{request_id}.md")
        state = graph.invoke({"request": request, "text": text, "explain": request_id in explained}, config)
        if state.get("__interrupt__"):
            state = graph.invoke(Command(resume={"unanswered": True}), config)
        records.append(state["record"])
    return records


def without_engine(llm, data):
    """Ask the model for the outcomes directly, to see what the engine adds."""
    answers, calls = {}, []
    requests = [{k: v for k, v in r.items()} for r in data["requests"]]
    for start in range(0, len(requests), BATCH):
        messages = prompts.llm_only(data["texts"], requests[start:start + BATCH], data["settings"]["as_of"])
        answer, call = llm.ask("llm_only", messages, schemas.LlmOnly)
        answers.update({a.request_id: a.model_dump() for a in answer.answers})
        calls.append(call)
    return {"answers": [answers.get(r["request_id"]) for r in requests], "calls": calls}


def run_ai(llm, progress=lambda text: None):
    data = engine.load()
    progress("Drafting rules from the policies")
    policies = import_policies(llm)
    progress("Reviewing the requests")
    inbox = engine.DATA / "inbox/requests"
    records = review_requests(llm, data, inbox, data["requests"], EXPLAINED)
    by_id = {r["request_id"]: r for r in records}
    typo = [r for r in data["requests"] if r["request_id"] in ("PR-025", "PR-026")]
    materiality = {basis: review_requests(llm, data, inbox, typo, date_basis=basis) for basis in ("last_amended", "last_material_amended")}
    progress("Reading requests written as prose")
    folder = engine.DATA / "eval/requests"
    prose = review_requests(llm, data, folder, [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.json"))])
    progress("Answering challenges")
    for request_id, question in CHALLENGES:
        by_id[request_id]["challenges"].append(request_graph.challenge(llm, by_id[request_id], question))
    progress("Asking the model to decide without the engine")
    alone = without_engine(llm, data)
    results = {"ai_policies": policies, "ai_requests": records, "ai_prose_requests": prose, "ai_materiality": materiality, "ai_without_engine": alone}
    drafted = next((p for p in policies if p["doc_id"] == "POL-PROC-r3" and p["status"] == "published"), None)
    results["ai_policy_edit"] = drafted and policy_graph.impact(*policy_graph.load_pair(engine.DATA / "inbox/policies", "POL-PROC-r3"), drafted["rules"])
    return results


def ai_files(results):
    out = {f"{name}.json": json.dumps(result, indent=2, ensure_ascii=False) + "\n" for name, result in results.items()}
    out["evaluation.md"] = evaluate.report(results)
    return out


def write(files):
    review.OUT.mkdir(exist_ok=True)
    for name, text in files.items():
        (review.OUT / name).write_text(text, encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description="Review purchase requests with AI steps around a rule engine.")
    parser.add_argument("--record", action="store_true", help="call a model for answers that are not recorded yet")
    commands = parser.add_subparsers(dest="command")
    ask = commands.add_parser("challenge", help="ask a question about one decision")
    ask.add_argument("request_id")
    ask.add_argument("question")
    args = parser.parse_args()
    say = lambda text: print(text, file=sys.stderr, flush=True)
    try:
        if args.command == "challenge":
            data = engine.load()
            request = next((r for r in data["requests"] if r["request_id"] == args.request_id), None)
            if not request:
                parser.error(f"unknown request {args.request_id}")
            llm = LLM("live", log=say)
            record = review_requests(llm, data, engine.DATA / "inbox/requests", [request])[0]
            print(json.dumps(request_graph.challenge(llm, record, args.question), indent=2, ensure_ascii=False))
            return
        # The engine needs no model, so its results are written first.
        written = review.files(review.scenarios())
        write(written)
        print(written["summary.txt"])
        llm = LLM("record" if args.record else "replay", log=say)
        files = ai_files(run_ai(llm, say))
        write(files)
        print(files["evaluation.md"])
        say(f"{llm.new_calls} new model calls. Outputs are in {review.OUT.name}/")
    except (MissingRecording, ModelUnavailable, BadOutput, engine.DataError) as error:
        sys.exit(f"Stopped: {error}")


if __name__ == "__main__":
    main()
