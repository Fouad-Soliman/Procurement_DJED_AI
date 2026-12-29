"""Streamlit interface for the approval review. Decisions come from engine.py."""
import difflib
from datetime import date

import pandas as pd
import streamlit as st

import app_import
import engine
import review
from ui import (BASIS, CATEGORIES, SITES, STATUS, doc_title, highlighted, label_amendments, load_data,
                show_decision, show_route)

DEFAULT_REQUEST = "PR-015"


def settings_sidebar():
    with st.sidebar:
        st.subheader("Team decisions")
        st.selectbox("Which date decides the rules?", ["unsettled", *engine.DATE_BASES], key="date_basis",
                     format_func=lambda v: "Not settled" if v == "unsettled" else BASIS[v].capitalize())
        st.selectbox("Is the memo binding?", ["unsettled", *engine.MEMO_POSITIONS], key="memo_authority",
                     format_func={"unsettled": "Not settled", "binding": "Yes, binding", "advisory": "No, advice only"}.get)
        st.toggle("Apply policy Revision 3", key="with_edit",
                  help="Lowers the clause 2.2 limit from EGP 150,000 to EGP 120,000 from 1 February 2026.")


def current_settings(data):
    return {"as_of": data["settings"]["as_of"], "date_basis": st.session_state.date_basis,
            "memo_authority": st.session_state.memo_authority, "policy_edit_applied": st.session_state.with_edit,
            "approved_facts": list(data["facts"])}


# Pages

def requests_page():
    settings_sidebar()
    data = load_data(st.session_state.with_edit)
    settings = current_settings(data)
    decisions = [engine.review(data, label_amendments(r), settings["date_basis"], settings["memo_authority"]) for r in data["requests"]]
    st.title("Purchase requests", anchor=False)

    def option(status):
        if status == "all":
            return f"All {len(decisions)}"
        return f"{STATUS[status][0]} {sum(d['status'] == status for d in decisions)}"

    chosen = st.segmented_control("Show", ["all", *STATUS], format_func=option, key="status_filter",
                                  label_visibility="collapsed") or "all"
    visible = [d for d in decisions if chosen in ("all", d["status"])]
    left, right = st.columns([2, 3], gap="large")
    with left:
        table = pd.DataFrame([{"Request": d["request_id"], "Result": STATUS[d["status"]][0], "Title": d["title"]} for d in visible],
                             columns=["Request", "Result", "Title"])
        picked = st.dataframe(table, hide_index=True, width="stretch", height=640, on_select="rerun",
                              selection_mode="single-row", key=f"table_{chosen}",
                              column_config={"Request": st.column_config.TextColumn(width=65),
                                             "Result": st.column_config.TextColumn(width=75)})
        st.caption("Select a row to see its decision.")
    rows = picked.selection.rows
    if rows and rows[0] < len(visible):
        st.query_params["request"] = visible[rows[0]]["request_id"]
    wanted = st.query_params.get("request", DEFAULT_REQUEST)
    decision = next((d for d in visible if d["request_id"] == wanted), visible[0] if visible else None)
    with right:
        if decision:
            st.caption(decision["request_id"])
            text = engine.read_text(engine.DATA / f"inbox/requests/{decision['request_id']}.md")
            show_decision(data, decision, settings, text)
        else:
            st.info("No requests have this result under the current settings.")


def try_page():
    settings_sidebar()
    data = load_data(st.session_state.with_edit)
    settings = current_settings(data)
    limit = date.fromisoformat(settings["as_of"])
    st.title("Try a request", anchor=False)
    left, right = st.columns([2, 3], gap="large")
    with left:
        amount = st.number_input("Value", min_value=1, value=60000, step=5000)
        currency = st.selectbox("Currency", ["EGP", "USD"])
        category = st.selectbox("Category", list(CATEGORIES), index=2, format_func=CATEGORIES.get)
        site = st.selectbox("Site", SITES)
        urgent = st.checkbox("Urgent")
        submitted = st.date_input("Submitted", date(2025, 8, 28), max_value=limit)
        events = [{"type": "submitted", "date": submitted.isoformat(), "amount": amount}]
        if st.checkbox("The value was amended"):
            changed = st.date_input("Amended", max(submitted, date(2025, 9, 5)), max_value=limit)
            new_value = st.number_input("Value after the amendment", min_value=1, value=70000, step=5000)
            label = st.radio("Was it material?", ["unclear", "material", "not_material"], horizontal=True,
                             format_func={"unclear": "Not sure", "material": "Yes", "not_material": "No, a correction"}.get,
                             help="A changed value is always material.")
            events.append({"type": "amended", "date": changed.isoformat(), "amount": new_value, "materiality": label})
        if st.checkbox("It has been approved", value=True):
            approved = st.date_input("Approved", max(submitted, date(2025, 9, 16)), max_value=limit)
            events.append({"type": "approved", "date": approved.isoformat()})
    with right:
        if any(e["date"] < events[0]["date"] for e in events):
            st.error("Amendment and approval dates must be on or after the submission date.")
            return
        # A same-day amendment is taken to come before the approval.
        events.sort(key=lambda e: e["date"])
        request = {"request_id": "TRIAL", "title": "Your request", "site": site, "category": category,
                   "urgent": urgent, "currency": currency, "events": events}
        show_decision(data, engine.review(data, request, settings["date_basis"], settings["memo_authority"]), settings)


COMPARISONS = {
    "Policy edit": ("Before the edit", "After the edit", {}, {"with_edit": True},
                    "Revision 3 lowers the clause 2.2 limit from EGP 150,000 to EGP 120,000 from 1 February 2026."),
    "Deciding date": ("Submission date", "Approval date", {"date_basis": "submitted"}, {"date_basis": "approved"},
                      "The same requests, with the team choosing one date or the other. The memo stays unsettled."),
    "Memo authority": ("Advice only", "Binding", {"memo_authority": "advisory"}, {"memo_authority": "binding"},
                       "The same requests, with the memo read as advice or as policy. The deciding date stays unsettled."),
    "First version": ("First version", "Current version", {"conclude": engine.conclude_by_rules}, {},
                      "The first version called a dispute whenever the readings used different clauses. "
                      "The current one does so only when the routes differ."),
}


def marked_changes(old, new):
    """The new clause text with changed words marked."""
    a, b = old.split(), new.split()
    out = []
    for kind, _, _, start, stop in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if stop > start:
            words = " ".join(b[start:stop])
            out.append(words if kind == "equal" else f":orange-background[{words}]")
    return " ".join(out)


def compare_page():
    st.title("Comparisons", anchor=False)
    choice = st.segmented_control("Compare", list(COMPARISONS), default="Policy edit", key="comparison",
                                  label_visibility="collapsed") or "Policy edit"
    left_name, right_name, left_args, right_args, text = COMPARISONS[choice]
    st.markdown(text)
    # These runs always start with both questions unsettled.
    open_questions = {"date_basis": "unsettled", "memo_authority": "unsettled"}
    before = review.run(**{**open_questions, **left_args})
    after = review.run(**{**open_questions, **right_args})
    changed, evidence_only, same = review.compare(before, after)
    for column, name, number in zip(st.columns(3), ("Outcome changed", "Only the evidence changed", "No change"),
                                    (len(changed), len(evidence_only), len(same))):
        column.metric(name, number, border=True)

    def cell(decision):
        if decision["status"] == "decided":
            return show_route(decision["route"])
        needs = {"date_basis": "deciding date", "memo_authority": "memo authority"}
        why = [needs.get(q["question"], q["question"].replace("_", " ")) for q in decision["needs_answer"]]
        return f"{STATUS[decision['status']][0]}: {' and '.join(why) or 'no question identified'}"

    if changed:
        st.dataframe(pd.DataFrame([{"Request": old["request_id"], "Title": old["title"],
                                    left_name: cell(old), right_name: cell(new)} for old, new in changed]),
                     hide_index=True, width="stretch")
    st.markdown(f"**Only the evidence changed:** {', '.join(evidence_only) or 'none'}")
    st.markdown(f"**No change:** {', '.join(same)}")

    if choice == "Policy edit":
        st.subheader("What the edit changed", anchor=False)
        clauses = engine.load(True)["clauses"]
        for number in ("2.2", "2.3"):
            old, new = clauses[f"POL-PROC-r2:{number}"], clauses[f"POL-PROC-r3:{number}"]
            for column, name, body in zip(st.columns(2), ("Revision 2", "Revision 3"), (old, marked_changes(old, new))):
                with column.container(border=True, height="stretch"):
                    st.caption(f"{name}, clause {number}")
                    st.markdown(body)


def documents_page():
    st.title("Documents", anchor=False)
    data = load_data(True)
    docs = data["documents"]
    doc = st.selectbox("Document", docs, format_func=lambda d: doc_title(data, d))
    if doc.get("authority") == "unsettled":
        st.warning(f"The authority of this document is not settled. {doc.get('note', '')}", icon=":material/gavel:")
    if doc["doc_id"] == "POL-PROC-r3":
        st.info("This revision applies when it is switched on in the sidebar, or approved on the Import page.")
    with st.container(border=True):
        st.markdown(highlighted(data["texts"][doc["doc_id"]], None))


def start_state():
    defaults = {"date_basis": "unsettled", "memo_authority": "unsettled", "with_edit": False, "status_filter": "all"}
    for key, value in defaults.items():
        # Writing the value back keeps it when moving between pages.
        st.session_state[key] = st.session_state.get(key, value)


def main():
    st.set_page_config(page_title="Procurement approval review", page_icon=":material/fact_check:", layout="wide")
    start_state()
    page = st.navigation({"Procurement approval review": [
        st.Page(requests_page, title="Requests", icon=":material/list_alt:", url_path="requests", default=True),
        st.Page(compare_page, title="Comparisons", icon=":material/compare_arrows:", url_path="comparisons"),
        st.Page(try_page, title="Try a request", icon=":material/edit_note:", url_path="try"),
        st.Page(app_import.import_page, title="Import", icon=":material/upload_file:", url_path="import"),
        st.Page(app_import.facts_page, title="Added facts", icon=":material/add_notes:", url_path="facts"),
        st.Page(documents_page, title="Documents", icon=":material/description:", url_path="documents"),
    ]})
    with st.sidebar:
        st.caption("All companies, people, amounts and policies are invented.")
    try:
        page.run()
    except engine.DataError as error:
        st.error(f"The input files disagree, so no decision is shown. {error}")


if __name__ == "__main__":
    main()
