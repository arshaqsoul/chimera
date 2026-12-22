"""arXiv metadata via the official Atom API (metadata is CC0). One request at a time, 3 s apart."""
from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import httpx

API = "https://export.arxiv.org/api/query"
NS = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
USER_AGENT = "chimera-personal-research-radar/0.1 (local, non-commercial)"


def arxiv_id_from_url(url: str) -> tuple[str, int | None]:
    m = re.search(r"arxiv\.org/abs/(.+?)(?:v(\d+))?$", url.strip())
    if not m:
        raise ValueError(f"Not an arXiv abs URL: {url}")
    return m.group(1), int(m.group(2)) if m.group(2) else None


def parse_feed(xml_text: str, *, wildcard: bool = False) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_text)
    out: list[dict[str, Any]] = []
    for entry in root.findall("a:entry", NS):
        id_url = (entry.findtext("a:id", default="", namespaces=NS) or "").strip()
        if "arxiv.org/abs/" not in id_url:
            continue  # error entries
        aid, _ = arxiv_id_from_url(id_url)
        title = re.sub(r"\s+", " ", entry.findtext("a:title", default="", namespaces=NS)).strip()
        abstract = re.sub(r"\s+", " ", entry.findtext("a:summary", default="", namespaces=NS)).strip()
        authors = [re.sub(r"\s+", " ", a.findtext("a:name", default="", namespaces=NS)).strip() for a in entry.findall("a:author", NS)]
        cats = [c.get("term") for c in entry.findall("a:category", NS) if c.get("term")]
        primary = entry.find("x:primary_category", NS)
        if primary is not None and primary.get("term") in cats:
            cats.remove(primary.get("term"))
            cats.insert(0, primary.get("term"))
        pdf = None
        for link in entry.findall("a:link", NS):
            if link.get("title") == "pdf" or link.get("type") == "application/pdf":
                pdf = link.get("href")
        out.append({
            "id": f"arxiv-{aid}",
            "arxiv_id": aid,
            "title": title,
            "authors": authors,
            "abstract": abstract,
            "published_at": (entry.findtext("a:published", default="", namespaces=NS) or "").strip(),
            "landing_url": f"https://arxiv.org/abs/{aid}",
            "pdf_url": pdf or f"https://arxiv.org/pdf/{aid}",
            "categories": cats,
            "is_wildcard": 1 if wildcard else 0,
        })
    return out


def build_query(categories: list[str], terms: list[str] | None = None) -> str:
    cat = " OR ".join(f"cat:{c}" for c in categories)
    if not terms:
        return f"({cat})"
    abs_terms = " OR ".join(f'abs:"{t}"' for t in terms)
    return f"({cat}) AND ({abs_terms})"


def _get_with_retry(client: httpx.Client, params: dict, sleep: Callable[[float], None], tries: int = 4) -> httpx.Response:
    """arXiv answers 429 when requests come too fast (or from a shared network). Wait and retry before giving up."""
    for attempt in range(tries):
        r = client.get(API, params=params, headers={"User-Agent": USER_AGENT})
        if r.status_code not in (429, 500, 502, 503, 504):
            r.raise_for_status()
            return r
        if attempt == tries - 1:
            r.raise_for_status()
        try:
            wait = float(r.headers.get("retry-after", ""))
        except ValueError:
            wait = 0.0
        sleep(min(max(wait, 20.0 * (attempt + 1)), 120.0))
    raise RuntimeError("unreachable")


def harvest(
    client: httpx.Client,
    categories: list[str],
    since: datetime,
    *,
    terms: list[str] | None = None,
    wildcard: bool = False,
    page_size: int = 100,
    max_total: int = 400,
    delay_s: float = 3.0,
    sleep: Callable[[float], None] = time.sleep,
) -> list[dict[str, Any]]:
    """Newest-first harvest until entries are older than `since` (UTC)."""
    query = build_query(categories, terms)
    collected: list[dict[str, Any]] = []
    start = 0
    while start < max_total:
        params = {"search_query": query, "start": start, "max_results": min(page_size, max_total - start),
                  "sortBy": "submittedDate", "sortOrder": "descending"}
        r = _get_with_retry(client, params, sleep)
        batch = parse_feed(r.text, wildcard=wildcard)
        if not batch:
            break
        stop = False
        for p in batch:
            published = datetime.fromisoformat(p["published_at"].replace("Z", "+00:00"))
            if published < since:
                stop = True
                continue
            collected.append(p)
        if stop or len(batch) < params["max_results"]:
            break
        start += len(batch)
        sleep(delay_s)
    return collected


def fetch_ids(client: httpx.Client, ids: list[str], *, delay_s: float = 3.0, sleep: Callable[[float], None] = time.sleep) -> list[dict[str, Any]]:
    """Metadata for specific arXiv ids, 50 per request. Ids arXiv does not know are simply absent."""
    out: list[dict[str, Any]] = []
    for i in range(0, len(ids), 50):
        if i:
            sleep(delay_s)
        chunk = ids[i:i + 50]
        r = _get_with_retry(client, {"id_list": ",".join(chunk), "max_results": len(chunk)}, sleep)
        out += parse_feed(r.text)
    return out


def lookback_start(days: int, now: datetime | None = None) -> datetime:
    return (now or datetime.now(timezone.utc)) - timedelta(days=days)
