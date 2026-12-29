"""Import and added-facts pages: a person checks drafts and approves what the engine may use."""
import hashlib
import json
import re
import sqlite3
from datetime import date

import pandas as pd
import streamlit as st
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

import engine
import review
from ai import checks, facts as fact_log, policy_graph, request_graph
from ai.llm import LLM, BadOutput, MissingRecording, ModelUnavailable, can_call, settings as llm_settings
from ui import CATEGORIES, FACTS, SITES, WORKSPACE, highlighted, load_data, show_date, show_decision

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,39}")
POLICY_KINDS = ("policy", "local_exception", "memo")
QUESTIONS = {"date_basis": "Which date decides the rules?", "memo_authority": "Is the memo binding?"}


def model():
    return LLM("live" if can_call(llm_settings()) else "replay")


@st.cache_resource
def saver(path):
    """One shared connection. SqliteSaver has its own lock."""
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    return SqliteSaver(sqlite3.connect(path, check_same_thread=False))


def run(graph, value, config):
    """Run a graph, showing model problems instead of failing."""
    try:
        with st.spinner("Working"):
            return graph.invoke(value, config)
    except MissingRecording:
        st.error("There is no recorded answer for this text. Set a model in .env to read new documents (see README).")
    except (ModelUnavailable, BadOutput) as error:
        st.error(str(error))
    return None


def when_words(when):
    """A rule's conditions in plain words."""
    words = {"amount_gt": lambda v: f"above EGP {v:,}", "amount_lte": lambda v: f"up to and including EGP {v:,}", "site": str,
             "category": lambda v: CATEGORIES[v].lower() if v != "it_hardware" else "IT hardware", "urgent": lambda v: "urgent only"}
    return ", ".join(words[k](when[k]) for k in words if k in when) or "none"


def waiting_for(snapshot):
    return next((i.value for t in snapshot.tasks for i in t.interrupts), None)


# Facts

def fact_form(key, doc_id, start):
    """Ask for one fact and save it as proposed. It has no effect until it is approved."""
    kind = st.selectbox("What do you want to add?", list(fact_log.TYPES), format_func=fact_log.TYPES.get, key=f"{key}_type")
    text = st.text_input("The fact, in words", key=f"{key}_text", help="Citations show this text.")
    payload = {}
    if kind in ("additional_step", "replacement_route"):
        if kind == "additional_step":
            payload["approver"] = st.text_input("Approver to add", key=f"{key}_approver").strip()
            payload["position"] = st.radio("Where in the route?", ["first", "last"], index=1, horizontal=True, key=f"{key}_position")
        else:
            payload["replaces"] = st.text_input("Clause or section it replaces, such as 2.2", key=f"{key}_replaces").strip()
            payload["route"] = [r.strip() for r in st.text_input("New approvers in order, separated by commas", key=f"{key}_route").split(",") if r.strip()]
        st.caption("Limit it to some requests, or leave as any.")
        when = {}
        category = st.selectbox("Category", [None, *CATEGORIES], format_func=lambda c: CATEGORIES.get(c, "Any"), key=f"{key}_category")
        site = st.selectbox("Site", [None, *SITES], format_func=lambda s: s or "Any", key=f"{key}_site")
        above = st.number_input("Value above (EGP)", min_value=0, value=None, step=1000, key=f"{key}_above")
        up_to = st.number_input("Value up to and including (EGP)", min_value=1, value=None, step=1000, key=f"{key}_up_to")
        for name, value in (("category", category), ("site", site), ("amount_gt", above), ("amount_lte", up_to)):
            if value is not None:
                when[name] = value
        if st.checkbox("Only urgent requests", key=f"{key}_urgent"):
            when["urgent"] = True
        payload["when"] = when
    elif kind == "exchange_rate":
        payload["currency"] = st.text_input("Currency code", "USD", max_chars=3, key=f"{key}_currency").strip().upper()
        payload["rate"] = st.number_input("EGP for one unit", min_value=0.0, value=0.0, key=f"{key}_rate")
    elif kind == "answer":
        question = st.selectbox("Question", list(QUESTIONS), format_func=QUESTIONS.get, key=f"{key}_question")
        payload = {"question": question, "value": st.selectbox("Answer", fact_log.ANSWERS[question], key=f"{key}_value",
                                                               format_func=lambda v: v.replace("_", " ").capitalize())}
    reason = st.text_input("Reason or source", key=f"{key}_reason")
    # Answers and rates are not tied to one document.
    dated = kind not in ("answer", "note")
    begins = st.date_input("Applies from", start, key=f"{key}_from") if dated else start
    ends = st.date_input("Applies until (optional)", None, key=f"{key}_to") if dated else None
    by = st.text_input("Your name", key=f"{key}_by")
    if st.button("Add as proposed", key=f"{key}_add", icon=":material/add:"):
        fact = {"type": kind, "text": text.strip(), "reason": reason.strip(), "doc_id": doc_id if kind not in ("answer", "exchange_rate") else None,
                "effective_from": begins.isoformat(), "effective_to": ends.isoformat() if ends else None, "payload": payload}
        if doc_id and fact["doc_id"] is None:
            fact["added_with"] = doc_id
        try:
            log, fact_id = fact_log.propose(fact_log.read(FACTS), fact, by)
            fact_log.write(FACTS, log)
            st.toast(f"{fact_id} is proposed. It has no effect until it is approved.")
            st.rerun()
        except ValueError as error:
            st.error(str(error))


def show_impact(impact):
    if impact["changed"]:
        st.dataframe(pd.DataFrame([{"Request": c["request_id"], "Now": c["before"].replace(" > ", " → "), "After approval": c["after"].replace(" > ", " → ")}
                                   for c in impact["changed"]]), hide_index=True, width="stretch")
    st.caption(f"{len(impact['changed'])} outcomes change. {len(impact['evidence_only'])} keep their outcome with different evidence. {len(impact['same'])} do not change.")


def fact_impact(fact_id):
    log, done = fact_log.read(FACTS), policy_graph.published(WORKSPACE)
    before = review.run(data=engine.load(facts=fact_log.approved(log), published=done))
    after = review.run(data=engine.load(facts=fact_log.as_approved(log, fact_id), published=done))
    changed, evidence_only, same = review.compare(before, after)
    return {"changed": [{"request_id": a["request_id"], "before": review.outcome(a), "after": review.outcome(b)} for a, b in changed],
            "evidence_only": evidence_only, "same": same}


def facts_page():
    st.title("Added facts", anchor=False)
    st.markdown("Facts that people added to the policies. Only approved facts are used, and citations always show them as added, not as policy text.")
    all_facts = fact_log.current(fact_log.read(FACTS))
    if not all_facts:
        st.info("No facts yet. Add one below, or while importing a policy.")
    for fact in reversed(list(all_facts.values())):
        color = {"proposed": "orange", "approved": "green"}.get(fact["status"], "gray")
        with st.container(border=True):
            st.markdown(f"**{fact['fact_id']}** · {fact_log.TYPES[fact['type']]} :{color}-badge[{fact['status'].capitalize()}]")
            st.markdown(fact["text"])
            linked = fact.get("doc_id") or fact.get("added_with")
            st.caption(f"Reason: {fact['reason']}" + (f". Added with {linked}" if linked else ""))
            st.caption(" · ".join(f"{h['action'].capitalize()} by {h['by']}, {show_date(h['at'])}" for h in fact["history"]))
            actions = fact_log.ALLOWED[fact["status"]]
            if not actions:
                continue
            if fact["status"] == "proposed" and st.toggle("Show what approving it would change", key=f"impact_{fact['fact_id']}"):
                show_impact(fact_impact(fact["fact_id"]))
            by = st.text_input("Your name", key=f"act_by_{fact['fact_id']}")
            with st.container(horizontal=True):
                for action in actions:
                    word = {"approved": "Approve", "rejected": "Reject", "revoked": "Revoke"}[action]
                    if st.button(word, key=f"{action}_{fact['fact_id']}", type="primary" if action == "approved" else "secondary"):
                        try:
                            fact_log.write(FACTS, fact_log.act(fact_log.read(FACTS), fact["fact_id"], action, by))
                            st.rerun()
                        except (ValueError, engine.DataError) as error:
                            st.error(str(error))
    with st.expander("Add a fact", expanded=not all_facts, icon=":material/add_notes:"):
        fact_form("facts_page", None, date(2025, 1, 1))


# Importing policies

def upload(folder, check):
    """Save an uploaded .md and .json pair. Returns after a rerun, so the pair joins the list."""
    files = st.file_uploader("The .md and .json files for one item", type=["md", "json"], accept_multiple_files=True, key=f"upload_{folder}")
    if not st.button("Add this pair", key=f"save_{folder}", disabled=not files):
        return
    by_type = {f.name.rsplit(".", 1)[-1].lower(): f for f in files}
    if len(files) != 2 or set(by_type) != {"md", "json"}:
        st.error("Choose exactly one .md file and one .json file.")
        return
    try:
        text = by_type["md"].getvalue().decode("utf-8-sig").replace("\r\n", "\n")
        data = json.loads(by_type["json"].getvalue().decode("utf-8-sig"))
    except ValueError:
        st.error("The files must be UTF-8 text, and the .json must be valid JSON.")
        return
    problem = check(data)
    if problem:
        st.error(problem)
        return
    name = data.get("doc_id") or data["request_id"]
    target = WORKSPACE / "inbox" / folder
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{name}.md").write_text(text, encoding="utf-8", newline="\n")
    (target / f"{name}.json").write_text(json.dumps(data, indent=2), encoding="utf-8", newline="\n")
    st.rerun()


def policy_problem(doc):
    if not isinstance(doc, dict) or not ID.fullmatch(str(doc.get("doc_id", ""))):
        return "The .json needs a doc_id made of letters, digits and hyphens."
    if doc.get("kind") not in POLICY_KINDS:
        return f"kind must be one of: {', '.join(POLICY_KINDS)}."
    try:
        for field in ("issued", "effective_from"):
            date.fromisoformat(doc[field])
        if doc.setdefault("effective_to", None):
            date.fromisoformat(doc["effective_to"])
    except (KeyError, TypeError, ValueError):
        return "The .json needs issued and effective_from dates as YYYY-MM-DD, and effective_to if there is an end date."
    if doc["doc_id"] in load_data()["texts"]:
        return f"{doc['doc_id']} is already in use. Give a new revision its own doc_id."
    return None


def request_problem(request):
    if not isinstance(request, dict) or not ID.fullmatch(str(request.get("request_id", ""))):
        return "The .json needs a request_id made of letters, digits and hyphens."
    events = request.get("events")
    if not isinstance(events, list) or not events or not all(isinstance(e, dict) for e in events) or events[0].get("type") != "submitted":
        return "The .json needs a list of events that starts with a submission."
    for number, event in enumerate(events):
        if event.get("type") not in ("submitted", "amended", "approved") or (number and event["type"] == "submitted"):
            return "Events must be submitted, then amended or approved."
        try:
            if event.get("date") is not None or number:
                date.fromisoformat(event["date"])
        except (KeyError, TypeError, ValueError):
            return "Every event needs a date as YYYY-MM-DD."
        if event["type"] != "approved" and event.get("amount") is not None and (not isinstance(event["amount"], int) or event["amount"] <= 0):
            return "Amounts must be whole numbers above zero."
        if number and event["type"] == "amended" and event.get("amount") is None:
            return "Every amendment needs the value after the change."
    dates = [e["date"] for e in events if e.get("date")]
    if dates != sorted(dates):
        return "Events must be in date order."
    request.setdefault("title", request["request_id"])
    for field in ("site", "category", "urgent", "currency"):
        request.setdefault(field, None)
    return None


def list_pairs(folders):
    return {p.stem: p.parent for folder in folders for p in sorted(folder.glob("*.json"))}


def policy_tab():
    used = load_data()["texts"]
    pairs = {k: v for k, v in list_pairs([engine.DATA / "inbox/policies", WORKSPACE / "inbox/policies"]).items() if k not in used}
    done = policy_graph.published(WORKSPACE)
    if done:
        with st.expander(f"Approved here: {', '.join(d['document']['doc_id'] for d in done)}"):
            for item in done:
                doc_id = item["document"]["doc_id"]
                st.markdown(f"**{doc_id}**, approved by {item['approval']['by']}")
                if st.button("Withdraw", key=f"withdraw_{doc_id}", help="The engine stops using it. It returns to the list below."):
                    source, away = WORKSPACE / "published" / f"{doc_id}.json", WORKSPACE / "withdrawn"
                    away.mkdir(exist_ok=True)
                    source.rename(away / f"{doc_id}-{len(list(away.glob('*.json'))) + 1}.json")
                    st.rerun()
    with st.expander("Add a policy from the upstream system", icon=":material/upload_file:"):
        upload("policies", policy_problem)
    if not pairs:
        st.info("No policies are waiting.")
        return
    doc_id = st.selectbox("Waiting for approval", list(pairs), key="import_policy")
    try:
        document, text = policy_graph.load_pair(pairs[doc_id], doc_id)
    except engine.DataError as error:
        st.error(str(error))
        return
    memory = saver(str(WORKSPACE / "state.db"))
    graph = policy_graph.build(model(), WORKSPACE, memory)
    rounds = len(list((WORKSPACE / "withdrawn").glob(f"{doc_id}-*.json")))
    thread = f"{doc_id}-{hashlib.sha256((json.dumps(document) + text).encode()).hexdigest()[:12]}-{rounds}"
    config = {"configurable": {"thread_id": thread}}
    snapshot = graph.get_state(config)
    state, ask = snapshot.values, waiting_for(snapshot)
    if state.get("status") == "rejected":
        st.warning(f"Rejected by {state['approval']['by'] or 'someone'}. The engine does not use it.")
    if not ask:
        if st.button("Draft rules again" if state else "Draft rules", type="primary", icon=":material/auto_awesome:"):
            memory.delete_thread(thread)
            if run(graph, {"document": document, "text": text}, config):
                st.rerun()
        with st.container(border=True):
            st.markdown(highlighted(text, None))
        return
    if ask["kind"] == "mismatch":
        st.warning("The .md and .json disagree. Choose which one is right, or fix the files upstream.")
        use = {}
        for m in ask["mismatches"]:
            if m["field"] == "doc_id":
                st.error(f"The document says it is {m['md']}, but the data says {m['json']}. Fix this upstream.")
                continue
            use[m["field"]] = st.radio(m["field"].replace("_", " ").capitalize(), ["md", "json"], index=None, key=f"use_{thread}_{m['field']}",
                                       format_func=lambda side, m=m: f"{m[side] or 'not stated'} (.{side})")
        by = st.text_input("Your name", key=f"mismatch_by_{thread}")
        if st.button("Continue", disabled=None in use.values() or not by.strip() or len(use) < len(ask["mismatches"])):
            if run(graph, Command(resume={"by": by, "use": use}), config):
                st.rerun()
        return
    review_draft(graph, config, thread, state, ask)


def review_draft(graph, config, thread, state, ask):
    document = state["document"]
    last = state["calls"][-1]
    st.caption(f"Drafted by {last['model']} ({last['backend']}) in {state['tries']} {'try' if state['tries'] == 1 else 'tries'}. Nothing is used until you approve it.")
    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("Document", anchor=False)
        with st.container(border=True, height=560):
            st.markdown(highlighted(state["text"], None))
    with right:
        st.subheader("Drafted rules", anchor=False)
        for problem in ask["problems"]:
            st.error(problem)
        if not ask["problems"]:
            st.success("Quotes, amounts, conditions and value bands match the document.")
        with st.container(height=480, border=False):
            for rule in ask["rules"]:
                with st.container(border=True):
                    effect = " → ".join(rule["effect"].get("route", [])) or (f"{rule['effect']['add_first']} first" if rule["effect"] else "No route of its own")
                    st.markdown(f"**Clause {rule['clause']}**, {rule['kind'].replace('_', ' ')}: {effect}")
                    st.caption(f"Conditions: {when_words(rule['when'])}. “{rule['quote']}”")
        if ask["skipped"]:
            # A wrongly skipped clause passes every automatic check, so a person must read these.
            st.warning("The model treated these clauses as not affecting approval. Please check each one.")
            clauses = engine.parse_clauses(state["text"])
            for skipped in ask["skipped"]:
                st.markdown(f"**{skipped['clause']}** {clauses.get(skipped['clause'], '')}")
                st.caption(f"Model's reason: {skipped['why']}")
    with st.expander("Correct the drafted rules", expanded=bool(ask["problems"])):
        edited = st.text_area("Rules as JSON", json.dumps(ask["rules"], indent=2, ensure_ascii=False), height=320, key=f"edit_{thread}_{len(ask['problems'])}")
    try:
        rules = json.loads(edited)
        problems = checks.rule_problems(document, state["text"], rules)
    except (ValueError, KeyError, TypeError, AttributeError):
        rules, problems = None, ["The edited rules are not valid. Check the JSON."]
    for problem in problems if rules != ask["rules"] else []:
        st.error(problem)

    st.subheader("Facts to add", anchor=False)
    st.caption("Add what the document does not say. Each fact needs your approval too.")
    log = fact_log.read(FACTS)
    mine = [f for f in fact_log.current(log).values() if f["status"] == "proposed" and document["doc_id"] in (f.get("doc_id"), f.get("added_with"))]
    choices = {}
    for fact in mine:
        with st.container(border=True):
            st.markdown(f"**{fact['fact_id']}** · {fact_log.TYPES[fact['type']]}: {fact['text']}")
            st.caption(f"Added by {fact['added_by']}. Reason: {fact['reason']}")
            choices[fact["fact_id"]] = st.radio("Use this fact?", ["approved", "rejected"], index=None, horizontal=True, key=f"use_{thread}_{fact['fact_id']}",
                                                format_func={"approved": "Yes, use it", "rejected": "No"}.get)
    with st.expander("Add a fact", icon=":material/add_notes:"):
        fact_form(f"import_{thread}_{len(fact_log.current(log))}", document["doc_id"], date.fromisoformat(document["effective_from"]))

    st.subheader("What would change", anchor=False)
    if problems:
        st.info("Fix the problems above to see the effect.")
    else:
        now = fact_log.approved(log)
        after = now + [{**f, "status": "approved", "approved_by": "preview"} for f in mine if choices[f["fact_id"]] == "approved"]
        try:
            show_impact(policy_graph.impact(document, state["text"], rules, now, after, policy_graph.published(WORKSPACE)))
        except engine.DataError as error:
            st.error(str(error))
            problems = [str(error)]

    by = st.text_input("Your name", key=f"approve_by_{thread}")
    open_facts = [k for k, v in choices.items() if v is None]
    if open_facts:
        st.caption(f"Answer yes or no for {', '.join(open_facts)} before approving.")
    with st.container(horizontal=True):
        if st.button("Approve and use", type="primary", disabled=bool(problems or open_facts) or not by.strip()):
            answer = {"decision": "approve", "by": by, "at": date.today().isoformat(), "rules": rules, "facts": list(choices.items())}
            if run(graph, Command(resume=answer), config):
                st.toast(f"{document['doc_id']} is now used by the engine.")
                st.rerun()
        if st.button("Reject", disabled=not by.strip()):
            if run(graph, Command(resume={"decision": "reject", "by": by}), config):
                st.rerun()


# Importing requests

def request_tab():
    with st.expander("Add a purchase request from the upstream system", icon=":material/upload_file:"):
        upload("requests", request_problem)
    pairs = list_pairs([engine.DATA / "eval/requests", WORKSPACE / "inbox/requests"])
    request_id = st.selectbox("Purchase request", list(pairs), key="import_request")
    try:
        request, text = policy_graph.load_pair(pairs[request_id], request_id)
    except engine.DataError as error:
        st.error(str(error))
        return
    left, right = st.columns([2, 3], gap="large")
    with left:
        st.caption("Text from the upstream system")
        with st.container(border=True):
            st.markdown(text.replace("\n", "  \n"))
        with st.expander("Data from the upstream system"):
            st.json(request)
    data = load_data()
    memory = st.session_state.setdefault("request_memory", InMemorySaver())
    graph = request_graph.build(data, model(), checkpointer=memory)
    key = json.dumps([request, text, list(data["facts"]), list(data["texts"])])
    config = {"configurable": {"thread_id": hashlib.sha256(key.encode()).hexdigest()}}
    with right:
        snapshot = graph.get_state(config)
        if not snapshot.values or (snapshot.next and not waiting_for(snapshot)):
            if not st.button("Check and review", type="primary"):
                return
            if run(graph, {"request": request, "text": text, "explain": False}, config) is None:
                return
            snapshot = graph.get_state(config)
        ask, source = waiting_for(snapshot), snapshot.values["source_check"]
        st.caption(f"Compared with the data as {source['method']}.")
        if ask:
            st.warning("Some facts are missing or in conflict. Nothing is guessed, so please confirm them.")
            values = {}
            for p in ask["problems"]:
                field, say = p["field"], lambda v: "not stated" if v is None else v
                st.markdown(f"**{field.capitalize()}**: the text says {say(p['md'])}, the data says {say(p['json'])}." + (f" “{p['quote']}”" if p["quote"] else ""))
                name = f"answer_{config['configurable']['thread_id']}_{field}"
                if field == "site":
                    values[field] = st.selectbox("Site", SITES, index=None, key=name)
                elif field == "category":
                    values[field] = st.selectbox("Category", list(CATEGORIES), index=None, format_func=CATEGORIES.get, key=name)
                elif field == "urgent":
                    values[field] = st.radio("Urgent?", [True, False], index=None, format_func={True: "Yes", False: "No"}.get, horizontal=True, key=name)
                elif field == "amount":
                    values[field] = st.number_input("Value", min_value=1, value=None, step=1000, key=name)
                elif field == "submitted":
                    day = st.date_input("Submitted", None, key=name)
                    values[field] = day.isoformat() if day else None
                elif field == "currency":
                    values[field] = st.selectbox("Currency", ["EGP", "USD", "EUR"], index=None, key=name)
                elif field == "events":
                    values[field] = st.radio("Which history is right?", [p["md"], p["json"]], index=None, key=name,
                                             format_func=lambda e, p=p: "The text's" if e == p["md"] else "The data's")
            by = st.text_input("Your name", key=f"answer_by_{config['configurable']['thread_id']}")
            if st.button("Confirm", type="primary", disabled=None in values.values() or not by.strip()):
                if run(graph, Command(resume={"by": by, "values": values}), config) is not None:
                    st.rerun()
            return
        if "human" in source:
            st.success(f"Confirmed by {source['human']['answered_by']}: " + ", ".join(f"{k} is {v}" for k, v in source["human"]["values"].items()))
        settings = {"as_of": data["settings"]["as_of"], "date_basis": "unsettled", "memo_authority": "unsettled", "approved_facts": list(data["facts"])}
        show_decision(data, snapshot.values["record"], settings)


def import_page():
    st.title("Import", anchor=False)
    st.markdown("The upstream system turns each PDF into a `.md` and a `.json`. Here they are compared, read, and approved by a person.")
    policies, requests = st.tabs(["Policies", "Purchase requests"])
    with policies:
        policy_tab()
    with requests:
        request_tab()
