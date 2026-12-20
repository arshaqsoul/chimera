"""Research profiles: each profile is its own interests, sources, scoring rules, database and vault.

Layout (the original single profile is called ``default`` and keeps using ``data/`` and ``vault/``):

    profiles/<slug>/profile.toml   name, goal, sources (arXiv categories, keywords), triage overrides
    profiles/<slug>/interests.md   what to watch for (bullets), plus a "Not interested" section
    profiles/<slug>/data/          this profile's database and paper markdown
    profiles/<slug>/vault/         this profile's Obsidian vault
"""
from __future__ import annotations

import json
import re
import sqlite3
import tomllib
from pathlib import Path
from typing import Any

from .config import ACTIVE_FILE, DEFAULT_GOAL, active_profile

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
CATEGORY_RE = re.compile(r"^[A-Za-z][A-Za-z-]*(\.[A-Za-z-]+)?$")

TEMPLATES: dict[str, dict[str, Any]] = {
    "search-retrieval": {
        "name": "Search and retrieval",
        "description": "Information retrieval for real search systems: lexical, sparse, dense and hybrid retrieval, rerankers, indexing and storage, evaluation.",
        "accent": "magenta",
        "goal": (
            "Research that improves real-world search and information-retrieval systems, especially production B2B and e-commerce search:\n"
            "(a) lexical and learned-sparse retrieval: BM25, term weighting, SPLADE and relatives, query and document expansion, inverted indexes;\n"
            "(b) dense, late-interaction and hybrid retrieval, rank fusion, cross-encoder and LLM rerankers, learning to rank;\n"
            "(c) indexing and storage: ANN and vector indexes, index compression, columnar storage, data warehousing, query engines;\n"
            "(d) query understanding, relevance judgments, search evaluation, click models, search analytics;\n"
            "(e) RAG treated as retrieval engineering: chunking, context selection, grounding;\n"
            "(f) PROBLEM-FINDING work: papers that show where production search fails (latency, relevance, cost, data quality) with evidence and fix it."
        ),
        "interests": [
            "BM25 and lexical retrieval improvements, term weighting, query expansion",
            "Learned sparse retrieval such as SPLADE, ELSER-style sparse encoders, sparse-dense combinations",
            "Hybrid search and reciprocal rank fusion, score normalisation, combining lexical and semantic signals",
            "Cross-encoder, late-interaction (ColBERT-style) and LLM rerankers, and making them cheap and fast",
            "Dense retrieval and embedding models for search, domain adaptation, multilingual and long-document retrieval",
            "Inverted index design and compression, approximate nearest neighbour indexes, vector databases, index maintenance",
            "Data warehousing, columnar storage and query engines that serve analytics and search workloads",
            "Search relevance evaluation: judgments, LLM-as-judge for relevance, test collections, online metrics, A/B testing",
            "E-commerce and B2B product search, catalogue and taxonomy quality, product data cleansing and attribute extraction",
            "Query understanding: intent classification, spelling, synonyms, query rewriting, faceting",
            "RAG as retrieval engineering: chunking, context selection, grounding, retrieval evaluation",
            "Production search failures: latency, cost, freshness, relevance regressions, diagnosed with evidence and fixed",
        ],
        "avoid": [
            "Image, video and 3D generation; speech and audio models; robotics and embodied AI",
            "General LLM pretraining, scaling and alignment papers with no retrieval or search angle",
            "New benchmarks and surveys that propose no method or finding",
        ],
        "categories": ["cs.IR", "cs.DB"],
        "wildcard_categories": ["cs.CL", "cs.LG", "cs.DS", "cs.DC"],
        "wildcard_terms": ["retrieval", "search", "ranking", "reranking", "index", "BM25", "sparse", "embedding", "vector search", "query"],
        "boost_terms": ["bm25", "splade", "sparse retrieval", "dense retrieval", "hybrid search", "rank fusion", "reranking", "cross-encoder",
                        "colbert", "inverted index", "vector index", "approximate nearest neighbor", "relevance", "e-commerce search",
                        "query understanding", "retrieval-augmented", "learning to rank", "data warehouse", "columnar", "elasticsearch"],
        "use_hf": False, "wildcards_per_run": 8, "deep_per_run": 20,
    },
    "blank": {
        "name": "New profile", "description": "", "accent": "blue", "goal": "", "interests": [], "avoid": [],
        "categories": ["cs.AI", "cs.LG", "cs.CL"], "wildcard_categories": [], "wildcard_terms": [], "boost_terms": [],
        "use_hf": True, "wildcards_per_run": 0, "deep_per_run": 20,
    },
}


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "profile"


def _toml_str(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _toml_list(items: list[str]) -> str:
    return "[" + ", ".join(_toml_str(i) for i in items) + "]"


def _clean_list(items: Any, limit: int = 60, maxlen: int = 300) -> list[str]:
    out: list[str] = []
    for i in items or []:
        t = " ".join(str(i).split())
        if t and t not in out:
            out.append(t[:maxlen])
    return out[:limit]


def _paths(root: Path, slug: str) -> tuple[Path, Path]:
    d = root / "profiles" / slug
    return d / "profile.toml", d / "interests.md"


def _counts(db_file: Path) -> dict[str, int]:
    if not db_file.exists():
        return {"papers": 0, "analyzed": 0, "ideas": 0}
    try:
        con = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True, timeout=2)
        try:
            papers = con.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
            analyzed = con.execute("SELECT COUNT(*) FROM papers WHERE status='analyzed'").fetchone()[0]
            ideas = con.execute("SELECT COUNT(*) FROM ideas").fetchone()[0]
        finally:
            con.close()
        return {"papers": papers, "analyzed": analyzed, "ideas": ideas}
    except sqlite3.Error:
        return {"papers": 0, "analyzed": 0, "ideas": 0}


def _default_db(root: Path) -> Path:
    new = root / "profiles" / "default" / "data" / "chimera.sqlite"
    return new if new.exists() or not (root / "data" / "chimera.sqlite").exists() else root / "data" / "chimera.sqlite"


def list_profiles(root: Path, active: str | None = None) -> list[dict[str, Any]]:
    """Every profile with its name, description and paper counts. The built-in `default` profile always comes first."""
    cur = active or active_profile(root)
    out: list[dict[str, Any]] = []
    from .config import ProfileConfig
    d = ProfileConfig()
    try:
        main = tomllib.loads((root / "chimera.toml").read_text(encoding="utf-8")) if (root / "chimera.toml").exists() else {}
    except tomllib.TOMLDecodeError:
        main = {}
    meta = main.get("profile", {})
    out.append({"slug": "default", "name": meta.get("name", d.name), "description": meta.get("description", d.description),
                "accent": meta.get("accent", d.accent), "active": cur == "default", **_counts(_default_db(root))})
    pdir = root / "profiles"
    if pdir.exists():
        for sub in sorted(pdir.iterdir()):
            f = sub / "profile.toml"
            if not f.exists():
                continue
            try:
                m = tomllib.loads(f.read_text(encoding="utf-8")).get("profile", {})
            except tomllib.TOMLDecodeError:
                m = {}
            out.append({"slug": sub.name, "name": m.get("name", sub.name), "description": m.get("description", ""),
                        "accent": m.get("accent", "blue"), "active": cur == sub.name, **_counts(sub / "data" / "chimera.sqlite")})
    return out


def read_profile(root: Path, slug: str) -> dict[str, Any]:
    """The editable fields of a profile (for the edit form)."""
    if slug == "default":
        raise ValueError("The default profile is configured in chimera.toml and profile/interests.md.")
    f, i = _paths(root, slug)
    if not f.exists():
        raise KeyError(slug)
    cfg = tomllib.loads(f.read_text(encoding="utf-8"))
    interests, avoid, target = [], [], None
    target = interests
    for line in (i.read_text(encoding="utf-8") if i.exists() else "").splitlines():
        h = re.match(r"^\s*#{1,6}\s+(.*\S)", line)
        if h:
            target = avoid if re.search(r"not interested|avoid|exclude|ignore", h.group(1), re.I) else interests
            continue
        b = re.match(r"^\s*[-*]\s+(.*\S)", line)
        if b:
            target.append(b.group(1))
    ax, tr, pr = cfg.get("arxiv", {}), cfg.get("triage", {}), cfg.get("profile", {})
    return {"slug": slug, "name": pr.get("name", slug), "description": pr.get("description", ""), "accent": pr.get("accent", "blue"),
            "goal": pr.get("goal", ""), "interests": interests, "avoid": avoid, "categories": ax.get("categories", []),
            "wildcard_categories": ax.get("wildcard_categories", []), "wildcard_terms": ax.get("wildcard_terms", []),
            "terms": ax.get("terms", []), "use_hf": ax.get("use_hf", True), "boost_terms": tr.get("boost_terms", []),
            "wildcards_per_run": tr.get("wildcards_per_run", 0), "deep_per_run": tr.get("deep_per_run", 20),
            "min_relevance": tr.get("min_relevance", 5.5)}


def save_profile(root: Path, *, name: str, slug: str | None = None, template: str | None = None, overwrite: bool = False,
                 **fields: Any) -> dict[str, Any]:
    """Create (or, with overwrite, replace) a profile. Fields override the template; blank fields fall back to it."""
    base = dict(TEMPLATES.get(template or "blank", TEMPLATES["blank"]))
    if template and template not in TEMPLATES:
        raise ValueError(f"unknown template '{template}'. Available: {', '.join(sorted(TEMPLATES))}")
    for k, v in fields.items():
        if v is not None and v != "" and v != []:
            base[k] = v
    name = " ".join(name.split())[:60]
    if not name:
        raise ValueError("a profile needs a name")
    slug = slug or slugify(name)
    if not SLUG_RE.fullmatch(slug) or slug == "default":
        raise ValueError("profile id must be 1-40 characters: lowercase letters, digits and dashes (and not 'default')")
    f, i = _paths(root, slug)
    if f.exists() and not overwrite:
        raise FileExistsError(f"profile '{slug}' already exists")
    cats = _clean_list(base.get("categories"), 20, 30)
    wild = _clean_list(base.get("wildcard_categories"), 20, 30)
    for c in cats + wild:
        if not CATEGORY_RE.fullmatch(c):
            raise ValueError(f"'{c}' is not an arXiv category (examples: cs.IR, cs.DB, q-bio.NC)")
    if not cats:
        raise ValueError("choose at least one arXiv category")
    interests = _clean_list(base.get("interests"))
    if not interests:
        raise ValueError("add at least one interest (one per line)")
    goal = (base.get("goal") or "").strip() or ("What I want from research:\n" + "\n".join(f"- {x}" for x in interests[:12]))
    desc = " ".join(str(base.get("description") or "").split())[:240]
    accent = str(base.get("accent") or "blue")[:16]
    lines = ["# Generated by Chimera. Safe to edit by hand.", "",
             "[profile]", f"name = {_toml_str(name)}", f"description = {_toml_str(desc)}", f"accent = {_toml_str(accent)}",
             f"goal = {_toml_str(goal)}", "",
             "[arxiv]", f"categories = {_toml_list(cats)}", f"wildcard_categories = {_toml_list(wild)}",
             f"wildcard_terms = {_toml_list(_clean_list(base.get('wildcard_terms'), 40, 60))}",
             f"terms = {_toml_list(_clean_list(base.get('terms'), 40, 60))}",
             f"use_hf = {'true' if base.get('use_hf', True) else 'false'}", "",
             "[triage]", f"deep_per_run = {int(base.get('deep_per_run', 20))}", f"wildcards_per_run = {int(base.get('wildcards_per_run', 0))}",
             f"min_relevance = {float(base.get('min_relevance', 5.5))}"]
    boost = _clean_list(base.get("boost_terms"), 60, 60)
    if boost:
        lines.append(f"boost_terms = {_toml_list(boost)}")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    avoid = _clean_list(base.get("avoid"))
    text = f"# {name}: what to watch for\n\n## Goal\n" + "\n".join(f"- {g}" for g in goal.splitlines() if g.strip()) + "\n\n## Interests\n"
    text += "\n".join(f"- {x}" for x in interests) + "\n"
    if avoid:
        text += "\n## Not interested (deprioritise these)\n" + "\n".join(f"- {x}" for x in avoid) + "\n"
    i.write_text(text, encoding="utf-8")
    (f.parent / "data").mkdir(exist_ok=True)
    return {"slug": slug, "name": name, "path": str(f.parent)}


def set_active(root: Path, slug: str) -> None:
    if slug != "default" and not _paths(root, slug)[0].exists():
        raise KeyError(slug)
    (root / ACTIVE_FILE).write_text(slug + "\n", encoding="utf-8")


def template_names() -> list[dict[str, str]]:
    return [{"id": k, "name": v["name"], "description": v["description"]} for k, v in TEMPLATES.items() if k != "blank"]


def migrate_legacy(root: Path) -> list[str]:
    """Move the original root-level data/, vault/ and profile/interests.md into profiles/default/. Renames only; nothing is deleted."""
    root = Path(root)
    dest = root / "profiles" / "default"
    moves = [(root / "data", dest / "data"), (root / "vault", dest / "vault"), (root / "profile" / "interests.md", dest / "interests.md"),
             (root / "profile" / "background.md", dest / "background.md"), (root / "profile" / "supervisors.json", dest / "supervisors.json")]
    done: list[str] = []
    dest.mkdir(parents=True, exist_ok=True)
    for src, dst in moves:
        if src.exists() and not dst.exists():
            src.rename(dst)
            done.append(f"{src.relative_to(root)} -> {dst.relative_to(root)}")
        elif src.exists() and dst.exists() and src.is_dir() and not any(dst.iterdir()):
            dst.rmdir()
            src.rename(dst)
            done.append(f"{src.relative_to(root)} -> {dst.relative_to(root)}")
    return done
