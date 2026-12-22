"""JSON the dashboard reads. Served live by the API and writable as a static snapshot (for Cloudflare Pages)."""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .config import Config
from .db import DB
from .taxonomy import SECTIONS, TOPICS, section_of

SCHEMA_VERSION = 1


def slugify(title: str, max_len: int = 80) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", re.sub(r"['’]", "", title.lower())).strip("-") or "paper"
    return s[:max_len].rstrip("-")


def _slug_map(rows: list[dict[str, Any]]) -> dict[str, str]:
    seen: dict[str, str] = {}
    out: dict[str, str] = {}
    for r in sorted(rows, key=lambda r: r["id"]):
        base = slugify(r["title"])
        slug = base
        if slug in seen:
            slug = f"{base[:60].rstrip('-')}-{r['id'].removeprefix('arxiv-').replace('.', '-')}"
        seen[slug] = r["id"]
        out[r["id"]] = slug
    return out


def _summary_markdown(p: dict[str, Any]) -> str:
    text = (p.get("summary") or "").strip()
    if not text:
        a = (p.get("abstract") or "").strip()
        return (a[:420] + "…") if len(a) > 420 else a
    bullets = "\n".join(f"- {b}" for b in (p.get("key_points") or []))
    return f"{text}\n\n{bullets}".strip()


def listing(p: dict[str, Any], slug: str) -> dict[str, Any]:
    first = (p.get("summary") or "").strip() or (p.get("abstract") or "")[:280]
    return {
        "id": p["id"], "slug": slug, "title": p["title"], "authors": p.get("authors") or [], "publishedAt": p.get("published_at") or "",
        "landingUrl": p.get("landing_url") or "", "topics": p.get("topics") or [], "editorialTopics": p.get("topics") or [],
        "primaryTopic": p.get("primary_topic"), "upvotes": p.get("upvotes"), "summary": first, "lab": p.get("org"),
        "citations": None, "githubRepository": p.get("github_repo"), "githubStars": p.get("github_stars"), "venue": None,
        "score": p.get("breakthrough_score"), "why": p.get("why"), "analyzed": p.get("status") == "analyzed",
        "isWildcard": bool(p.get("is_wildcard")), "concepts": p.get("concepts") or [],
    }


def _all_rows(db: DB) -> list[dict[str, Any]]:
    return db.list_papers(
        columns="id,title,authors,abstract,published_at,landing_url,topics,primary_topic,upvotes,summary,org,github_repo,github_stars,"
                "breakthrough_score,why,status,is_wildcard,concepts,key_points",
        order="published_at DESC",
    )


def build_catalog(db: DB) -> dict[str, Any]:
    rows = _all_rows(db)
    slugs = _slug_map(rows)
    cutoff = (date.today() - timedelta(days=21)).isoformat()
    keep = [r for r in rows if r["status"] == "analyzed" or (r["published_at"] or "")[:10] >= cutoff]
    return {"schemaVersion": SCHEMA_VERSION, "generatedAt": datetime.now(timezone.utc).isoformat(),
            "papers": [listing(r, slugs[r["id"]]) for r in keep]}


def build_homepage(db: DB, cfg: Config) -> dict[str, Any]:
    rows = _all_rows(db)
    slugs = _slug_map(rows)
    analyzed = [r for r in rows if r["status"] == "analyzed"]
    month_ago = (date.today() - timedelta(days=30)).isoformat()
    recent = [r for r in analyzed if (r["published_at"] or "")[:10] >= month_ago] or analyzed
    breakthroughs = sorted(recent, key=lambda r: -(r["breakthrough_score"] or 0))[:12]
    two_weeks = (date.today() - timedelta(days=14)).isoformat()
    trending = sorted([r for r in rows if (r["published_at"] or "")[:10] >= two_weeks and (r["upvotes"] or 0) > 0], key=lambda r: -(r["upvotes"] or 0))[:10]
    newest = analyzed[:12]
    section_counts = {s.slug: 0 for s in SECTIONS}
    topic_counts: dict[str, int] = {}
    month_counts: dict[str, int] = {}
    for r in analyzed:
        sec = section_of(r["primary_topic"])
        if sec:
            section_counts[sec] += 1
        topic_counts[r["primary_topic"] or "other-ai"] = topic_counts.get(r["primary_topic"] or "other-ai", 0) + 1
        month_counts[(r["published_at"] or "")[:7]] = month_counts.get((r["published_at"] or "")[:7], 0) + 1
    latest = db.list_digests(limit=1)
    threshold = cfg.analysis.breakthrough_threshold
    return {
        "schemaVersion": SCHEMA_VERSION, "generatedAt": datetime.now(timezone.utc).isoformat(),
        "profile": {"slug": cfg.profile.slug, "name": cfg.profile.name, "description": cfg.profile.description, "accent": cfg.profile.accent},
        "breakthroughs": [listing(r, slugs[r["id"]]) for r in breakthroughs],
        "trending": [listing(r, slugs[r["id"]]) for r in trending],
        "newest": [listing(r, slugs[r["id"]]) for r in newest],
        "sectionCounts": section_counts, "topicCounts": topic_counts, "monthCounts": month_counts,
        "stats": {
            "papers": len(rows), "analyzed": len(analyzed), "breakthroughs": sum(1 for r in analyzed if (r["breakthrough_score"] or 0) >= threshold),
            "ideas": len(db.list_ideas(limit=100000)), "threshold": threshold,
        },
        "latestDigest": ({"day": latest[0]["day"], "kind": latest[0]["kind"], "headline": (latest[0]["data"] or {}).get("headline")} if latest else None),
    }


def build_search_index(db: DB) -> dict[str, Any]:
    rows = db.list_papers(columns="id,title,authors,published_at,primary_topic,topics,org,status", order="published_at DESC")
    slugs = _slug_map(db.list_papers(columns="id,title"))
    return {"papers": [{"id": r["id"], "slug": slugs[r["id"]], "title": r["title"], "authors": (r["authors"] or [])[:3], "lab": r["org"],
                        "topics": r["topics"] or [], "publishedAt": r["published_at"] or ""} for r in rows]}


def build_paper(db: DB, paper_id: str) -> dict[str, Any] | None:
    from .service import Chimera  # local import: avoids a cycle
    p = db.get_paper(paper_id)
    if not p:
        return None
    slugs = _slug_map(db.list_papers(columns="id,title"))
    paper = {
        **listing(p, slugs[p["id"]]),
        "arxivId": p.get("arxiv_id"), "abstract": p.get("abstract"), "pdfUrl": p.get("pdf_url"), "pageCount": None,
        "categories": p.get("categories") or [], "summary": _summary_markdown(p), "projectPage": p.get("project_page"), "doi": None,
        "license": p.get("license"),
        "problem": p.get("problem"), "problem_evidence": p.get("problem_evidence"), "triage_kind": p.get("triage_kind"), "mechanism": p.get("mechanism"), "limitations": p.get("limitations"), "critique": p.get("critique"),
        "scores": p.get("scores") or {}, "status": p.get("status"),
    }
    related_rows: list[dict[str, Any]] = []
    from .db import from_blob
    emb = from_blob(db.conn.execute("SELECT emb_abstract FROM papers WHERE id=?", (paper_id,)).fetchone()["emb_abstract"])
    if emb is not None:
        for oid, _ in db.nearest("papers", "emb_abstract", emb, k=4, exclude={paper_id}):
            op = db.get_paper(oid)
            if op:
                related_rows.append(listing(op, slugs[oid]))
    ideas = [{"id": i["id"], "title": i["title"], "status": i["status"]} for i in db.list_ideas(limit=1000) if paper_id in (i["paper_ids"] or [])]
    return {"paper": paper, "relatedPapers": related_rows, "ideas": ideas}


def build_digests(db: DB) -> dict[str, Any]:
    return {"digests": [{"day": d["day"], "kind": d["kind"], "headline": (d["data"] or {}).get("headline"), "markdown": d["markdown"], "data": d["data"]}
                        for d in db.list_digests(limit=120)]}


def build_supervisors(db: DB, cfg: Config, llm=None) -> dict[str, Any]:
    from . import scout
    from .llm import LLMError
    try:
        ranked = scout.match(db, llm, cfg) if llm is not None else []
    except LLMError:
        ranked = []
    return {"schemaVersion": 1, "program": cfg.scout.program, "domains": cfg.scout.domains,
            "supervisors": ranked, "pitches": scout.list_pitches(db)}


def build_ideas(db: DB) -> dict[str, Any]:
    slugs = _slug_map(db.list_papers(columns="id,title"))
    items = []
    for i in db.list_ideas(limit=1000):
        papers = []
        for pid in i["paper_ids"] or []:
            p = db.get_paper(pid)
            if p:
                papers.append({"id": pid, "slug": slugs.get(pid, pid), "title": p["title"], "topic": p.get("primary_topic")})
        items.append({"id": i["id"], "title": i["title"], "kind": i["kind"], "body": i["body"], "data": i["data"], "tags": i["tags"],
                      "status": i["status"], "rating": i["rating"], "notes": i["notes"], "createdAt": i["created_at"],
                      "updatedAt": i["updated_at"], "papers": papers})
    return {"ideas": items}


def export_file(db: DB, cfg: Config, path: str, llm=None) -> Any | None:
    """Map a request path like 'homepage.json' or 'papers/arxiv-2512.00001/summary.json' to its JSON payload."""
    path = path.strip("/")
    if path == "catalog.json":
        return build_catalog(db)
    if path == "homepage.json":
        return build_homepage(db, cfg)
    if path == "search-index.json":
        return build_search_index(db)
    if path == "digests.json":
        return build_digests(db)
    if path == "ideas.json":
        return build_ideas(db)
    if path == "supervisors.json":
        return build_supervisors(db, cfg, llm)
    if path == "lineage.json":
        from .lineage import commands, graph  # local import: avoids a cycle
        return graph.build(db, *commands.load_lists(cfg))
    m = re.fullmatch(r"papers/([^/]+)/summary\.json", path)
    if m:
        return build_paper(db, m.group(1))
    return None


def write_static(db: DB, cfg: Config, out: Path, llm=None) -> dict[str, int]:
    out.mkdir(parents=True, exist_ok=True)
    files = ["catalog.json", "homepage.json", "search-index.json", "digests.json", "ideas.json", "supervisors.json", "lineage.json"]
    pages: set[str] = set()  # the static site only has pages for catalog papers
    for f in files:
        payload = export_file(db, cfg, f, llm)
        if f == "catalog.json":
            pages = {p["id"] for p in payload["papers"]}
        elif f == "search-index.json":
            payload = {"papers": [p for p in payload["papers"] if p["id"] in pages]}
        (out / f).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    n = 0
    for pid in sorted(pages):
        payload = build_paper(db, pid)
        if payload:
            d = out / "papers" / pid
            d.mkdir(parents=True, exist_ok=True)
            (d / "summary.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            n += 1
    return {"files": len(files) + n, "papers": n}
