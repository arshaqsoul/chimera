"""Grow the set from the seeds: what they cite and what cites them, ranked, then approved by hand."""
from __future__ import annotations

import json
import time
import tomllib
from pathlib import Path
from typing import Any, Callable

import httpx

from ..db import DB
from . import s2
from .seeds import Seed, paper_id


def rank(links: dict[str, set[str]], info: dict[str, dict], held: set[str] = frozenset()) -> list[dict[str, Any]]:
    """Most connected to the seeds first, then most cited."""
    out = [{"id": k, "links": len(v), **info[k]} for k, v in links.items() if k not in held]
    return sorted(out, key=lambda c: (-c["links"], -(c.get("citations") or 0), c["id"]))


def collect(db: DB, client: httpx.Client, seeds: list[Seed], progress: Callable[[str], None] = lambda m: None,
            sleep: Callable[[float], None] = time.sleep) -> list[dict[str, Any]]:
    """Candidates on arXiv that a seed cites, or that cite a seed (the first 1000 citers of each)."""
    main = {r[0]: r[1] for r in db.conn.execute("SELECT paper_id, concept FROM lineage_concepts WHERE is_main=1")}
    held = {p["arxiv_id"] for p in db.list_papers(columns="arxiv_id") if p.get("arxiv_id")}
    links: dict[str, set[str]] = {}
    info: dict[str, dict] = {}
    concept_of: dict[str, str] = {}
    fields = "externalIds,title,year,citationCount"
    for s in seeds:
        if not s.arxiv_id:
            continue
        progress(f"expand: {s.key}")
        for side, key in (("references", "citedPaper"), ("citations", "citingPaper")):
            try:
                data = s2.request(client, "GET", f"{s2.API}/ARXIV:{s.arxiv_id}/{side}", sleep=sleep, params={"fields": fields, "limit": 1000})
            except httpx.HTTPError as exc:
                progress(f"  {side} skipped: {exc}")
                continue
            for row in data.get("data") or []:
                p = row.get(key) or {}
                aid = (p.get("externalIds") or {}).get("ArXiv")
                if not aid or not p.get("title"):
                    continue
                links.setdefault(aid, set()).add(s.key)
                info[aid] = {"title": p["title"], "year": p.get("year") or 0, "citations": p.get("citationCount") or 0}
                concept_of.setdefault(aid, main.get(paper_id(s), s.concept))
            sleep(3)
    for c in (out := rank(links, info, held=held)):
        c["concept"] = concept_of[c["id"]]
    return out


def write_candidates(path: Path, candidates: list[dict[str, Any]]) -> None:
    kept = {s.arxiv_id for s in load_kept(path)} if path.exists() else set()
    lines = ["# Set keep = true on the papers to add, then run: chimera add --candidates", ""]
    for c in candidates:
        lines += ["[[candidate]]", f"keep = {'true' if c['id'] in kept else 'false'}", f"arxiv_id = {json.dumps(c['id'])}", f"title = {json.dumps(c['title'], ensure_ascii=False)}",
                  f"year = {int(c['year'])}", f"concept = {json.dumps(c['concept'])}",
                  f"# linked to {c['links']} seeds, {c['citations']} citations", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def load_kept(path: Path) -> list[Seed]:
    data = tomllib.loads(path.read_text(encoding="utf-8")).get("candidate", [])
    return [Seed(key=c["arxiv_id"], title=c["title"], year=c["year"], concept=c["concept"], arxiv_id=c["arxiv_id"])
            for c in data if c.get("keep")]
