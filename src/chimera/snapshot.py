"""The read-only hosted snapshot, built to stay inside Cloudflare's free limits.

A static-assets Worker on the free plan takes at most 20,000 files of 25 MiB each; asset requests and storage
are free. So nothing here writes one file per paper. Paper records and search entries are packed, gzipped,
into a capped number of shard files, and the browser fetches the one shard it needs.
"""
from __future__ import annotations

import gzip
import json
import math
import re
import shutil
import tempfile
import unicodedata
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Iterator

from . import siteexport
from .config import Config
from .db import DB, from_blob

MAX_FILES = 20_000                  # Cloudflare free plan: files per Worker version
MAX_FILE_BYTES = 25 * 1024 * 1024   # Cloudflare: size of one asset
APP_FILES_PER_PROFILE = 1_500       # room kept for each profile's own pages (about 400 today, more as digests pile up)
FILE_MARGIN = 1_000
TARGET_SHARD_BYTES = 512 * 1024     # uncompressed; shards grow past this only once their number is capped
CATALOG_LIMIT = 2_500               # papers on the list pages; every paper stays reachable through search
POSTINGS_PER_WORD = 100             # best papers kept for each search word
RELATED_POOL = 50_000

Slug = Callable[[dict[str, Any]], str]


def fnv1a(text: str) -> int:
    """32-bit FNV-1a over UTF-8. web/lib/shards.ts has the same function."""
    h = 0x811C9DC5
    for b in text.encode("utf-8"):
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


def words(text: str) -> list[str]:
    """Search words. web/lib/shards.ts splits queries the same way."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return [w for w in re.findall(r"[^\W_]+", plain.lower()) if len(w) >= 2]


def shard_budget(papers: dict[str, int]) -> dict[str, tuple[int, int]]:
    """profile -> (paper shards, search shards), shared out by how many papers each profile holds."""
    free = MAX_FILES - FILE_MARGIN - APP_FILES_PER_PROFILE * len(papers)
    if free < 8 * len(papers):
        raise ValueError(f"{len(papers)} profiles leave no room under Cloudflare's {MAX_FILES:,} file limit; publish fewer profiles.")
    total = sum(papers.values()) or 1
    spare = free - 8 * len(papers)
    out = {}
    for slug, n in papers.items():
        share = 8 + spare * n // total
        out[slug] = (share * 3 // 4, share // 4)
    return out


def check_site(root: Path) -> list[str]:
    """Why Cloudflare would refuse this folder; empty when it fits."""
    files = [p for p in root.rglob("*") if p.is_file()]
    problems = []
    if len(files) > MAX_FILES:
        problems.append(f"{len(files)} files; Cloudflare's free plan allows {MAX_FILES}.")
    problems += [f"{p.relative_to(root)} is {p.stat().st_size} bytes; the limit is {MAX_FILE_BYTES}."
                 for p in files if p.stat().st_size > MAX_FILE_BYTES]
    return problems


class _Spool:
    """Lines bucketed into temporary files, so memory holds one shard at a time."""

    def __init__(self, root: Path, buckets: int):
        self.paths = [root / f"{i}.tmp" for i in range(buckets)]
        self.buf: list[list[str]] = [[] for _ in range(buckets)]
        self.size = 0

    def add(self, i: int, line: str) -> None:
        self.buf[i].append(line)
        self.size += len(line)
        if self.size > 32_000_000:
            self.flush()

    def flush(self) -> None:
        for path, lines in zip(self.paths, self.buf):
            if lines:
                with path.open("a", encoding="utf-8") as f:
                    f.write("".join(x + "\n" for x in lines))
                lines.clear()
        self.size = 0

    def read(self, i: int) -> Iterator[str]:
        if self.paths[i].exists():
            with self.paths[i].open(encoding="utf-8") as f:
                for line in f:
                    yield line.rstrip("\n")


def _shard_count(estimated_bytes: int, cap: int) -> int:
    """A power of two, so shard names (and unchanged uploads) stay put while the collection grows a little."""
    want = max(1, math.ceil(estimated_bytes / TARGET_SHARD_BYTES))
    return min(cap, 2 ** math.ceil(math.log2(want)))


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _pack(value: str) -> bytes:
    return gzip.compress(value.encode("utf-8"), mtime=0)  # no timestamp: unchanged shards are not re-uploaded


def _rows(db: DB, columns: str, where: str = "1=1", order: str = "id", params: tuple = ()) -> Iterator[dict[str, Any]]:
    cur = db.conn.execute(f"SELECT {columns} FROM papers WHERE {where} ORDER BY {order}", params)
    for row in cur:
        yield db._decode("papers", row)


def _slugger(db: DB) -> Slug:
    """Same slugs as the live API, keeping only the collisions in memory."""
    seen: set[int] = set()
    clashes: dict[str, str] = {}
    for pid, title in db.conn.execute("SELECT id, title FROM papers ORDER BY id"):
        base = siteexport.slugify(title)
        if hash(base) in seen:
            clashes[pid] = f"{base[:60].rstrip('-')}-{pid.removeprefix('arxiv-').replace('.', '-')}"
        seen.add(hash(base))
    return lambda row: clashes.get(row["id"]) or siteexport.slugify(row["title"])


_LIST_COLUMNS = ("id,title,authors,abstract,published_at,landing_url,topics,primary_topic,upvotes,summary,org,github_repo,"
                 "github_stars,breakthrough_score,why,status,is_wildcard,concepts,key_points")


def _catalog(db: DB, slug: Slug) -> dict[str, Any]:
    cutoff = (date.today() - timedelta(days=21)).isoformat()
    keep = list(_rows(db, _LIST_COLUMNS, "status='analyzed'", f"breakthrough_score DESC, published_at DESC LIMIT {CATALOG_LIMIT}"))
    if len(keep) < CATALOG_LIMIT:
        keep += _rows(db, _LIST_COLUMNS, "status!='analyzed' AND substr(published_at,1,10)>=?",
                      f"published_at DESC LIMIT {CATALOG_LIMIT - len(keep)}", (cutoff,))
    keep.sort(key=lambda r: r["published_at"] or "", reverse=True)
    return {**siteexport.build_catalog_header(), "papers": [siteexport.listing(r, slug(r)) for r in keep]}


def _ideas_by_paper(db: DB) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for i in db.list_ideas(limit=1000):
        for pid in i["paper_ids"] or []:
            out.setdefault(pid, []).append({"id": i["id"], "title": i["title"], "status": i["status"]})
    return out


def _related(db: DB, paper_id: str, slug: Slug) -> list[dict[str, Any]]:
    row = db.conn.execute("SELECT emb_abstract FROM papers WHERE id=?", (paper_id,)).fetchone()
    emb = from_blob(row["emb_abstract"])
    if emb is None:
        return []
    pool = f"id IN (SELECT id FROM papers ORDER BY status='analyzed' DESC, published_at DESC LIMIT {RELATED_POOL})"
    out = []
    for other, _ in db.nearest("papers", "emb_abstract", emb, k=4, where=pool, exclude={paper_id}):
        p = db.get_paper(other)
        if p:
            full = siteexport.listing(p, slug(p))
            out.append({k: full[k] for k in ("id", "slug", "title", "summary", "score", "publishedAt")})
    return out


def _record(row: dict[str, Any], slug: str) -> dict[str, Any]:
    """One paper page's data, without the fields the browser can rebuild or that are empty."""
    paper = siteexport.paper_fields(row, slug)
    if not paper["analyzed"]:
        paper.pop("summary", None)  # the page shows the abstract
    paper.pop("editorialTopics", None)
    return {k: v for k, v in paper.items() if v not in (None, "", [], {}, False)}


def write_papers(db: DB, out: Path, cap: int, slug: Slug, related_for: set[str]) -> int:
    count, chars = db.conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(LENGTH(title)+COALESCE(LENGTH(abstract),0)+COALESCE(LENGTH(summary),0)"
        "+COALESCE(LENGTH(problem),0)+COALESCE(LENGTH(mechanism),0)+600),0) FROM papers").fetchone()
    n = _shard_count(chars, cap)
    ideas = _ideas_by_paper(db)
    with tempfile.TemporaryDirectory() as tmp:
        spool = _Spool(Path(tmp), n)
        for row in _rows(db, "id"):
            p = db.get_paper(row["id"])
            key = slug(p)
            record: dict[str, Any] = {"paper": _record(p, key)}
            if p["id"] in related_for:
                record["relatedPapers"] = _related(db, p["id"], slug)
            if p["id"] in ideas:
                record["ideas"] = ideas[p["id"]]
            spool.add(fnv1a(key) % n, f"{_json(key)}:{_json(record)}")
        spool.flush()
        (out / "p").mkdir(parents=True, exist_ok=True)
        for i in range(n):
            data = _pack("{" + ",".join(spool.read(i)) + "}")
            if len(data) > MAX_FILE_BYTES:
                raise ValueError(f"A paper shard is {len(data)} bytes, over Cloudflare's {MAX_FILE_BYTES}. "
                                 f"{count} papers do not fit this profile's {cap} shards; publish fewer profiles or papers.")
            (out / "p" / f"{i}.json.gz").write_bytes(data)
    return n


def _search_shard(lines: list[str], keep: int) -> bytes:
    table: dict[str, list[int]] = {}
    entries: list[str] = []
    seen: dict[str, int] = {}
    for line in lines:
        word, entry = line.split("\t", 1)
        hits = table.setdefault(word, [])
        if len(hits) >= keep:
            continue
        if entry not in seen:
            seen[entry] = len(entries)
            entries.append(entry)
        hits.append(seen[entry])
    return _pack('{"t":' + _json(table) + ',"p":[' + ",".join(entries) + "]}")


def write_search(db: DB, out: Path, cap: int, slug: Slug) -> int:
    count = db.count_papers()
    m = _shard_count(count * 1_500, cap)
    used: dict[str, int] = {}
    with tempfile.TemporaryDirectory() as tmp:
        spool = _Spool(Path(tmp), m)
        # best first, so the first POSTINGS_PER_WORD seen for a word are the ones kept
        for p in _rows(db, "id,title,authors,org,topics,status,breakthrough_score,published_at",
                       order="status='analyzed' DESC, breakthrough_score DESC, published_at DESC, id"):
            authors = ", ".join((p["authors"] or [])[:3])
            topics = " ".join(p["topics"] or [])
            entry = _json([slug(p), p["title"], p["org"] or "", authors, topics])
            for word in dict.fromkeys(words(f"{p['title']} {p['org'] or ''} {authors} {topics}")):
                if used.get(word, 0) < POSTINGS_PER_WORD:
                    used[word] = used.get(word, 0) + 1
                    spool.add(fnv1a(word[:3]) % m, f"{word}\t{entry}")
        spool.flush()
        (out / "s").mkdir(parents=True, exist_ok=True)
        for i in range(m):
            lines = list(spool.read(i))
            keep = POSTINGS_PER_WORD
            data = _search_shard(lines, keep)
            while len(data) > MAX_FILE_BYTES and keep > 0:
                keep //= 2
                data = _search_shard(lines, keep)
            (out / "s" / f"{i}.json.gz").write_bytes(data)
    return m


def write_static(db: DB, cfg: Config, out: Path, llm=None, paper_shards: int | None = None, search_shards: int | None = None) -> dict[str, int]:
    out.mkdir(parents=True, exist_ok=True)
    for stale in ("p", "s", "papers"):
        shutil.rmtree(out / stale, ignore_errors=True)
    (out / "search-index.json").unlink(missing_ok=True)
    if paper_shards is None or search_shards is None:
        paper_shards, search_shards = shard_budget({cfg.profile.slug: db.count_papers()})[cfg.profile.slug]
    slug = _slugger(db)
    catalog = _catalog(db, slug)
    payloads = {
        "catalog.json": catalog,
        "homepage.json": siteexport.build_homepage(db, cfg, slug),
        "digests.json": siteexport.build_digests(db),
        "ideas.json": siteexport.build_ideas(db, slug),
        "supervisors.json": siteexport.build_supervisors(db, cfg, llm),
        "lineage.json": siteexport.export_file(db, cfg, "lineage.json"),
    }
    for name, payload in payloads.items():
        (out / name).write_text(_json(payload), encoding="utf-8")
    manifest = {
        "version": 1,
        "papers": write_papers(db, out, paper_shards, slug, {p["id"] for p in catalog["papers"]}),
        "search": write_search(db, out, search_shards, slug),
    }
    (out / "shards.json").write_text(_json(manifest), encoding="utf-8")
    return {"files": len(payloads) + 1 + manifest["papers"] + manifest["search"], "papers": db.count_papers()}
