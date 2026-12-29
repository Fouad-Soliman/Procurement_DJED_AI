import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

WORK = tempfile.mkdtemp(prefix="procurement-test-")
os.environ["PROCUREMENT_WORKSPACE"] = WORK

from streamlit.testing.v1 import AppTest

import app_import
import engine
from ai import facts, policy_graph
from tests.test_ai import Scripted, drafts

APP = str(engine.DATA.parent / "app.py")


def page(name):
    source = {
        "compare": "app.compare_page()", "try": "app.try_page()", "documents": "app.documents_page()",
        "import": "app_import.import_page()", "facts": "app_import.facts_page()",
    }[name]
    return AppTest.from_string(f"import app, app_import\napp.start_state()\n{source}", default_timeout=30)


def shown(app):
    return "\n".join(m.value for m in app.markdown)


def press(app, label):
    next(b for b in app.button if b.label == label).click()
    return app.run()


class Case(unittest.TestCase):
    def setUp(self):
        # Windows cannot delete the folder while the import page's database is open.
        database = Path(WORK) / "state.db"
        if database.exists():
            app_import.saver(str(database)).conn.close()
            app_import.saver.clear()
        shutil.rmtree(WORK)
        Path(WORK).mkdir()


class Requests(Case):
    def check(self, with_edit, ids):
        data = engine.load(with_edit)
        for request in [r for r in data["requests"] if r["request_id"] in ids]:
            with self.subTest(request=request["request_id"], with_edit=with_edit):
                app = AppTest.from_file(APP, default_timeout=30)
                app.query_params["request"] = request["request_id"]
                app.session_state["with_edit"] = with_edit
                app.run()
                self.assertFalse(app.exception)
                text = shown(app)
                decision = engine.review(data, request)
                for item in decision["evidence"]:
                    self.assertIn(f"“{item['quote']}”", text)
                for reading in decision["readings"]:
                    self.assertIn("#### " + " → ".join(reading["route"]), text)
                    for step in reading["route_steps"]:
                        self.assertIn(f"**{step['approver']}**", text)

    def test_every_request_shows_route_and_quotes(self):
        self.check(False, [r["request_id"] for r in engine.load()["requests"]])

    def test_requests_touched_by_the_edit(self):
        self.check(True, ["PR-018", "PR-020", "PR-021", "PR-022", "PR-023", "PR-024"])


class Pages(Case):
    def test_comparisons(self):
        app = page("compare")
        for choice, counts in (("Policy edit", ["3", "3", "20"]), ("Deciding date", ["6", "1", "19"]), ("First version", ["1", "0", "25"])):
            with self.subTest(choice):
                app.session_state["comparison"] = choice
                app.run()
                self.assertFalse(app.exception)
                self.assertEqual([m.value for m in app.metric], counts)

    def test_settling_both_questions_decides_the_trial_request(self):
        app = page("try").run()
        self.assertIn("Possible route 1", [c.value for c in app.caption])
        app.selectbox(key="date_basis").set_value("approved")
        app.selectbox(key="memo_authority").set_value("binding").run()
        self.assertFalse(app.exception)
        self.assertIn("Approval route", [c.value for c in app.caption])
        self.assertIn("#### Line Manager", [m.value for m in app.markdown])

    def test_documents(self):
        app = page("documents").run()
        for index in range(5):
            app.selectbox[0].select_index(index).run()
            self.assertFalse(app.exception)

    def test_fact_is_used_only_after_approval_and_until_revoked(self):
        log, _ = facts.propose([], json.loads((engine.DATA / "approvals.json").read_text(encoding="utf-8"))["facts_log"][0]["fact"], "Amal")
        facts.write(Path(WORK) / "facts.json", log)
        app = page("facts").run()
        self.assertFalse(app.exception)
        press(app, "Approve")
        self.assertEqual(facts.approved(facts.read(Path(WORK) / "facts.json")), [])  # no name given
        app.text_input(key="act_by_FACT-001").set_value("Badr")
        press(app, "Approve")
        self.assertEqual(len(facts.approved(facts.read(Path(WORK) / "facts.json"))), 1)
        whole = AppTest.from_file(APP, default_timeout=30)
        whole.query_params["request"] = "PR-017"
        whole.run()
        self.assertFalse(whole.exception)
        self.assertIn("**FACT-001: added fact, not policy text**", shown(whole))
        app.text_input(key="act_by_FACT-001").set_value("Badr")
        press(app, "Revoke")
        self.assertEqual(facts.approved(facts.read(Path(WORK) / "facts.json")), [])


class Import(Case):
    def test_policy_is_drafted_given_a_fact_and_approved(self):
        with mock.patch("app_import.model", lambda: Scripted(extract_rules=[drafts("POL-PROC-r3")])):
            app = press(page("import").run(), "Draft rules")
            self.assertFalse(app.exception)
            self.assertIn("**Clause 2.2**", shown(app))
            self.assertIn("3 outcomes change. 3 keep their outcome with different evidence. 20 do not change.", [c.value for c in app.caption])
            find = lambda kind, end: next(w for w in getattr(app, kind) if w.key and w.key.startswith("import_") and w.key.endswith(end))
            find("text_input", "_text").set_value("Legal reviews every service contract.")
            find("text_input", "_approver").set_value("Legal")
            find("text_input", "_reason").set_value("Agreed with Legal")
            find("text_input", "_by").set_value("Amal")
            press(app, "Add as proposed")
            self.assertFalse(app.exception)
            approve = lambda: next(b for b in app.button if b.label == "Approve and use")
            next(t for t in app.text_input if t.key.startswith("approve_by_")).set_value("Badr").run()
            self.assertTrue(approve().disabled)  # the fact still needs a yes or no
            next(r for r in app.radio if r.key.startswith("use_")).set_value("approved").run()
            self.assertFalse(approve().disabled)
            press(app, "Approve and use")
            self.assertFalse(app.exception)
        self.assertEqual([p["document"]["doc_id"] for p in policy_graph.published(WORK)], ["POL-PROC-r3"])
        data = engine.load(facts=facts.approved(facts.read(Path(WORK) / "facts.json")), published=policy_graph.published(WORK))
        request = next(r for r in data["requests"] if r["request_id"] == "PR-020")
        self.assertEqual(engine.review(data, request)["route"], ["Line Manager", "Department Head", "Finance Director", "Legal"])
        press(app, "Withdraw")
        self.assertEqual(policy_graph.published(WORK), [])


if __name__ == "__main__":
    unittest.main()
