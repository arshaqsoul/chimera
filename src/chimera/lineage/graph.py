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
    nodes = []
    for p in db.list_papers():
        pid = p["id"]
        if pid not in main:
            continue
        nodes.append({"id": pid, "title": p["title"], "year": years.get(pid) or int((p.get("published_at") or "0")[:4]),
                      "concept": main[pid], "others": others.get(pid, []), "from_abstract": not p.get("md_path"),
                      "limitations": p.get("limitations") or "", "url": p.get("landing_url") or ""})
    nodes.sort(key=lambda n: (n["year"], n["id"]))
    year = {n["id"]: n["year"] for n in nodes}
    edges, backwards = [], []
    for r in db.conn.execute("SELECT src, dst, relation, quote, review FROM lineage_edges ORDER BY src, dst"):
        if r["src"] not in year or r["dst"] not in year:
            continue
        if year[r["src"]] > year[r["dst"]]:
            backwards.append({"src": r["src"], "dst": r["dst"]})
        else:
            edges.append(dict(r))
    return {"concepts": [vars(c) for c in concepts], "nodes": nodes, "edges": edges,
            "error_rate": json.loads(db.get_meta("lineage_error_rate", '{"checked": 0, "wrong": 0}')),
            "flagged": {"unmatched": json.loads(db.get_meta("lineage_unmatched", "[]")), "backwards": backwards}}
