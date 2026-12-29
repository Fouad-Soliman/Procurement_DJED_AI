"""Shared parts of the Streamlit interface: loading, wording, and how a decision is shown.

Decisions come from engine.py. AI text is shown only after its checks, and always labelled.
"""
import json
import os
from datetime import date
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

import engine
from ai import facts as fact_log, policy_graph, request_graph
from ai.llm import LLM, BadOutput, MissingRecording, ModelUnavailable, can_call, settings as llm_settings

# Policies and facts approved in the interface are kept here, apart from the committed data.
WORKSPACE = Path(os.environ.get("PROCUREMENT_WORKSPACE") or Path(__file__).parent / "workspace")
FACTS = WORKSPACE / "facts.json"

STATUS = {
    "decided": ("Decided", "green", ":material/check_circle:"),
    "disputed": ("Disputed", "orange", ":material/help:"),
    "insufficient_information": ("Insufficient information", "gray", ":material/info:"),
}
BASIS = {"submitted": "submission date", "last_amended": "last amendment date",
         "last_material_amended": "last material amendment date", "approved": "approval date"}
CATEGORIES = {
    "services": "Services",
    "office_supplies": "Office supplies",
    "it_hardware": "IT hardware",
    "software": "Software",
    "spare_parts": "Spare parts",
}
SITES = ["Cairo Head Office", "Alexandria Depot"]
VIEWS = {"material": "counts as material", "not_material": "does not count as material"}


# Loading

def load_data(with_edit=False):
    """The committed data plus whatever a person approved in this workspace."""
    return engine.load(with_edit, facts=fact_log.approved(fact_log.read(FACTS)), published=policy_graph.published(WORKSPACE))


def label_amendments(request):
    """Use recorded amendment labels. Without a recording the label stays open."""
    try:
        return request_graph.label(LLM("replay"), request)[0]
    except (MissingRecording, BadOutput):
        return request


# Wording

def show_date(value):
    d = date.fromisoformat(value)
    return f"{d.day} {d:%b %Y}"


def show_route(route):
    return " → ".join(route)


def doc_title(data, doc):
    title = data["texts"][doc["doc_id"]].splitlines()[0].removeprefix("# ")
    revision = doc["doc_id"].rsplit("-r", 1)
    return f"{title}, Revision {revision[1]}" if doc["kind"] == "policy" and len(revision) == 2 else title


def join_words(words, last="or"):
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} {last} {words[-1]}"


def possible_dates(readings):
    """The distinct (basis, view, date) choices, without ones that repeat another."""
    options = list(dict.fromkeys((r["date_basis"], r["amendment_view"], r["date"]) for r in readings))
    dates = {basis: on for basis, view, on in options if view is None}
    if "submitted" in dates and dates.get("last_amended") == dates["submitted"]:  # never amended
        return [o for o in options if o[0] not in ("last_amended", "last_material_amended")]
    if "last_amended" in dates and dates.get("last_material_amended") == dates["last_amended"]:
        return [o for o in options if o[0] != "last_material_amended"]
    return options


def conditions(readings, route):
    """Say in words which open readings lead to a route."""
    options = possible_dates(readings)
    memos = {r["memo_authority"] for r in readings}
    groups = {}
    for option in options:
        hits = frozenset(r["memo_authority"] for r in readings
                         if (r["date_basis"], r["amendment_view"], r["date"]) == option and r["route"] == route)
        if hits:
            groups.setdefault(hits, []).append(option)

    def words(option):
        basis, view, on = option
        return f"{BASIS[basis]} ({show_date(on)}" + (f", if the amendment {VIEWS[view]})" if view else ")")

    lines = []
    for hits, matched in groups.items():
        if len(matched) == len(options) > 1:
            text = "Whichever date decides the rules"
        else:
            text = f"If the {join_words([words(o) for o in matched])} decides the rules"
        if len(memos) > 1 and hits != memos:
            text += f", and the memo is {next(iter(hits))}"
        lines.append(text)
    return lines


# Pieces of a decision

def highlighted(text, clause):
    """The full document as markdown, with one clause marked."""
    lines = []
    for line in text.splitlines():
        if clause and line.startswith(f"**{clause}** "):
            line = f"**{clause}** :blue-background[{line.split('** ', 1)[1]}]"
        elif line.startswith("#"):
            line = "####" + line.lstrip("#")
        elif line:
            line += "  "
        lines.append(line)
    return "\n".join(lines)


def show_fact(item):
    fact = item["fact"]
    who = f"Added by {fact['added_by']}, approved by {fact['approved_by']}."
    if fact["same_person"]:
        who += " The same person did both."
    st.markdown(f"**{item['clause']}: added fact, not policy text**")
    st.markdown(item["quote"])
    st.caption(f"{who} Reason: {fact['reason']}")


def show_source(data, item, key=None):
    """One citation: the exact clause with a link into the document, or a fact with its people."""
    if "fact" in item:
        show_fact(item)
        return
    doc_id, clause = item["clause"].split(":")
    doc = next(d for d in data["documents"] if d["doc_id"] == doc_id)
    st.markdown(f"**{doc_title(data, doc)}, clause {clause}**")
    st.markdown(f"“{item['quote']}”")
    dates = f"Issued {show_date(doc['issued'])}. In effect from {show_date(doc['effective_from'])}"
    if doc["effective_to"]:
        dates += f" to {show_date(doc['effective_to'])}"
    st.caption(f"{dates}. Reference {item['clause']}.")
    if doc.get("authority") == "unsettled":
        st.warning(f"The authority of this document is not settled. {doc.get('note', '')}", icon=":material/gavel:")
    with st.popover("Show in the full document", key=key):
        st.markdown(highlighted(data["texts"][doc_id], clause))


def show_citations(data, decision):
    for item in decision["evidence"]:
        with st.container(border=True):
            show_source(data, item, key=f"cite_{decision['request_id']}_{item['clause']}")
    for item in decision["reviewer_notes"]:
        with st.container(border=True):
            show_fact(item)


def show_cycle(data, decision, route, number):
    """The approvers in order, each with the clause or fact that puts them there."""
    readings = [r for r in decision["readings"] if r["route"] == route]
    evidence = {e["clause"]: e for e in decision["evidence"]}
    kinds = {r["rule_id"]: r["kind"] for r in data["rules"]}
    why = {"base_route": "The value falls in this band", "replacement_route": "An exception or memo replaces the usual route",
           "additional_step": "This kind of purchase needs an extra review"}
    columns = st.columns(max(len(route), 2))
    for place, (column, role) in enumerate(zip(columns, route)):
        sources = list(dict.fromkeys(r["route_steps"][place]["source"] for r in readings))
        with column.container(border=True, height="stretch"):
            st.caption(f"Step {place + 1} of {len(route)}")
            st.markdown(f"**{role}**")
            for text in dict.fromkeys(why.get(kinds.get(s), "An approved fact adds this") for s in sources):
                st.caption(text)
            for source in sources:
                with st.popover(source.split(":")[-1] if source.startswith("FACT") else f"Clause {source.split(':')[1]}, {source.split(':')[0]}",
                                key=f"step_{decision['request_id']}_{number}_{place}_{source}", width="stretch"):
                    show_source(data, evidence[source], key=f"doc_{decision['request_id']}_{number}_{place}_{source}")


def show_stages(data, decision):
    """Walk through one reading: date, policy, value band, exceptions, extra steps, result."""
    readings = decision["readings"]

    def name(i):
        r = readings[i]
        view = f", amendment {VIEWS[r['amendment_view']]}" if r["amendment_view"] else ""
        return f"{BASIS[r['date_basis']].capitalize()} ({show_date(r['date'])}), memo {r['memo_authority']}{view}"

    choice = 0
    if len(readings) > 1:
        choice = st.selectbox("Reading of the policy", range(len(readings)), format_func=name, key=f"stage_{decision['request_id']}_{len(readings)}")
    reading = readings[choice]
    st.markdown(f"**1. Deciding date:** {BASIS[reading['date_basis']]}, {show_date(reading['date'])}")
    for number, stage in enumerate(reading["stages"], 2):
        st.markdown(f"**{number}. {stage['stage']}:** {stage['result'].replace(' > ', ' → ')}")
        for source in stage["sources"]:
            label = "Added fact" if source in data["facts"] else "Clause text"
            st.markdown(f"> {source}. {label}: {data['clauses'][source]}")
        if stage["stage"].startswith("Exception"):
            for rule in data["rules"]:
                if rule["kind"] == "replacement_route" and rule["rule_id"] in reading["rules_rejected"]:
                    st.caption(f"{rule['rule_id']} was considered and not used: {reading['rules_rejected'][rule['rule_id']]}.")


def show_timeline(data, decision):
    readings = decision["readings"]
    approved = any(e["type"] == "approved" for e in decision["request"]["events"])
    names = {"submitted": "Submitted", "last_amended": "Amended", "last_material_amended": "Material amendment",
             "approved": "Approved" if approved else "Not yet approved"}
    shown = {}
    for basis, view, on in possible_dates(readings):
        shown[names[basis] + (f" ({'yes' if view == 'material' else 'no'})" if view else "")] = on
    points = pd.DataFrame([{"row": name, "date": pd.Timestamp(d), "label": show_date(d)} for name, d in shown.items()])
    start = points["date"].min() - pd.Timedelta(days=75)
    end = points["date"].max() + pd.Timedelta(days=75)

    replaced = {d["replaces"]: d["effective_from"] for d in data["documents"] if d.get("replaces")}
    bars = []
    for doc in data["documents"]:
        begins = pd.Timestamp(doc["effective_from"])
        stops = pd.Timestamp(replaced[doc["doc_id"]]) if doc["doc_id"] in replaced else (
            pd.Timestamp(doc["effective_to"]) + pd.Timedelta(days=1) if doc["effective_to"] else None)
        if begins > end or (stops is not None and stops < start):
            continue
        covers = any(begins <= p and (stops is None or p < stops) for p in points["date"])
        name = {"policy": f"Policy Revision {doc['doc_id'][-1]}", "local_exception": "Alexandria exception" if doc["doc_id"] == "LEX-ALX-01" else doc["doc_id"]}.get(doc["kind"], "IT hardware memo" if doc["doc_id"] == "MEM-2025-09" else doc["doc_id"])
        last_day = "no end date" if stops is None else show_date(str((stops - pd.Timedelta(days=1)).date()))
        bars.append({"row": name, "from": max(begins, start), "to": min(stops, end) if stops is not None else end,
                     "covers": covers, "First day": show_date(doc["effective_from"]), "Last day": last_day})
    bars = pd.DataFrame(bars)
    order = [*points["row"], *bars["row"]]
    y = alt.Y("row:N", sort=order, title=None, axis=alt.Axis(ticks=False, domain=False, labelLimit=180, labelPadding=10))
    scale = alt.Scale(domain=[start, end])
    height = 36 * len(order) + 30
    x_axis = alt.Axis(title=None, format="%b %Y", tickCount="month", grid=False, labelOverlap=True)
    chart = alt.layer(
        alt.Chart(bars).mark_bar(size=14, cornerRadius=4).encode(
            x=alt.X("from:T", scale=scale, axis=x_axis), x2="to:T", y=y,
            color=alt.condition("datum.covers", alt.value("#257de0"), alt.value("#c9ced6")),
            tooltip=["row:N", "First day:N", "Last day:N"]),
        alt.Chart(points).mark_rule(color="#14233b", strokeDash=[3, 3], opacity=0.5, clip=True).encode(
            x=alt.X("date:T", scale=scale), y=y, y2=alt.value(height)),
        alt.Chart(points).mark_point(size=90, filled=True, color="#14233b", opacity=1).encode(
            x=alt.X("date:T", scale=scale), y=y, tooltip=["row:N", "label:N"]),
        alt.Chart(points).mark_text(align="left", dx=10, color="#14233b", fontSize=12).encode(
            x=alt.X("date:T", scale=scale), y=y, text="label:N"),
    ).properties(height=height).configure_view(stroke=None)
    st.altair_chart(chart, width="stretch")
    st.caption("Blue documents are in effect on at least one of the possible dates. Grey ones are not.")


def show_readings(decision):
    st.dataframe(pd.DataFrame([{
        "Date that decides": BASIS[r["date_basis"]].capitalize() + (f" (amendment {VIEWS[r['amendment_view']]})" if r["amendment_view"] else ""),
        "Date": show_date(r["date"]),
        "Memo": r["memo_authority"].capitalize(),
        "Route": show_route(r["route"]),
        "Clauses used": ", ".join(r["rules_used"]),
    } for r in decision["readings"]]), hide_index=True, width="stretch")


def show_rejected(data, decision):
    reasons = {}
    for r in decision["readings"]:
        for rule, reason in r["rules_rejected"].items():
            where = f"{BASIS[r['date_basis']].capitalize()}, memo {r['memo_authority']}"
            reasons.setdefault((rule, reason), []).append(where)
    total = len(decision["readings"])
    st.dataframe(pd.DataFrame([{
        "Clause": rule,
        "Why it was not used": reason[0].upper() + reason[1:],
        "In which readings": "All" if len(where) == total else "; ".join(where),
        "Text": data["clauses"][rule],
    } for (rule, reason), where in sorted(reasons.items())]), hide_index=True, width="stretch")


def explain_now(data, request, text, settings, llm):
    graph = request_graph.build(data, llm, settings["date_basis"], settings["memo_authority"])
    return graph.invoke({"request": request, "text": text, "explain": True})["record"]


def show_ai(data, decision, settings, text):
    """Explanation, memo evidence and challenges. None of it can change the decision."""
    request_id = decision["request_id"]
    config = llm_settings()
    st.caption("Written by a model from this record. Citations, approvers and amounts are checked by code. It cannot change the decision.")
    slot = f"ai_{request_id}_{hash(json.dumps([decision, settings], sort_keys=True))}"
    if slot not in st.session_state:
        try:
            st.session_state[slot] = explain_now(data, decision["request"], text, settings, LLM("replay"))
        except (MissingRecording, BadOutput):
            st.session_state[slot] = None
    record = st.session_state[slot]
    if record is None:
        if can_call(config):
            if st.button("Explain this decision", key=f"explain_{slot}", icon=":material/auto_awesome:"):
                try:
                    with st.spinner("Asking the model"):
                        st.session_state[slot] = explain_now(data, decision["request"], text, settings, LLM("live"))
                    st.rerun()
                except (ModelUnavailable, BadOutput) as error:
                    st.error(str(error))
        else:
            st.info("No recorded explanation for this request under these settings. Set a model in .env to ask for one (see README).")
    else:
        answer = record["explanation"]
        st.markdown(answer["summary"])
        for point in answer["points"]:
            st.markdown(f"- {point['text']}" + (f" `{'` `'.join(point['clauses'])}`" if point["clauses"] else ""))
        last = record["model_calls"][-1]
        if answer["written_by"] == "template":
            st.warning("The model's text failed its checks twice, so this is fixed wording.")
        st.caption(f"Answered by {last['model']} ({last['backend']}).")
        if record["memo_evidence"]:
            with st.expander("Evidence about the memo's authority"):
                st.caption("For a person to weigh. The model does not say which side is right.")
                for column, side, title in zip(st.columns(2), ("for", "against"), ("For binding", "For advice only")):
                    with column:
                        st.markdown(f"**{title}**")
                        for p in record["memo_evidence"]["points"]:
                            if p["side"] == side:
                                st.markdown(f"- “{p['quote']}” ({p['doc_id']}). {p['why']}")
    for a in (record or {}).get("amendments", []):
        if a["decided_by"] == "model":
            st.markdown(f"**Amendment on {show_date(a['date'])}:** read as {a['label'].replace('_', ' ')}. {a['reason']} It relies on “{a['quote']}”")

    st.markdown("**Challenge this decision**")
    saved = WORKSPACE / "challenges" / f"{request_id}.json"
    history = json.loads(saved.read_text(encoding="utf-8")) if saved.exists() else []
    recorded = []
    from main import CHALLENGES
    for rid, question in CHALLENGES:
        if rid == request_id:
            try:
                recorded.append(request_graph.challenge(LLM("replay"), decision, question))
            except (MissingRecording, BadOutput):
                pass
    for item in recorded + history:
        with st.chat_message("user"):
            st.markdown(item["question"])
        with st.chat_message("assistant"):
            st.markdown(item["answer"])
            st.markdown(f"**{item['standing']}**")
            st.caption("Relies on " + ", ".join(item["clauses"]) if item["clauses"] else "No clause cited.")
    if can_call(config):
        with st.form(f"challenge_{request_id}", clear_on_submit=True):
            question = st.text_input("Your question")
            if st.form_submit_button("Ask") and question.strip():
                try:
                    with st.spinner("Asking the model"):
                        item = request_graph.challenge(LLM("live"), decision, question.strip())
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    saved.write_text(json.dumps([*history, {**item, "settings": settings}], indent=2, ensure_ascii=False), encoding="utf-8")
                    st.rerun()
                except (ModelUnavailable, BadOutput) as error:
                    st.error(str(error))
    else:
        st.caption("New questions need a model. Set one in .env (see README).")
    return record, recorded + history


def show_decision(data, decision, settings, text=None):
    request = decision["request"]
    label, color, icon = STATUS[decision["status"]]
    st.subheader(decision["title"], anchor=False)
    st.badge(label, color=color, icon=icon)
    values = [e["amount"] for e in request["events"] if "amount" in e]
    value = " → ".join(f"{v:,}" for v in values)
    facts = [f"{request['currency']} {value}", CATEGORIES[request["category"]], request["site"]]
    if request["urgent"]:
        facts.append("Urgent")
    st.markdown(" · ".join(facts))
    st.caption(" · ".join(f"{e['type'].capitalize()} {show_date(e['date'])}" for e in request["events"]))

    routes = [list(r) for r in dict.fromkeys(tuple(r["route"]) for r in decision["readings"])]
    for number, route in enumerate(routes, 1):
        with st.container(border=True):
            st.caption("Approval route" if decision["status"] == "decided" else f"Possible route {number}")
            st.markdown(f"#### {show_route(route)}")
            if decision["status"] != "decided":
                for line in conditions(decision["readings"], route):
                    st.markdown(f"- {line}")
            show_cycle(data, decision, route, number)
    if routes:
        final = [e["date"] for e in request["events"] if e["type"] == "approved"]
        st.caption((f"Final approval was recorded on {show_date(final[-1])}. " if final else "No final approval is recorded yet. ")
                   + "The cards show who must approve. The data does not say who has signed.")
    if decision["needs_answer"]:
        st.warning("**A person needs to answer**\n\n" + "\n".join(f"- {q['text']}" for q in decision["needs_answer"]))
    for note in decision["notes"]:
        st.info(note.replace("the as_of date", "the review date"))

    names = ["Citations"]
    if decision["readings"]:
        names += ["Route trace", "Timeline", "Readings", "Not used"]
    if text is not None:
        names.append("Explain")
    tabs = dict(zip([*names, "Record"], st.tabs([*names, "Record"])))
    with tabs["Citations"]:
        show_citations(data, decision)
    if decision["readings"]:
        with tabs["Route trace"]:
            show_stages(data, decision)
        with tabs["Timeline"]:
            show_timeline(data, decision)
        with tabs["Readings"]:
            show_readings(decision)
        with tabs["Not used"]:
            show_rejected(data, decision)
    explained, challenges = None, []
    if text is not None:
        with tabs["Explain"]:
            explained, challenges = show_ai(data, decision, settings, text)
    with tabs["Record"]:
        record = {"settings": settings, "input_hashes": data["input_hashes"], "decision": decision, "challenges": challenges,
                  "explanation": explained and explained["explanation"], "model_calls": explained and explained["model_calls"]}
        st.download_button("Download record", json.dumps(record, indent=2), icon=":material/download:",
                           file_name=f"{decision['request_id']}.json", mime="application/json")
        st.json(record, expanded=1)
