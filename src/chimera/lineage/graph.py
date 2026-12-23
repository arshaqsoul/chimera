"""The one document the lineage page draws."""
from __future__ import annotations

import json
from typing import Any

from ..db import DB
from .seeds import Concept, Seed, paper_id


def build(db: DB, concepts: list[Concept], seeds: list[Seed]) -> dict[str, Any]:
    years = {paper_id(s): s.year for s in seeds}
    main: dict[str, str] = {}
    others: dict[str, list[str]] = {}
    for r in db.conn.execute("SELECT paper_id, concept, is_main FROM lineage_concepts ORDER BY concept"):
        if r["is_main"]:
            main[r["paper_id"]] = r["concept"]
        else:
            others.setdefault(r["paper_id"], []).append(r["concept"])
    known = {c.id for c in concepts}
    nodes, dated, unknown = [], {}, []
    for p in db.list_papers(where="id IN (SELECT paper_id FROM lineage_concepts WHERE is_main=1)"):
        pid = p["id"]
        if pid not in main:
            continue
        if main[pid] not in known:
            unknown.append(pid)
            continue
        when = p.get("published_at") or ""
        dated[pid] = None if "-01-01T" in when or len(when) <= 10 and when.endswith("-01-01") else when
        nodes.append({"id": pid, "title": p["title"], "year": years.get(pid) or int((p.get("published_at") or "0")[:4]),
                      "concept": main[pid], "others": others.get(pid, []), "from_abstract": not p.get("md_path"),
                      "limitations": p.get("limitations") or "", "url": p.get("landing_url") or ""})
    nodes.sort(key=lambda n: (n["year"], n["id"]))
    year = {n["id"]: n["year"] for n in nodes}
    edges, backwards = [], []
    for r in db.conn.execute("SELECT src, dst, relation, quote, review FROM lineage_edges ORDER BY src, dst"):
        if r["src"] not in year or r["dst"] not in year:
            continue
        a, b = r["src"], r["dst"]
        same_year_reversed = year[a] == year[b] and dated[a] and dated[b] and dated[a] > dated[b]
        if year[a] > year[b] or same_year_reversed:
            backwards.append({"src": r["src"], "dst": r["dst"]})
        else:
            edges.append(dict(r))
    return {"concepts": [vars(c) for c in concepts], "nodes": nodes, "edges": edges,
            "error_rate": json.loads(db.get_meta("lineage_error_rate", '{"checked": 0, "wrong": 0}')),
            "flagged": {"unmatched": sorted(set(json.loads(db.get_meta("lineage_unmatched", "[]")) + unknown)), "backwards": backwards}}
