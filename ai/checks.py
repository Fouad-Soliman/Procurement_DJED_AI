"""Plain checks on model output and on the .md and .json pairs. No model is used here.

Each check returns a list of problems in words. An empty list means it passed.
"""
import re
from datetime import date

import engine

CATEGORY_WORDS = {"services": "services", "office_supplies": "office supplies", "it_hardware": "it hardware",
                  "software": "software", "spare_parts": "spare parts"}
SITES = ("Cairo Head Office", "Alexandria Depot")
ROLES = ("Line Manager", "Department Head", "Finance Director", "Chief Financial Officer", "Information Security", "Depot Manager")
FIELDS = ("site", "category", "urgent", "currency", "amount", "submitted")


def flat(text):
    return " ".join((text or "").split())


# Policies

def pair_mismatches(doc, text):
    """Compare a policy's .json with what its .md says."""
    found = []
    for field, label in (("doc_id", "Document"), ("issued", "Issued"), ("effective_from", "Effective from"), ("effective_to", "Effective to")):
        line = re.search(rf"^{label}: (.+)$", text, re.M)
        said = line.group(1).strip() if line else None
        have = doc.get(field)
        if field == "doc_id":
            have = re.sub(r"-r\d+$", "", have) if doc["kind"] == "policy" else have
        if field == "effective_from" and said is None and doc["kind"] == "memo":
            continue  # memos may only say "with immediate effect"; the JSON note records how that is read
        if said != have:
            found.append({"field": field, "json": have, "md": said})
    return found


def to_rules(doc_id, drafts):
    """Turn drafted rules into the shape the engine reads."""
    rules = []
    for d in drafts:
        rule = {"rule_id": f"{doc_id}:{d['clause']}", "doc_id": doc_id, "clause": d["clause"], "kind": d["kind"],
                "when": {k: d[k] for k in ("site", "category", "urgent", "amount_gt", "amount_lte") if d[k] is not None},
                "effect": {}}
        if d["route"]:
            rule["effect"]["route"] = d["route"]
        if d["add_first"]:
            rule["effect"]["add_first"] = d["add_first"]
        if d["replaces"]:
            # "clause 2.2" and "Section 2" mean the same as the bare number.
            rule["replaces"] = re.sub(r"^(clause|section)\s+", "", d["replaces"].strip(), flags=re.I)
        rule["quote"] = d["quote"]
        rules.append(rule)
    return rules


def rule_problems(doc, text, rules, skipped=None):
    """Check rules against the document they claim to come from."""
    clauses = engine.parse_clauses(text)
    found = []
    if len({r["clause"] for r in rules}) != len(rules):
        found.append("The same clause is used by more than one rule.")
    for r in rules:
        name, quote, when = f"Clause {r['clause']}", r["quote"], r["when"]
        if r["clause"] not in clauses:
            found.append(f"{name}: there is no such clause." if r["clause"].strip() else "A rule has no clause number.")
            continue
        if clauses[r["clause"]] != quote:
            found.append(f"{name}: the quote is not the exact text of the clause.")
            continue
        if r["kind"] in ("base_route", "replacement_route", "additional_step"):
            for key, words in (("amount_gt", "above"), ("amount_lte", "up to and including")):
                stated = [int(n.replace(",", "")) for n in re.findall(rf"{words} EGP ([\d,]*\d)", quote, re.I)]
                have = [when[key]] if key in when else []
                if stated != have:
                    found.append(f"{name}: {key} is {have or 'null'}, but the text says {stated or 'nothing'}.")
            if when.get("urgent", False) != bool(re.search(r"\burgent\b", quote, re.I)):
                found.append(f"{name}: the urgent condition does not match the text.")
            if [s for s in SITES if s in quote] != ([when["site"]] if "site" in when else []):
                found.append(f"{name}: the site condition does not match the text.")
            if "category" in when and CATEGORY_WORDS[when["category"]] not in quote.lower():
                found.append(f"{name}: category {when['category']} is not in the text.")
            if "category" not in when and any(w in quote.lower() for w in CATEGORY_WORDS.values()):
                found.append(f"{name}: the text names a category, but the rule has none.")
        elif when or r["effect"]:
            found.append(f"{name}: a {r['kind']} rule has no conditions, route or add_first. Use null.")
        roles = r["effect"].get("route", []) + ([r["effect"]["add_first"]] if "add_first" in r["effect"] else [])
        places = [quote.find(role) for role in roles]
        if -1 in places:
            found.append(f"{name}: {', '.join(x for x, p in zip(roles, places) if p == -1)} is not named in the text.")
        elif places != sorted(places):
            found.append(f"{name}: the approvers are not in the order of the text.")
        needs = {"base_route": "route", "replacement_route": "route", "additional_step": "add_first"}.get(r["kind"])
        if needs and not r["effect"].get(needs):
            found.append(f"{name}: a {r['kind']} rule needs {needs}.")
        if (r["kind"] == "replacement_route") != ("replaces" in r):
            found.append(f"{name}: only a replacement_route rule has replaces, and it must have it.")
        if r["kind"] == "replacement_route" and "replaces" in r and not re.search(rf"\b(clause|section) {re.escape(r['replaces'])}(?![\d.]*\d)", text, re.I):
            found.append(f"{name}: the document does not name clause or section {r['replaces']}.")
    if doc["kind"] == "policy":
        bands = sorted((r["when"] for r in rules if r["kind"] == "base_route"), key=lambda w: w.get("amount_gt", -1))
        joined = bands and "amount_gt" not in bands[0] and "amount_lte" not in bands[-1] and all(
            low.get("amount_lte") is not None and low.get("amount_lte") == high.get("amount_gt") for low, high in zip(bands, bands[1:]))
        if not joined:
            found.append("The value bands have a gap or an overlap, or do not cover every value.")
    elif any(r["kind"] == "base_route" for r in rules):
        found.append("Only a policy can have base_route rules. Use replacement_route.")
    if skipped is not None:
        seen = [r["clause"] for r in rules] + [s["clause"] for s in skipped]
        missing = [c for c in clauses if c not in seen]
        twice = sorted({c for c in seen if seen.count(c) > 1})
        if missing:
            found.append(f"These clauses are neither a rule nor skipped: {', '.join(missing)}.")
        if twice and "" not in twice:
            found.append(f"These clauses appear more than once: {', '.join(twice)}.")
    return list(dict.fromkeys(found))


def rule_differences(drafted, reference):
    """Compare drafted rules with a reference, field by field."""
    a, b = ({r["clause"]: r for r in rules} for rules in (drafted, reference))
    found = [{"clause": c, "field": "rule", "drafted": c in a, "reference": c in b} for c in sorted(a.keys() ^ b.keys())]
    for c in sorted(a.keys() & b.keys()):
        for field in ("kind", "when", "effect", "replaces", "quote"):
            if a[c].get(field) != b[c].get(field):
                found.append({"clause": c, "field": field, "drafted": a[c].get(field), "reference": b[c].get(field)})
    return found


# Requests

def read_form(text):
    """Read a request that uses the standard form. Returns None if it does not."""
    head = dict(re.findall(r"^(Site|Category|Urgent|Currency): (.+)$", text, re.M))
    events = re.findall(r"^- (\d{4}-\d{2}-\d{2}) (Submitted|Amended|Approved)(?:, value [A-Z]{3} ([\d,]*\d))?", text, re.M)
    if len(head) < 4 or not events:
        return None
    category = {words: key for key, words in CATEGORY_WORDS.items()}.get(head["Category"].lower())
    return {"site": head["Site"], "category": category, "urgent": {"Yes": True, "No": False}.get(head["Urgent"]),
            "currency": head["Currency"],
            "events": [{"type": t.lower(), "date": d, **({"amount": int(a.replace(",", ""))} if a else {})} for d, t, a in events]}


def form_mismatches(request, form):
    found = [{"field": k, "json": request.get(k), "md": form[k], "quote": None}
             for k in ("site", "category", "urgent", "currency") if request.get(k) != form[k] or form[k] is None]
    events = [{k: e[k] for k in ("type", "date", "amount") if k in e} for e in request["events"]]
    if events != form["events"]:
        found.append({"field": "events", "json": events, "md": form["events"], "quote": None})
    return found


def stated_facts(facts, text):
    """Keep only facts whose quote is in the text and supports the value. Returns (facts, dropped)."""
    kept, dropped = {}, []
    for field in FIELDS:
        value, quote = facts[field]["value"], flat(facts[field]["quote"])
        why = None
        if value is not None:
            if not quote or quote not in flat(text):
                why = "the quote is not in the request"
            elif field == "amount" and value not in [int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", quote) if n.replace(",", "")]:
                why = "the amount is not in the quote"
            elif field in ("site", "currency") and value.lower() not in quote.lower():
                why = f"the {field} is not in the quote"
            elif field == "submitted" and not date_in(value, quote):
                why = "the date is not in the quote"
        if why:
            dropped.append(f"{field}: {why}")
            value = None
        kept[field] = {"value": value, "quote": quote if value is not None else None}
    return kept, dropped


def date_in(value, quote):
    try:
        d = date.fromisoformat(value)
    except ValueError:
        return False
    return value in quote or bool(re.search(rf"\b0?{d.day} {d:%B} {d.year}\b", quote))


def fact_mismatches(request, facts):
    """Compare facts read from prose with the .json. A fact missing on either side is a problem."""
    first = request["events"][0]
    data = {**{k: request.get(k) for k in ("site", "category", "urgent", "currency")},
            "amount": first.get("amount"), "submitted": first.get("date")}
    return [{"field": k, "json": data[k], "md": facts[k]["value"], "quote": facts[k]["quote"]}
            for k in FIELDS if data[k] is None or data[k] != facts[k]["value"]]


# Amendments, memo evidence, explanations

def amendment_label(answer, description):
    """Fall back to 'unclear' unless the label rests on words in the description."""
    quote = flat(answer["quote"])
    if not quote or quote not in flat(description):
        return "unclear", ["The quote is not in the amendment description, so the label was not used."]
    return answer["label"], []


def memo_points(points, texts):
    kept, dropped = [], []
    for p in points:
        quote = flat(p["quote"])
        lines = [flat(line.replace("**", "")) for line in texts.get(p["doc_id"], "").splitlines()]
        (kept if quote and any(quote in line for line in lines) else dropped).append(p)
    return kept, dropped


def text_problems(text, clauses, record):
    """Check wording about a decision: known clauses, and no approver or amount from outside the record."""
    known = {e["clause"] for e in record["evidence"]} | {c for r in record["readings"] for c in r["rules_rejected"]}
    found = [f"{c} is not a clause in the record." for c in clauses if c not in known]
    allowed = str(record["evidence"]) + str(record["readings"]) + str(record["needs_answer"])
    found += [f"{role} is not in the record." for role in ROLES if role in text and role not in allowed]
    numbers = {int(n.replace(",", "")) for n in re.findall(r"\d{1,3}(?:,\d{3})+", allowed)}
    numbers |= {e["amount"] for e in record["request"]["events"] if e.get("amount")}
    found += [f"The amount {n} is not in the record." for n in re.findall(r"\d{1,3}(?:,\d{3})+", text) if int(n.replace(",", "")) not in numbers]
    return found


def explanation_problems(answer, record):
    text = " ".join([answer["summary"], *(p["text"] for p in answer["points"])])
    cited = [c for p in answer["points"] for c in p["clauses"]]
    found = text_problems(text, cited, record)
    if record["evidence"] and not cited:
        found.append("No clause is cited.")
    # Approvers named in the summary must belong to one of the engine's routes.
    routes = {tuple(r["route"]) for r in record["readings"]}
    if record["status"] == "decided":
        missing = [role for role in record["route"] if role not in answer["summary"]]
        if missing:
            found.append(f"The summary leaves out {', '.join(missing)}.")
        extra = [role for role in ROLES if role in answer["summary"] and role not in record["route"]]
        if extra:
            found.append(f"The summary names {', '.join(extra)}, who is not in the route.")
    elif record["status"] == "disputed":
        missing = sorted({role for route in routes for role in route if role not in answer["summary"]})
        if missing:
            found.append(f"The request is disputed, but the summary leaves out {', '.join(missing)}.")
    return found
