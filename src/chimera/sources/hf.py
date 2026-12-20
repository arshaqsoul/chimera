"""Hugging Face Daily Papers: community upvotes and linked code. Used as a popularity signal and a discovery feed."""
from __future__ import annotations

from datetime import date
from typing import Any

import httpx

BASE = "https://huggingface.co/api"


def _norm(item: dict[str, Any]) -> dict[str, Any] | None:
    paper = item.get("paper") or item
    aid = paper.get("id")
    if not aid or not isinstance(aid, str) or "." not in aid:
        return None
    authors = []
    for a in paper.get("authors") or []:
        name = a.get("name") if isinstance(a, dict) else a
        if name:
            authors.append(name)
    org = None
    o = paper.get("organization") or item.get("organization")
    if isinstance(o, dict):
        org = o.get("fullname") or o.get("name")
    return {
        "id": f"arxiv-{aid}",
        "arxiv_id": aid,
        "title": (paper.get("title") or item.get("title") or "").strip(),
        "abstract": (paper.get("summary") or item.get("summary") or "").strip() or None,
        "published_at": paper.get("publishedAt") or item.get("publishedAt") or "",
        "authors": authors,
        "upvotes": paper.get("upvotes"),
        "github_repo": paper.get("githubRepo"),
        "github_stars": paper.get("githubStars"),
        "project_page": paper.get("projectPage"),
        "org": org,
        "landing_url": f"https://arxiv.org/abs/{aid}",
        "pdf_url": f"https://arxiv.org/pdf/{aid}",
    }


def daily_papers(client: httpx.Client, day: date) -> list[dict[str, Any]]:
    r = client.get(f"{BASE}/daily_papers", params={"date": day.isoformat()})
    if r.status_code in (404, 400):
        return []
    r.raise_for_status()
    data = r.json()
    items = data if isinstance(data, list) else data.get("papers", [])
    return [n for n in (_norm(i) for i in items) if n and n["title"]]


def paper_info(client: httpx.Client, arxiv_id: str) -> dict[str, Any] | None:
    r = client.get(f"{BASE}/papers/{arxiv_id}")
    if r.status_code != 200:
        return None
    return _norm(r.json())
