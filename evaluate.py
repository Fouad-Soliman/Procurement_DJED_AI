"""Score the AI steps against hand-written answers and write outputs/evaluation.md."""
import json

import engine
import review


def expected(name):
    return json.loads((engine.DATA / name).read_text(encoding="utf-8"))


def table(head, rows):
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return lines + ["| " + " | ".join(str(c).replace("|", "/").replace("\n", " ") for c in row) + " |" for row in rows]


def models(results):
    found = {}

    def look(value):
        if isinstance(value, dict):
            if "recordings" in value:
                for key in value["recordings"]:
                    found[key] = f"{value['model']} ({value['backend']})"
            for v in value.values():
                look(v)
        elif isinstance(value, list):
            for v in value:
                look(v)
    look(results)
    counts = {}
    for name in found.values():
        counts[name] = counts.get(name, 0) + 1
    return counts


def score_without_engine(answers):
    """Return (correct, status-only correct, wrong rows). Correct needs the right status and route."""
    correct, status_only, wrong = 0, 0, []
    for want, got in zip(expected("expected/baseline.json"), answers):
        same_status = bool(got) and got["status"] == want["status"]
        if same_status and (want["status"] != "decided" or got["route"] == want["route"]):
            correct += 1
            continue
        status_only += same_status
        show = lambda x: "no answer" if not x else " > ".join(x["route"] or []) if x["status"] == "decided" else x["status"].replace("_", " ")
        wrong.append((want["request_id"], show(want), show(got)))
    return correct, status_only, wrong


def report(results):
    lines = ["# Evaluation of the AI steps", "", "Written by `main.py` from the recorded answers. The labels were written by hand.", ""]
    lines += ["Answers used: " + "; ".join(f"{n} from {name}" for name, n in models(results).items()) + ".", ""]

    lines += ["## Rules drafted from the policies", ""]
    rows = [(p["doc_id"], len(p["rules"] or []), p["tries"], len(p["first_problems"] or []), len(p["problems"] or []),
             "not compared" if p["differences_from_reference"] is None else len(p["differences_from_reference"]), p["status"]) for p in results["ai_policies"]]
    lines += table(("Document", "Rules", "Tries", "Problems in first draft", "Problems left", "Differences from handwritten rules", "Result"), rows)
    for p in results["ai_policies"]:
        for problem in p["first_problems"] or []:
            lines.append(f"- {p['doc_id']}, first draft: {problem}")
        for d in p["differences_from_reference"] or []:
            lines.append(f"- {p['doc_id']} clause {d['clause']}, {d['field']}: drafted {json.dumps(d['drafted'])}, handwritten {json.dumps(d['reference'])}")

    lines += ["", "## Requests written as prose", ""]
    want = expected("eval/expected.json")
    rows, right = [], 0
    for r in results["ai_prose_requests"]:
        w = want[r["request_id"]]
        got = [p["field"] for p in r["source_check"]["problems_left"]]
        ok = got == w["problems"]
        right += ok
        rows.append((r["request_id"], w["case"], ", ".join(w["problems"]) or "none", ", ".join(got) or "none", "yes" if ok else "NO", review.outcome(r)))
    lines += table(("Request", "Case", "Should ask about", "Asked about", "Correct", "Outcome"), rows)
    lines += ["", f"{right} of {len(rows)} correct."]

    lines += ["", "## Amendments", ""]
    rows = [(r["request_id"], a["date"], a["label"], a.get("reason", ""), a.get("quote", "")) for r in results["ai_requests"] for a in r["amendments"] if a["decided_by"] == "model"]
    lines += table(("Request", "Date", "Label", "Reason", "Quote"), rows)
    lines += ["", "Outcome under two choices of deciding date, using these labels:", ""]
    m = results["ai_materiality"]
    lines += table(("Request", "Any amendment moves the date", "Only a material amendment does"),
                   [(a["request_id"], review.outcome(a), review.outcome(b)) for a, b in zip(m["last_amended"], m["last_material_amended"])])

    explained = [r for r in results["ai_requests"] if r["explanation"]]
    first = sum(r["explanation"]["written_by"] == "model" and r["explanation"]["tries"] == 1 for r in explained)
    fixed = sum(r["explanation"]["written_by"] == "template" for r in explained)
    lines += ["", "## Explanations", "", f"{first} of {len(explained)} passed the checks first time, {len(explained) - first - fixed} after one retry, and {fixed} fell back to fixed wording."]
    for r in explained:
        lines += [f"- {r['request_id']}, rejected: {p}" for p in r["explanation"]["rejected_for"]]
    lines += ["", "The checks cover citations, approvers and amounts. They do not prove that every sentence is true."]

    lines += ["", "## Challenges", ""]
    lines += table(("Request", "Question", "Answer", "Clauses", "Added by code"), [(r["request_id"], c["question"], c["answer"], ", ".join(c["clauses"]), c["standing"]) for r in results["ai_requests"] for c in r["challenges"]])

    memo = next((r["memo_evidence"] for r in results["ai_requests"] if r["memo_evidence"]), None)
    if memo:
        lines += ["", "## Evidence on the memo", "", f"{len(memo['points'])} points kept, {len(memo['dropped'])} dropped because the quote was not exact.", ""]
        lines += table(("Side", "Document", "Quote", "Why"), [(p["side"], p["doc_id"], p["quote"], p["why"]) for p in memo["points"]])

    correct, status_only, wrong = score_without_engine(results["ai_without_engine"]["answers"])
    total = len(results["ai_without_engine"]["answers"])
    lines += ["", "## The model without the engine", "", f"Given all the documents and asked for outcomes directly, the model got {correct} of {total} right. "
              f"The engine matches all {total} labels. {status_only} of the wrong answers had the right status but the wrong route.", ""]
    lines += table(("Request", "Label", "Model alone"), wrong) if wrong else []
    given = {a["status"] for a in results["ai_without_engine"]["answers"] if a}
    if len(given) == 1:
        lines += ["", f"The model gave the same status, {given.pop()}, to every request, so its score says little about its judgement."]

    lines += ["", "## Policy edit with drafted rules", ""]
    edit = results["ai_policy_edit"]
    if not edit:
        lines.append("Not run: the drafted Revision 3 rules were not approved.")
    else:
        want = expected("expected/after_edit.json")
        ok = [c["request_id"] for c in edit["changed"]] == [w["request_id"] for w in want["route_or_status_changes"]] and edit["evidence_only"] == want["citation_changes_only"]
        lines += table(("Request", "Before", "After"), [(c["request_id"], c["before"], c["after"]) for c in edit["changed"]])
        lines += ["", f"Only the evidence changed: {', '.join(edit['evidence_only'])}. No change: {len(edit['same'])} requests. " + ("This matches the labels." if ok else "This does NOT match the labels.")]
    return "\n".join(lines) + "\n"
