"""The daily pipeline: ingest -> embed -> triage -> parse -> analyse -> embed again."""
from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

import httpx
import numpy as np

from . import parse as parse_mod
from .analyze import analyze_paper, community_signal
from .config import Config
from .db import DB, normalize_rows
from .llm import LLM, LLMError
from .memory import Memory
from .sources import arxiv as arxiv_src
from .sources import hf as hf_src
from .taxonomy import section_of

log = logging.getLogger("chimera")
Progress = Callable[[str], None]


def _noop(_: str) -> None:
    pass


def embed_batched(llm: LLM, texts: list[str], kind: str = "document", batch: int = 16) -> list[list[float]]:
    out: list[list[float]] = []
    for i in range(0, len(texts), batch):
        out.extend(llm.embed(texts[i : i + batch], kind=kind))
    return out


# ------------------------------------------------------------------ ingest
def ingest(db: DB, cfg: Config, http: httpx.Client, *, days: int | None = None, progress: Progress = _noop,
           sleep: Callable[[float], None] = time.sleep) -> dict[str, int]:
    days = days or cfg.arxiv.lookback_days
    since = arxiv_src.lookback_start(days)
    stats = {"arxiv": 0, "wildcard": 0, "hf": 0, "new": 0}
    seen: set[str] = set()
    if not cfg.arxiv.collect:
        progress("This profile does not collect new papers (arxiv.collect = false).")
        return stats

    def safely(label: str, fetch) -> list[dict[str, Any]]:
        """One source failing (rate limit, network) must not lose the rest of the run."""
        try:
            return fetch()
        except httpx.HTTPError as exc:
            progress(f"{label} skipped: {exc}. Try again later; papers already fetched are kept.")
            return []

    def add(papers: list[dict[str, Any]], key: str) -> None:
        for p in papers:
            if not p.get("title") or not p.get("published_at"):
                continue
            if db.upsert_paper(p):
                stats["new"] += 1
            seen.add(p["id"])
            stats[key] += 1

    progress(f"arXiv: {len(cfg.arxiv.categories)} core categories, last {days} days")
    add(safely("arXiv core", lambda: arxiv_src.harvest(http, cfg.arxiv.categories, since, terms=cfg.arxiv.terms or None,
                                                       max_total=cfg.arxiv.max_results_per_query, delay_s=cfg.arxiv.request_delay_s, sleep=sleep)), "arxiv")
    if cfg.arxiv.wildcard_categories:
        sleep(cfg.arxiv.request_delay_s)
        progress("arXiv: cross-domain wildcard categories")
        add(safely("arXiv wildcards", lambda: arxiv_src.harvest(http, cfg.arxiv.wildcard_categories, since, terms=cfg.arxiv.wildcard_terms,
                                                                wildcard=True, max_total=cfg.arxiv.max_results_per_query,
                                                                delay_s=cfg.arxiv.request_delay_s, sleep=sleep)), "wildcard")

    progress("Hugging Face Daily Papers (popularity + code links)" if cfg.arxiv.use_hf else "Hugging Face skipped by this profile")
    today_utc = datetime.now(timezone.utc).date()  # HF and arXiv publish by UTC date, not the user's local date
    for offset in range(days + 1 if cfg.arxiv.use_hf else 0):
        day = today_utc - timedelta(days=offset)
        try:
            items = hf_src.daily_papers(http, day)
        except httpx.HTTPError as exc:
            log.warning("HF daily papers %s failed: %s", day, exc)
            continue
        for item in items:
            item.setdefault("categories", [])
            item["is_wildcard"] = 0
            if not item.get("published_at"):
                item["published_at"] = datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc).isoformat()
            if db.upsert_paper(item):
                stats["new"] += 1
            seen.add(item["id"])
            stats["hf"] += 1
    return stats


def embed_abstracts(db: DB, llm: LLM, progress: Progress = _noop) -> int:
    rows = db.list_papers(where="emb_abstract IS NULL AND abstract IS NOT NULL", columns="id,title,abstract", order="published_at DESC")
    if not rows:
        return 0
    progress(f"Embedding {len(rows)} abstracts")
    vecs = embed_batched(llm, [f"{r['title']}. {r['abstract']}" for r in rows])
    for r, v in zip(rows, vecs):
        db.update_paper(r["id"], emb_abstract=np.asarray(v, dtype=np.float32))
    return len(rows)


# ------------------------------------------------------------------ triage
def _kw_boost(paper: dict[str, Any], terms: list[str]) -> float:
    text = f"{paper['title']} {paper.get('abstract') or ''}".lower()
    hits = sum(1 for t in terms if re.search(r"\b" + re.escape(t.lower()), text))
    return min(0.2, 0.04 * hits)


KINDS = ["problem_and_solution", "new_mechanism", "problem_diagnosis", "practice_or_standard", "harness_or_eval",
         "application", "benchmark_or_dataset", "survey", "other"]

RERANK_SCHEMA = {
    "title": "TriageRerank",
    "type": "object",
    "properties": {
        "relevance": {"type": "number"},
        "novelty": {"type": "number"},
        "problem_clarity": {"type": "number"},
        "kind": {"type": "string", "enum": KINDS},
        "off_topic": {"type": "boolean"},
        "note": {"type": "string"},
    },
    "required": ["relevance", "novelty", "problem_clarity", "kind", "off_topic", "note"],
}

RERANK_SYSTEM = """You are a strict research triage assistant for one person. Judge a paper from its title and abstract only.

THE READER'S GOAL:
{goal}

Score harshly; most papers deserve 2-5.
- relevance 0-10: how directly it advances the reader's goal. A paper that merely uses a buzzword from the goal in an unrelated application scores low.
- novelty 0-10: a genuinely new mechanism, idea or finding scores high; incremental gains, benchmarks and applications score low.
- problem_clarity 0-10: does the abstract identify a real, important problem or bottleneck AND give evidence that it matters (a measurement,
  failure analysis, user study, cost or latency number)? High when the need is demonstrated, not just asserted. Papers that show why something
  was needed and then deliver the fix score highest.
- kind, exactly one of: problem_and_solution (diagnoses a real problem with evidence and builds a fix), new_mechanism, problem_diagnosis
  (exposes a problem, no fix yet), practice_or_standard (guidelines, protocols, process, governance, design patterns for using AI well),
  harness_or_eval (evaluation methodology, harness or testing design), application (existing methods applied to a domain),
  benchmark_or_dataset, survey, other.
- off_topic: true if it belongs to a domain the reader excluded (listed below).
For a cross-domain wildcard paper, relevance means: could its core mechanism be transplanted into the reader's field to solve a problem there?
note: one short sentence (max 20 words) saying why."""


def _clamp10(x: Any) -> float:
    try:
        return max(0.0, min(10.0, float(x)))
    except (TypeError, ValueError):
        return 0.0


def _rerank(db: DB, llm: LLM, cfg: Config, mem: Memory, progress: Progress) -> int:
    """Stage 2: a local LLM judges relevance and novelty for the best embedding candidates."""
    from .llm import chat_json

    t = cfg.triage
    todo = db.list_papers(where="status='indexed' AND triage_score IS NOT NULL AND triage_llm=0", order="triage_score DESC")
    main = [p for p in todo if not p["is_wildcard"]][: t.rerank_pool]
    wild = [p for p in todo if p["is_wildcard"]][: t.rerank_wildcard_pool]
    pool = main + wild
    if not pool:
        return 0
    interests = [m["content"] for m in db.list_memory("interest", limit=60)]
    avoids = [m["content"] for m in db.list_memory("avoid", limit=60)]
    system = RERANK_SYSTEM.replace("{goal}", cfg.profile.goal) + "\n\nTheir interests:\n- " + "\n- ".join(interests[:40])
    system += "\n\nExcluded domains (not interested):\n- " + ("\n- ".join(avoids) if avoids else "(none)")
    done = 0
    for i, p in enumerate(pool, 1):
        user = f"{'CROSS-DOMAIN WILDCARD' if p['is_wildcard'] else 'Paper'}\nTitle: {p['title']}\nAbstract: {(p.get('abstract') or '')[:2200]}"
        try:
            r = chat_json(llm, system, user, RERANK_SCHEMA, max_tokens=220)
        except LLMError as exc:
            if "Cannot reach" in str(exc):
                progress("LLM unreachable during re-ranking; using embedding scores for the rest.")
                break
            continue  # one bad answer: leave this paper on its embedding score and move on
        rel, nov, clar = _clamp10(r.get("relevance")), _clamp10(r.get("novelty")), _clamp10(r.get("problem_clarity"))
        kind = r.get("kind") if r.get("kind") in KINDS else "other"
        score = (0.5 * rel + 0.25 * nov + 0.25 * clar) / 10.0
        score *= float(t.kind_weights.get(kind, 1.0))       # profile decides what kinds of papers it values
        if r.get("off_topic"):
            score *= 0.3
        score += t.community_weight * community_signal(p.get("upvotes"), p.get("github_stars"))
        db.update_paper(p["id"], triage_relevance=rel, triage_novelty=nov, triage_kind=kind, triage_note=str(r.get("note") or "")[:200],
                        triage_llm=1, triage_score=round(score, 4) if not r.get("off_topic") else round(min(score, 0.3), 4))
        done += 1
        if i % 10 == 0 or i == len(pool):
            progress(f"Re-ranking: {i}/{len(pool)}")
    return done


def triage(db: DB, llm: LLM, cfg: Config, progress: Progress = _noop) -> dict[str, int]:
    """Stage 1: cheap embedding score against your interests. Stage 2: local-LLM relevance/novelty check. Then pick."""
    t = cfg.triage
    mem = Memory(db, llm)
    mem.seed_from_profile(cfg.profile_path)
    interests = mem.interest_vectors()
    avoids = mem.avoid_vectors()
    rows = db.list_papers(where="status='indexed' AND triage_score IS NULL AND emb_abstract IS NOT NULL", order="published_at DESC")
    if rows:
        from .db import from_blob
        for p in rows:
            v = from_blob(db.conn.execute("SELECT emb_abstract FROM papers WHERE id=?", (p["id"],)).fetchone()[0])
            sim = bad = 0.0
            if v is not None:
                unit = v / (np.linalg.norm(v) or 1.0)
                if interests.size and interests.shape[1] == v.shape[0]:
                    sim = float(np.mean(np.sort(interests @ unit)[::-1][:3]))
                if avoids.size and avoids.shape[1] == v.shape[0]:
                    bad = float(np.max(avoids @ unit))
            score = sim + _kw_boost(p, t.boost_terms) + t.community_weight * community_signal(p.get("upvotes"), p.get("github_stars"))
            score -= t.avoid_weight * max(0.0, bad - sim)  # closer to an excluded topic than to your interests
            db.update_paper(p["id"], triage_score=round(score, 4))

    reranked = _rerank(db, llm, cfg, mem, progress) if t.rerank else 0

    pending = db.list_papers(where="status='indexed' AND triage_score IS NOT NULL", order="triage_score DESC")
    if t.rerank:  # only papers the LLM actually judged can be picked; the rest stay searchable but unread
        pending = [p for p in pending if p.get("triage_llm") and (p.get("triage_relevance") or 0) >= t.min_relevance]
    already = db.count_papers("status IN ('selected','parsed')")
    budget = max(0, t.deep_per_run - already)
    chosen: list[str] = []
    main = [p for p in pending if not p["is_wildcard"]]
    wild = [p for p in pending if p["is_wildcard"]]
    chosen += [p["id"] for p in wild[: t.wildcards_per_run]]
    chosen += [p["id"] for p in main[: max(0, budget - len(chosen))]]
    for p in pending:  # community-validated papers that are also on topic always get read
        if p["id"] not in chosen and (p.get("upvotes") or 0) >= t.min_upvotes_auto_select:
            chosen.append(p["id"])
    for pid in chosen:
        db.update_paper(pid, status="selected")
    progress(f"Triage: {len(rows)} newly scored, {reranked} judged by the LLM, {len(chosen)} selected for deep reading")
    return {"scored": len(rows), "reranked": reranked, "selected": len(chosen)}


def retriage(db: DB) -> int:
    """Forget old triage results for papers not yet read, so the next triage re-scores them with the current settings."""
    with db.tx() as c:
        cur = c.execute("UPDATE papers SET triage_score=NULL, triage_llm=0, triage_relevance=NULL, triage_novelty=NULL, triage_note=NULL, triage_kind=NULL "
                        "WHERE status IN ('indexed','selected')")
    return cur.rowcount


# ----------------------------------------------------------------- process
def process_paper(db: DB, llm: LLM, cfg: Config, http: httpx.Client, paper: dict[str, Any], progress: Progress = _noop) -> None:
    markdown: str | None = None
    md_path = None
    try:
        if not (paper.get("pdf_url") or paper.get("arxiv_id")):
            raise ValueError("no PDF source")
        pdf = parse_mod.fetch_pdf(http, paper.get("pdf_url") or f"https://arxiv.org/pdf/{paper['arxiv_id']}")
        markdown = parse_mod.pdf_to_markdown(pdf, cfg.parser)
        md_path = parse_mod.save_markdown(cfg.markdown_path, paper["id"], markdown)
        db.update_paper(paper["id"], status="parsed", md_path=str(md_path), md_chars=len(markdown))
    except Exception as exc:  # network, bad PDF, parser error: fall back to the abstract
        log.warning("PDF stage failed for %s (%s); analysing from the abstract only", paper["id"], exc)
    result = analyze_paper(llm, paper, markdown, cfg.analysis, goal=cfg.profile.goal)
    emb_problem = llm.embed([result["problem"] or paper["title"]], kind="document")[0]
    emb_mech = llm.embed([result["mechanism"] or paper["title"]], kind="document")[0]
    db.update_paper(
        paper["id"], status="analyzed", error=None, analyzed_at=time.time(),
        summary=result["summary"], key_points=result["key_points"], problem=result["problem"], problem_evidence=result["problem_evidence"], mechanism=result["mechanism"],
        limitations=result["limitations"], why=result["why"], critique=result["critique"],
        primary_topic=result["primary_topic"], topics=result["topics"], concepts=result["concepts"], scores=result["scores"],
        breakthrough_score=result["breakthrough_score"],
        emb_problem=np.asarray(emb_problem, dtype=np.float32), emb_mechanism=np.asarray(emb_mech, dtype=np.float32),
    )


def process(db: DB, llm: LLM, cfg: Config, http: httpx.Client, *, limit: int | None = None, progress: Progress = _noop) -> dict[str, int]:
    rows = db.list_papers(where="status IN ('selected','parsed')", order="triage_score DESC", limit=limit)
    ok = failed = 0
    for i, p in enumerate(rows, 1):
        progress(f"[{i}/{len(rows)}] {p['title'][:90]}")
        try:
            process_paper(db, llm, cfg, http, p, progress)
            ok += 1
        except LLMError as exc:
            # Model server down or bad output: stop early on connection problems, mark others for retry.
            msg = str(exc)
            failed += 1
            if "Cannot reach" in msg:
                db.update_paper(p["id"], error=msg[:300])  # stays queued for the next run
                progress("LLM server unreachable, stopping this run (papers stay queued).")
                break
            db.update_paper(p["id"], status="failed", error=msg[:300])
        except Exception as exc:  # noqa: BLE001
            db.update_paper(p["id"], status="failed", error=str(exc)[:300])
            failed += 1
    return {"analyzed": ok, "failed": failed, "queued": len(rows)}


def retry_failed(db: DB) -> int:
    rows = db.list_papers(where="status='failed'", columns="id")
    for r in rows:
        db.update_paper(r["id"], status="selected", error=None)
    return len(rows)
