"""One way to ask a model, with recordings and fallbacks.

replay   use recordings only, never the network (default)
record   use a recording if there is one, otherwise call a model and save the answer in recordings/
live     as record, but save in workspace/, which is not committed

Order of calls: each OpenRouter key in turn, then a local llama.cpp server.
"""
import hashlib
import json
import os
import time
from datetime import date
from pathlib import Path

from pydantic import ValidationError

ROOT = Path(__file__).parent.parent
RECORDINGS = ROOT / "recordings"
LIVE_RECORDINGS = ROOT / "workspace" / "recordings"
OPENROUTER_URL = "https://openrouter.ai/api/v1"
MIN_GAP = 3.1  # seconds between OpenRouter calls; free models allow 20 a minute
MAX_WAIT = 60


class MissingRecording(Exception):
    """Replay needs an answer that was never recorded."""


class ModelUnavailable(Exception):
    """Every backend failed. The message lists what was tried, never a key."""


class BadOutput(Exception):
    """The model answered, but not in the required shape."""


def settings(env_file=ROOT / ".env"):
    """Read settings from the environment, then from .env."""
    values = {}
    if Path(env_file).exists():
        for line in Path(env_file).read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                name, value = line.split("=", 1)
                values[name.strip()] = value.strip().strip("\"'")
    values.update({k: v for k, v in os.environ.items() if k.startswith(("OPENROUTER_", "LLAMA_CPP_", "LLM_"))})
    keys = [k.strip() for k in values.get("OPENROUTER_API_KEYS", "").split(",") if k.strip()]
    return {
        "keys": [] if values.get("LLM_BACKEND") == "local" else keys,
        "openrouter_url": values.get("OPENROUTER_URL") or OPENROUTER_URL,
        "openrouter_model": values.get("OPENROUTER_MODEL") or "z-ai/glm-5.3:free",
        "local_url": values.get("LLAMA_CPP_URL") or "http://127.0.0.1:8080/v1",
        "local_model": values.get("LLAMA_CPP_MODEL") or "local",
        "local_chosen": bool(values.get("LLAMA_CPP_URL")) or values.get("LLM_BACKEND") == "local",
    }


def can_call(config):
    return bool(config["keys"]) or config["local_chosen"]


def recording_name(step, messages, schema):
    """The name depends on the question, not on which model answers it."""
    content = json.dumps([step, messages, schema], sort_keys=True, ensure_ascii=False)
    return f"{step}-{hashlib.sha256(content.encode('utf-8')).hexdigest()[:16]}"


class LLM:
    def __init__(self, mode="replay", folder=None, config=None, log=lambda text: None, sleep=time.sleep):
        self.mode, self.config, self.log, self.sleep = mode, config or settings(), log, sleep
        self.folder = Path(folder or RECORDINGS)
        self.save_to = LIVE_RECORDINGS if mode == "live" and folder is None else self.folder
        self.last_call = 0.0
        self.new_calls = 0

    def ask(self, step, messages, schema):
        """Return (validated answer, facts about the call). Retries once if the shape is wrong."""
        used = []
        for attempt in range(2):
            recording = self._answer(step, messages, schema)
            used.append(recording["key"])
            try:
                answer = schema.model_validate_json(unfence(recording["response"]))
            except ValidationError as error:
                problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()[:5])
                messages = messages + [{"role": "assistant", "content": recording["response"][:4000]},
                                       {"role": "user", "content": f"That did not match the required JSON format ({problems}). Answer again in the correct format."}]
                continue
            return answer, {"step": step, "recordings": used, "backend": recording["backend"],
                            "model": recording["model"], "format_retries": attempt}
        raise BadOutput(f"{step}: the model did not return the required format after 2 tries")

    def _answer(self, step, messages, schema):
        shape = schema.model_json_schema()
        key = recording_name(step, messages, shape)
        for folder in dict.fromkeys((self.folder, self.save_to)):
            path = folder / f"{key}.json"
            if path.exists():
                return json.loads(path.read_text(encoding="utf-8"))
        if self.mode == "replay":
            raise MissingRecording(f"No recording for step '{step}' ({key}). Run main.py --record with a model available.")
        backend, model, text = self._call(step, messages, shape)
        self.new_calls += 1
        recording = {"key": key, "step": step, "backend": backend, "model": model,
                     "recorded_on": date.today().isoformat(), "messages": messages, "response": text}
        self.save_to.mkdir(parents=True, exist_ok=True)
        (self.save_to / f"{key}.json").write_text(json.dumps(recording, indent=2, ensure_ascii=False) + "\n",
                                                  encoding="utf-8", newline="\n")
        return recording

    def _call(self, step, messages, shape):
        import openai  # only needed for real calls

        config, tried = self.config, []
        response_format = {"type": "json_schema", "json_schema": {"name": step, "strict": True, "schema": shape}}

        def send(url, key, model, extra, timeout):
            client = openai.OpenAI(base_url=url, api_key=key, max_retries=0, timeout=timeout)
            reply = client.chat.completions.create(model=model, messages=messages, temperature=0,
                                                   response_format=response_format, extra_body=extra)
            text = reply.choices[0].message.content if reply.choices else None
            if not text:
                raise ValueError("empty answer")
            # llama.cpp may report a full file path; keep only the file name.
            name = reply.model or model
            return name.replace("\\", "/").rsplit("/", 1)[-1] if name.endswith(".gguf") else name, text

        def attempt(name, *args):
            """Return (answer or None, 'key' to try another key, or 'local' to leave OpenRouter)."""
            for number in range(2):
                wait = 0
                try:
                    return send(*args), None
                except openai.APIStatusError as error:
                    # Log the status only: error bodies can repeat part of a key.
                    code = error.status_code
                    tried.append(f"{name}: HTTP {code}")
                    self.log(tried[-1])
                    if code in (401, 402, 403):
                        return None, "key"
                    if code != 429 and code < 500:
                        return None, "local"
                    if code == 429:
                        try:
                            wait = float(error.response.headers.get("retry-after", 5))
                        except ValueError:
                            wait = 5
                        if wait > MAX_WAIT:
                            return None, "local"
                except (openai.APIConnectionError, ValueError) as error:
                    tried.append(f"{name}: {type(error).__name__}")
                    self.log(tried[-1])
                if number == 0:
                    self.sleep(wait)
            return None, "local"

        for number, key in enumerate(config["keys"], 1):
            self.sleep(max(0, MIN_GAP - (time.monotonic() - self.last_call)))
            answer, then = attempt(f"OpenRouter key {number}", config["openrouter_url"], key, config["openrouter_model"],
                                   {"provider": {"require_parameters": True}}, 120)
            self.last_call = time.monotonic()
            if answer:
                return "openrouter", *answer
            if then == "local":
                break
        answer, _ = attempt("llama.cpp", config["local_url"], "not-needed", config["local_model"],
                            {"chat_template_kwargs": {"enable_thinking": False}, "max_tokens": 6000}, 300)
        if answer:
            return "llama.cpp", *answer
        raise ModelUnavailable("No model could answer. Tried: " + "; ".join(tried))


def unfence(text):
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0]
    return text.strip()
