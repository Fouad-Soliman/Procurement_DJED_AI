"""Facts a user adds to a policy, kept in an append-only log.

proposed -> approved or rejected, and approved -> revoked. Only approved facts
reach the engine. Names are typed in, not authenticated.
"""
import json
from datetime import date
from pathlib import Path

import engine

TYPES = {
    "additional_step": "Add an approver",
    "replacement_route": "Replace a clause's route",
    "exchange_rate": "Exchange rate",
    "answer": "Answer an open question",
    "note": "Note for reviewers",
}
ALLOWED = {"proposed": ("approved", "rejected"), "approved": ("revoked",), "rejected": (), "revoked": ()}
ANSWERS = {"date_basis": engine.DATE_BASES, "memo_authority": engine.MEMO_POSITIONS}


def problems(fact):
    """List what is wrong with a fact, in words a user can act on."""
    found = []
    payload = fact.get("payload", {})
    if fact.get("type") not in TYPES:
        return ["Choose a type."]
    if not fact.get("text", "").strip():
        found.append("Write the fact in words. This is what citations show.")
    if not fact.get("reason", "").strip():
        found.append("Give a reason or a source.")
    try:
        start = date.fromisoformat(fact.get("effective_from") or "")
        end = date.fromisoformat(fact["effective_to"]) if fact.get("effective_to") else None
        if end and end < start:
            found.append("The end date is before the start date.")
    except ValueError:
        found.append("Give a valid start date.")
    kind = fact["type"]
    if kind == "additional_step" and not str(payload.get("approver", "")).strip():
        found.append("Name the approver to add.")
    if kind == "replacement_route" and not (payload.get("route") and payload.get("replaces")):
        found.append("Give the clause to replace and the new route.")
    if kind == "exchange_rate" and not (payload.get("currency") and payload["currency"] != "EGP" and payload.get("rate", 0) > 0):
        found.append("Give a currency other than EGP and a rate above zero.")
    if kind == "answer" and payload.get("value") not in ANSWERS.get(payload.get("question"), ()):
        found.append("Choose a question and one of its answers.")
    return found


def current(log):
    """Replay the log into {fact_id: fact with status, people and history}."""
    facts = {}
    for entry in log:
        if entry["action"] == "proposed":
            facts[entry["fact_id"]] = {"fact_id": entry["fact_id"], **entry["fact"], "status": "proposed",
                                       "added_by": entry["by"], "approved_by": None, "same_person": False, "history": []}
        fact = facts[entry["fact_id"]]
        if entry["action"] != "proposed":
            if entry["action"] not in ALLOWED[fact["status"]]:
                raise engine.DataError(f"{entry['fact_id']}: a {fact['status']} fact cannot become {entry['action']}")
            fact["status"] = entry["action"]
            if entry["action"] == "approved":
                fact["approved_by"] = entry["by"]
                fact["same_person"] = entry["by"].strip().casefold() == fact["added_by"].strip().casefold()
        fact["history"].append({k: entry.get(k) for k in ("action", "by", "at")})
    return facts


def approved(log):
    return [f for f in current(log).values() if f["status"] == "approved"]


def propose(log, fact, by, at=None):
    """Return a new log with the fact proposed, and its id."""
    found = problems(fact) + ([] if by.strip() else ["Enter your name."])
    if found:
        raise ValueError(" ".join(found))
    fact_id = f"FACT-{len(current(log)) + 1:03d}"
    return log + [{"action": "proposed", "fact_id": fact_id, "by": by.strip(), "at": at or date.today().isoformat(), "fact": fact}], fact_id


def act(log, fact_id, action, by, at=None):
    """Return a new log with an approval, rejection or revocation added."""
    if not by.strip():
        raise ValueError("Enter your name.")
    new = log + [{"action": action, "fact_id": fact_id, "by": by.strip(), "at": at or date.today().isoformat()}]
    current(new)  # raises if the step is not allowed
    return new


def as_approved(log, fact_id):
    """The approved facts as they would be if this one were approved too, for a preview."""
    fact = {**current(log)[fact_id], "status": "approved", "approved_by": "preview"}
    return [f for f in approved(log) if f["fact_id"] != fact_id] + [fact]


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).exists() else []


def write(path, log):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(log, indent=2) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(path)
