"""LLM access. Local-first: Ollama by default, any OpenAI-compatible server (LM Studio, llama.cpp) also works."""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Protocol

import httpx

from .config import LLMConfig


class LLMError(RuntimeError):
    pass


class LLM(Protocol):
    def chat(self, system: str, user: str, *, schema: dict | None = None, max_tokens: int | None = None) -> str: ...
    def embed(self, texts: list[str], kind: str = "document") -> list[list[float]]: ...


_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def strip_think(text: str) -> str:
    text = _THINK.sub("", text)
    if "</think>" in text:  # unterminated opening tag from some servers
        text = text.split("</think>", 1)[1]
    return text.strip()


def parse_json(text: str) -> Any:
    """Parse the first JSON object in `text`, tolerating code fences and chatter around it."""
    text = strip_think(text)
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    start = text.find("{")
    if start < 0:
        raise LLMError(f"No JSON object in model output: {text[:200]!r}")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start : i + 1])
    raise LLMError("Unterminated JSON object in model output")


def chat_json(llm: LLM, system: str, user: str, schema: dict, *, max_tokens: int | None = None, retries: int = 1) -> dict:
    last: Exception | None = None
    for attempt in range(retries + 1):
        prompt = user if attempt == 0 else user + "\n\nReturn ONLY a single valid JSON object that follows the schema. No prose."
        raw = llm.chat(system, prompt, schema=schema, max_tokens=max_tokens)
        try:
            data = parse_json(raw)
            if isinstance(data, dict):
                return data
        except (LLMError, json.JSONDecodeError) as exc:
            last = exc
    raise LLMError(f"Model did not return valid JSON: {last}")


def _prefix(model: str, kind: str) -> str:
    if "nomic" in model.lower():
        return "search_query: " if kind == "query" else "search_document: "
    return ""


def _clip(text: str, n: int = 6000) -> str:
    return text if len(text) <= n else text[:n]


class OllamaLLM:
    def __init__(self, cfg: LLMConfig, client: httpx.Client | None = None):
        self.cfg = cfg
        self.client = client or httpx.Client(base_url=cfg.host.rstrip("/"), timeout=cfg.timeout_s)

    def _post(self, path: str, payload: dict) -> dict:
        try:
            r = self.client.post(path, json=payload)
        except httpx.HTTPError as exc:
            raise LLMError(f"Cannot reach Ollama at {self.cfg.host}: {exc}. Is `ollama serve` running?") from exc
        if r.status_code != 200:
            raise LLMError(f"Ollama {path} returned {r.status_code}: {r.text[:300]}")
        return r.json()

    def chat(self, system: str, user: str, *, schema: dict | None = None, max_tokens: int | None = None) -> str:
        options: dict[str, Any] = {"temperature": self.cfg.temperature, "num_ctx": self.cfg.num_ctx}
        if max_tokens:
            options["num_predict"] = max_tokens
        payload: dict[str, Any] = {
            "model": self.cfg.chat_model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "think": False,
            "options": options,
        }
        if schema is not None:
            payload["format"] = schema
        data = self._post("/api/chat", payload)
        return strip_think(data.get("message", {}).get("content", ""))

    def embed(self, texts: list[str], kind: str = "document") -> list[list[float]]:
        if not texts:
            return []
        prefix = _prefix(self.cfg.embed_model, kind)
        data = self._post("/api/embed", {"model": self.cfg.embed_model, "input": [prefix + _clip(t) for t in texts]})
        vecs = data.get("embeddings")
        if not vecs or len(vecs) != len(texts):
            raise LLMError("Ollama returned no embeddings; is the embedding model pulled? (ollama pull nomic-embed-text)")
        return vecs

    def installed_models(self) -> list[str]:
        try:
            r = self.client.get("/api/tags")
            return [m["name"] for m in r.json().get("models", [])]
        except (httpx.HTTPError, ValueError) as exc:
            raise LLMError(f"Cannot reach Ollama at {self.cfg.host}: {exc}") from exc


class OpenAICompatLLM:
    def __init__(self, cfg: LLMConfig, client: httpx.Client | None = None):
        self.cfg = cfg
        base = cfg.host.rstrip("/")
        if not base.endswith("/v1"):
            base += "/v1"
        headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
        self.client = client or httpx.Client(base_url=base, timeout=cfg.timeout_s, headers=headers)

    def _post(self, path: str, payload: dict) -> dict:
        try:
            r = self.client.post(path, json=payload)
        except httpx.HTTPError as exc:
            raise LLMError(f"Cannot reach {self.cfg.host}: {exc}") from exc
        if r.status_code != 200:
            raise LLMError(f"{path} returned {r.status_code}: {r.text[:300]}")
        return r.json()

    def chat(self, system: str, user: str, *, schema: dict | None = None, max_tokens: int | None = None) -> str:
        payload: dict[str, Any] = {
            "model": self.cfg.chat_model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": self.cfg.temperature,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        if schema is not None:
            payload["response_format"] = {"type": "json_schema", "json_schema": {"name": schema.get("title", "out"), "schema": schema}}
        data = self._post("/chat/completions", payload)
        return strip_think(data["choices"][0]["message"]["content"] or "")

    def embed(self, texts: list[str], kind: str = "document") -> list[list[float]]:
        if not texts:
            return []
        prefix = _prefix(self.cfg.embed_model, kind)
        data = self._post("/embeddings", {"model": self.cfg.embed_model, "input": [prefix + _clip(t) for t in texts]})
        return [row["embedding"] for row in sorted(data["data"], key=lambda r: r["index"])]


class FakeLLM:
    """Deterministic offline stand-in used by the test-suite and for `provider = "fake"` dry runs.

    Embeddings are hashed bags of words (so similar text is genuinely closer); chat output is
    built from the prompt itself. It exists to exercise the plumbing, not to judge research.
    """

    DIM = 192

    def __init__(self, cfg: LLMConfig | None = None):
        self.cfg = cfg
        self.calls: list[tuple[str, str]] = []

    def embed(self, texts: list[str], kind: str = "document") -> list[list[float]]:
        out = []
        for t in texts:
            v = [0.0] * self.DIM
            for w in re.findall(r"[a-z0-9]{3,}", t.lower()):
                h = int(hashlib.md5(w.encode()).hexdigest(), 16)
                v[h % self.DIM] += 1.0 if (h >> 8) & 1 else -1.0
                v[(h >> 16) % self.DIM] += 0.5
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / n for x in v])
        return out

    def chat(self, system: str, user: str, *, schema: dict | None = None, max_tokens: int | None = None) -> str:
        self.calls.append((system[:60], user[:60]))
        title = (schema or {}).get("title", "")
        if title == "PaperAnalysis":
            return json.dumps(self._analysis(user))
        if title == "SkepticReview":
            return json.dumps({"novelty": 5, "impact": 5, "evidence": 5, "objection": "Fake skeptic: gains may not transfer beyond the reported benchmarks."})
        if title == "PhDPitch":
            return json.dumps({"angles": [{"title": f"Fake angle {i}", "problem": "A domain problem.", "approach": "An approach.",
                                           "why_this_supervisor": "Builds on their recent work.", "first_year_plan": "Read, replicate.",
                                           "risks": "Data access.", "papers_used": []} for i in range(1, 4)]})
        if title == "TriageRerank":
            low = user.lower()
            off = any(w in low for w in ("video", "robot"))
            return json.dumps({"relevance": 3 if off else 7, "novelty": 6, "problem_clarity": 6, "kind": "new_mechanism", "off_topic": off, "note": "Fake triage note."})
        if title == "Collision":
            return json.dumps(self._collision(user))
        if title == "DigestNarrative":
            return json.dumps({"headline": "Fake digest headline", "narrative": "Fake narrative of the period."})
        return "Fake notes: " + " ".join(user.split()[:40])

    # --- helpers ---------------------------------------------------------------
    def _analysis(self, user: str) -> dict:
        title = (re.search(r"TITLE:\s*(.+)", user) or [None, "paper"])[1].strip()
        low = user.lower()
        topic = "other-ai"
        rules = [
            ("quantiz", "quantization"), ("kv cache", "kv-cache-long-context"), ("speculative", "speculative-decoding"),
            ("state space", "state-space-recurrent"), ("mamba", "state-space-recurrent"), ("mixture of experts", "mixture-of-experts"),
            ("agent", "agent-architectures"), ("memory", "agent-memory-skills"), ("neuro", "neuroscience-inspired"),
            ("on-device", "on-device-runtimes"), ("distill", "distillation-small-models"), ("thermodynamic", "physics-dynamics"),
        ]
        for needle, slug in rules:
            if needle in low:
                topic = slug
                break
        h = int(hashlib.md5(title.encode()).hexdigest(), 16)
        base = 3 + (h % 6)
        words = [w for w in re.findall(r"[a-z]{5,}", low) if w not in {"abstract", "title", "paper", "which", "these", "their", "using"}]
        concepts = list(dict.fromkeys(words))[:5] or ["general"]
        return {
            "summary": f"{title} proposes a technique and evaluates it. It reports gains over baselines.",
            "key_points": ["Introduces a new method", "Evaluates on standard benchmarks", "Reports efficiency gains"],
            "problem": f"Inference or training cost in the setting studied by {title[:40]}.",
            "mechanism": f"A mechanism described in {title[:40]} that reorganises computation.",
            "limitations": "Evaluated on limited benchmarks.",
            "primary_topic": topic,
            "secondary_topics": [],
            "concepts": concepts,
            "scores": {"novelty": base, "local_impact": base, "architecture_shift": max(1, base - 2), "agentic_leverage": max(1, base - 1),
                       "cross_domain": 4, "goal_fit": max(1, base - 1), "evidence": 5 + (h % 3)},
            "problem_evidence": "Fake evidence: a measurement shows the bottleneck.",
            "why": "Plausibly useful, details unverified (fake model).",
        }

    def _collision(self, user: str) -> dict:
        ids = re.findall(r"\[(arxiv-[0-9.]+)\]", user)
        return {
            "title": "Fake hybrid: " + " x ".join(ids[:2]),
            "pitch": "Apply the mechanism of one paper to the bottleneck of the other.",
            "insight": "The mechanism of A matches the problem of B at an abstract level.",
            "third_problem": "A different problem neither paper targets.",
            "how_it_works": ["Take mechanism A", "Plug it into B's pipeline", "Measure"],
            "first_experiment": "Reproduce B's baseline, swap in A's mechanism, compare on one GPU.",
            "why_now": "Both techniques became practical recently.",
            "risks": ["Mechanisms may not compose"],
            "novelty_check_queries": ["fake query"],
            "weakest_assumption": "That A's mechanism survives B's data regime.",
            "scores": {"novelty": 6, "feasibility": 6, "impact": 6},
            "sources": ids[:2],
        }


def make_llm(cfg: LLMConfig) -> LLM:
    provider = cfg.provider.lower()
    if provider == "ollama":
        return OllamaLLM(cfg)
    if provider in ("openai", "lmstudio", "openai-compatible"):
        return OpenAICompatLLM(cfg)
    if provider == "fake":
        return FakeLLM(cfg)
    raise LLMError(f"Unknown llm.provider '{cfg.provider}' (use ollama, openai or fake)")
