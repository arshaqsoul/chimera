"""Give every paper one main and up to three other concepts, only from the fixed list."""
from __future__ import annotations

import json

from typing import Any, Callable


from ..db import DB
from ..llm import LLM, LLMError, chat_json
from .seeds import Concept, Seed, paper_id

SCHEMA = {
    "title": "LineageConcepts",
    "type": "object",
    "properties": {"main": {"type": "string"}, "others": {"type": "array", "items": {"type": "string"}}},
    "required": ["main", "others"],
}
SYSTEM = ("You label a research paper with concept ids from a fixed list. `main` is the one the paper is mainly about, `others` up to "
          "three more it really uses or changes. Use only ids from the list. If none fits as main, set main to \"none\".\n\nCONCEPTS:\n{menu}")


def assign(db: DB, llm: LLM, concepts: list[Concept], seeds: list[Seed], progress: Callable[[str], None] = lambda m: None) -> dict[str, Any]:
    known = {c.id for c in concepts}
    seed_concept = {paper_id(s): s.concept for s in seeds}
    stored = {r[0]: r[1] for r in db.conn.execute("SELECT paper_id, concept FROM lineage_concepts WHERE is_main=1")}
    labelled = set(json.loads(db.get_meta("lineage_labelled", "[]")))  # ids the model has already read
    system = SYSTEM.format(menu="\n".join(f"{c.id}: {c.name}. {c.definition}" for c in concepts))
    res: dict[str, Any] = {"assigned": 0, "unmatched": []}
    for p in db.list_papers(order="published_at"):
        pid = p["id"]
        if pid in stored and seed_concept.get(pid) in (None, stored[pid]) and (pid in labelled or p["status"] != "analyzed"):
            continue
        main, others = seed_concept.get(pid), []
        if p["status"] == "analyzed":
            progress(f"concepts: {p['title'][:80]}")
            try:
                out = chat_json(llm, system, f"TITLE: {p['title']}\nSUMMARY: {p.get('summary') or p.get('abstract') or ''}\n"
                                             f"MECHANISM: {p.get('mechanism') or ''}", SCHEMA, max_tokens=200)
            except LLMError as exc:
                progress(f"  skipped: {exc}")
                if "Cannot reach" in str(exc):
                    break
                continue
            main = main or (out.get("main") if out.get("main") in known else None)
            others = [c for c in out.get("others") or [] if c in known]
        elif not main:
            continue  # not read yet
        if not main:
            res["unmatched"].append(pid)
            continue
        others = [c for c in dict.fromkeys(others) if c != main][:3]
        if p["status"] == "analyzed":
            labelled.add(pid)
        with db.tx() as c:
            c.execute("DELETE FROM lineage_concepts WHERE paper_id=?", (pid,))
            c.executemany("INSERT OR IGNORE INTO lineage_concepts VALUES (?,?,?)", [(pid, main, 1), *[(pid, o, 0) for o in others]])
        res["assigned"] += 1
    db.set_meta("lineage_labelled", json.dumps(sorted(labelled)))
    db.set_meta("lineage_unmatched", json.dumps(res["unmatched"]))
    return res
