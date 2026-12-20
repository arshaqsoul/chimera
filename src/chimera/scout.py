"""Supervisor Scout: find the researchers behind a PhD programme, read what they publish, and see where it overlaps with
what you read and care about. Data comes from OpenAlex (open, CC0). Nothing here contacts anyone: it only reads public metadata."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from datetime import date
from typing import Any

import httpx
import numpy as np

from .config import Config
from .db import DB, from_blob
from .llm import LLM, LLMError, chat_json
from .memory import Memory

log = logging.getLogger("chimera.scout")
API = "https://api.openalex.org"

# Supervisors listed on https://grad.usask.ca/programs/applied-computing.php (name, areas as listed there).
SEED: list[tuple[str, str]] = [
    ("Zadia Codabux", "software engineering, technical debt, software analytics, security"),
    ("Ralph Deters", "IoT, cloud, blockchain, distributed systems, mobile"),
    ("Chris Dutchyn", "game semantics, programming languages, type theory"),
    ("Derek Eager", "content delivery, networks, multimedia, video"),
    ("Mark Eramian", "deep learning, computer vision, image processing"),
    ("Carl Gutwin", "HCI, surface computing, video games"),
    ("Nadeem Jamali", "AI, multi-agent systems, concurrency, formal methods"),
    ("Lingling Jin", "genomics, bioinformatics, automata theory"),
    ("Lucas Lehnert", "AI, reasoning, reinforcement learning"),
    ("Matthew Links", "bioinformatics, genomics, microbiome"),
    ("Dwight Makaroff", "data storage, energy efficiency, mobile, security"),
    ("Ian McQuillan", "automata and formal language theory, machine learning"),
    ("Debajyoti Mondal", "algorithms, computational geometry, graph drawing"),
    ("Nathaniel Osgood", "epidemiology, public health, mathematical modelling"),
    ("Mrigank Rochan", "computer vision, deep learning"),
    ("Banani Roy", "software analytics, program comprehension, scientific workflows"),
    ("Chanchal Roy", "software maintenance, clone detection, mining repositories"),
    ("Kevin Schneider", "software architecture, program comprehension, programming languages"),
    ("Ray Spiteri", "scientific computing, numerical analysis, optimization, bioinformatics"),
    ("Natalia Stakhanova", "malware analysis, mobile and software security"),
    ("Ian Stavness", "applied AI, computer vision, computational agriculture"),
    ("Julita Vassileva", "AI in education, multi-agent systems, user modeling"),
    ("Allen Yeh", "CSCW, computer vision, HCI"),
]

DOMAIN_TERMS = {
    "agriculture": r"agricultur|crop|plant|phenotyp|farm|soil|wheat|canola|livestock|greenhouse|yield",
    "health": r"health|clinical|medical|patient|epidemi|disease|public.health|diabet|hospital|genom|bioinformat",
    "iot": r"\biot\b|internet of things|edge comput|fog comput|embedded|sensor|mobile|wireless|energy.efficien|low.power|on.device",
    "agents": r"agent|reinforcement|planning|reasoning",
    "software": r"software|program comprehension|code|technical debt|repositor",
}


def _scout_file(cfg, rel: str):
    """Configured path, or the pre-migration location (profile/<name>) if the file has not been moved yet."""
    path = cfg.root / rel
    legacy = cfg.root / "profile" / path.name
    return path if path.exists() or not legacy.exists() else legacy


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _params(cfg: Config, **extra: Any) -> dict[str, Any]:
    import os
    p: dict[str, Any] = dict(extra)
    if cfg.scout.mailto:
        p["mailto"] = cfg.scout.mailto
    if os.environ.get("OPENALEX_API_KEY"):
        p["api_key"] = os.environ["OPENALEX_API_KEY"]
    return p


def _abstract(inv: dict[str, list[int]] | None) -> str:
    """OpenAlex ships abstracts as an inverted index; rebuild the text."""
    if not inv:
        return ""
    slots: dict[int, str] = {}
    for word, positions in inv.items():
        for pos in positions:
            slots[pos] = word
    return " ".join(slots[i] for i in sorted(slots))


def load_roster(cfg: Config) -> list[tuple[str, str]]:
    path = _scout_file(cfg, cfg.scout.supervisors_file)
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        return [(d["name"], d.get("areas", "")) for d in data]
    return SEED


def find_author(http: httpx.Client, cfg: Config, name: str) -> dict[str, Any] | None:
    r = http.get(f"{API}/authors", params=_params(
        cfg, search=name, select="id,display_name,works_count,last_known_institutions,topics", **{"per-page": 10}), timeout=30)
    r.raise_for_status()
    best = None
    for a in r.json().get("results", []):
        insts = " ".join(i.get("display_name", "") for i in (a.get("last_known_institutions") or []))
        if cfg.scout.institution_match.lower() in insts.lower():
            if best is None or (a.get("works_count") or 0) > (best.get("works_count") or 0):
                best = {**a, "institution": insts}
    return best


def fetch_works(http: httpx.Client, cfg: Config, author_id: str) -> list[dict[str, Any]]:
    since = date.today().year - cfg.scout.years_back
    r = http.get(f"{API}/works", params=_params(
        cfg, filter=f"author.id:{author_id},from_publication_date:{since}-01-01", sort="publication_date:desc",
        select="id,title,publication_year,primary_location,abstract_inverted_index,doi",
        **{"per-page": min(100, cfg.scout.works_per_supervisor)}), timeout=40)
    r.raise_for_status()
    out = []
    for w in r.json().get("results", []):
        title = (w.get("title") or "").strip()
        if not title:
            continue
        src = ((w.get("primary_location") or {}).get("source") or {}).get("display_name")
        out.append({"id": w["id"], "title": title, "year": w.get("publication_year"), "venue": src,
                    "abstract": _abstract(w.get("abstract_inverted_index")), "url": w.get("doi") or w["id"]})
    return out


def _tags(text: str) -> list[str]:
    return [k for k, rx in DOMAIN_TERMS.items() if len(re.findall(rx, text.lower())) >= 2]


def sync(db: DB, llm: LLM, cfg: Config, http: httpx.Client, *, only: str | None = None, progress=lambda m: None) -> dict[str, int]:
    """Fetch (or refresh) each supervisor's recent publications and embed them."""
    found = missing = works_n = 0
    for name, areas in load_roster(cfg):
        sid = slugify(name)
        if only and only.lower() not in name.lower():
            continue
        existing = db.conn.execute("SELECT id FROM supervisors WHERE id=?", (sid,)).fetchone()
        try:
            author = find_author(http, cfg, name)
            works = fetch_works(http, cfg, author["id"]) if author else []
        except httpx.HTTPError as exc:
            progress(f"{name}: OpenAlex request failed ({exc})")
            missing += 1
            continue
        topics = [t.get("display_name") for t in ((author or {}).get("topics") or [])[:8] if t.get("display_name")]
        corpus = " ".join(w["title"] + " " + w["abstract"] for w in works) + " " + areas + " " + " ".join(topics)
        row = {"id": sid, "name": name, "areas": areas, "program": cfg.scout.program,
               "openalex_id": (author or {}).get("id"), "institution": (author or {}).get("institution"),
               "works_count": (author or {}).get("works_count"), "topics": topics, "tags": _tags(corpus), "fetched_at": time.time()}
        vecs: list[np.ndarray] = []
        if works:
            try:
                texts = [f"{w['title']}. {w['abstract'][:900]}" for w in works]
                embs = [np.asarray(v, dtype=np.float32) for v in llm.embed(texts, kind="document")]
            except LLMError as exc:
                progress(f"{name}: embedding failed ({exc})")
                embs = []
            with db.tx() as c:
                c.execute("DELETE FROM supervisor_works WHERE supervisor_id=?", (sid,))
                for i, w in enumerate(works):
                    c.execute("INSERT OR REPLACE INTO supervisor_works (id, supervisor_id, title, year, venue, abstract, url, emb) VALUES (?,?,?,?,?,?,?,?)",
                              (f"{sid}:{w['id']}", sid, w["title"], w["year"], w["venue"], w["abstract"], w["url"],
                               embs[i].tobytes() if i < len(embs) else None))
            vecs = embs
        if vecs:
            cen = np.mean([v / (np.linalg.norm(v) or 1) for v in vecs], axis=0).astype(np.float32)
            row["emb"] = cen
        data = db._encode("supervisors", row)
        cols = ", ".join(data)
        with db.tx() as c:
            c.execute(f"INSERT OR REPLACE INTO supervisors ({cols}) VALUES ({', '.join('?' for _ in data)})", list(data.values()))
        db._matrix_cache.clear()
        if author:
            found += 1
        else:
            missing += 1
            progress(f"{name}: no OpenAlex profile at '{cfg.scout.institution_match}' (check spelling or add it manually)")
        works_n += len(works)
        progress(f"{name}: {len(works)} recent works")
        time.sleep(0.15)
    return {"supervisors": found, "not_found": missing, "works": works_n}


# ---------------------------------------------------------------- matching
def _unit(m: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(m, axis=1, keepdims=True)
    return m / np.where(n == 0, 1, n)


def _work_matrix(db: DB, sid: str) -> tuple[list[dict[str, Any]], np.ndarray]:
    rows = db.conn.execute("SELECT id, title, year, venue, url, emb FROM supervisor_works WHERE supervisor_id=? AND emb IS NOT NULL ORDER BY year DESC", (sid,)).fetchall()
    works, vecs = [], []
    for r in rows:
        v = from_blob(r["emb"])
        if v is not None:
            works.append({"id": r["id"], "title": r["title"], "year": r["year"], "venue": r["venue"], "url": r["url"]})
            vecs.append(v)
    return works, (_unit(np.vstack(vecs)) if vecs else np.zeros((0, 0), dtype=np.float32))


def _profile_vectors(db: DB, llm: LLM, cfg: Config) -> np.ndarray:
    """Interest bullets plus your background text: what a supervisor's work should overlap with."""
    mem = Memory(db, llm)
    vecs = [v for v in _unit(mem.interest_vectors())] if mem.interest_vectors().size else []
    path = _scout_file(cfg, cfg.scout.background_file)
    if path.exists() and llm is not None:
        try:
            bullets = [m.group(1) for m in (re.match(r"^\s*[-*]\s+(.*\S)", ln) for ln in path.read_text(encoding="utf-8").splitlines()) if m]
            if bullets:
                vecs += list(_unit(np.asarray(llm.embed(bullets, kind="document"), dtype=np.float32)))
        except LLMError:
            pass
    return np.vstack(vecs) if vecs else np.zeros((0, 0), dtype=np.float32)


def match(db: DB, llm: LLM, cfg: Config, *, domain: str | None = None, top_bridges: int = 4) -> list[dict[str, Any]]:
    """Rank supervisors by overlap with your interests and your reading, with the specific bridging papers."""
    prof = _profile_vectors(db, llm, cfg)
    kb_ids, kb = db.matrix("papers", "emb_abstract", "status='analyzed'")
    kb_meta = {r["id"]: r for r in db.list_papers(where="status='analyzed'", columns="id,title,breakthrough_score,primary_topic,landing_url")}
    out: list[dict[str, Any]] = []
    for sup in db.conn.execute("SELECT * FROM supervisors ORDER BY name").fetchall():
        sup = db._decode("supervisors", sup)
        works, W = _work_matrix(db, sup["id"])
        fit = reading = 0.0
        bridges: list[dict[str, Any]] = []
        if len(works) and prof.size and prof.shape[1] == W.shape[1]:
            best_per_work = (W @ prof.T).max(axis=1)
            fit = float(np.mean(np.sort(best_per_work)[::-1][:5]))
        if len(works) and kb_ids and kb.shape[1] == W.shape[1]:
            S = kb @ W.T                                   # papers you read x their works
            flat = np.dstack(np.unravel_index(np.argsort(-S, axis=None)[: top_bridges * 6], S.shape))[0]
            seen_p: set[int] = set(); seen_w: set[int] = set()
            for pi, wi in flat:
                if pi in seen_p or wi in seen_w:
                    continue
                seen_p.add(int(pi)); seen_w.add(int(wi))
                meta = kb_meta.get(kb_ids[pi], {})
                bridges.append({"paper_id": kb_ids[pi], "paper_title": meta.get("title"), "paper_score": meta.get("breakthrough_score"),
                                "work_title": works[wi]["title"], "work_year": works[wi]["year"], "work_url": works[wi]["url"],
                                "similarity": round(float(S[pi, wi]), 3)})
                if len(bridges) >= top_bridges:
                    break
            reading = float(np.mean([b["similarity"] for b in bridges[:3]])) if bridges else 0.0
        tags = sup.get("tags") or []
        dom_hit = 1.0 if (domain and domain.lower() in tags) else (0.5 if (not domain and {"agriculture", "health", "iot"} & set(tags)) else 0.0)
        score = 0.5 * fit + 0.3 * reading + 0.2 * dom_hit * 0.5   # domain tag is a nudge, not a driver
        out.append({"id": sup["id"], "name": sup["name"], "areas": sup["areas"], "score": round(score, 3), "interest_fit": round(fit, 3),
                    "reading_overlap": round(reading, 3), "domains": tags, "topics": sup["topics"], "works_count": sup["works_count"],
                    "openalex_id": sup["openalex_id"], "bridges": bridges, "recent_works": works[:6], "have_works": len(works)})
    out.sort(key=lambda r: r["score"], reverse=True)
    return out


# ---------------------------------------------------------------- pitches
PITCH_SCHEMA = {
    "title": "PhDPitch",
    "type": "object",
    "properties": {"angles": {"type": "array", "items": {"type": "object", "properties": {
        "title": {"type": "string"}, "problem": {"type": "string"}, "approach": {"type": "string"},
        "why_this_supervisor": {"type": "string"}, "first_year_plan": {"type": "string"},
        "risks": {"type": "string"}, "papers_used": {"type": "array", "items": {"type": "string"}}},
        "required": ["title", "problem", "approach", "why_this_supervisor", "first_year_plan", "risks"]}}},
    "required": ["angles"],
}

PITCH_SYSTEM = """You help a PhD applicant prepare to approach a potential supervisor. Propose concrete, realistic PhD research directions
that sit where the applicant's skills and interests meet the supervisor's published work. Rules:
- Ground every angle in the supervisor's ACTUAL recent works listed below (cite titles) and, where useful, in the applicant's reading list.
- Applied Computing means a real-world domain problem solved with computing methods. Name the domain and the data or system involved.
- Be honest about risk (data access, novelty, compute). Prefer directions achievable on modest hardware, ideally on-device or edge.
- Do not invent publications, results or facts about the supervisor. If their works don't support an angle, say so.
- Do not write flattery. Keep each field to 2-4 sentences."""


def pitch(db: DB, llm: LLM, cfg: Config, supervisor: str, *, domain: str | None = None, n: int = 3) -> list[dict[str, Any]]:
    sid = slugify(supervisor)
    row = db.conn.execute("SELECT * FROM supervisors WHERE id=? OR lower(name) LIKE ?", (sid, f"%{supervisor.lower()}%")).fetchone()
    if not row:
        raise KeyError(supervisor)
    sup = db._decode("supervisors", row)
    works = db.conn.execute("SELECT title, year, venue, abstract FROM supervisor_works WHERE supervisor_id=? ORDER BY year DESC LIMIT 10", (sup["id"],)).fetchall()
    ranked = next((m for m in match(db, llm, cfg, domain=domain) if m["id"] == sup["id"]), None)
    papers = []
    for b in (ranked or {}).get("bridges", [])[:4]:
        p = db.get_paper(b["paper_id"]) or {}
        papers.append(f"- {p.get('id')}: {p.get('title')}\n  mechanism: {(p.get('mechanism') or '')[:300]}\n  problem: {(p.get('problem') or '')[:200]}")
    bg = _scout_file(cfg, cfg.scout.background_file)
    background = bg.read_text(encoding="utf-8") if bg.exists() else ""
    domains = domain or ", ".join(cfg.scout.domains)
    user = (f"APPLICANT BACKGROUND:\n{background}\n\nPREFERRED DOMAINS: {domains}\n\n"
            f"SUPERVISOR: {sup['name']} (listed areas: {sup['areas']})\nRECENT WORKS:\n" +
            "\n".join(f"- ({w['year']}) {w['title']} [{w['venue'] or 'n/a'}] {(w['abstract'] or '')[:350]}" for w in works) +
            "\n\nPAPERS THE APPLICANT HAS READ THAT ARE CLOSE TO THIS WORK:\n" + ("\n".join(papers) or "(none yet)") +
            f"\n\nPropose {n} distinct PhD angles.")
    data = chat_json(llm, PITCH_SYSTEM, user, PITCH_SCHEMA, max_tokens=1800)
    saved = []
    for a in (data.get("angles") or [])[:n]:
        pid = "pitch-" + hashlib.sha1(f"{sup['id']}|{a.get('title','')}".encode()).hexdigest()[:10]
        rec = {"id": pid, "supervisor_id": sup["id"], "title": str(a.get("title") or "Untitled angle"), "data": a, "created_at": time.time()}
        enc = db._encode("pitches", rec)
        with db.tx() as c:
            c.execute("INSERT OR REPLACE INTO pitches (id, supervisor_id, title, data, created_at) VALUES (?,?,?,?,?)",
                      (enc["id"], enc["supervisor_id"], enc["title"], enc["data"], enc["created_at"]))
        saved.append({**rec, "supervisor": sup["name"]})
    return saved


def list_pitches(db: DB, supervisor: str | None = None) -> list[dict[str, Any]]:
    rows = db.conn.execute("SELECT p.*, s.name AS supervisor FROM pitches p JOIN supervisors s ON s.id=p.supervisor_id ORDER BY p.created_at DESC").fetchall()
    out = [db._decode("pitches", r) | {"supervisor": r["supervisor"]} for r in rows]
    if supervisor:
        out = [p for p in out if supervisor.lower() in p["supervisor"].lower()]
    return out


def update_pitch(db: DB, pitch_id: str, *, status: str | None = None, notes: str | None = None) -> None:
    sets, vals = [], []
    if status is not None:
        sets.append("status=?"); vals.append(status)
    if notes is not None:
        sets.append("notes=?"); vals.append(notes)
    if sets:
        with db.tx() as c:
            c.execute(f"UPDATE pitches SET {', '.join(sets)} WHERE id=?", [*vals, pitch_id])
