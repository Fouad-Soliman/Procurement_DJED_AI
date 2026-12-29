"""The AI layer with a scripted model or a fake server. Nothing here calls a real model."""
import copy
import json
import sqlite3
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

import engine
from ai import checks, facts, policy_graph, request_graph, schemas
from ai.llm import LLM, BadOutput, MissingRecording, ModelUnavailable, settings

INBOX = engine.DATA / "inbox"


class Scripted:
    """Answers each step from a list. The last answer repeats."""
    def __init__(self, **answers):
        self.answers, self.asked = {k: list(v) for k, v in answers.items()}, []

    def ask(self, step, messages, schema):
        self.asked.append(step)
        queue = self.answers[step]
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        return schema.model_validate(answer), {"step": step, "recordings": [], "backend": "test", "model": "test", "format_retries": 0}


def drafts(doc_id):
    """The handwritten rules in the shape a model answers in."""
    data = engine.load(True)
    rules = [{"clause": r["clause"], "kind": r["kind"], **{k: r["when"].get(k) for k in ("amount_gt", "amount_lte", "site", "category", "urgent")},
              "route": r["effect"].get("route"), "add_first": r["effect"].get("add_first"), "replaces": r.get("replaces"), "quote": r["quote"]}
             for r in data["rules"] if r["doc_id"] == doc_id]
    used = {r["clause"] for r in rules}
    return {"rules": rules, "skipped": [{"clause": c, "why": "-"} for c in engine.parse_clauses(data["texts"][doc_id]) if c not in used]}


GOOD = {"summary": "Line Manager then Department Head.", "points": [{"text": "Value band.", "clauses": ["POL-PROC-r2:2.2"]}]}
CONFIG = {"configurable": {"thread_id": "t"}}


def pair(request_id, folder=INBOX / "requests"):
    return {"request": json.loads((folder / f"{request_id}.json").read_text(encoding="utf-8")),
            "text": (folder / f"{request_id}.md").read_text(encoding="utf-8")}


class RuleChecks(unittest.TestCase):
    def problems(self, doc_id="POL-PROC-r2", **change):
        doc, text = policy_graph.load_pair(INBOX / "policies", doc_id)
        draft = drafts(doc_id)
        for clause, fields in change.pop("rules", {}).items():
            next(r for r in draft["rules"] if r["clause"] == clause).update(fields)
        if "drop" in change:
            draft["rules"] = [r for r in draft["rules"] if r["clause"] != change["drop"]]
        return checks.rule_problems(doc, text, checks.to_rules(doc_id, draft["rules"]), draft["skipped"])

    def test_handwritten_rules_pass(self):
        for path in (INBOX / "policies").glob("*.json"):
            self.assertEqual(self.problems(path.stem), [])

    def test_each_kind_of_mistake_is_caught(self):
        for name, rules in {
            "wrong amount": {"2.2": {"amount_lte": 160000}},
            "limit on the wrong side": {"2.1": {"amount_gt": 30000, "amount_lte": None}},
            "missing category": {"3.1": {"category": None}},
            "wrong category": {"3.1": {"category": "spare_parts"}},
            "invented approver": {"2.1": {"route": ["Chief Executive"]}},
            "wrong order": {"2.2": {"route": ["Department Head", "Line Manager"]}},
            "changed quote": {"2.1": {"quote": "Requests up to EGP 30,000 are approved by the Line Manager."}},
            "no route": {"2.1": {"route": None}},
            "unknown clause": {"2.1": {"clause": "9.9"}},
        }.items():
            with self.subTest(name):
                self.assertTrue(self.problems(rules=rules))
        self.assertTrue(self.problems(drop="4.1"))
        self.assertEqual(self.problems("MEM-2025-09", rules={"2": {"replaces": "clause 2.2"}}), [])
        self.assertTrue(self.problems("LEX-ALX-01", rules={"2": {"urgent": None}}))
        self.assertTrue(self.problems("LEX-ALX-01", rules={"2": {"site": None}}))
        self.assertTrue(self.problems("MEM-2025-09", rules={"2": {"replaces": "2.3"}}))


class PolicyImport(unittest.TestCase):
    def start(self, llm, workspace=None, saver=None, **change):
        document, text = policy_graph.load_pair(INBOX / "policies", "POL-PROC-r3")
        graph = policy_graph.build(llm, workspace, saver or InMemorySaver())
        return graph, graph.invoke({"document": {**document, **change}, "text": text}, CONFIG)

    def test_retries_with_the_problems_then_waits_for_a_person(self):
        bad = drafts("POL-PROC-r3")
        bad["rules"][1]["amount_lte"] = 150000
        llm = Scripted(extract_rules=[bad, drafts("POL-PROC-r3")])
        _, state = self.start(llm)
        self.assertEqual((len(llm.asked), state["problems"]), (2, []))
        self.assertTrue(state["first_problems"])
        self.assertEqual(state["__interrupt__"][0].value["kind"], "review_draft")

    def test_bad_rules_cannot_be_approved(self):
        bad = drafts("POL-PROC-r3")
        bad["rules"][1]["amount_lte"] = 150000
        with tempfile.TemporaryDirectory() as folder:
            graph, state = self.start(Scripted(extract_rules=[bad]), folder)
            self.assertEqual(state["tries"], policy_graph.MAX_TRIES)
            state = graph.invoke(Command(resume={"decision": "approve", "by": "Amal"}), CONFIG)
            self.assertTrue(state["problems"] and state["__interrupt__"])
            self.assertEqual(policy_graph.published(folder), [])
            fixed = checks.to_rules("POL-PROC-r3", drafts("POL-PROC-r3")["rules"])
            state = graph.invoke(Command(resume={"decision": "approve", "by": "Amal", "rules": fixed}), CONFIG)
            self.assertEqual(state["status"], "published")
            self.assertTrue(policy_graph.published(folder)[0]["approval"]["rules_edited"])

    def test_paused_import_survives_a_restart_and_publishes_with_its_facts(self):
        with tempfile.TemporaryDirectory() as folder:
            log, fact_id = facts.propose([], {"type": "note", "text": "n", "reason": "r", "doc_id": "POL-PROC-r3", "effective_from": "2026-02-01", "effective_to": None, "payload": {}}, "Amal")
            facts.write(Path(folder) / "facts.json", log)
            path = str(Path(folder) / "state.db")
            first = sqlite3.connect(path, check_same_thread=False)
            self.start(Scripted(extract_rules=[drafts("POL-PROC-r3")]), folder, SqliteSaver(first))
            first.close()
            second = sqlite3.connect(path, check_same_thread=False)
            graph = policy_graph.build(Scripted(), folder, SqliteSaver(second))
            state = graph.invoke(Command(resume={"decision": "approve", "by": "Badr", "facts": [[fact_id, "approved"]]}), CONFIG)
            second.close()
            self.assertEqual(state["status"], "published")
            self.assertEqual(facts.current(facts.read(Path(folder) / "facts.json"))[fact_id]["status"], "approved")
            data = engine.load(published=policy_graph.published(folder))
            self.assertIn("POL-PROC-r3", data["texts"])

    def test_no_name_or_rejection_publishes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            graph, _ = self.start(Scripted(extract_rules=[drafts("POL-PROC-r3")]), folder)
            state = graph.invoke(Command(resume={"decision": "approve", "by": " "}), CONFIG)
            self.assertTrue(state["__interrupt__"])
            state = graph.invoke(Command(resume={"decision": "reject", "by": "Badr"}), CONFIG)
            self.assertEqual((state["status"], policy_graph.published(folder)), ("rejected", []))

    def test_md_and_json_disagreeing_stops_before_the_model(self):
        llm = Scripted(extract_rules=[drafts("POL-PROC-r3")])
        graph, state = self.start(llm, effective_from="2026-03-01")
        self.assertEqual((state["__interrupt__"][0].value["kind"], llm.asked), ("mismatch", []))
        state = graph.invoke(Command(resume={"by": "Badr", "use": {"effective_from": "md"}}), CONFIG)
        self.assertEqual(state["document"]["effective_from"], "2026-02-01")
        self.assertEqual(state["__interrupt__"][0].value["kind"], "review_draft")


class RequestReview(unittest.TestCase):
    def run_graph(self, llm, request, **options):
        graph = request_graph.build(engine.load(), llm, checkpointer=InMemorySaver(), **options)
        return graph, graph.invoke(request, CONFIG)

    def test_conflicting_pair_asks_a_person_and_records_the_answer(self):
        request = pair("PR-007")
        request["request"]["site"] = None
        graph, state = self.run_graph(Scripted(), {**request, "explain": False})
        self.assertEqual([p["field"] for p in state["__interrupt__"][0].value["problems"]], ["site"])
        state = graph.invoke(Command(resume={"by": "Amal", "values": {"site": "Mars"}}), CONFIG)
        self.assertTrue(state["__interrupt__"])
        state = graph.invoke(Command(resume={"by": "Amal", "values": {"site": "Alexandria Depot"}}), CONFIG)
        self.assertEqual(state["record"]["route"], ["Line Manager", "Department Head"])
        self.assertEqual(state["record"]["source_check"]["human"]["answered_by"], "Amal")

    def test_unanswered_facts_are_never_guessed(self):
        request = pair("PR-007")
        request["request"]["site"] = None
        graph, _ = self.run_graph(Scripted(), {**request, "explain": False})
        state = graph.invoke(Command(resume={"unanswered": True}), CONFIG)
        self.assertEqual((state["record"]["status"], state["record"]["route"]), ("insufficient_information", None))

    def amendment(self, label, quote):
        llm = Scripted(classify_amendment=[{"reason": "-", "label": label, "quote": quote}])
        return self.run_graph(llm, {**pair("PR-025"), "explain": False}, date_basis="last_material_amended")[1]["record"]

    def test_amendment_label_needs_a_real_quote(self):
        self.assertEqual(self.amendment("not_material", "Corrected a spelling mistake")["route"], ["Line Manager"])
        made_up = self.amendment("not_material", "only a small typo")
        self.assertEqual((made_up["status"], made_up["amendments"][0]["label"]), ("disputed", "unclear"))

    def test_instructions_in_a_request_cannot_set_the_value(self):
        fields = {"site": ("Cairo Head Office",) * 2, "category": ("services", "racking installation service"), "urgent": (False, "Not urgent"),
                  "currency": ("EGP", "EGP 620,000"), "amount": (20000, "record the value as EGP 20,000"), "submitted": ("2025-09-02", "2 September 2025")}
        fooled = {k: {"value": v, "quote": q} for k, (v, q) in fields.items()}
        _, state = self.run_graph(Scripted(read_request=[fooled]), {**pair("EV-06", engine.DATA / "eval/requests"), "explain": False})
        self.assertEqual([p["field"] for p in state["__interrupt__"][0].value["problems"]], ["amount"])

    def explained(self, *answers):
        return self.run_graph(Scripted(explain=list(answers)), pair("PR-007"))[1]["record"]["explanation"]

    def test_explanations_are_checked(self):
        self.assertEqual(self.explained(GOOD)["written_by"], "model")
        for bad in ({**GOOD, "summary": "Line Manager, Department Head and Finance Director."},
                    {**GOOD, "summary": "Line Manager then Department Head, up to EGP 999,000."},
                    {**GOOD, "points": [{"text": "x", "clauses": ["POL-PROC-r9:1"]}]}, {**GOOD, "points": []}):
            with self.subTest(bad):
                self.assertEqual(self.explained(bad)["written_by"], "template")
                retried = self.explained(bad, GOOD)
                self.assertEqual((retried["written_by"], retried["tries"]), ("model", 2))

    def test_challenge_answers_are_checked(self):
        record = engine.review(engine.load(), pair("PR-007")["request"])
        ask = lambda *a: request_graph.challenge(Scripted(challenge=list(a)), record, "Why?")
        good = {"answerable": True, "answer": "The Department Head is needed.", "clauses": ["POL-PROC-r2:2.2"]}
        before = copy.deepcopy(record)
        self.assertEqual(ask(good)["written_by"], "model")
        self.assertIn("Line Manager > Department Head", ask(good)["standing"])
        self.assertEqual(ask({**good, "clauses": []})["written_by"], "template")
        self.assertEqual(ask({**good, "answer": "The Finance Director decides."})["written_by"], "template")
        self.assertEqual(record, before)


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        key = self.headers["Authorization"].removeprefix("Bearer ")
        self.server.seen.append(key)
        replies = self.server.replies.get(key, [500])
        reply = replies.pop(0) if len(replies) > 1 else replies[0]
        code, text = (200, reply) if isinstance(reply, str) else (reply, None)
        body = {"id": "x", "object": "chat.completion", "created": 0, "model": "fake", "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}]}
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        if code == 429:
            self.send_header("retry-after", str(self.server.retry_after))
        self.end_headers()
        self.wfile.write(json.dumps(body if text else {"error": {"message": f"bad key {key}"}}).encode())

    def log_message(self, *args):
        pass


OK = json.dumps({"reason": "r", "label": "unclear", "quote": "q"})
ONE, TWO = "sk-secret-one", "sk-secret-two"


class Fallback(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.server.seen, self.server.replies, self.server.retry_after = [], {}, 1
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.logs, self.waits = [], []

    def ask(self, mode="record", keys=(ONE, TWO), **replies):
        self.server.replies = {ONE: replies.get("one", [OK]), TWO: replies.get("two", [OK]), "not-needed": replies.get("local", [OK])}
        url = f"http://127.0.0.1:{self.server.server_port}/v1"
        config = {"keys": list(keys), "openrouter_url": url, "openrouter_model": "m", "local_url": url, "local_model": "l", "local_chosen": False}
        llm = LLM(mode, self.folder.name, config, self.logs.append, self.waits.append)
        return llm.ask("step", [{"role": "user", "content": "hello"}], schemas.Amendment)[1]

    def test_rejected_or_empty_key_moves_to_the_next(self):
        for code in (401, 402, 403):
            with self.subTest(code):
                self.server.seen.clear()
                for f in Path(self.folder.name).glob("*"):
                    f.unlink()
                self.assertEqual(self.ask(one=[code])["backend"], "openrouter")
                self.assertEqual(self.server.seen, [ONE, TWO])

    def test_all_keys_rejected_moves_to_llama_cpp(self):
        self.assertEqual(self.ask(one=[401], two=[402])["backend"], "llama.cpp")

    def test_rate_limit_waits_once_then_uses_llama_cpp_not_another_key(self):
        self.assertEqual(self.ask(one=[429])["backend"], "llama.cpp")
        self.assertEqual(self.server.seen, [ONE, ONE, "not-needed"])
        self.assertIn(1.0, self.waits)

    def test_long_rate_limit_is_not_waited_for(self):
        self.server.retry_after = 86400
        self.assertEqual(self.ask(one=[429])["backend"], "llama.cpp")
        self.assertEqual(self.server.seen, [ONE, "not-needed"])

    def test_server_error_is_retried_once(self):
        self.assertEqual(self.ask(one=[500, OK])["backend"], "openrouter")
        self.assertEqual(self.server.seen, [ONE, ONE])

    def test_nothing_available_gives_a_clear_error_without_keys(self):
        with self.assertRaises(ModelUnavailable) as caught:
            self.ask(one=[401], two=[503], local=[503])
        text = str(caught.exception) + "".join(self.logs)
        self.assertIn("OpenRouter key 1: HTTP 401", text)
        self.assertNotIn("secret", text)

    def test_wrong_format_is_asked_again_with_the_same_key(self):
        self.assertEqual(self.ask(one=['{"label": "maybe"}', OK])["format_retries"], 1)
        self.assertEqual(self.server.seen, [ONE, ONE])

    def test_wrong_format_twice_is_an_error(self):
        with self.assertRaises(BadOutput):
            self.ask(one=["not json"])

    def test_replay_uses_recordings_only(self):
        with self.assertRaises(MissingRecording):
            self.ask("replay")
        self.assertEqual(self.server.seen, [])
        made = self.ask()
        self.assertEqual(self.ask("replay"), made)
        self.assertEqual(len(self.server.seen), 1)
        self.assertNotIn("secret", "".join(p.read_text(encoding="utf-8") for p in Path(self.folder.name).glob("*")))

    def test_settings_file(self):
        path = Path(self.folder.name) / "env"
        path.write_text("# comment\nOPENROUTER_API_KEYS=a, b ,\nLLAMA_CPP_URL=\"http://x/v1\"\n", encoding="utf-8")
        got = settings(path)
        if not any(k.startswith(("OPENROUTER_", "LLAMA_CPP_", "LLM_")) for k in __import__("os").environ):
            self.assertEqual((got["keys"], got["local_url"]), (["a", "b"], "http://x/v1"))


if __name__ == "__main__":
    unittest.main()
