"""The collision engine: pair papers from different fields so one's *mechanism* meets the other's *problem*."""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from typing import Any

import numpy as np

from .config import Config
from .db import DB, from_blob
from .llm import LLM, LLMError, chat_json
from .memory import Memory
from .taxonomy import section_of

COLLISION_SCHEMA = {
    "title": "Collision",
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "pitch": {"type": "string"},
        "insight": {"type": "string"},
        "third_problem": {"type": "string"},
        "how_it_works": {"type": "array", "items": {"type": "string"}},
        "first_experiment": {"type": "string"},
        "why_now": {"type": "string"},
        "risks": {"type": "array", "items": {"type": "string"}},
        "novelty_check_queries": {"type": "array", "items": {"type": "string"}},
        "weakest_assumption": {"type": "string"},
        "scores": {"type": "object", "properties": {k: {"type": "number"} for k in ("novelty", "feasibility", "impact")},
                   "required": ["novelty", "feasibility", "impact"]},
        "sources": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "pitch", "insight", "third_problem", "how_it_works", "first_experiment", "risks", "scores"],
}

SYSTEM = """You are an inventive but disciplined research partner for one builder. Their method: take two pieces of research from
different fields and combine them so the hybrid solves a THIRD problem that neither paper was aimed at.
Ground rules:
- Build only on what the two summaries actually say. Never invent results, numbers or capabilities. Mark guesses as guesses.
- The interesting part is the non-obvious bridge: say what the mechanism really does at an abstract level, and why that matches the other
  side's bottleneck.
- Prefer ideas that could be tried cheaply on one consumer GPU, a laptop or a phone, and that push toward capable AI running locally,
  with lower cost and energy, or toward better agentic systems.
- Be specific about the first experiment (what to build, what to measure, what would count as failure).
- Name the weakest assumption honestly. Scores are integers 0-10 and should be sober.
- In `sources`, list the paper ids you used, e.g. ["arxiv-2512.00001", "arxiv-2512.00002"]."""


@dataclass
class Pair:
    a: str  # paper whose MECHANISM is applied
    b: str  # paper whose PROBLEM is attacked
    sim: float
    rank: float


def _existing_pairs(db: DB) -> set[frozenset[str]]:
    seen: set[frozenset[str]] = set()
    for idea in db.list_ideas(kind="collision", limit=5000):
        ids = idea.get("paper_ids") or []
        if len(ids) >= 2:
            seen.add(frozenset(ids[:2]))
    return seen


def candidate_pairs(db: DB, cfg: Config, *, k: int = 5, min_score: float | None = None, seed: int | None = None,
                    sections: tuple[str, str] | None = None, paper_id: str | None = None) -> list[Pair]:
    """Rank (mechanism of A -> problem of B) pairs. Directional similarity in a 'near but not the same' band, across fields."""
    cc = cfg.collide
    floor = cc.min_score if min_score is None else min_score
    where = f"status='analyzed' AND breakthrough_score >= {float(floor)}"
    ids_m, M = db.matrix("papers", "emb_mechanism", where)
    ids_p, P = db.matrix("papers", "emb_problem", where)
    if not ids_m or M.shape[1] != P.shape[1]:
        return []
    common = [i for i in ids_m if i in set(ids_p)]
    idx_m = {i: n for n, i in enumerate(ids_m)}
    idx_p = {i: n for n, i in enumerate(ids_p)}
    meta = {r["id"]: r for r in db.list_papers(where=where, columns="id,primary_topic,breakthrough_score,is_wildcard")}
    done = _existing_pairs(db)
    rng = random.Random(seed)
    pairs: list[Pair] = []
    for a in common:
        for b in common:
            if a == b or frozenset((a, b)) in done:
                continue
            if paper_id and paper_id not in (a, b):
                continue
            sa, sb = section_of(meta[a]["primary_topic"]), section_of(meta[b]["primary_topic"])
            if cc.cross_section_only and sa == sb:
                continue
            if sections and not ({sa, sb} == set(sections)):
                continue
            sim = float(M[idx_m[a]] @ P[idx_p[b]])
            if not (cc.min_sim <= sim <= cc.max_sim):
                continue
            quality = (meta[a]["breakthrough_score"] + meta[b]["breakthrough_score"]) / 20.0
            wildcard_bonus = 0.08 if (meta[a]["is_wildcard"] or meta[b]["is_wildcard"]) else 0.0
            rank = sim * 0.6 + quality * 0.4 + wildcard_bonus + rng.random() * 0.05  # a little noise = variety between runs
            pairs.append(Pair(a, b, round(sim, 3), rank))
    pairs.sort(key=lambda p: -p.rank)
    # one pairing per unordered pair (keep the stronger direction)
    out, used = [], set()
    for p in pairs:
        key = frozenset((p.a, p.b))
        if key in used:
            continue
        used.add(key)
        out.append(p)
        if len(out) >= k:
            break
    return out


def _paper_block(p: dict[str, Any], role: str) -> str:
    kp = "\n".join(f"  - {x}" for x in (p.get("key_points") or []))
    return (f"[{p['id']}] ({role}) {p['title']}\n  Field: {p.get('primary_topic')}\n  Summary: {p.get('summary')}\n"
            f"  Problem it attacks: {p.get('problem')}\n  Core mechanism: {p.get('mechanism')}\n  Limitations: {p.get('limitations')}\n"
            f"  Key points:\n{kp}")


def brief(db: DB, a_id: str, b_id: str, target: str | None = None) -> str:
    """The raw material for a collision as plain text. MCP clients (e.g. Claude) can ideate from this directly."""
    a, b = db.get_paper(a_id), db.get_paper(b_id)
    if not a or not b:
        raise KeyError("unknown paper id")
    text = (_paper_block(a, "supplies the MECHANISM") + "\n\n" + _paper_block(b, "supplies the PROBLEM") + "\n")
    if target:
        text += f"\nTARGET PROBLEM THE BUILDER CARES ABOUT: {target}\n"
    return text


def idea_markdown(data: dict[str, Any]) -> str:
    def bullets(items: list[str] | None) -> str:
        return "\n".join(f"- {x}" for x in (items or []))
    s = data.get("scores") or {}
    return (
        f"**Pitch.** {data.get('pitch', '')}\n\n**The bridge.** {data.get('insight', '')}\n\n"
        f"**Third problem it could solve.** {data.get('third_problem', '')}\n\n**How it would work**\n{bullets(data.get('how_it_works'))}\n\n"
        f"**First experiment.** {data.get('first_experiment', '')}\n\n**Why now.** {data.get('why_now', '')}\n\n"
        f"**Risks**\n{bullets(data.get('risks'))}\n\n**Weakest assumption.** {data.get('weakest_assumption', '')}\n\n"
        f"**Check prior art with:** {', '.join(data.get('novelty_check_queries') or [])}\n\n"
        f"_Self-scores: novelty {s.get('novelty')}, feasibility {s.get('feasibility')}, impact {s.get('impact')}. Treat as hypotheses._"
    )


def make_collision(db: DB, llm: LLM, a_id: str, b_id: str, *, target: str | None = None, interests: list[str] | None = None) -> dict[str, Any]:
    user = brief(db, a_id, b_id, target)
    if interests:
        user += "\nWHAT THE BUILDER CARES ABOUT (from memory):\n" + "\n".join(f"- {i}" for i in interests[:5]) + "\n"
    user += ("\nTask: propose ONE hybrid. Apply the mechanism of the first paper to the problem of the second (or the reverse if it "
             "is clearly stronger). Then name a third, different problem the hybrid could unlock.")
    data = chat_json(llm, SYSTEM, user, COLLISION_SCHEMA, max_tokens=1300)
    data["sources"] = [a_id, b_id]
    s = data.get("scores") or {}
    data["scores"] = {k: max(0, min(10, int(float(s.get(k, 0) or 0)))) for k in ("novelty", "feasibility", "impact")}
    return data


def save_collision(db: DB, llm: LLM, a_id: str, b_id: str, data: dict[str, Any], *, target: str | None = None) -> dict[str, Any]:
    a, b = db.get_paper(a_id), db.get_paper(b_id)
    idea_id = "idea-" + hashlib.sha1(("|".join(sorted([a_id, b_id])) + (target or "")).encode()).hexdigest()[:10]
    body = idea_markdown(data)
    emb = None
    try:
        emb = llm.embed([f"{data.get('title','')}. {data.get('pitch','')}"])[0]
    except LLMError:
        pass
    tags = sorted({t for t in (a["primary_topic"], b["primary_topic"]) if t})
    if target:
        tags.append("targeted")
    idea = {"id": idea_id, "title": data.get("title") or f"{a['title'][:40]} x {b['title'][:40]}", "kind": "collision", "body": body,
            "data": {**data, "target": target}, "paper_ids": [a_id, b_id], "tags": tags, "status": "new", "emb": emb}
    db.save_idea(idea)
    return db.get_idea(idea_id)  # type: ignore[return-value]


def run_collisions(db: DB, llm: LLM, cfg: Config, *, n: int | None = None, seed: int | None = None, progress=lambda m: None) -> list[dict[str, Any]]:
    n = cfg.collide.ideas_per_run if n is None else n
    mem = Memory(db, llm)
    interests = [m["content"] for m in db.list_memory("interest", limit=6)]
    made = []
    for pair in candidate_pairs(db, cfg, k=n, seed=seed):
        progress(f"Colliding {pair.a} (mechanism) x {pair.b} (problem), sim {pair.sim}")
        try:
            data = make_collision(db, llm, pair.a, pair.b, interests=interests)
        except LLMError as exc:
            progress(f"  skipped: {exc}")
            continue
        made.append(save_collision(db, llm, pair.a, pair.b, data))
    return made


def collide_for_target(db: DB, llm: LLM, cfg: Config, target: str, *, n: int = 2, progress=lambda m: None) -> list[dict[str, Any]]:
    """Aim the engine at a problem you care about, e.g. 'run a Claude-class model on a phone'."""
    qv = np.asarray(llm.embed([target], kind="query")[0], dtype=np.float32)
    near_problem = db.nearest("papers", "emb_problem", qv, k=8, where="status='analyzed'")
    near_mech = db.nearest("papers", "emb_mechanism", qv, k=12, where="status='analyzed'")
    sec = {r["id"]: section_of(r["primary_topic"]) for r in db.list_papers(where="status='analyzed'", columns="id,primary_topic")}
    done = _existing_pairs(db)
    combos: list[tuple[float, str, str]] = []
    for pid, ps in near_problem:           # B: shares the target's problem
        for mid, ms in near_mech:          # A: offers a mechanism in a different field
            if pid == mid or frozenset((pid, mid)) in done:
                continue
            if sec.get(pid) == sec.get(mid):
                continue
            combos.append((ps + ms, mid, pid))
    combos.sort(reverse=True)
    interests = [m["content"] for m in db.list_memory("interest", limit=6)]
    made, used = [], set()
    for _, a, b in combos:
        if frozenset((a, b)) in used:
            continue
        used.add(frozenset((a, b)))
        progress(f"Target collision: {a} x {b}")
        try:
            data = make_collision(db, llm, a, b, target=target, interests=interests)
        except LLMError as exc:
            progress(f"  skipped: {exc}")
            continue
        made.append(save_collision(db, llm, a, b, data, target=target))
        if len(made) >= n:
            break
    return made
