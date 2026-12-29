"""Review one request: check the pair, label amendments, let the engine decide, explain, verify.

cross_check -> [ask_person] -> label_amendments -> decide -> [memo_evidence] -> explain -> verify -> finish
"""
import copy
import json
import re
from datetime import date
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

import engine
from ai import checks, prompts, schemas


class State(TypedDict, total=False):
    request: dict        # the .json from the upstream system
    text: str            # the .md from the upstream system
    explain: bool        # skip the explanation when False
    problems: list       # facts missing or in conflict
    source_check: dict   # how the pair was compared, and what a person answered
    answer: Any
    amendments: list
    record: dict
    memo: dict
    messages: list
    draft: dict
    draft_problems: list
    tries: int
    explanation: dict
    calls: list          # every model call used


def record_facts(record):
    """The parts of a record a model needs to explain it."""
    routes, unused = {}, {}
    for r in record["readings"]:
        condition = f"{r['date_basis']} date {r['date']}, memo {r['memo_authority']}"
        if r["amendment_view"]:
            condition += f", amendment {r['amendment_view']}"
        route = " > ".join(r["route"])
        routes.setdefault(route, []).append(condition)
        for rule, why in r["rules_rejected"].items():
            # Tie each rejection to its reading, or a model mixes up the dates.
            why = f"{rule}: {why} (when the rules of {r['date']} are used)"
            if why not in unused.setdefault(route, []):
                unused[route].append(why)
    request = record["request"]
    return {
        "request": {k: request[k] for k in ("request_id", "title", "site", "category", "urgent", "currency", "events")},
        "status": record["status"],
        "routes": [{"route": route, "applies_when": when, "clauses_not_used": unused.get(route, [])} for route, when in routes.items()],
        "a_person_must_settle": [q["text"] for q in record["needs_answer"]],
        "evidence": [{"clause": e["clause"], "text": e["quote"],
                      **({"note": "a fact added by a user, not policy text"} if "fact" in e else {})} for e in record["evidence"]],
        "notes": record["notes"],
    }


def template(record):
    """Fixed wording, used when a model's explanation fails its checks twice."""
    if record["status"] == "decided":
        summary = f"Every open reading of the policy gives the same route: {', then '.join(record['route'])}."
    elif record["status"] == "disputed":
        routes = list(dict.fromkeys(" > ".join(r["route"]) for r in record["readings"]))
        summary = f"The route is not settled. The possible routes are {' or '.join(routes)}."
    else:
        summary = "The documents and the request do not give enough information to decide."
    points = [{"text": q["text"], "clauses": []} for q in record["needs_answer"]]
    return {"summary": summary, "points": points + [{"text": "The clauses relied on.", "clauses": [e["clause"] for e in record["evidence"]]}]}


def undecided(request, problems):
    """A record for a request whose facts nobody has confirmed."""
    question = {"question": "request_facts", "text": engine.QUESTIONS["request_facts"]}
    notes = [f"{p['field']}: the data says {json.dumps(p['json'])}, the text says {json.dumps(p['md'])}." for p in problems]
    return {"request_id": request["request_id"], "title": request["title"], "status": "insufficient_information", "route": None,
            "needs_answer": [question], "evidence": [], "notes": notes, "reviewer_notes": [], "readings": [], "request": request}


def valid(field, value):
    if field == "urgent":
        return isinstance(value, bool)
    if field == "amount":
        return isinstance(value, int) and not isinstance(value, bool) and value > 0
    if field == "site":
        return value in checks.SITES
    if field == "category":
        return value in checks.CATEGORY_WORDS
    if field == "events":
        return isinstance(value, list) and bool(value)
    if field == "submitted":
        try:
            return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)) and bool(date.fromisoformat(value))
        except (TypeError, ValueError):
            return False
    return isinstance(value, str) and len(value) == 3


def label(llm, request):
    """Label each amendment as material, not_material or unclear. Returns (request, labels, calls)."""
    request, calls, found = copy.deepcopy(request), [], []
    amount = None
    for event in request["events"]:
        if event["type"] == "amended":
            if event["amount"] != amount:
                found.append({"date": event["date"], "label": "material", "decided_by": "code: the value changed"})
            elif not event.get("description"):
                found.append({"date": event["date"], "label": "unclear", "decided_by": "code: no description"})
            else:
                messages = prompts.classify_amendment(request, event["description"])
                answer, call = llm.ask("classify_amendment", messages, schemas.Amendment)
                kind, problems = checks.amendment_label(answer.model_dump(), event["description"])
                calls = calls + [call]
                found.append({"date": event["date"], "label": kind, "decided_by": "model", "problems": problems, **{k: v for k, v in answer.model_dump().items() if k != "label"}})
            event["materiality"] = found[-1]["label"]
        amount = event.get("amount", amount)
    return request, found, calls


def build(data, llm, date_basis="unsettled", memo_authority="unsettled", checkpointer=None):
    def cross_check(state):
        request, text, calls = state["request"], state["text"], state.get("calls", [])
        form = checks.read_form(text)
        if form:
            return {"problems": checks.form_mismatches(request, form), "source_check": {"method": "standard form, read by code"}, "calls": calls}
        answer, call = llm.ask("read_request", prompts.read_request(text), schemas.RequestFacts)
        facts, dropped = checks.stated_facts(answer.model_dump(), text)
        return {"problems": checks.fact_mismatches(request, facts), "calls": calls + [call],
                "source_check": {"method": "prose, read by a model", "facts": facts, "dropped": dropped}}

    def ask_person(state):
        # Nothing before the interrupt: this node restarts from the top when resumed.
        return {"answer": interrupt({"kind": "request_facts", "problems": state["problems"]})}

    def use_answer(state):
        answer, request = state["answer"], copy.deepcopy(state["request"])
        if answer.get("unanswered"):
            return {"record": undecided(request, state["problems"]), "answer": None}
        values = answer.get("values", {})
        if not str(answer.get("by", "")).strip() or not all(valid(p["field"], values.get(p["field"])) for p in state["problems"]):
            return {"answer": None}  # ask again; nothing is used until every fact is answered
        for problem in state["problems"]:
            field = problem["field"]
            if field in ("amount", "submitted"):
                request["events"][0]["amount" if field == "amount" else "date"] = values[field]
            else:
                request[field] = values[field]
        human = {"answered_by": answer["by"], "values": values, "problems": state["problems"]}
        return {"request": request, "problems": [], "source_check": {**state["source_check"], "human": human}}

    def label_amendments(state):
        request, found, calls = label(llm, state["request"])
        return {"request": request, "amendments": found, "calls": state["calls"] + calls}

    def decide(state):
        return {"record": engine.review(data, state["request"], date_basis, memo_authority)}

    def memo_evidence(state):
        memo = next(d["doc_id"] for d in data["documents"] if d["kind"] == "memo")
        # Every policy may be relevant, and the same question is asked for every request.
        texts = {d["doc_id"]: data["texts"][d["doc_id"]] for d in data["documents"] if d["kind"] in ("policy", "memo")}
        answer, call = llm.ask("memo_evidence", prompts.memo_evidence(memo, texts), schemas.MemoEvidence)
        kept, dropped = checks.memo_points(answer.model_dump()["points"], texts)
        return {"memo": {"points": kept, "dropped": dropped}, "calls": state["calls"] + [call]}

    def explain(state):
        messages = state.get("messages") or prompts.explain(record_facts(state["record"]))
        answer, call = llm.ask("explain", messages, schemas.Explanation)
        return {"messages": messages, "draft": answer.model_dump(), "calls": state["calls"] + [call], "tries": state.get("tries", 0) + 1}

    def verify(state):
        problems = checks.explanation_problems(state["draft"], state["record"])
        if not problems:
            return {"explanation": {**state["draft"], "written_by": "model", "tries": state["tries"], "rejected_for": state.get("draft_problems", [])}, "draft_problems": []}
        seen = state.get("draft_problems", []) + problems
        if state["tries"] >= 2:
            return {"explanation": {**template(state["record"]), "written_by": "template", "tries": state["tries"], "rejected_for": seen}}
        return {"draft_problems": seen, "messages": prompts.feedback(state["messages"], json.dumps(state["draft"], ensure_ascii=False), problems)}

    def finish(state):
        record = {**state["record"], "source_check": {**state["source_check"], "problems_left": state["problems"]},
                  "amendments": state.get("amendments", []), "memo_evidence": state.get("memo"),
                  "explanation": state.get("explanation"), "model_calls": state["calls"], "challenges": []}
        return {"record": record}

    def after_decide(state):
        if any(q["question"] == "memo_authority" for q in state["record"]["needs_answer"]):
            return "memo_evidence"
        return "explain" if state.get("explain", True) else "finish"

    graph = StateGraph(State)
    for node in (cross_check, ask_person, use_answer, label_amendments, decide, memo_evidence, explain, verify, finish):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "cross_check")
    graph.add_conditional_edges("cross_check", lambda s: "ask_person" if s["problems"] else "label_amendments", ["ask_person", "label_amendments"])
    graph.add_edge("ask_person", "use_answer")
    graph.add_conditional_edges("use_answer", lambda s: "finish" if s.get("record") else "ask_person" if s["problems"] else "label_amendments",
                                ["finish", "ask_person", "label_amendments"])
    graph.add_edge("label_amendments", "decide")
    graph.add_conditional_edges("decide", after_decide, ["memo_evidence", "explain", "finish"])
    graph.add_conditional_edges("memo_evidence", lambda s: "explain" if s.get("explain", True) else "finish", ["explain", "finish"])
    graph.add_edge("explain", "verify")
    graph.add_conditional_edges("verify", lambda s: "finish" if s.get("explanation") else "explain", ["finish", "explain"])
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)


def standing(record):
    """The decision's real status, attached by code because an answer can argue for one side."""
    if record["status"] == "decided":
        return f"The decision is unchanged: {' > '.join(record['route'])}."
    return f"The request is still {record['status'].replace('_', ' ')}. A person must answer: " + " ".join(q["text"] for q in record["needs_answer"])


def challenge(llm, record, question):
    """Answer a reviewer's question from the record. The decision itself never changes."""
    messages = prompts.challenge(record_facts(record), question)
    calls, seen = [], []
    for _ in range(2):
        answer, call = llm.ask("challenge", messages, schemas.ChallengeAnswer)
        answer = answer.model_dump()
        calls.append(call)
        problems = checks.text_problems(answer["answer"], answer["clauses"], record)
        if answer["answerable"] and not answer["clauses"]:
            problems.append("No clause is cited.")
        if not problems:
            return {"question": question, **answer, "standing": standing(record), "written_by": "model", "rejected_for": seen, "model_calls": calls}
        seen += problems
        messages = prompts.feedback(messages, json.dumps(answer, ensure_ascii=False), problems)
    return {"question": question, "answerable": False, "answer": "The model's answer did not pass the citation checks, so it is not shown. Use the clauses and readings in the record.",
            "clauses": [], "standing": standing(record), "written_by": "template", "rejected_for": seen, "model_calls": calls}
