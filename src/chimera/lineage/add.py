"""Add hand-chosen papers (seeds or approved candidates) and queue them for the normal analysis step."""
from __future__ import annotations

import re
import time
from typing import Any, Callable

import httpx

from ..db import DB
from ..sources import arxiv as arxiv_src
from .seeds import Seed, paper_id


def _key(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", title.lower())


def titles_match(a: str, b: str) -> bool:
    a, b = _key(a), _key(b)
    return bool(a and b) and (a.startswith(b) or b.startswith(a))


def add_seeds(db: DB, http: httpx.Client, seeds: list[Seed], progress: Callable[[str], None] = lambda m: None,
              sleep: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    res: dict[str, Any] = {"added": 0, "existing": 0, "refused": [], "no_text": []}
    wanted = [s for s in seeds if s.arxiv_id and not db.get_paper(paper_id(s))]
    found = {p["arxiv_id"]: p for p in arxiv_src.fetch_ids(http, [s.arxiv_id for s in wanted], sleep=sleep)} if wanted else {}
    for s in seeds:
        pid = paper_id(s)
        held = db.get_paper(pid)
        if held:
            res["existing"] += 1
            if not s.arxiv_id and held["status"] == "indexed":  # text added to the seed after the first run
                url = s.pdf_url if s.pdf_approved else None
                if url or s.abstract:
                    db.update_paper(pid, abstract=s.abstract or held.get("abstract"), pdf_url=url, status="selected", triage_score=10)
            continue
        if s.arxiv_id:
            paper = found.get(s.arxiv_id)
            if not paper or not titles_match(s.title, paper["title"]):
                res["refused"].append(s.key)
                progress(f"refused {s.key}: arXiv {s.arxiv_id} is " + (f"'{paper['title']}'" if paper else "not found"))
                continue
        else:
            paper = {"id": pid, "title": s.title, "authors": s.authors, "abstract": s.abstract, "published_at": f"{s.year}-01-01T00:00:00Z",
                     "landing_url": f"https://doi.org/{s.doi}" if s.doi else None, "pdf_url": s.pdf_url if s.pdf_approved else None}
        db.upsert_paper(paper)
        res["added"] += 1
        if paper.get("pdf_url") or paper.get("abstract"):
            db.update_paper(pid, status="selected", triage_score=10)
        else:
            res["no_text"].append(s.key)  # nothing to read: analysing a bare title would invent content
    return res
