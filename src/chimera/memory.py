"""Agentic memory layer: durable, searchable notes about the builder's interests, decisions and insights.

Both the pipeline (to personalise triage) and the MCP server (so Claude remembers across sessions) use it.
"""
from __future__ import annotations

import hashlib
import re
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np

from .db import DB, from_blob
from .llm import LLM, LLMError

KINDS = {"interest", "avoid", "insight", "decision", "fact", "preference", "todo"}


def _hash_id(kind: str, content: str) -> str:
    return "mem-" + hashlib.sha1(f"{kind}\n{content}".encode()).hexdigest()[:12]


class Memory:
    def __init__(self, db: DB, llm: LLM):
        self.db = db
        self.llm = llm

    def add(self, kind: str, content: str, *, tags: list[str] | None = None, source: str | None = None,
            importance: float = 0.5, stable_id: bool = False) -> str:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {sorted(KINDS)}")
        content = content.strip()
        if not content:
            raise ValueError("content is empty")
        mem_id = _hash_id(kind, content) if stable_id else "mem-" + uuid.uuid4().hex[:12]
        emb = None
        try:
            emb = self.llm.embed([content], kind="document")[0]
        except LLMError:
            pass  # stored without a vector; `chimera reembed` fills it in later
        self.db.save_memory({
            "id": mem_id, "kind": kind, "content": content, "tags": tags or [], "source": source,
            "importance": float(importance), "emb": emb, "created_at": time.time(),
        })
        return mem_id

    def search(self, query: str, k: int = 8, kind: str | None = None) -> list[dict[str, Any]]:
        try:
            qv = np.asarray(self.llm.embed([query], kind="query")[0], dtype=np.float32)
        except LLMError:
            qv = None
        where, params = ("kind=?", [kind]) if kind else ("1=1", [])
        if qv is not None:
            hits = self.db.nearest("memory", "emb", qv, k=k, where=where, params=params)
            by_id = {m["id"]: m for m in self.db.list_memory(kind, limit=1000)}
            return [{**by_id[i], "similarity": round(s, 3)} for i, s in hits if i in by_id]
        words = set(re.findall(r"[a-z0-9]{3,}", query.lower()))
        scored = []
        for m in self.db.list_memory(kind, limit=1000):
            overlap = len(words & set(re.findall(r"[a-z0-9]{3,}", m["content"].lower())))
            if overlap:
                scored.append((overlap, m))
        scored.sort(key=lambda t: -t[0])
        return [m for _, m in scored[:k]]

    def interest_vectors(self) -> np.ndarray:
        ids, mat = self.db.matrix("memory", "emb", "kind='interest'")
        return mat

    def avoid_vectors(self) -> np.ndarray:
        ids, mat = self.db.matrix("memory", "emb", "kind='avoid'")
        return mat

    def seed_from_profile(self, path: Path) -> int:
        """Load bullet lines of the profile file as stable 'interest' memories (idempotent)."""
        if not path.exists():
            return 0
        added = 0
        existing = {m["id"] for kind in ("interest", "avoid") for m in self.db.list_memory(kind, limit=5000)}
        kind = "interest"
        for line in path.read_text(encoding="utf-8").splitlines():
            h = re.match(r"^\s*#{1,6}\s+(.*\S)\s*$", line)
            if h:  # a heading like "Not interested" or "Avoid" switches the following bullets to the avoid list
                kind = "avoid" if re.search(r"not interested|avoid|exclude|ignore", h.group(1), re.I) else "interest"
                continue
            m = re.match(r"^\s*[-*]\s+(.*\S)\s*$", line)
            if not m:
                continue
            text = m.group(1)
            if _hash_id(kind, text) in existing:
                continue
            self.add(kind, text, source="profile", importance=0.8, stable_id=True)
            added += 1
        return added

    def backfill_embeddings(self) -> int:
        n = 0
        for m in self.db.list_memory(limit=5000):
            if from_blob(self.db.conn.execute("SELECT emb FROM memory WHERE id=?", (m["id"],)).fetchone()["emb"]) is None:
                vec = self.llm.embed([m["content"]])[0]
                self.db.conn.execute("UPDATE memory SET emb=? WHERE id=?", (np.asarray(vec, dtype=np.float32).tobytes(), m["id"]))
                n += 1
        self.db.conn.commit()
        self.db._matrix_cache.clear()
        return n
