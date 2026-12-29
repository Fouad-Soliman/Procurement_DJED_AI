import tempfile
import unittest
from pathlib import Path

import engine
import review
from ai import facts


def fact(kind="additional_step", payload=None, **extra):
    return {"type": kind, "text": "Legal reviews service contracts.", "reason": "Told by Legal", "doc_id": None,
            "effective_from": "2025-01-01", "effective_to": None,
            "payload": payload or {"approver": "Legal", "position": "last", "when": {"category": "services"}}, **extra}


def changed(approved):
    result = review.compare(review.run(), review.run(data=engine.load(facts=approved)))
    return [new for _, new in result[0]]


class Facts(unittest.TestCase):
    def setUp(self):
        self.log, self.id = facts.propose([], fact(), "Amal")

    def test_only_an_approved_fact_changes_anything(self):
        base = review.run()["decisions"]
        rejected = facts.act(self.log, self.id, "rejected", "Badr")
        approved = facts.act(self.log, self.id, "approved", "Badr")
        revoked = facts.act(approved, self.id, "revoked", "Badr")
        for log in (self.log, rejected, revoked):
            self.assertEqual(facts.approved(log), [])
            self.assertEqual(review.run(data=engine.load(facts=facts.approved(log)))["decisions"], base)
        for decision in changed(facts.approved(approved)):
            self.assertEqual(decision["request"]["category"], "services")
        route = changed(facts.approved(approved))[0]["route"]
        self.assertEqual(route[-1], "Legal")

    def test_a_fact_is_cited_as_a_fact_with_its_people(self):
        approved = facts.approved(facts.act(self.log, self.id, "approved", " amal "))
        item = next(e for e in changed(approved)[0]["evidence"] if e["clause"] == self.id)
        self.assertEqual((item["fact"]["added_by"], item["fact"]["approved_by"], item["fact"]["same_person"]), ("Amal", "amal", True))

    def test_history_is_kept_and_wrong_steps_are_refused(self):
        log = facts.act(facts.act(self.log, self.id, "approved", "Badr"), self.id, "revoked", "Carim")
        self.assertEqual([h["action"] for h in facts.current(log)[self.id]["history"]], ["proposed", "approved", "revoked"])
        for action in ("approved", "revoked", "rejected"):
            with self.assertRaises(engine.DataError):
                facts.act(log, self.id, action, "Badr")
        with self.assertRaises(ValueError):
            facts.act(self.log, self.id, "approved", "  ")

    def test_exchange_rate_changes_only_the_usd_request(self):
        self.assertEqual([(d["request_id"], d["route"]) for d in changed(review.demo_facts())],
                         [("PR-017", ["Information Security", "Line Manager", "Department Head", "Finance Director"])])

    def test_exchange_rate_must_cover_every_date(self):
        short = [{**review.demo_facts()[0], "effective_to": "2025-12-31"}]
        self.assertEqual(changed(short), [])
        two = [review.demo_facts()[0], {**review.demo_facts()[0], "fact_id": "FACT-002"}]
        self.assertEqual(changed(two)[0]["needs_answer"][0]["question"], "overlapping_exchange_rates")

    def approve(self, *items):
        log = []
        for item in items:
            log, fact_id = facts.propose(log, item, "Amal")
            log = facts.act(log, fact_id, "approved", "Badr")
        return facts.approved(log)

    def test_answers_settle_a_question_unless_they_contradict(self):
        answer = lambda value: fact("answer", {"question": "date_basis", "value": value})
        one = {d["request_id"]: d for d in review.run(data=engine.load(facts=self.approve(answer("submitted"))))["decisions"]}
        self.assertEqual(one["PR-009"]["route"], ["Line Manager"])
        self.assertIn("FACT-001", [e["clause"] for e in one["PR-009"]["evidence"]])
        both = {d["request_id"]: d for d in review.run(data=engine.load(facts=self.approve(answer("submitted"), answer("approved"))))["decisions"]}
        self.assertEqual(both["PR-009"]["status"], "disputed")

    def test_a_clash_with_a_clause_is_declined(self):
        rule = fact("replacement_route", {"replaces": "2", "route": ["Line Manager"], "when": {"site": "Alexandria Depot", "urgent": True}})
        records = {d["request_id"]: d for d in changed(self.approve(rule))}
        self.assertEqual(records["PR-006"]["needs_answer"][0]["question"], "overlapping_replacements")

    def test_a_fact_for_one_policy_applies_only_while_it_is_in_force(self):
        for d in changed(self.approve(fact(doc_id="POL-PROC-r1"))):
            self.assertTrue(any(r["policy_in_force"] == "POL-PROC-r1" for r in d["readings"]))
            for r in d["readings"]:
                self.assertEqual("Legal" in r["route"], r["policy_in_force"] == "POL-PROC-r1")

    def test_a_note_never_changes_a_route(self):
        self.assertEqual(changed(self.approve(fact("note", {}, doc_id="POL-PROC-r2"))), [])

    def test_incomplete_facts_are_refused(self):
        for bad in (fact(text=" "), fact(reason=""), fact(effective_from="soon"), fact("exchange_rate", {"currency": "EGP", "rate": 1}),
                    fact("exchange_rate", {"currency": "USD", "rate": 0}), fact("answer", {"question": "date_basis", "value": "x"})):
            with self.assertRaises(ValueError):
                facts.propose([], bad, "Amal")

    def test_log_survives_saving(self):
        with tempfile.TemporaryDirectory() as folder:
            facts.write(Path(folder) / "a/facts.json", self.log)
            self.assertEqual(facts.read(Path(folder) / "a/facts.json"), self.log)


if __name__ == "__main__":
    unittest.main()
