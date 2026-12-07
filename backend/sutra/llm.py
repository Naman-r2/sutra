"""One small wrapper around Groq so every agent asks for JSON the same way."""
import json
import re
import threading
import time

from .config import GROQ_API_KEY, GROQ_FAST_MODEL, GROQ_MODEL, log


class LLMError(Exception):
    pass


def parse_json(text):
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    try:
        return json.loads(text)
    except Exception:
        a, b = text.find("{"), text.rfind("}")
        if a >= 0 and b > a:
            try:
                return json.loads(text[a : b + 1])
            except Exception:
                pass
    raise LLMError("The model did not return valid JSON.")


# Agents whose answers need the bigger model. Everyone else uses the small one.
HEAVY = {"curator", "casting", "actor", "storyboard", "recast", "script", "score", "kinds"}


class GroqLLM:
    """Counts tokens per agent so the app can show what each chapter cost."""

    def __init__(self):
        self.usage = {}
        self._lock = threading.Lock()
        self._json_mode = True
        self._clients = {}
        self._effort = True       # ask the model to think briefly; switched off if it is refused
        self._fast_ok = True

    @property
    def available(self):
        return bool(GROQ_API_KEY)

    def _model_for(self, agent):
        return GROQ_MODEL if agent in HEAVY or not self._fast_ok else GROQ_FAST_MODEL

    def _chat(self, model):
        key = (model, self._effort)
        if key not in self._clients:
            from langchain_groq import ChatGroq

            extra = {"reasoning_effort": "low"} if self._effort else {}
            self._clients[key] = ChatGroq(model=model, api_key=GROQ_API_KEY, temperature=0.2, max_retries=0, **extra)
        return self._clients[key]

    def _count(self, agent, tokens):
        with self._lock:
            u = self.usage.setdefault(agent, {"calls": 0, "tokens": 0})
            u["calls"] += 1
            u["tokens"] += tokens

    def json(self, agent, system, user):
        if not self.available:
            raise LLMError("GROQ_API_KEY is not set.")
        messages = [("system", system + "\nReply with one JSON object and nothing else."), ("human", user)]
        last = None
        swapped = False
        for attempt in range(6):
            try:
                model = self._model_for(agent) if not swapped else (GROQ_MODEL if self._model_for(agent) != GROQ_MODEL else GROQ_FAST_MODEL)
                chat = self._chat(model)
                if self._json_mode:
                    chat = chat.bind(response_format={"type": "json_object"})
                reply = chat.invoke(messages)
                meta = getattr(reply, "usage_metadata", None) or {}
                self._count(agent, int(meta.get("total_tokens") or 0))
                content = reply.content if isinstance(reply.content, str) else str(reply.content)
                return parse_json(content)
            except LLMError as e:
                last = e
                log(f"[llm] {agent}: reply was not JSON, attempt {attempt + 1}")
            except Exception as e:  # network, rate limit, bad request
                last = e
                msg = str(e).lower()
                log(f"[llm] {agent}: attempt {attempt + 1} failed: {str(e)[:600]}")
                if "reasoning_effort" in msg and self._effort:
                    self._effort = False
                    continue
                limited = "429" in msg[:40] or "rate limit" in msg or "rate_limit" in msg
                # Not on a rate limit: its text carries token counts, and a count like "3404" is not a 404.
                if not limited and model != GROQ_MODEL and any(w in msg for w in ("model_not_found", "decommissioned", "does not exist", "error code: 404")):
                    self._fast_ok = False
                    log(f"[llm] {GROQ_FAST_MODEL} is not available, using {GROQ_MODEL} for every agent")
                    continue
                if "response_format" in msg or "json_validate_failed" in msg or "json mode" in msg:
                    self._json_mode = False
                    continue
                if limited:
                    # Each model has its own per-minute allowance. If this one is
                    # used up, ask the other one once before waiting.
                    if not swapped and GROQ_MODEL != GROQ_FAST_MODEL and self._fast_ok:
                        swapped = True
                        continue
                    swapped = False
                    wait = re.search(r"try again in ([\d.]+)\s*(ms|s|m)", msg)
                    secs = 8.0 * (attempt + 1)
                    if wait:
                        n = float(wait.group(1))
                        secs = n / 1000 if wait.group(2) == "ms" else n * 60 if wait.group(2) == "m" else n
                    time.sleep(min(secs + 1, 60))
                    continue
                if "401" in msg or "invalid api key" in msg or "invalid_api_key" in msg:
                    break
                time.sleep(2)
        raise LLMError(str(last)[:300])


class OfflineLLM:
    """Used when there is no key. Agents fall back to their simple rules."""

    usage = {}
    available = False

    def json(self, agent, system, user):
        raise LLMError("offline")


def get_llm():
    return GroqLLM() if GROQ_API_KEY else OfflineLLM()
