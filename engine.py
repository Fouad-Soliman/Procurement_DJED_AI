"""Work out approval routes under every reading of the policy that is still open.

Plain rules only: no language model, no network, no clock.
"""
import hashlib
import json
import re
from pathlib import Path

DATA = Path(__file__).parent / "data"
DATE_BASES = ("submitted", "last_amended", "last_material_amended", "approved")
MEMO_POSITIONS = ("advisory", "binding")

QUESTIONS = {
    "date_basis": "Which date decides the rules: submission, last amendment or approval?",
    "memo_authority": "Does the memo change the policy, or is it only advice?",
    "currency_conversion": "The policy sets limits in EGP. Which exchange rate and date apply?",
    "no_policy_in_force": "No policy revision was in force on at least one possible date. What applies?",
    "amended_after_approval": "The request changed after approval and the policy does not cover this. Does the approval stand?",
    "overlapping_replacements": "More than one exception, memo or added fact replaces the same clause. Which one applies?",
    "overlapping_exchange_rates": "More than one approved exchange rate covers the same date. Which one applies?",
    "amendment_materiality": "Was the amendment material, or only a correction?",
    "request_facts": "The request is missing a fact, or its text and data disagree. What is the correct value?",
}


class DataError(Exception):
    """The input files disagree with each other, so no decision is safe."""


class Declined(Exception):
    """The documents do not settle this request. Carries a key from QUESTIONS."""


def read_text(path):
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise DataError(f"{path.name} is missing. Every item needs a .md and a .json file.") from None


def parse_clauses(text):
    """Numbered clauses of a document, as {number: text}."""
    return dict(re.findall(r"^\*\*([\d.]+)\*\* (.+)$", text, re.M))


def load(with_edit=False, data=DATA, facts=(), published=(), replace_rules=None):
    """Read the inputs, checking every rule still quotes its document exactly.

    facts          approved facts only (see ai/facts.py)
    published      extra policies a person approved: [{"document", "text", "rules"}]
    replace_rules  {doc_id: rules} to use drafted rules instead of the handwritten ones
    """
    data = Path(data)
    hashes = {}

    def read(name):
        text = read_text(data / name)
        hashes[name] = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return text

    names = json.loads(read("published.json"))["documents"]
    rules = json.loads(read("rules.json"))
    if with_edit:
        edit = json.loads(read("edits/r3-rules.json"))
        names = names + [edit["doc_id"]]
        rules += edit["rules"]
    documents, texts = [], {}
    for name in names:
        documents.append(json.loads(read(f"inbox/policies/{name}.json")))
        texts[name] = read(f"inbox/policies/{name}.md")
    for item in published:
        doc = item["document"]
        if doc["doc_id"] in texts:
            continue
        documents.append(doc)
        texts[doc["doc_id"]] = item["text"]
        rules += item["rules"]
        hashes[f"published/{doc['doc_id']}.md"] = hashlib.sha256(item["text"].encode("utf-8")).hexdigest()
    for doc_id, drafted in (replace_rules or {}).items():
        rules = [r for r in rules if r["doc_id"] != doc_id] + drafted

    clauses = {f"{d}:{number}": text for d in texts for number, text in parse_clauses(texts[d]).items()}
    for rule in rules:
        if clauses.get(rule["rule_id"]) != rule["quote"]:
            raise DataError(f"{rule['rule_id']}: rule quote does not match the document")
    clauses.update({f["fact_id"]: f["text"] for f in facts})
    requests = []
    for path in sorted((data / "inbox/requests").glob("*.json")):
        requests.append(json.loads(read(f"inbox/requests/{path.name}")))
        read(f"inbox/requests/{path.stem}.md")
    return {
        "documents": documents,
        "texts": texts,
        "rules": rules,
        "clauses": clauses,
        "facts": {f["fact_id"]: f for f in facts},
        "requests": requests,
        "settings": json.loads(read("settings.json")),
        "input_hashes": hashes,
    }


def not_in_force(doc, on):
    """Return why a document does not apply on a date, or None if it does."""
    if on < doc["effective_from"]:
        return f"not in force until {doc['effective_from']}"
    if doc["effective_to"] and on > doc["effective_to"]:
        return f"ended on {doc['effective_to']}"
    return None


def policy_on(data, on):
    policies = [d for d in data["documents"] if d["kind"] == "policy" and not not_in_force(d, on)]
    if not policies:
        raise Declined("no_policy_in_force")
    return max(policies, key=lambda d: d["effective_from"])


def mismatch(rule, facts):
    """Return why a rule does not fit the request, or None if it does."""
    when = rule["when"]
    if "amount_gt" in when and facts["amount"] <= when["amount_gt"]:
        return f"value {facts['amount']:,} is not above {when['amount_gt']:,}"
    if "amount_lte" in when and facts["amount"] > when["amount_lte"]:
        return f"value {facts['amount']:,} is above {when['amount_lte']:,}"
    for key in ("site", "category", "urgent"):
        if key in when and facts[key] != when[key]:
            return f"{key} is {json.dumps(facts[key])}, rule needs {json.dumps(when[key])}"
    return None


def fact_applies(data, fact, on, policy, memo_position):
    """Return why an approved fact does not apply to a reading, or None if it does."""
    reason = not_in_force(fact, on)
    if reason or not fact.get("doc_id"):
        return reason
    doc = next((d for d in data["documents"] if d["doc_id"] == fact["doc_id"]), None)
    if doc is None:
        return f"{fact['doc_id']} is not published"
    if doc["kind"] == "policy" and doc["doc_id"] != policy["doc_id"]:
        return f"belongs to {doc['doc_id']}, but {policy['doc_id']} is in force"
    if doc["kind"] == "memo" and memo_position == "advisory":
        return "belongs to a memo read as advice only"
    return not_in_force(doc, on)


def read_history(data, request, as_of):
    """Turn the event history into the current value and the possible dates.

    A changed value is always a material amendment. Otherwise the event's
    "materiality" label is used, and without a clear label both views are kept.
    """
    amount = submitted = amended = approved = None
    material = {"material": None, "not_material": None}
    cites, notes = [], []
    for event in request["events"]:
        on = event["date"]
        if event["type"] == "submitted":
            submitted, amount = on, event["amount"]
        elif event["type"] == "approved":
            approved = on
        elif event["type"] == "amended":
            if approved:
                clause = next((r for r in data["rules"] if r["kind"] == "restart_on_increase"
                               and r["doc_id"] == policy_on(data, on)["doc_id"]), None)
                if not clause or event["amount"] <= amount:
                    raise Declined("amended_after_approval")
                cites.append(clause["rule_id"])
                notes.append(f"Value rose after approval on {approved}. Treated as a new request submitted on {on}.")
                submitted, amended, approved = on, None, None
                material = {"material": None, "not_material": None}
            else:
                amended = on
                label = "material" if event["amount"] != amount else event.get("materiality", "unclear")
                if label != "not_material":
                    material["material"] = on
                if label == "material":
                    material["not_material"] = on
                if label == "unclear":
                    notes.append(f"It is not settled whether the amendment on {on} was material. Both views are tried.")
            amount = event["amount"]
    if not approved:
        notes.append(f"Not yet approved. The approval reading uses the as_of date, {as_of}.")
    views = {view: on or submitted for view, on in material.items()}
    if views["material"] == views["not_material"]:
        views = {None: views["material"]}
    dates = {"submitted": {None: submitted}, "last_amended": {None: amended or submitted},
             "last_material_amended": views, "approved": {None: approved or as_of}}
    return amount, dates, cites, notes


def to_egp(data, currency, amount, on):
    """Convert with an approved exchange rate. Returns the value and the fact used."""
    if currency == "EGP":
        return amount, None
    rates = [f for f in data["facts"].values() if f["type"] == "exchange_rate"
             and f["payload"]["currency"] == currency and not not_in_force(f, on)]
    if not rates:
        raise Declined("currency_conversion")
    if len(rates) > 1:
        raise Declined("overlapping_exchange_rates")
    return round(amount * rates[0]["payload"]["rate"]), rates[0]["fact_id"]


def read_rules(data, facts, on, memo_position):
    """Apply the documents in force on one date.

    Returns the route, the rules used and rejected, who each step comes from,
    and the stages the decision went through.
    """
    policy = policy_on(data, on)
    policy_rules = [r for r in data["rules"] if r["doc_id"] == policy["doc_id"]]
    rejected = {}

    def fits(rule):
        reason = mismatch(rule, facts)
        if reason:
            rejected[rule["rule_id"]] = reason
        return not reason

    base = [r for r in policy_rules if r["kind"] == "base_route" and fits(r)]
    if len(base) != 1:
        raise DataError(f"{policy['doc_id']}: {len(base)} approval limits fit value {facts['amount']}")
    base = base[0]
    section = base["clause"].split(".")[0]

    replacements = []
    for doc in data["documents"]:
        for rule in data["rules"]:
            if rule["doc_id"] != doc["doc_id"] or rule["kind"] != "replacement_route":
                continue
            reason = not_in_force(doc, on)
            if reason:
                rejected[rule["rule_id"]] = reason
            elif not fits(rule):
                pass
            elif rule["replaces"] not in (base["clause"], section):
                rejected[rule["rule_id"]] = f"replaces clause {rule['replaces']}, but clause {base['clause']} applies"
            elif doc["kind"] == "memo" and memo_position == "advisory":
                rejected[rule["rule_id"]] = "memo read as advice only"
            else:
                replacements.append((doc["kind"], rule))

    # Approved facts take part under the same conditions as clauses, with no priority over them.
    added_steps = []
    for fact in data["facts"].values():
        if fact["type"] not in ("replacement_route", "additional_step"):
            continue
        rule = {"rule_id": fact["fact_id"], "when": fact["payload"].get("when", {})}
        reason = fact_applies(data, fact, on, policy, memo_position)
        if reason:
            rejected[fact["fact_id"]] = reason
        elif not fits(rule):
            pass
        elif fact["type"] == "additional_step":
            added_steps.append(fact)
        elif fact["payload"]["replaces"] not in (base["clause"], section):
            rejected[fact["fact_id"]] = f"replaces clause {fact['payload']['replaces']}, but clause {base['clause']} applies"
        else:
            replacements.append(("fact", {**rule, "effect": {"route": fact["payload"]["route"]}}))
    if len(replacements) > 1:
        raise Declined("overlapping_replacements")

    def stage(name, result, *sources):
        return {"stage": name, "result": result, "sources": list(sources)}

    stages = [stage("Policy in force", f"{policy['doc_id']} on {on}"),
              stage("Value band", f"EGP {facts['amount']:,}: {' > '.join(base['effect']['route'])}", base["rule_id"])]
    if replacements:
        kind, chosen = replacements[0]
        rejected[base["rule_id"]] = f"replaced by {chosen['rule_id']}"
        used = [chosen["rule_id"]]
        if kind == "local_exception":
            used += [r["rule_id"] for r in policy_rules if r["kind"] == "exception_authority"]
        stages.append(stage("Exception, memo or fact", f"Replaces the value band: {' > '.join(chosen['effect']['route'])}", *used))
    else:
        chosen, used = base, [base["rule_id"]]
        stages.append(stage("Exception, memo or fact", "None applies"))

    steps = [{"approver": role, "source": chosen["rule_id"]} for role in chosen["effect"]["route"]]
    extra = []
    for rule in policy_rules:
        if rule["kind"] == "additional_step" and fits(rule):
            steps.insert(0, {"approver": rule["effect"]["add_first"], "source": rule["rule_id"]})
            used.append(rule["rule_id"])
            extra.append(rule["rule_id"])
    for fact in added_steps:
        role = fact["payload"]["approver"]
        if role in [s["approver"] for s in steps]:
            rejected[fact["fact_id"]] = f"{role} is already in the route"
            continue
        place = 0 if fact["payload"].get("position") == "first" else len(steps)
        steps.insert(place, {"approver": role, "source": fact["fact_id"]})
        used.append(fact["fact_id"])
        extra.append(fact["fact_id"])
    route = [s["approver"] for s in steps]
    stages.append(stage("Extra steps", ", ".join(s["approver"] for s in steps if s["source"] in extra) or "None", *extra))
    stages.append(stage("Result", " > ".join(route)))
    return {"policy_in_force": policy["doc_id"], "route": route, "route_steps": steps, "rules_used": used,
            "rules_rejected": rejected, "stages": stages}


def open_questions(readings):
    """Name the questions that change the route, looking at one question at a time."""
    route = {(r["date_basis"], r["memo_authority"], r["amendment_view"]): tuple(r["route"]) for r in readings}
    bases = {b for b, _, _ in route}
    memos = {m for _, m, _ in route}
    views = {v for _, _, v in route if v} or {None}

    def get(basis, memo, view):
        # The view only matters to the material-amendment date.
        return route.get((basis, memo, view), route.get((basis, memo, None)))

    found = []
    if any(len({get(b, m, v) for b in bases}) > 1 for m in memos for v in views):
        found.append("date_basis")
    if any(len({get(b, m, v) for m in memos}) > 1 for b in bases for v in views):
        found.append("memo_authority")
    if any(len({get(b, m, v) for v in views}) > 1 for b in bases for m in memos):
        found.append("amendment_materiality")
    return found


def settle(data, question, value):
    """Use the given setting, or an approved answer when the setting is unsettled."""
    answers = [f for f in data["facts"].values() if f["type"] == "answer" and f["payload"]["question"] == question]
    if value != "unsettled" or len({f["payload"]["value"] for f in answers}) != 1:
        return value, []  # no answer, or answers that contradict each other
    return answers[0]["payload"]["value"], [f["fact_id"] for f in answers]


def make_evidence(data, clause):
    item = {"clause": clause, "quote": data["clauses"][clause]}
    fact = data["facts"].get(clause)
    if fact:
        item["fact"] = {k: fact[k] for k in ("type", "reason", "added_by", "approved_by", "same_person")}
    return item


def review(data, request, date_basis="unsettled", memo_authority="unsettled", conclude=None):
    """Review one request and return a record a person can challenge later."""
    as_of = data["settings"]["as_of"]
    date_basis, date_facts = settle(data, "date_basis", date_basis)
    memo_authority, memo_facts = settle(data, "memo_authority", memo_authority)
    bases = DATE_BASES if date_basis == "unsettled" else (date_basis,)
    memos = MEMO_POSITIONS if memo_authority == "unsettled" else (memo_authority,)
    currency = request["currency"]
    readings, cites, notes = [], [], []
    try:
        if currency != "EGP":
            # The clause that sets limits in EGP is why a conversion is needed.
            cites = [policy_on(data, request["events"][0]["date"])["doc_id"] + ":1.1"]
            if not any(f["type"] == "exchange_rate" and f["payload"]["currency"] == currency for f in data["facts"].values()):
                raise Declined("currency_conversion")
        raw, dates, more, notes = read_history(data, request, as_of)
        cites += more
        for basis in bases:
            for view, on in dates[basis].items():
                for memo in memos:
                    amount, rate = to_egp(data, currency, raw, on)
                    facts = {"amount": amount, **{k: request[k] for k in ("site", "category", "urgent")}}
                    result = read_rules(data, facts, on, memo)
                    if rate:
                        result["rules_used"].insert(0, rate)
                        result["stages"].insert(1, {"stage": "Currency", "sources": [rate],
                                                    "result": f"{currency} {raw:,} is EGP {amount:,}"})
                    readings.append({"date_basis": basis, "date": on, "memo_authority": memo, "amendment_view": view, **result})
        status, unsettled = (conclude or conclude_by_route)(readings)
        cites += date_facts + memo_facts
    except Declined as reason:
        status, unsettled, readings = "insufficient_information", [str(reason)], []

    for reading in readings:
        cites = cites + reading["rules_used"]
    evidence = [make_evidence(data, c) for c in dict.fromkeys(cites)]
    cited_docs = {e["clause"].split(":")[0] for e in evidence}
    return {
        "request_id": request["request_id"],
        "title": request["title"],
        "status": status,
        "route": readings[0]["route"] if status == "decided" else None,
        "needs_answer": [{"question": q, "text": QUESTIONS[q]} for q in unsettled],
        "evidence": evidence,
        "notes": notes,
        "reviewer_notes": [make_evidence(data, f["fact_id"]) for f in data["facts"].values()
                           if f["type"] == "note" and f.get("doc_id") in cited_docs | {None}],
        "readings": readings,
        "request": request,
    }


def conclude_by_rules(readings):
    """First version, kept for comparison: a dispute whenever readings rely on different rules."""
    if len({tuple(r["rules_used"]) for r in readings}) == 1:
        return "decided", []
    return "disputed", open_questions(readings)


def conclude_by_route(readings):
    """Current version: a dispute only when the readings give different routes."""
    unsettled = open_questions(readings)
    return ("disputed", unsettled) if unsettled else ("decided", [])
