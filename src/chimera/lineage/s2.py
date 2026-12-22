"""Citation data from the Semantic Scholar graph API. Only paper ids are sent."""
from __future__ import annotations

import re
import time
from typing import Any, Callable

import httpx

from ..db import DB

API = "https://api.semanticscholar.org/graph/v1/paper"
USER_AGENT = "chimera-personal-research-radar/0.1 (local, non-commercial)"
BATCH = 50


def _title_key(title: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (title or "").lower())


def _doi(paper: dict[str, Any]) -> str | None:
    url = paper.get("landing_url") or ""
    return url.split("doi.org/", 1)[1] if "doi.org/" in url else None


def _s2_id(paper: dict[str, Any]) -> str | None:
    if paper.get("arxiv_id"):
        return f"ARXIV:{paper['arxiv_id']}"
    return f"DOI:{_doi(paper)}" if _doi(paper) else None


def request(client: httpx.Client, method: str, url: str, *, sleep: Callable[[float], None], **kw: Any) -> Any:
    for attempt in range(1, 7):
        try:
            r = client.request(method, url, headers={"User-Agent": USER_AGENT}, **kw)
        except httpx.TransportError:
            if attempt == 6:
                raise
            sleep(8 * attempt)
            continue
        if not (r.status_code == 429 or r.status_code >= 500) or attempt == 6:
            r.raise_for_status()
            return r.json()
        sleep(8 * attempt)


def fetch_references(db: DB, client: httpx.Client, *, sleep: Callable[[float], None] = time.sleep,
                     progress: Callable[[str], None] = lambda m: None) -> dict[str, list[dict] | None]:
    """Reference list of every paper in the database; None when the service has none or the publisher withholds it."""
    papers = db.list_papers()
    out: dict[str, list[dict] | None] = {p["id"]: None for p in papers}
    known = [(p["id"], _s2_id(p)) for p in papers if _s2_id(p)]
    for i in range(0, len(known), BATCH):
        chunk = known[i:i + BATCH]
        if i:
            sleep(3)
        try:
            answers = request(client, "POST", f"{API}/batch", sleep=sleep,
                              params={"fields": "externalIds,references.externalIds,references.title"}, json={"ids": [s for _, s in chunk]})
        except httpx.HTTPError as exc:
            progress(f"Semantic Scholar batch failed: {exc}")
            continue  # these stay listed as unavailable; a rerun asks again
        for (pid, _), answer in zip(chunk, answers):
            out[pid] = (answer or {}).get("references") or None
    return out


def store_citations(db: DB, refs: dict[str, list[dict] | None]) -> dict[str, Any]:
    """Keep only citations between two papers we hold."""
    papers = db.list_papers()
    by_arxiv = {p["arxiv_id"]: p["id"] for p in papers if p.get("arxiv_id")}
    by_doi = {_doi(p).lower(): p["id"] for p in papers if _doi(p)}
    by_title = {_title_key(p["title"]): p["id"] for p in papers}
    rows: set[tuple[str, str]] = set()
    for dst, references in refs.items():
        for ref in references or []:
            ids = ref.get("externalIds") or {}
            src = by_arxiv.get(ids.get("ArXiv")) or by_doi.get((ids.get("DOI") or "").lower()) or by_title.get(_title_key(ref.get("title")))
            if src and src != dst:
                rows.add((dst, src))
    with db.tx() as c:
        c.executemany("INSERT OR IGNORE INTO citations VALUES (?,?)", sorted(rows))
    return {"citations": len(rows), "unavailable": [pid for pid, r in refs.items() if r is None]}
