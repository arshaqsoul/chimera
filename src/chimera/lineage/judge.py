"""Turn citations into arrows: the local model says how, code checks that its quote is really in the text."""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any, Callable

from ..db import DB
from ..llm import LLM, LLMError, chat_json
from .quotes import mention_test, passages_mentioning, quote_in

RELATIONS = ("builds_on", "improves", "replaces", "mentions")
SCHEMA = {
    "title": "LineageEdge",
    "type": "object",
    "properties": {"relation": {"type": "string", "enum": list(RELATIONS)}, "quote": {"type": "string"}},
    "required": ["relation", "quote"],
}
SYSTEM = """You decide how a LATER paper relates to an EARLIER paper it cites, using only the passages given.
builds_on: the later paper's method uses the earlier paper's method as a foundation.
improves: it takes the earlier method and makes it better on the same job.
replaces: it proposes something that does away with the earlier method.
mentions: anything else, including related work, lists of prior work, datasets, baselines, tools and background. When unsure, choose mentions.
Comparing against it, or beating its score, is not improves: improves and builds_on need the later METHOD to start from the earlier one.
`quote`: copy one whole sentence, character for character, from the passages. It must be the sentence that names or cites the EARLIER paper
and shows the relation, not a neighbouring sentence."""


def _meta_list(db: DB, key: str) -> list:
    return json.loads(db.get_meta(key, "[]"))


def judge(db: DB, llm: LLM, seed_aliases: dict[str, list[str]] | None = None, progress: Callable[[str], None] = lambda m: None,
          redo: bool = False) -> dict[str, int]:
    """`redo` asks again about everything no person has ruled on."""
    if redo:
        with db.tx() as c:
            c.execute("DELETE FROM lineage_edges WHERE review='model'")
        db.set_meta("lineage_rejected", "[]")
    res = {"edges": 0, "rejected": 0, "no_text": 0, "no_mention": 0}
    done = {(r[0], r[1]) for r in db.conn.execute("SELECT dst, src FROM lineage_edges")}
    rejected = {tuple(x) for x in _meta_list(db, "lineage_rejected")}
    ruled_out = {tuple(x) for x in _meta_list(db, "lineage_wrong")}
    todo = [(r[0], r[1]) for r in db.conn.execute("SELECT dst, src FROM citations ORDER BY dst, src")]
    for i, (dst, src) in enumerate(todo, 1):
        if (dst, src) in done | rejected | ruled_out:
            continue
        later, earlier = db.get_paper(dst), db.get_paper(src)
        if not later or not earlier:
            continue
        md = later.get("md_path")
        text = Path(md).read_text(encoding="utf-8") if md and Path(md).exists() else (later.get("abstract") or "")
        if not text:
            res["no_text"] += 1
            continue
        cited = {"title": earlier["title"], "authors": earlier.get("authors"), "year": int((earlier.get("published_at") or "0")[:4]),
                 "aliases": (seed_aliases or {}).get(src, [])}
        passages = passages_mentioning(text, cited)
        if not passages:
            res["no_mention"] += 1
            continue
        progress(f"[{i}/{len(todo)}] {later['title'][:40]} <- {earlier['title'][:40]}")
        try:
            out = chat_json(llm, SYSTEM, f"LATER PAPER: {later['title']}\nITS METHOD: {later.get('mechanism') or ''}\n"
                                         f"EARLIER PAPER: {earlier['title']}\nITS METHOD: {earlier.get('mechanism') or ''}\n\nPASSAGES FROM THE LATER PAPER:\n"
                                         + "\n---\n".join(passages), SCHEMA, max_tokens=300)
        except LLMError as exc:
            if "Cannot reach" in str(exc):
                progress("LLM server unreachable, stopping; run again to continue.")
                break
            if not str(exc).startswith("Model did not return"):  # server trouble, not an answer: ask again next run
                progress(f"  skipped for now: {exc}")
                continue
            out = {}
        if out.get("relation") in RELATIONS and any(quote_in(out.get("quote") or "", p) for p in passages):
            if out["relation"] != "mentions" and not mention_test(text, cited)(out["quote"]):
                out["relation"] = "mentions"  # a real sentence, but not one about the earlier paper
            with db.tx() as c:
                c.execute("INSERT OR IGNORE INTO lineage_edges (dst, src, relation, quote) VALUES (?,?,?,?)",
                          (dst, src, out["relation"], out["quote"]))
            res["edges"] += 1
        else:
            rejected.add((dst, src))
            db.set_meta("lineage_rejected", json.dumps(sorted(rejected)))
            res["rejected"] += 1
            progress(f"  no arrow: answer had no usable relation and quote ({dst} <- {src})")
    return res


def export_review(db: DB, path: Path, *, seed_ids: set[str] | None = None, sample: int | None = None) -> int:
    """Write arrows nobody has checked yet. Fill each `verdict` with ok, another relation, or wrong."""
    if path.exists() and any(e.get("verdict") for e in json.loads(path.read_text(encoding="utf-8")).get("edges", [])):
        raise ValueError(f"{path} has verdicts that were not imported; run review-import first or move the file")
    rows = [dict(r) for r in db.conn.execute("SELECT dst, src, relation, quote FROM lineage_edges WHERE review='model' ORDER BY dst, src")]
    if seed_ids is not None:
        rows = [r for r in rows if r["dst"] in seed_ids and r["src"] in seed_ids]
    if sample and len(rows) > sample:
        rows = random.sample(rows, sample)
    for r in rows:
        r["later"], r["earlier"], r["verdict"] = db.get_paper(r["dst"])["title"], db.get_paper(r["src"])["title"], ""
    path.write_text(json.dumps({"sample": bool(sample), "edges": rows}, indent=1, ensure_ascii=False), encoding="utf-8")
    return len(rows)


def import_review(db: DB, path: Path) -> dict[str, int]:
    data = json.loads(path.read_text(encoding="utf-8"))
    res = {"reviewed": 0, "wrong": 0}
    ruled_out = {tuple(x) for x in _meta_list(db, "lineage_wrong")}
    for e in data["edges"]:
        verdict, key = e.get("verdict"), (e["dst"], e["src"])
        if verdict not in ("ok", "wrong", *RELATIONS):
            continue
        res["reviewed"] += 1
        res["wrong"] += verdict != "ok" and verdict != e["relation"]
        with db.tx() as c:
            if verdict == "wrong":
                c.execute("DELETE FROM lineage_edges WHERE dst=? AND src=?", key)
                ruled_out.add(key)
            else:
                c.execute("UPDATE lineage_edges SET relation=?, review='reviewed' WHERE dst=? AND src=?",
                          (e["relation"] if verdict == "ok" else verdict, *key))
    db.set_meta("lineage_wrong", json.dumps(sorted(ruled_out)))
    path.replace(path.with_suffix(".imported.json"))
    if data.get("sample"):
        db.set_meta("lineage_error_rate", json.dumps({"checked": res["reviewed"], "wrong": res["wrong"]}))
    return res
