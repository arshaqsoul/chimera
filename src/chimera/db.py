"""SQLite storage: papers, concepts, ideas, memory, digests, plus full-text and vector search."""
from __future__ import annotations

import json
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

import numpy as np

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS papers (
  id TEXT PRIMARY KEY,               -- 'arxiv-2512.02556'
  arxiv_id TEXT UNIQUE,
  title TEXT NOT NULL,
  authors TEXT NOT NULL DEFAULT '[]',
  abstract TEXT,
  published_at TEXT,
  landing_url TEXT,
  pdf_url TEXT,
  categories TEXT NOT NULL DEFAULT '[]',
  is_wildcard INTEGER NOT NULL DEFAULT 0,
  upvotes INTEGER,
  github_repo TEXT,
  github_stars INTEGER,
  project_page TEXT,
  org TEXT,
  license TEXT,
  status TEXT NOT NULL DEFAULT 'indexed',   -- indexed | selected | parsed | analyzed | failed
  triage_score REAL,
  md_path TEXT,
  md_chars INTEGER,
  summary TEXT,
  key_points TEXT NOT NULL DEFAULT '[]',
  problem TEXT,
  mechanism TEXT,
  limitations TEXT,
  why TEXT,
  critique TEXT,
  primary_topic TEXT,
  topics TEXT NOT NULL DEFAULT '[]',
  concepts TEXT NOT NULL DEFAULT '[]',
  scores TEXT NOT NULL DEFAULT '{}',
  breakthrough_score REAL,
  emb_abstract BLOB,
  emb_problem BLOB,
  emb_mechanism BLOB,
  error TEXT,
  ingested_at REAL NOT NULL,
  analyzed_at REAL
);
CREATE INDEX IF NOT EXISTS idx_papers_status ON papers(status);
CREATE INDEX IF NOT EXISTS idx_papers_published ON papers(published_at);
CREATE INDEX IF NOT EXISTS idx_papers_score ON papers(breakthrough_score);

CREATE TABLE IF NOT EXISTS paper_concepts (
  paper_id TEXT NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
  concept TEXT NOT NULL,
  PRIMARY KEY (paper_id, concept)
);
CREATE INDEX IF NOT EXISTS idx_concepts ON paper_concepts(concept);

CREATE TABLE IF NOT EXISTS ideas (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'user',       -- collision | user | claude
  body TEXT NOT NULL DEFAULT '',
  data TEXT NOT NULL DEFAULT '{}',         -- structured collision output
  paper_ids TEXT NOT NULL DEFAULT '[]',
  tags TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'new',      -- new | exploring | promising | parked | dropped | built
  rating INTEGER,
  notes TEXT NOT NULL DEFAULT '',
  emb BLOB,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS memory (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,                      -- interest | insight | decision | fact | preference | todo
  content TEXT NOT NULL,
  tags TEXT NOT NULL DEFAULT '[]',
  source TEXT,
  importance REAL NOT NULL DEFAULT 0.5,
  emb BLOB,
  created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS supervisors (
  id TEXT PRIMARY KEY,                     -- slug of the name
  name TEXT NOT NULL,
  areas TEXT,                              -- as listed by the programme
  program TEXT,
  openalex_id TEXT,
  institution TEXT,
  works_count INTEGER,
  topics TEXT NOT NULL DEFAULT '[]',
  tags TEXT NOT NULL DEFAULT '[]',
  note TEXT,
  emb BLOB,                                -- centroid of their recent works
  fetched_at REAL
);

CREATE TABLE IF NOT EXISTS supervisor_works (
  id TEXT PRIMARY KEY,                     -- OpenAlex work id
  supervisor_id TEXT NOT NULL,
  title TEXT NOT NULL,
  year INTEGER,
  venue TEXT,
  abstract TEXT,
  url TEXT,
  emb BLOB
);
CREATE INDEX IF NOT EXISTS idx_sworks_sup ON supervisor_works(supervisor_id);

CREATE TABLE IF NOT EXISTS pitches (
  id TEXT PRIMARY KEY,
  supervisor_id TEXT NOT NULL,
  title TEXT NOT NULL,
  data TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'draft',
  notes TEXT NOT NULL DEFAULT '',
  created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS digests (
  day TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'daily',      -- daily | weekly
  markdown TEXT NOT NULL,
  data TEXT NOT NULL DEFAULT '{}',
  created_at REAL NOT NULL,
  PRIMARY KEY (day, kind)
);

CREATE TABLE IF NOT EXISTS lineage_concepts (
  paper_id TEXT NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
  concept TEXT NOT NULL,
  is_main INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (paper_id, concept)
);
-- src is the earlier paper, dst the later one that cites it / builds on it
CREATE TABLE IF NOT EXISTS citations (dst TEXT NOT NULL, src TEXT NOT NULL, PRIMARY KEY (dst, src));
CREATE TABLE IF NOT EXISTS lineage_edges (
  dst TEXT NOT NULL,
  src TEXT NOT NULL,
  relation TEXT NOT NULL,                  -- builds_on | improves | replaces | mentions
  quote TEXT NOT NULL,
  review TEXT NOT NULL DEFAULT 'model',    -- model | reviewed
  PRIMARY KEY (dst, src)
);

CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at REAL NOT NULL,
  finished_at REAL,
  stage TEXT,
  stats TEXT NOT NULL DEFAULT '{}'
);
"""

JSON_COLS = {
    "papers": {"authors", "categories", "key_points", "topics", "concepts", "scores"},
    "ideas": {"data", "paper_ids", "tags"},
    "memory": {"tags"},
    "supervisors": {"topics", "tags"},
    "pitches": {"data"},
    "digests": {"data"},
}
BLOB_COLS = {"emb_abstract", "emb_problem", "emb_mechanism", "emb"}


def to_blob(vec: Iterable[float]) -> bytes:
    return np.asarray(list(vec) if not isinstance(vec, np.ndarray) else vec, dtype=np.float32).tobytes()


def from_blob(blob: bytes | None) -> np.ndarray | None:
    if not blob:
        return None
    return np.frombuffer(blob, dtype=np.float32)


def normalize_rows(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


def fts_query(text: str) -> str:
    """Turn free text into a safe FTS5 OR-query over word tokens."""
    words = [w for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-\.]*", text.lower()) if len(w) > 1]
    return " OR ".join(f'"{w}"' for w in words[:24])


class DB:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        self._ensure_columns()
        self.fts_ok = self._init_fts()
        self._matrix_cache: dict[tuple, tuple[list[str], np.ndarray]] = {}

    def _ensure_columns(self) -> None:
        """Add columns introduced after a database was first created (tiny forward-only migration)."""
        have = {r["name"] for r in self.conn.execute("PRAGMA table_info(papers)").fetchall()}
        for name, ddl in (("triage_relevance", "REAL"), ("triage_novelty", "REAL"), ("triage_note", "TEXT"),
                          ("triage_llm", "INTEGER NOT NULL DEFAULT 0"), ("triage_kind", "TEXT"),
                          ("problem_evidence", "TEXT")):
            if name not in have:
                self.conn.execute(f"ALTER TABLE papers ADD COLUMN {name} {ddl}")
        self.conn.commit()

    # ---------------------------------------------------------------- basics
    def close(self) -> None:
        self.conn.close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        try:
            yield self.conn
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def _init_fts(self) -> bool:
        try:
            self.conn.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS papers_fts USING fts5("
                "id UNINDEXED, title, abstract, summary, concepts, tokenize='porter unicode61')"
            )
            return True
        except sqlite3.OperationalError:
            return False

    def get_meta(self, key: str, default: str | None = None) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self.tx() as c:
            c.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    # ------------------------------------------------------------ row helpers
    def _decode(self, table: str, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        out = {k: v for k, v in dict(row).items() if k not in BLOB_COLS}  # raw vectors never leave the DB layer
        for col in JSON_COLS.get(table, ()):
            if col in out and isinstance(out[col], str):
                try:
                    out[col] = json.loads(out[col])
                except json.JSONDecodeError:
                    out[col] = [] if col not in ("scores", "data") else {}
        return out

    def _encode(self, table: str, values: dict[str, Any]) -> dict[str, Any]:
        out = {}
        for k, v in values.items():
            if k in JSON_COLS.get(table, ()) and not isinstance(v, str):
                v = json.dumps(v, ensure_ascii=False)
            elif k in BLOB_COLS and v is not None and not isinstance(v, (bytes, bytearray)):
                v = to_blob(v)
            out[k] = v
        return out

    # ----------------------------------------------------------------- papers
    def upsert_paper(self, paper: dict[str, Any]) -> bool:
        """Insert a new paper or merge fresh source data into an existing one.

        Returns True if the paper is new. Analysis fields are never overwritten here.
        """
        existing = self.get_paper(paper["id"], decode=False)
        data = self._encode("papers", paper)
        if existing is None:
            data.setdefault("ingested_at", time.time())
            cols = ", ".join(data)
            marks = ", ".join("?" for _ in data)
            with self.tx() as c:
                c.execute(f"INSERT INTO papers ({cols}) VALUES ({marks})", list(data.values()))
            self.fts_sync(paper["id"])
            return True
        mergeable = {"upvotes", "github_repo", "github_stars", "project_page", "org", "license", "abstract", "pdf_url", "is_wildcard"}
        updates: dict[str, Any] = {}
        for k in mergeable & data.keys():
            if data[k] is None:
                continue
            if k == "is_wildcard":
                updates[k] = min(int(existing["is_wildcard"]), int(data[k]))  # a mainstream hit wins over wildcard
            elif data[k] != existing[k]:
                updates[k] = data[k]
        if updates:
            self.update_paper(paper["id"], **updates)
        return False

    def update_paper(self, paper_id: str, **fields: Any) -> None:
        if not fields:
            return
        data = self._encode("papers", fields)
        sets = ", ".join(f"{k}=?" for k in data)
        with self.tx() as c:
            c.execute(f"UPDATE papers SET {sets} WHERE id=?", [*data.values(), paper_id])
        if {"title", "abstract", "summary", "concepts"} & fields.keys():
            self.fts_sync(paper_id)
        if "concepts" in fields:
            self.sync_concepts(paper_id)
        if BLOB_COLS & fields.keys():
            self._matrix_cache.clear()

    def get_paper(self, paper_id: str, decode: bool = True) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM papers WHERE id=?", (paper_id,)).fetchone()
        return self._decode("papers", row) if decode else (dict(row) if row else None)

    def resolve_paper_id(self, ref: str) -> str | None:
        ref = ref.strip()
        for candidate in (ref, f"arxiv-{ref}", f"arxiv-{ref.removeprefix('arXiv:').removeprefix('arxiv:')}"):
            if self.conn.execute("SELECT 1 FROM papers WHERE id=?", (candidate,)).fetchone():
                return candidate
        m = re.search(r"(\d{4}\.\d{4,5})", ref)
        if m:
            cid = f"arxiv-{m.group(1)}"
            if self.conn.execute("SELECT 1 FROM papers WHERE id=?", (cid,)).fetchone():
                return cid
        return None

    def list_papers(
        self,
        *,
        where: str = "1=1",
        params: Iterable[Any] = (),
        order: str = "published_at DESC",
        limit: int | None = None,
        columns: str = "*",
    ) -> list[dict[str, Any]]:
        sql = f"SELECT {columns} FROM papers WHERE {where} ORDER BY {order}"
        if limit:
            sql += f" LIMIT {int(limit)}"
        return [self._decode("papers", r) for r in self.conn.execute(sql, list(params)).fetchall()]

    def count_papers(self, where: str = "1=1", params: Iterable[Any] = ()) -> int:
        return self.conn.execute(f"SELECT COUNT(*) FROM papers WHERE {where}", list(params)).fetchone()[0]

    # -------------------------------------------------------------- fts/concepts
    def fts_sync(self, paper_id: str) -> None:
        if not self.fts_ok:
            return
        p = self.get_paper(paper_id)
        if not p:
            return
        with self.tx() as c:
            c.execute("DELETE FROM papers_fts WHERE id=?", (paper_id,))
            c.execute(
                "INSERT INTO papers_fts(id,title,abstract,summary,concepts) VALUES (?,?,?,?,?)",
                (paper_id, p["title"], p.get("abstract") or "", p.get("summary") or "", " ".join(p.get("concepts") or [])),
            )

    def sync_concepts(self, paper_id: str) -> None:
        p = self.get_paper(paper_id)
        if not p:
            return
        with self.tx() as c:
            c.execute("DELETE FROM paper_concepts WHERE paper_id=?", (paper_id,))
            for concept in {x.strip().lower() for x in (p.get("concepts") or []) if x and x.strip()}:
                c.execute("INSERT OR IGNORE INTO paper_concepts(paper_id,concept) VALUES (?,?)", (paper_id, concept))

    def search_fts(self, query: str, limit: int = 50) -> list[tuple[str, float]]:
        q = fts_query(query)
        if not q:
            return []
        if self.fts_ok:
            rows = self.conn.execute(
                "SELECT id, bm25(papers_fts, 8.0, 2.0, 3.0, 4.0) AS rank FROM papers_fts WHERE papers_fts MATCH ? ORDER BY rank LIMIT ?",
                (q, limit),
            ).fetchall()
            return [(r["id"], -r["rank"]) for r in rows]
        like = f"%{query.lower()}%"
        rows = self.conn.execute(
            "SELECT id FROM papers WHERE lower(title) LIKE ? OR lower(abstract) LIKE ? LIMIT ?", (like, like, limit)
        ).fetchall()
        return [(r["id"], 1.0) for r in rows]

    def concept_counts(self, limit: int = 200) -> list[tuple[str, int]]:
        rows = self.conn.execute(
            "SELECT concept, COUNT(*) n FROM paper_concepts GROUP BY concept ORDER BY n DESC, concept LIMIT ?", (limit,)
        ).fetchall()
        return [(r["concept"], r["n"]) for r in rows]

    def papers_for_concept(self, concept: str) -> list[str]:
        return [r["paper_id"] for r in self.conn.execute("SELECT paper_id FROM paper_concepts WHERE concept=?", (concept.lower(),))]

    # ---------------------------------------------------------------- vectors
    def matrix(self, table: str, column: str, where: str = "1=1", params: Iterable[Any] = ()) -> tuple[list[str], np.ndarray]:
        """Return (ids, L2-normalised matrix) for rows where `column` is set. Cached until a write."""
        key = (table, column, where, tuple(params))
        if key in self._matrix_cache:
            return self._matrix_cache[key]
        rows = self.conn.execute(
            f"SELECT id, {column} AS v FROM {table} WHERE {column} IS NOT NULL AND ({where})", list(params)
        ).fetchall()
        ids: list[str] = []
        vecs: list[np.ndarray] = []
        dim = None
        for r in rows:
            v = from_blob(r["v"])
            if v is None:
                continue
            if dim is None:
                dim = v.shape[0]
            if v.shape[0] != dim:
                continue  # mixed models after a switch; `chimera reembed` fixes this
            ids.append(r["id"])
            vecs.append(v)
        mat = normalize_rows(np.vstack(vecs)) if vecs else np.zeros((0, 0), dtype=np.float32)
        self._matrix_cache[key] = (ids, mat)
        return ids, mat

    def nearest(self, table: str, column: str, query_vec: np.ndarray, k: int = 10, where: str = "1=1",
                params: Iterable[Any] = (), exclude: set[str] | None = None) -> list[tuple[str, float]]:
        ids, mat = self.matrix(table, column, where, params)
        if not ids or mat.shape[1] != query_vec.shape[0]:
            return []
        q = query_vec / (np.linalg.norm(query_vec) or 1.0)
        sims = mat @ q
        order = np.argsort(-sims)
        out: list[tuple[str, float]] = []
        for i in order:
            if exclude and ids[i] in exclude:
                continue
            out.append((ids[i], float(sims[i])))
            if len(out) >= k:
                break
        return out

    # ------------------------------------------------------------------ ideas
    def save_idea(self, idea: dict[str, Any]) -> str:
        now = time.time()
        idea = dict(idea)
        idea.setdefault("created_at", now)
        idea["updated_at"] = now
        data = self._encode("ideas", idea)
        cols = ", ".join(data)
        marks = ", ".join("?" for _ in data)
        updates = ", ".join(f"{k}=excluded.{k}" for k in data if k not in ("id", "created_at"))
        with self.tx() as c:
            c.execute(f"INSERT INTO ideas ({cols}) VALUES ({marks}) ON CONFLICT(id) DO UPDATE SET {updates}", list(data.values()))
        self._matrix_cache.clear()
        return idea["id"]

    def update_idea(self, idea_id: str, **fields: Any) -> None:
        fields["updated_at"] = time.time()
        data = self._encode("ideas", fields)
        sets = ", ".join(f"{k}=?" for k in data)
        with self.tx() as c:
            c.execute(f"UPDATE ideas SET {sets} WHERE id=?", [*data.values(), idea_id])
        self._matrix_cache.clear()

    def get_idea(self, idea_id: str) -> dict[str, Any] | None:
        return self._decode("ideas", self.conn.execute("SELECT * FROM ideas WHERE id=?", (idea_id,)).fetchone())

    def list_ideas(self, status: str | None = None, kind: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        where, params = ["1=1"], []
        if status:
            where.append("status=?"); params.append(status)
        if kind:
            where.append("kind=?"); params.append(kind)
        rows = self.conn.execute(
            f"SELECT * FROM ideas WHERE {' AND '.join(where)} ORDER BY updated_at DESC LIMIT ?", [*params, limit]
        ).fetchall()
        return [self._decode("ideas", r) for r in rows]

    # ----------------------------------------------------------------- memory
    def save_memory(self, mem: dict[str, Any]) -> str:
        mem = dict(mem)
        mem.setdefault("created_at", time.time())
        data = self._encode("memory", mem)
        cols = ", ".join(data)
        marks = ", ".join("?" for _ in data)
        with self.tx() as c:
            c.execute(f"INSERT OR REPLACE INTO memory ({cols}) VALUES ({marks})", list(data.values()))
        self._matrix_cache.clear()
        return mem["id"]

    def list_memory(self, kind: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        if kind:
            rows = self.conn.execute("SELECT * FROM memory WHERE kind=? ORDER BY created_at DESC LIMIT ?", (kind, limit)).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM memory ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [self._decode("memory", r) for r in rows]

    def delete_memory(self, memory_id: str) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM memory WHERE id=?", (memory_id,))
        self._matrix_cache.clear()

    # ---------------------------------------------------------------- digests
    def save_digest(self, day: str, kind: str, markdown: str, data: dict[str, Any]) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT INTO digests(day,kind,markdown,data,created_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(day,kind) DO UPDATE SET markdown=excluded.markdown, data=excluded.data, created_at=excluded.created_at",
                (day, kind, markdown, json.dumps(data, ensure_ascii=False), time.time()),
            )

    def list_digests(self, kind: str | None = None, limit: int = 60) -> list[dict[str, Any]]:
        if kind:
            rows = self.conn.execute("SELECT * FROM digests WHERE kind=? ORDER BY day DESC LIMIT ?", (kind, limit)).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM digests ORDER BY day DESC, kind LIMIT ?", (limit,)).fetchall()
        return [self._decode("digests", r) for r in rows]

    def get_digest(self, day: str, kind: str = "daily") -> dict[str, Any] | None:
        return self._decode("digests", self.conn.execute("SELECT * FROM digests WHERE day=? AND kind=?", (day, kind)).fetchone())

    # ------------------------------------------------------------------- runs
    def start_run(self, stage: str) -> int:
        with self.tx() as c:
            cur = c.execute("INSERT INTO runs(started_at, stage) VALUES (?,?)", (time.time(), stage))
            return int(cur.lastrowid)

    def finish_run(self, run_id: int, stats: dict[str, Any]) -> None:
        with self.tx() as c:
            c.execute("UPDATE runs SET finished_at=?, stats=? WHERE id=?", (time.time(), json.dumps(stats), run_id))
