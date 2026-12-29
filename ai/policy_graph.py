"""Import one policy: check the pair, draft rules, validate, let a person add facts and approve.

check_pair -> [ask_mismatch] -> extract -> validate -> (extract again, max 2) -> review_draft -> use_decision -> publish
"""
import json
from pathlib import Path
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

import engine
import review
from ai import checks, facts as fact_log, prompts, schemas

MAX_TRIES = 3


class State(TypedDict, total=False):
    document: dict
    text: str
    mismatches: list
    answer: Any
    corrections: list
    messages: list
    drafts: dict
    rules: list
    skipped: list
    problems: list
    first_problems: list   # what the first draft got wrong, kept for the evaluation
    tries: int
    calls: list
    status: str            # published or rejected
    approval: dict


def load_pair(folder, doc_id):
    """Read a policy's .json and .md from the upstream inbox."""
    folder = Path(folder)
    return json.loads(engine.read_text(folder / f"{doc_id}.json")), engine.read_text(folder / f"{doc_id}.md")


def published(workspace):
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(workspace).glob("published/*.json"))]


def impact(document, text, rules, facts_now=(), facts_after=(), already=()):
    """Which sample requests change if these rules and facts are used."""
    before = engine.load(facts=facts_now, published=already)
    if document["doc_id"] in before["texts"]:
        after = engine.load(facts=facts_after, published=already, replace_rules={document["doc_id"]: rules})
    else:
        after = engine.load(facts=facts_after, published=[*already, {"document": document, "text": text, "rules": rules}])
    changed, evidence_only, same = review.compare(review.run(data=before), review.run(data=after))
    return {"changed": [{"request_id": old["request_id"], "before": review.outcome(old), "after": review.outcome(new)} for old, new in changed],
            "evidence_only": evidence_only, "same": same}


def build(llm, workspace=None, checkpointer=None):
    """workspace is where approved policies and facts are saved. None saves nothing."""
    def check_pair(state):
        return {"mismatches": checks.pair_mismatches(state["document"], state["text"]), "calls": [], "tries": 0, "corrections": []}

    def ask_mismatch(state):
        return {"answer": interrupt({"kind": "mismatch", "mismatches": state["mismatches"]})}

    def use_mismatch_answer(state):
        """A person says which side is right for each field."""
        answer, document, left = state["answer"], dict(state["document"]), []
        if answer.get("decision") == "reject":
            return {"status": "rejected", "approval": {"by": answer.get("by"), "reason": "The .md and .json disagree."}}
        corrections = []
        for m in state["mismatches"]:
            side = answer.get("use", {}).get(m["field"])
            if side not in ("md", "json") or m["field"] == "doc_id" or not str(answer.get("by", "")).strip():
                left.append(m)
            else:
                document[m["field"]] = m[side]
                corrections.append({**m, "used": side, "by": answer["by"]})
        if left:
            return {"answer": None}  # ask again
        return {"document": document, "mismatches": [], "corrections": corrections}

    def extract(state):
        messages = state.get("messages") or prompts.extract_rules(state["document"], state["text"])
        answer, call = llm.ask("extract_rules", messages, schemas.DraftRules)
        return {"messages": messages, "drafts": answer.model_dump(), "calls": state["calls"] + [call], "tries": state["tries"] + 1}

    def validate(state):
        drafts = state["drafts"]
        rules = checks.to_rules(state["document"]["doc_id"], drafts["rules"])
        problems = checks.rule_problems(state["document"], state["text"], rules, drafts["skipped"])
        out = {"rules": rules, "skipped": drafts["skipped"], "problems": problems}
        if state["tries"] == 1:
            out["first_problems"] = problems
        if problems and state["tries"] < MAX_TRIES:
            out["messages"] = prompts.feedback(state["messages"], json.dumps(drafts, ensure_ascii=False), problems)
        return out

    def review_draft(state):
        return {"answer": interrupt({"kind": "review_draft", "rules": state["rules"], "skipped": state["skipped"], "problems": state["problems"]})}

    def use_decision(state):
        answer = state["answer"]
        by = str(answer.get("by", "")).strip()
        if answer.get("decision") == "reject":
            return {"status": "rejected", "approval": {"by": by, "reason": answer.get("reason")}}
        rules = answer.get("rules") or state["rules"]
        problems = checks.rule_problems(state["document"], state["text"], rules)
        if answer.get("decision") != "approve" or not by:
            problems = problems + ["Enter your name and choose to approve or reject."]
        if problems:
            return {"rules": rules, "problems": problems}  # back to the person, never published
        return {"rules": rules, "problems": [], "status": "approved",
                "approval": {"by": by, "at": answer.get("at"), "rules_edited": rules != state["rules"], "facts": answer.get("facts", [])}}

    def publish(state):
        if workspace is not None:
            # Safe to repeat: the file is named after the document, and a fact is only acted on while proposed.
            path = Path(workspace) / "published" / f"{state['document']['doc_id']}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            item = {k: state[k] for k in ("document", "text", "rules", "skipped", "corrections", "approval", "calls")}
            path.write_text(json.dumps(item, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
            log = fact_log.read(Path(workspace) / "facts.json")
            for fact_id, action in state["approval"]["facts"]:
                if fact_log.current(log)[fact_id]["status"] == "proposed":
                    log = fact_log.act(log, fact_id, action, state["approval"]["by"], state["approval"]["at"])
            fact_log.write(Path(workspace) / "facts.json", log)
        return {"status": "published"}

    graph = StateGraph(State)
    for node in (check_pair, ask_mismatch, use_mismatch_answer, extract, validate, review_draft, use_decision, publish):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "check_pair")
    graph.add_conditional_edges("check_pair", lambda s: "ask_mismatch" if s["mismatches"] else "extract", ["ask_mismatch", "extract"])
    graph.add_edge("ask_mismatch", "use_mismatch_answer")
    graph.add_conditional_edges("use_mismatch_answer", lambda s: END if s.get("status") == "rejected" else "ask_mismatch" if s["mismatches"] else "extract",
                                [END, "ask_mismatch", "extract"])
    graph.add_edge("extract", "validate")
    graph.add_conditional_edges("validate", lambda s: "extract" if s["problems"] and s["tries"] < MAX_TRIES else "review_draft", ["extract", "review_draft"])
    graph.add_edge("review_draft", "use_decision")
    graph.add_conditional_edges("use_decision", lambda s: END if s.get("status") == "rejected" else "publish" if s.get("status") == "approved" else "review_draft",
                                [END, "publish", "review_draft"])
    graph.add_edge("publish", END)
    return graph.compile(checkpointer=checkpointer)
