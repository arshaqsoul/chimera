"""Daily / weekly snapshots: what is new, what looks like a breakthrough, and how it connects to what you already know."""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone
from typing import Any

import numpy as np

from .config import Config
from .db import DB, from_blob
from .llm import LLM, LLMError, chat_json
from .taxonomy import SECTIONS, TOPIC_BY_SLUG, section_of

NARRATIVE_SCHEMA = {
    "title": "DigestNarrative",
    "type": "object",
    "properties": {"headline": {"type": "string"}, "narrative": {"type": "string"}},
    "required": ["headline", "narrative"],
}


def _brief(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": p["id"], "title": p["title"], "score": p.get("breakthrough_score"), "topic": p.get("primary_topic"),
        "summary": p.get("summary"), "why": p.get("why"), "url": p.get("landing_url"),
        "upvotes": p.get("upvotes"), "problem": p.get("problem"), "mechanism": p.get("mechanism"),
    }


def builds_on(db: DB, paper_id: str, before_ts: float, k: int = 2) -> list[dict[str, Any]]:
    """Older papers in the knowledge base that are closest to this one (what it extends or contradicts)."""
    row = db.conn.execute("SELECT emb_abstract FROM papers WHERE id=?", (paper_id,)).fetchone()
    v = from_blob(row["emb_abstract"]) if row else None
    if v is None:
        return []
    hits = db.nearest("papers", "emb_abstract", v, k=k + 6, where=f"analyzed_at IS NOT NULL AND analyzed_at < {before_ts}", exclude={paper_id})
    out = []
    for pid, sim in hits[:k]:
        p = db.get_paper(pid)
        if p:
            out.append({"id": pid, "title": p["title"], "similarity": round(sim, 3)})
    return out


def build_digest(db: DB, llm: LLM, cfg: Config, *, day: date | None = None, kind: str = "daily", with_narrative: bool = True) -> dict[str, Any]:
    day = day or date.today()
    span = 1 if kind == "daily" else 7
    start_dt = datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc) - timedelta(days=span - 1)
    # "new in the KB" is measured by when we analysed it, so a quiet weekend still produces a digest of what we processed.
    since_ts = start_dt.timestamp()
    papers = db.list_papers(where="status='analyzed' AND analyzed_at >= ?", params=[since_ts], order="breakthrough_score DESC")
    threshold = cfg.analysis.breakthrough_threshold
    breakthroughs = [p for p in papers if (p["breakthrough_score"] or 0) >= threshold]
    picks = breakthroughs[:8] or papers[:3]
    sections: list[dict[str, Any]] = []
    for s in SECTIONS:
        in_section = [p for p in papers if section_of(p["primary_topic"]) == s.slug]
        if in_section:
            sections.append({"section": s.slug, "label": s.label, "papers": [_brief(p) for p in in_section[:4]], "total": len(in_section)})
    trending = sorted([p for p in papers if (p.get("upvotes") or 0) > 0], key=lambda p: -(p["upvotes"] or 0))[:5]
    for p in picks:
        p["builds_on"] = builds_on(db, p["id"], since_ts)
    ideas = [i for i in db.list_ideas(kind="collision", limit=50) if i["created_at"] >= since_ts][:5]

    data: dict[str, Any] = {
        "day": day.isoformat(), "kind": kind, "paper_count": len(papers), "threshold": threshold,
        "has_breakthroughs": bool(breakthroughs),
        "picks": [{**_brief(p), "builds_on": p.get("builds_on", [])} for p in picks],
        "sections": sections,
        "trending": [_brief(p) for p in trending],
        "ideas": [{"id": i["id"], "title": i["title"], "paper_ids": i["paper_ids"]} for i in ideas],
        "headline": None, "narrative": None,
    }
    if with_narrative and picks:
        facts = "\n".join(f"- {p['title']} (score {p['breakthrough_score']}): {p['summary']} WHY: {p['why']}" for p in picks)
        try:
            out = chat_json(
                llm,
                "You write the opening of a personal research digest for one builder interested in local LLMs, post-transformer "
                "architectures, agents and cross-domain ideas. Be concrete and calm; no hype; use only the facts given.",
                f"Papers this {kind} period:\n{facts}\n\nWrite a short headline and a 3-5 sentence narrative: what is the actual signal, "
                f"and is there anything here that could change how systems get built?",
                NARRATIVE_SCHEMA, max_tokens=400,
            )
            data["headline"], data["narrative"] = out.get("headline"), out.get("narrative")
        except LLMError:
            pass
    markdown = render_markdown(data)
    db.save_digest(day.isoformat(), kind, markdown, data)
    return data


def render_markdown(data: dict[str, Any]) -> str:
    kind = "Weekly" if data["kind"] == "weekly" else "Daily"
    lines = [f"# {kind} research digest, {data['day']}", ""]
    if data.get("headline"):
        lines += [f"**{data['headline']}**", ""]
    if data.get("narrative"):
        lines += [data["narrative"], ""]
    lines.append(f"_{data['paper_count']} papers analysed in this window. Breakthrough threshold: {data['threshold']}._")
    lines.append("")
    if data["picks"]:
        lines.append("## Breakthrough watch" if data["has_breakthroughs"] else "## Top picks (nothing crossed the breakthrough bar)")
        lines.append("")
        for p in data["picks"]:
            lines.append(f"### {p['title']}  (score {p['score']})")
            lines.append(f"{p['summary']}")
            if p.get("why"):
                lines.append(f"- **Why it matters:** {p['why']}")
            if p.get("mechanism"):
                lines.append(f"- **Core mechanism:** {p['mechanism']}")
            if p.get("builds_on"):
                lines.append("- **Builds on / close to:** " + "; ".join(b["title"] for b in p["builds_on"]))
            lines.append(f"- {p['url']}")
            lines.append("")
    for s in data["sections"]:
        lines.append(f"## {s['label']} ({s['total']})")
        for p in s["papers"]:
            lines.append(f"- **{p['title']}** ({p['score']}): {p['summary']}")
        lines.append("")
    if data["ideas"]:
        lines.append("## New collisions")
        for i in data["ideas"]:
            lines.append(f"- {i['title']}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"
