"""Thin LLM wrapper: Anthropic API, a local Ollama, or any OpenAI-compatible endpoint."""
from __future__ import annotations

import json
import os
import re

import requests

OLLAMA_DEFAULT = "http://localhost:11434"
_LOCAL = requests.Session()
_LOCAL.trust_env = False            # talk to the local Ollama directly, never through a network proxy


class LLM:
    def __init__(self, backend="anthropic", model=None, base_url=None, num_ctx=None):
        self.backend = backend
        if backend == "anthropic":
            import anthropic
            self.client = anthropic.Anthropic()          # reads ANTHROPIC_API_KEY
            self.model = model or "claude-sonnet-5-5"
        elif backend == "ollama":                        # Ollama's own API: lets us set the context size
            self.base_url = (base_url or OLLAMA_DEFAULT).rstrip("/").removesuffix("/v1")
            self.model = model or "qwen2.5:14b"
            self.num_ctx = int(num_ctx or 32768)
        else:                                            # "openai" compatible
            self.base_url = (base_url or os.getenv("OPENAI_BASE_URL", OLLAMA_DEFAULT + "/v1")).rstrip("/")
            self.key = os.getenv("OPENAI_API_KEY", "ollama")
            self.model = model or "llama3.1"

    def ask(self, system: str, prompt: str, max_tokens=4000, json_mode=False) -> str:
        if self.backend == "anthropic":
            msg = self.client.messages.create(
                model=self.model, max_tokens=max_tokens, temperature=0.2, system=system,
                messages=[{"role": "user", "content": prompt}])
            return "".join(b.text for b in msg.content if b.type == "text")
        if self.backend == "ollama":
            body = {"model": self.model, "stream": False,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                    "options": {"num_ctx": self.num_ctx, "temperature": 0.2, "num_predict": max_tokens}}
            if json_mode:
                body["format"] = "json"
            try:
                r = _LOCAL.post(f"{self.base_url}/api/chat", json=body, timeout=3600)
            except requests.ConnectionError as e:
                if "refused" in str(e).lower() or "NewConnectionError" in repr(e):
                    raise RuntimeError(f"Ollama is not running at {self.base_url} — start Ollama and try again")
                raise RuntimeError(f"Ollama dropped the connection while answering — often it ran out of memory. "
                                   f"Try a smaller context window ({self.num_ctx // 2} tokens) or a smaller model.")
            if r.status_code == 404:
                raise RuntimeError(f"Ollama has no model '{self.model}' — run:  ollama pull {self.model}")
            r.raise_for_status()
            return r.json()["message"]["content"]
        r = requests.post(f"{self.base_url}/chat/completions", timeout=600,
                          headers={"Authorization": f"Bearer {self.key}"},
                          json={"model": self.model, "max_tokens": max_tokens, "temperature": 0.2,
                                "messages": [{"role": "system", "content": system},
                                             {"role": "user", "content": prompt}]})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]

    def ask_json(self, system: str, prompt: str, max_tokens=4000):
        jm = self.backend == "ollama"
        txt = self.ask(system, prompt, max_tokens, json_mode=jm)
        try:
            return _unwrap(parse_json(txt))
        except ValueError:
            txt = self.ask(system, prompt + "\n\nReturn ONLY valid JSON, no prose.", max_tokens, json_mode=jm)
            return _unwrap(parse_json(txt))


def _unwrap(obj):
    """JSON mode always returns an object; a list the prompt asked for may arrive as {"papers": [...]}."""
    if isinstance(obj, dict) and len(obj) == 1:
        (v,) = obj.values()
        if isinstance(v, list) and (not v or isinstance(v[0], dict)):
            return v
    return obj


def parse_json(text: str):
    text = re.sub(r"```(?:json)?", "", text)
    starts = [i for i in (text.find("{"), text.find("[")) if i >= 0]
    if not starts:
        raise ValueError("no JSON found")
    obj, _ = json.JSONDecoder().raw_decode(text[min(starts):])
    return obj


# ------------------------------------------------------------------ Ollama helpers for the Settings screen
def ollama_models(base_url=None):
    url = (base_url or OLLAMA_DEFAULT).rstrip("/").removesuffix("/v1")
    r = _LOCAL.get(f"{url}/api/tags", timeout=5)
    r.raise_for_status()
    return [{"name": m["name"], "size_gb": round(m.get("size", 0) / 1e9, 1),
             "family": (m.get("details") or {}).get("family", "")} for m in r.json().get("models", [])]


def ai_problem(llm):
    """None when the model can be used now, else a plain-language reason (checked in a few seconds)."""
    if llm is None:
        return "no AI model is set up on this computer"
    if llm.backend != "ollama":
        return None                                   # cloud models: a failed call is reported when it happens
    try:
        names = [m["name"] for m in ollama_models(llm.base_url)]
    except Exception:
        return f"Ollama isn't running at {llm.base_url} (start Ollama on this computer)"
    want = llm.model
    if not any(n == want or n == f"{want}:latest" or n.split(":")[0] == want for n in names):
        return f"the model '{want}' isn't installed in Ollama (run: ollama pull {want})"
    return None


def text_budget(settings):
    """Characters of paper text that fit the model's context window (about 3 characters per token)."""
    mc = int(settings.get("max_chars") or 120000)
    if settings.get("backend") == "ollama":
        ctx = int(settings.get("ollama_ctx") or 32768)
        return max(6000, min(mc, int(ctx * 3) - 12000))
    return mc
