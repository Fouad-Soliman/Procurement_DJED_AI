import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import engine
import review

EXPECTED = engine.DATA / "expected"


def expected(name):
    return json.loads((EXPECTED / name).read_text(encoding="utf-8"))


def by_id(result):
    return {d["request_id"]: d for d in result["decisions"]}


class Labels(unittest.TestCase):
    def assert_matches(self, got, want):
        self.assertEqual(got["status"], want["status"])
        self.assertEqual(got["route"], want["route"])
        self.assertEqual([q["question"] for q in got["needs_answer"]], want["unsettled"])
        self.assertEqual({e["clause"] for e in got["evidence"]}, set(want["must_cite"]))
        for reading in got["readings"]:
            by_memo = want["readings"][reading["date_basis"]]
            route = by_memo.get(reading["amendment_view"], by_memo)["memo_" + reading["memo_authority"]]
            self.assertEqual(reading["route"], route)

    def test_baseline(self):
        got = by_id(review.run())
        for want in expected("baseline.json"):
            with self.subTest(want["request_id"]):
                self.assert_matches(got[want["request_id"]], want)

    def test_policy_edit(self):
        want = expected("after_edit.json")
        before, after = review.run(), review.run(with_edit=True)
        changed, evidence_only, same = review.compare(before, after)
        self.assertEqual([new["request_id"] for _, new in changed],
                         [w["request_id"] for w in want["route_or_status_changes"]])
        self.assertEqual(evidence_only, want["citation_changes_only"])
        for w in want["route_or_status_changes"]:
            self.assert_matches(by_id(after)[w["request_id"]], w)
        for request_id in same:
            old, new = by_id(before)[request_id], by_id(after)[request_id]
            self.assertEqual(old, new)


class Engine(unittest.TestCase):
    def setUp(self):
        self.data = engine.load()
        self.requests = {r["request_id"]: r for r in self.data["requests"]}

    def request(self, request_id, events):
        return {**copy.deepcopy(self.requests[request_id]), "events": events}

    def assert_declined(self, record, question):
        self.assertEqual(record["status"], "insufficient_information")
        self.assertEqual([q["question"] for q in record["needs_answer"]], [question])

    def test_first_version_wrongly_disputes_pr_011(self):
        record = engine.review(self.data, self.requests["PR-011"], conclude=engine.conclude_by_rules)
        self.assertEqual((record["status"], record["needs_answer"]), ("disputed", []))

    def test_declines_before_any_policy(self):
        self.assert_declined(engine.review(self.data, self.request("PR-001", [
            {"type": "submitted", "date": "2024-12-30", "amount": 100},
            {"type": "approved", "date": "2025-01-02"}])), "no_policy_in_force")

    def test_declines_change_after_approval_when_policy_is_silent(self):
        for changed_on, amount in (("2025-06-20", 200), ("2025-08-01", 50)):
            with self.subTest(changed_on):
                self.assert_declined(engine.review(self.data, self.request("PR-001", [
                    {"type": "submitted", "date": "2025-06-01", "amount": 100},
                    {"type": "approved", "date": "2025-06-10"},
                    {"type": "amended", "date": changed_on, "amount": amount}])), "amended_after_approval")

    def test_declines_overlapping_replacements(self):
        extra = copy.deepcopy(next(r for r in self.data["rules"] if r["doc_id"] == "LEX-ALX-01"))
        extra["effect"] = {"route": ["Line Manager"]}
        self.data["rules"].append(extra)
        self.assert_declined(engine.review(self.data, self.requests["PR-006"]), "overlapping_replacements")

    def test_first_and_last_day_of_exception_count(self):
        for day, route in (("2025-03-10", ["Depot Manager"]), ("2025-12-31", ["Depot Manager"]),
                           ("2025-03-09", ["Line Manager", "Department Head"]),
                           ("2026-01-01", ["Line Manager", "Department Head"])):
            with self.subTest(day):
                record = engine.review(self.data, self.request("PR-006", [
                    {"type": "submitted", "date": day, "amount": 85000}, {"type": "approved", "date": day}]))
                self.assertEqual(record["route"], route)

    def test_refuses_a_document_changed_without_its_rule(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder) / "data"
            shutil.copytree(engine.DATA, data)
            policy = data / "inbox/policies/POL-PROC-r2.md"
            policy.write_text(policy.read_text(encoding="utf-8").replace("EGP 30,000 are", "EGP 35,000 are"), encoding="utf-8")
            with self.assertRaises(engine.DataError):
                engine.load(data=data)

    def test_stops_when_half_of_a_pair_is_missing(self):
        for name in ("policies/POL-PROC-r2.md", "requests/PR-004.md"):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                data = Path(folder) / "data"
                shutil.copytree(engine.DATA, data)
                (data / "inbox" / name).unlink()
                with self.assertRaises(engine.DataError):
                    engine.load(data=data)

    def labelled(self, label, basis="unsettled"):
        request = copy.deepcopy(self.requests["PR-025"])
        request["events"][1]["materiality"] = label
        return engine.review(self.data, request, date_basis=basis)

    def test_materiality_label(self):
        lm, dh = ["Line Manager"], ["Line Manager", "Department Head"]
        self.assertEqual(self.labelled("not_material", "last_material_amended")["route"], lm)
        self.assertEqual(self.labelled("material", "last_material_amended")["route"], dh)
        unclear = self.labelled("unclear", "last_material_amended")
        self.assertEqual([q["question"] for q in unclear["needs_answer"]], ["amendment_materiality"])
        for label in ("material", "not_material"):
            self.assertEqual([q["question"] for q in self.labelled(label)["needs_answer"]], ["date_basis"])

    def test_changed_value_is_material_whatever_the_label_says(self):
        request = copy.deepcopy(self.requests["PR-010"])
        request["events"][1]["materiality"] = "not_material"
        self.assertEqual(engine.review(self.data, request, date_basis="last_material_amended")["readings"][0]["date"], "2025-07-03")

    def test_route_steps_name_the_clause_behind_each_approver(self):
        steps = engine.review(self.data, self.requests["PR-005"])["readings"][0]["route_steps"]
        self.assertEqual(steps, [{"approver": "Information Security", "source": "POL-PROC-r2:3.1"},
                                 {"approver": "Line Manager", "source": "POL-PROC-r2:2.1"}])

    def test_runs_without_the_expected_answers(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder) / "data"
            shutil.copytree(engine.DATA, data, ignore=shutil.ignore_patterns("expected"))
            self.assertEqual(engine.load(data=data)["rules"], self.data["rules"])


class Outputs(unittest.TestCase):
    def test_saved_outputs_match_a_fresh_run(self):
        for name, text in review.files(review.scenarios()).items():
            with self.subTest(name):
                self.assertTrue((review.OUT / name).read_text(encoding="utf-8") == text, f"{name} is out of date")


if __name__ == "__main__":
    unittest.main()
