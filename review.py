"""Run the approval review.

python review.py                        run the rule engine on every scenario and write outputs/
python review.py --request PR-015       print the full record for one request

No AI runs here. main.py adds the AI steps.
"""
import argparse
import json
from pathlib import Path

import engine
from ai import facts as fact_log

OUT = Path(__file__).parent / "outputs"


def run(with_edit=False, date_basis=None, memo_authority=None, conclude=None, data=None):
    data = data or engine.load(with_edit)
    settings = {
        "as_of": data["settings"]["as_of"],
        "date_basis": date_basis or data["settings"]["date_basis"],
        "memo_authority": memo_authority or data["settings"]["memo_authority"],
        "policy_edit_applied": with_edit,
        "approved_facts": list(data["facts"]),
    }
    decisions = [engine.review(data, r, settings["date_basis"], settings["memo_authority"], conclude)
                 for r in data["requests"]]
    return {"settings": settings, "input_hashes": data["input_hashes"], "decisions": decisions}


def outcome(decision):
    if decision["status"] == "decided":
        return " > ".join(decision["route"])
    questions = ", ".join(q["question"] for q in decision["needs_answer"]) or "no question identified"
    return f"{decision['status'].replace('_', ' ').upper()} ({questions})"



def compare(before, after):
    """Sort requests by what changed: outcome, evidence only, or nothing."""
    changed, evidence_only, same = [], [], []
    for old, new in zip(before["decisions"], after["decisions"]):
        if outcome(old) != outcome(new):
            changed.append((old, new))
        elif [e["clause"] for e in old["evidence"]] != [e["clause"] for e in new["evidence"]]:
            evidence_only.append(old["request_id"])
        else:
            same.append(old["request_id"])
    return changed, evidence_only, same


def demo_facts():
    """Facts approved in the committed demo log. All of its people are synthetic."""
    log = json.loads((engine.DATA / "approvals.json").read_text(encoding="utf-8"))["facts_log"]
    return fact_log.approved(log)


def scenarios():
    return {
        "baseline": run(),
        "date_submitted": run(date_basis="submitted"),
        "date_approved": run(date_basis="approved"),
        "policy_edit": run(with_edit=True),
        "fact_added": run(data=engine.load(facts=demo_facts())),
        "first_version": run(conclude=engine.conclude_by_rules),
    }


def summary(runs):
    lines = ["BASELINE: both questions open", ""]
    for d in runs["baseline"]["decisions"]:
        lines.append(f"{d['request_id']}  {outcome(d)}")
        if d["status"] == "disputed":
            routes = {}
            for r in d["readings"]:
                routes.setdefault(" > ".join(r["route"]), []).append(
                    f"{r['date_basis']} {r['date']}, memo {r['memo_authority']}"
                    + (f", amendment {r['amendment_view']}" if r["amendment_view"] else ""))
            for route, reasons in routes.items():
                lines.append(f"          {route}")
                lines += [f"              if {reason}" for reason in reasons]

    def section(title, first, second, left, right):
        changed, evidence_only, same = compare(runs[first], runs[second])
        lines.extend(["", "", title, ""])
        for old, new in changed:
            lines.extend([old["request_id"], f"    {left}: {outcome(old)}", f"    {right}: {outcome(new)}"])
        lines.append(f"Same outcome, different clauses cited: {', '.join(evidence_only) or 'none'}")
        lines.append(f"Same outcome and clauses: {len(same)} requests")

    section("ASSUMPTION: which date decides the rules", "date_submitted", "date_approved", "submitted", "approved")
    section("POLICY EDIT: clause 2.2 limit lowered from 150,000 to 120,000", "baseline", "policy_edit", "before", "after")
    section("FACT ADDED: approved exchange rate, 1 USD = 50 EGP", "baseline", "fact_added", "without", "with")
    section("FIRST VERSION compared with the current one", "first_version", "baseline", "first", "current")
    return "\n".join(lines) + "\n"


def files(runs):
    out = {f"{name}.json": json.dumps(result, indent=2) + "\n" for name, result in runs.items()}
    out["summary.txt"] = summary(runs)
    return out


def main():
    parser = argparse.ArgumentParser(description="Review purchase requests against changing policies.")
    parser.add_argument("--request", help="print the full record for one request, e.g. PR-015")
    parser.add_argument("--date-basis", choices=engine.DATE_BASES, help="needs --request")
    parser.add_argument("--memo-authority", choices=engine.MEMO_POSITIONS, help="needs --request")
    parser.add_argument("--with-edit", action="store_true", help="apply Revision 3; needs --request")
    args = parser.parse_args()
    if args.request:
        result = run(args.with_edit, args.date_basis, args.memo_authority)
        found = [d for d in result["decisions"] if d["request_id"] == args.request]
        if not found:
            parser.error(f"unknown request {args.request}")
        print(json.dumps({"settings": result["settings"], **found[0]}, indent=2))
        return
    if args.date_basis or args.memo_authority or args.with_edit:
        parser.error("these options need --request")
    OUT.mkdir(exist_ok=True)
    written = files(scenarios())
    for name, text in written.items():
        (OUT / name).write_text(text, encoding="utf-8", newline="\n")
    print(written["summary.txt"], end="")


if __name__ == "__main__":
    main()
