"""Check that the synthetic data is internally consistent. Standard library only.

This checks the inputs and labels. It does not decide any purchase request.
"""
import json
import sys
from datetime import date

import engine
from ai import checks

DATA = engine.DATA
errors = []


def check(ok, message):
    if not ok:
        errors.append(message)


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


data = engine.load(with_edit=True)
docs, rules, requests = data["documents"], data["rules"], data["requests"]
baseline, after, settings = load("expected/baseline.json"), load("expected/after_edit.json"), data["settings"]
text = {doc_id: engine.parse_clauses(body) for doc_id, body in data["texts"].items()}

# Each policy's .json must match its .md, and its handwritten rules must match the clauses.
check(len({r["rule_id"] for r in rules}) == len(rules), "duplicate rule_id")
for doc in docs:
    doc_id = doc["doc_id"]
    for m in checks.pair_mismatches(doc, data["texts"][doc_id]):
        errors.append(f"{doc_id}: {m['field']} is {m['json']} in the .json and {m['md']} in the .md")
    for problem in checks.rule_problems(doc, data["texts"][doc_id], [r for r in rules if r["doc_id"] == doc_id]):
        errors.append(f"{doc_id}: {problem}")

# The policy edit must change clause 1.2 (dates), 2.2 and 2.3, and nothing else.
r2, r3 = text["POL-PROC-r2"], text["POL-PROC-r3"]
changed = {c for c in r2.keys() | r3.keys() if r2.get(c) != r3.get(c)}
check(changed == {"1.2", "2.2", "2.3"}, f"edit touches unexpected clauses: {sorted(changed)}")

# Request pairs must agree, with complete histories in date order.
ids = [r["request_id"] for r in requests]
check(len(set(ids)) == len(ids), "duplicate request_id")
for r in requests:
    form = checks.read_form((DATA / f"inbox/requests/{r['request_id']}.md").read_text(encoding="utf-8"))
    check(form and not checks.form_mismatches(r, form), f"{r['request_id']}: .md and .json disagree")
    dates = [date.fromisoformat(e["date"]) for e in r["events"]]
    check(r["events"][0]["type"] == "submitted", f"{r['request_id']}: first event is not submission")
    check(dates == sorted(dates), f"{r['request_id']}: events out of order")
    check(dates[-1] <= date.fromisoformat(settings["as_of"]), f"{r['request_id']}: event after as_of")

# Labels must cover every request, cite real clauses and agree with their own readings.
check([e["request_id"] for e in baseline] == ids, "baseline labels do not match requests")
for e in baseline + after["route_or_status_changes"]:
    for cite in e["must_cite"]:
        doc_id, clause = cite.split(":")
        check(clause in text.get(doc_id, {}), f"{e['request_id']}: cites missing clause {cite}")
    if e["readings"] is None:
        check(e["status"] == "insufficient_information", f"{e['request_id']}: readings missing")
        continue
    routes = set()
    for basis in e["readings"].values():
        for view in (basis.values() if "material" in basis else [basis]):
            routes |= {tuple(route) for route in view.values()}
    check((len(routes) == 1) == (e["status"] == "decided"), f"{e['request_id']}: status disagrees with readings")
    if e["status"] == "decided":
        check(routes == {tuple(e["route"])}, f"{e['request_id']}: route disagrees with readings")

if errors:
    print("\n".join(errors))
    sys.exit(1)
counts = {}
for e in baseline:
    counts[e["status"]] = counts.get(e["status"], 0) + 1
print(f"OK: {len(docs)} documents, {len(rules)} rules, {len(requests)} requests")
print("Baseline labels:", ", ".join(f"{n} {s}" for s, n in counts.items()))
