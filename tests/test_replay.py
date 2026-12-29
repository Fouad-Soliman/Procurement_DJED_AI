"""The saved outputs must come out the same from recordings, with no network and no keys."""
import socket
import unittest
from unittest import mock

import main
import review
from ai.llm import LLM, RECORDINGS


def blocked(*args, **kwargs):
    raise AssertionError("Replay tried to use the network")


class Replay(unittest.TestCase):
    def test_ai_outputs_are_reproducible_offline(self):
        with mock.patch.object(socket.socket, "connect", blocked), mock.patch("socket.create_connection", blocked), \
                mock.patch.dict("os.environ", {"OPENROUTER_API_KEYS": "", "LLAMA_CPP_URL": ""}):
            llm = LLM("replay")
            files = main.ai_files(main.run_ai(llm))
        self.assertEqual(llm.new_calls, 0)
        for name, text in files.items():
            with self.subTest(name):
                self.assertTrue((review.OUT / name).read_text(encoding="utf-8") == text, f"{name} is out of date")

    def test_every_recording_is_used_and_holds_no_local_path(self):
        used = set()

        def look(value):
            if isinstance(value, dict):
                used.update(value.get("recordings", []))
                value = list(value.values())
            if isinstance(value, list):
                for v in value:
                    look(v)
        look(main.run_ai(LLM("replay")))
        self.assertEqual({p.stem for p in RECORDINGS.glob("*.json")}, used)
        for path in RECORDINGS.glob("*.json"):
            self.assertNotIn(":/", path.read_text(encoding="utf-8").replace("://", ""))


if __name__ == "__main__":
    unittest.main()
