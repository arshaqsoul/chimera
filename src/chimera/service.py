"""One facade over the knowledge base. The CLI, REST API and MCP server all call this, so they behave identically."""
from __future__ import annotations

import time
import uuid
from datetime import date, timedelta
from typing import Any

import numpy as np

from . import collide as collide_mod
from . import digest as digest_mod
from .config import Config, load_config
from .db import DB
from .llm import LLM, LLMError, make_llm
from .memory import Memory
from .taxonomy import SECTIONS, TOPICS, TOPIC_BY_SLUG, section_of

IDEA_STATUSES = {"new", "exploring", "promising", "parked", "dropped", "built"}


def brief(p: dict[str, Any], *, full: bool = False) -> dict[str, Any]:
    out = {
        "id": p["id"], "title": p["title"], "published": (p.get("published_at") or "")[:10], "score": p.get("breakthrough_score"),
        "topic": p.get("primary_topic"), "summary": p.get("summary") or (p.get("abstract") or "")[:400], "why": p.get("why"),
        "url": p.get("landing_url"), "upvotes": p.get("upvotes"), "analyzed": p.get("status") == "analyzed",
        "concepts": p.get("concepts") or [],
    }
    if full:
        out.update({
            "authors": p.get("authors"), "abstract": p.get("abstract"), "key_points": p.get("key_points"), "problem": p.get("problem"), "problem_evidence": p.get("problem_evidence"), "triage_kind": p.get("triage_kind"),
            "mechanism": p.get("mechanism"), "limitations": p.get("limitations"), "critique": p.get("critique"), "scores": p.get("scores"),
            "github_repo": p.get("github_repo"), "github_stars": p.get("github_stars"), "topics": p.get("topics"),
            "categories": p.get("categories"), "pdf_url": p.get("pdf_url"), "markdown_available": bool(p.get("md_path")),
        })
    return out


class Chimera:
    def __init__(self, cfg: Config | None = None, *, llm: LLM | None = None, db: DB | None = None):
        self.cfg = cfg or load_config()
        self.db = db or DB(self.cfg.db_path)
        self.llm = llm or make_llm(self.cfg.llm)
        self.memory = Memory(self.db, self.llm)

    def initialise(self) -> dict[str, Any]:
        """Create this profile's folders and seed its memory from interests.md (embedding needs the model server)."""
        for d in (self.cfg.data_path, self.cfg.markdown_path, self.cfg.vault_path):
            d.mkdir(parents=True, exist_ok=True)
        # First run of the default profile: start from the shipped examples (your own copies are git-ignored).
        for target in (self.cfg.profile_path, self.cfg.root / self.cfg.scout.background_file):
            example = target.with_name(target.stem + ".example" + target.suffix)
            if not target.exists() and example.exists():
                target.write_bytes(example.read_bytes())
        try:
            return {"seeded": self.memory.seed_from_profile(self.cfg.profile_path), "error": None}
        except LLMError as exc:
            return {"seeded": 0, "error": str(exc)}

    # ----------------------------------------------------------------- search
    def search(self, query: str, *, topic: str | None = None, since_days: int | None = None, min_score: float | None = None,
               limit: int = 10, analyzed_only: bool = False) -> list[dict[str, Any]]:
        """Hybrid keyword (BM25) + semantic search fused with reciprocal-rank fusion."""
        fts = [pid for pid, _ in self.db.search_fts(query, limit=100)]
        sem: list[str] = []
        try:
            qv = np.asarray(self.llm.embed([query], kind="query")[0], dtype=np.float32)
            sem = [pid for pid, _ in self.db.nearest("papers", "emb_abstract", qv, k=100)]
        except LLMError:
            pass  # embedding server down: keyword search still works
        scores: dict[str, float] = {}
        for ranking in (fts, sem):
            for rank, pid in enumerate(ranking):
                scores[pid] = scores.get(pid, 0.0) + 1.0 / (60 + rank)
        out = []
        cutoff = None
        if since_days:
            cutoff = (date.today() - timedelta(days=since_days)).isoformat()
        for pid, _ in sorted(scores.items(), key=lambda t: -t[1]):
            p = self.db.get_paper(pid)
            if not p:
                continue
            if topic and topic not in (p.get("topics") or []) and section_of(p.get("primary_topic")) != topic:
                continue
            if analyzed_only and p["status"] != "analyzed":
                continue
            if min_score is not None and (p.get("breakthrough_score") or 0) < min_score:
                continue
            if cutoff and (p.get("published_at") or "")[:10] < cutoff:
                continue
            out.append(brief(p))
            if len(out) >= limit:
                break
        return out

    def get_paper(self, ref: str, *, include_markdown: bool = False, max_chars: int = 30000) -> dict[str, Any] | None:
        pid = self.db.resolve_paper_id(ref)
        if not pid:
            return None
        p = self.db.get_paper(pid)
        out = brief(p, full=True)
        out["ideas"] = [{"id": i["id"], "title": i["title"], "status": i["status"]} for i in self.db.list_ideas(limit=500) if pid in (i["paper_ids"] or [])]
        out["related"] = self.related(pid, k=5)
        if include_markdown and p.get("md_path"):
            try:
                text = open(p["md_path"], encoding="utf-8").read()
                out["markdown"] = text[:max_chars]
                out["markdown_truncated"] = len(text) > max_chars
            except OSError:
                out["markdown"] = None
        return out

    def related(self, ref: str, k: int = 6) -> list[dict[str, Any]]:
        pid = self.db.resolve_paper_id(ref)
        if not pid:
            return []
        from .db import from_blob
        row = self.db.conn.execute("SELECT emb_abstract FROM papers WHERE id=?", (pid,)).fetchone()
        v = from_blob(row["emb_abstract"]) if row else None
        if v is None:
            return []
        out = []
        for oid, sim in self.db.nearest("papers", "emb_abstract", v, k=k, exclude={pid}):
            p = self.db.get_paper(oid)
            if p:
                out.append({**brief(p), "similarity": round(sim, 3)})
        return out

    def recent(self, *, days: int = 7, min_score: float = 0.0, limit: int = 15, topic: str | None = None) -> list[dict[str, Any]]:
        cutoff = time.time() - days * 86400
        rows = self.db.list_papers(where="status='analyzed' AND analyzed_at >= ? AND breakthrough_score >= ?",
                                   params=[cutoff, min_score], order="breakthrough_score DESC", limit=limit * 3)
        if topic:
            rows = [r for r in rows if topic in (r.get("topics") or []) or section_of(r.get("primary_topic")) == topic]
        return [brief(r) for r in rows[:limit]]

    def whats_new(self, *, consumer: str = "default", mark_seen: bool = True, limit: int = 25) -> dict[str, Any]:
        """Papers analysed since this consumer last asked. Lets an assistant stay 'aware' across sessions."""
        key = f"cursor:{consumer}"
        since = float(self.db.get_meta(key, "0") or 0)
        rows = self.db.list_papers(where="status='analyzed' AND analyzed_at > ?", params=[since], order="breakthrough_score DESC", limit=limit)
        total = self.db.count_papers("status='analyzed' AND analyzed_at > ?", [since])
        if mark_seen:
            self.db.set_meta(key, str(time.time()))
        return {"since": since or None, "new_count": total, "papers": [brief(r) for r in rows],
                "threshold": self.cfg.analysis.breakthrough_threshold}

    # ------------------------------------------------------------------ meta
    def stats(self) -> dict[str, Any]:
        db = self.db
        by_status = {r[0]: r[1] for r in db.conn.execute("SELECT status, COUNT(*) FROM papers GROUP BY status")}
        return {
            "papers": db.count_papers(), "by_status": by_status,
            "breakthroughs": db.count_papers("status='analyzed' AND breakthrough_score >= ?", [self.cfg.analysis.breakthrough_threshold]),
            "ideas": len(db.list_ideas(limit=100000)), "memories": len(db.list_memory(limit=100000)),
            "digests": len(db.list_digests()), "chat_model": self.cfg.llm.chat_model, "embed_model": self.cfg.llm.embed_model,
            "last_analysed": db.conn.execute("SELECT MAX(analyzed_at) FROM papers").fetchone()[0],
        }

    def topics(self) -> list[dict[str, Any]]:
        counts = {r[0]: r[1] for r in self.db.conn.execute("SELECT primary_topic, COUNT(*) FROM papers WHERE status='analyzed' GROUP BY primary_topic")}
        return [{"slug": t.slug, "section": t.section, "label": t.label, "description": t.description, "papers": counts.get(t.slug, 0)} for t in TOPICS]

    # --------------------------------------------------------------- collisions
    def find_collisions(self, *, k: int = 5, target: str | None = None, sections: tuple[str, str] | None = None,
                        paper: str | None = None, with_brief: bool = True) -> list[dict[str, Any]]:
        """Candidate (mechanism A -> problem B) pairs WITHOUT calling the local model. For assistants who will do the ideating."""
        pid = self.db.resolve_paper_id(paper) if paper else None
        pairs = collide_mod.candidate_pairs(self.db, self.cfg, k=k, sections=sections, paper_id=pid)
        out = []
        for pr in pairs:
            a, b = self.db.get_paper(pr.a), self.db.get_paper(pr.b)
            item = {"mechanism_from": brief(a), "problem_from": brief(b), "similarity": pr.sim}
            if with_brief:
                item["brief"] = collide_mod.brief(self.db, pr.a, pr.b, target)
            out.append(item)
        return out

    def collide(self, a: str | None = None, b: str | None = None, *, target: str | None = None, n: int = 1) -> list[dict[str, Any]]:
        """Generate hybrid ideas with the local model and save them."""
        if a and b:
            ida, idb = self.db.resolve_paper_id(a), self.db.resolve_paper_id(b)
            if not ida or not idb:
                raise KeyError("unknown paper id")
            interests = [m["content"] for m in self.db.list_memory("interest", limit=6)]
            data = collide_mod.make_collision(self.db, self.llm, ida, idb, target=target, interests=interests)
            return [collide_mod.save_collision(self.db, self.llm, ida, idb, data, target=target)]
        if a and not b:  # one paper given: find its best unexplored cross-field partner(s)
            ida = self.db.resolve_paper_id(a)
            if not ida:
                raise KeyError(a)
            interests = [m["content"] for m in self.db.list_memory("interest", limit=6)]
            made = []
            for pair in collide_mod.candidate_pairs(self.db, self.cfg, k=n, paper_id=ida):
                data = collide_mod.make_collision(self.db, self.llm, pair.a, pair.b, target=target, interests=interests)
                made.append(collide_mod.save_collision(self.db, self.llm, pair.a, pair.b, data, target=target))
            return made
        if target:
            return collide_mod.collide_for_target(self.db, self.llm, self.cfg, target, n=n)
        return collide_mod.run_collisions(self.db, self.llm, self.cfg, n=n)

    # ------------------------------------------------------------------- ideas
    def save_idea(self, title: str, body: str, *, paper_ids: list[str] | None = None, tags: list[str] | None = None,
                  kind: str = "user", status: str = "new") -> dict[str, Any]:
        ids = [self.db.resolve_paper_id(p) or p for p in (paper_ids or [])]
        if status not in IDEA_STATUSES:
            raise ValueError(f"status must be one of {sorted(IDEA_STATUSES)}")
        emb = None
        try:
            emb = self.llm.embed([f"{title}. {body[:800]}"])[0]
        except LLMError:
            pass
        idea_id = "idea-" + uuid.uuid4().hex[:10]
        self.db.save_idea({"id": idea_id, "title": title.strip(), "kind": kind, "body": body, "paper_ids": ids,
                           "tags": tags or [], "status": status, "emb": emb, "data": {}})
        return self.db.get_idea(idea_id)  # type: ignore[return-value]

    def update_idea(self, idea_id: str, **fields: Any) -> dict[str, Any]:
        allowed = {"title", "body", "status", "rating", "notes", "tags"}
        bad = set(fields) - allowed
        if bad:
            raise ValueError(f"cannot update {sorted(bad)}")
        if "status" in fields and fields["status"] not in IDEA_STATUSES:
            raise ValueError(f"status must be one of {sorted(IDEA_STATUSES)}")
        if "rating" in fields and fields["rating"] is not None and not 0 <= int(fields["rating"]) <= 5:
            raise ValueError("rating must be 0-5")
        if not self.db.get_idea(idea_id):
            raise KeyError(idea_id)
        self.db.update_idea(idea_id, **fields)
        return self.db.get_idea(idea_id)  # type: ignore[return-value]

    def list_ideas(self, status: str | None = None, kind: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        return self.db.list_ideas(status=status, kind=kind, limit=limit)

    def search_ideas(self, query: str, k: int = 8) -> list[dict[str, Any]]:
        try:
            qv = np.asarray(self.llm.embed([query], kind="query")[0], dtype=np.float32)
        except LLMError:
            return []
        hits = self.db.nearest("ideas", "emb", qv, k=k)
        return [{**(self.db.get_idea(i) or {}), "similarity": round(s, 3)} for i, s in hits]

    # ------------------------------------------------------------ supervisor scout
    def scout_sync(self, http, only: str | None = None, progress=lambda m: None) -> dict[str, int]:
        from . import scout
        return scout.sync(self.db, self.llm, self.cfg, http, only=only, progress=progress)

    def scout_match(self, domain: str | None = None) -> list[dict[str, Any]]:
        from . import scout
        return scout.match(self.db, self.llm, self.cfg, domain=domain)

    def scout_pitch(self, supervisor: str, domain: str | None = None, n: int = 3) -> list[dict[str, Any]]:
        from . import scout
        return scout.pitch(self.db, self.llm, self.cfg, supervisor, domain=domain, n=n)

    def scout_pitches(self, supervisor: str | None = None) -> list[dict[str, Any]]:
        from . import scout
        return scout.list_pitches(self.db, supervisor)
