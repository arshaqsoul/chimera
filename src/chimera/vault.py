"""Obsidian vault export (and idea sync back). Generated text lives between markers; anything you write outside them is kept."""
from __future__ import annotations

import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import Config
from .db import DB
from .taxonomy import SECTIONS, TOPIC_BY_SLUG, TOPICS

START = "<!-- chimera:start -->"
END = "<!-- chimera:end -->"
_BAD = re.compile(r'[\\/:*?"<>|#^\[\]]')


def safe_name(text: str, limit: int = 80) -> str:
    t = _BAD.sub("", " ".join(text.split())).strip(" .")
    return (t[:limit].rstrip(" .") or "untitled")


def paper_note_name(p: dict[str, Any]) -> str:
    return f"{safe_name(p['title'], 78)} - {p.get('arxiv_id') or p['id']}"


def idea_note_name(i: dict[str, Any]) -> str:
    return safe_name(i["title"], 90)


def _yaml_list(items: list[str]) -> str:
    return "[" + ", ".join(f'"{x}"' if re.search(r"[:,#\[\]]", x) else x for x in items) + "]"


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---"):
        return {}, text
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.DOTALL)
    if not m:
        return {}, text
    meta: dict[str, Any] = {}
    for line in m.group(1).splitlines():
        kv = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if not kv:
            continue
        key, val = kv.group(1), kv.group(2).strip()
        if val.startswith("[") and val.endswith("]"):
            meta[key] = [x.strip().strip('"\'') for x in val[1:-1].split(",") if x.strip()]
        elif re.fullmatch(r"-?\d+", val):
            meta[key] = int(val)
        elif val in ("null", "~", ""):
            meta[key] = None
        else:
            meta[key] = val.strip('"\'')
    return meta, m.group(2)


def _write_managed(path: Path, frontmatter: str, managed: str, default_tail: str = "") -> None:
    """Write `frontmatter + managed block`, preserving whatever the user wrote after the END marker."""
    tail = default_tail
    if path.exists():
        old = path.read_text(encoding="utf-8")
        if END in old:
            tail = old.split(END, 1)[1]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{frontmatter}\n{START}\n{managed.strip()}\n{END}{tail}", encoding="utf-8")


def _link(p: dict[str, Any]) -> str:
    return f"[[{paper_note_name(p)}|{p['title']}]]" if len(p["title"]) < 90 else f"[[{paper_note_name(p)}]]"


def export_vault(db: DB, cfg: Config) -> dict[str, int]:
    root = cfg.vault_path
    root.mkdir(parents=True, exist_ok=True)
    (root / ".obsidian").mkdir(exist_ok=True)
    stats = {"papers": 0, "concepts": 0, "topics": 0, "ideas": 0, "digests": 0}
    papers = db.list_papers(where="status='analyzed'", order="published_at DESC")
    by_id = {p["id"]: p for p in papers}
    idea_rows = db.list_ideas(limit=100000)

    # ---- papers
    for p in papers:
        scores = p.get("scores") or {}
        fm = "\n".join([
            "---", f"id: {p['id']}", f"arxiv: {p.get('arxiv_id')}", f'title: "{p["title"].replace(chr(34), chr(39))}"',
            f"published: {(p.get('published_at') or '')[:10]}", f"score: {p.get('breakthrough_score')}",
            f"topic: {p.get('primary_topic')}", f"topics: {_yaml_list(p.get('topics') or [])}", f"concepts: {_yaml_list(p.get('concepts') or [])}",
            f"wildcard: {'true' if p.get('is_wildcard') else 'false'}", f"upvotes: {p.get('upvotes') if p.get('upvotes') is not None else 'null'}",
            "tags: [paper]", "---",
        ])
        topic = TOPIC_BY_SLUG.get(p.get("primary_topic") or "")
        kp = "\n".join(f"- {x}" for x in (p.get("key_points") or []))
        concepts = " ".join(f"[[{safe_name(c, 50)}]]" for c in p.get("concepts") or [])
        ideas = [i for i in idea_rows if p["id"] in (i["paper_ids"] or [])]
        idea_links = "\n".join(f"- [[{idea_note_name(i)}]] ({i['status']})" for i in ideas)
        body = f"""# {p['title']}

**Score {p.get('breakthrough_score')}** · {topic.label if topic else p.get('primary_topic')} · [arXiv]({p.get('landing_url')}) · {(p.get('published_at') or '')[:10]}

{p.get('summary') or ''}

{kp}

**Problem.** {p.get('problem') or ''}

**How the problem was evidenced.** {p.get('problem_evidence') or ''}

**Mechanism.** {p.get('mechanism') or ''}

**Limitations.** {p.get('limitations') or ''}

**Why it matters.** {p.get('why') or ''}
{('**Sceptic says.** ' + p['critique']) if p.get('critique') else ''}

Scores: {', '.join(f'{k} {v:g}' for k, v in scores.items())}

Concepts: {concepts}

Topic: [[{safe_name(topic.label if topic else 'Other AI research')}]]"""
        if idea_links:
            body += f"\n\nIdeas using this paper:\n{idea_links}"
        _write_managed(root / "Papers" / f"{paper_note_name(p)}.md", fm, body, "\n\n## My notes\n\n")
        stats["papers"] += 1

    # ---- concepts
    for concept, n in db.concept_counts(limit=1000):
        ids = [pid for pid in db.papers_for_concept(concept) if pid in by_id]
        if not ids:
            continue
        links = "\n".join(f"- {_link(by_id[pid])}" for pid in sorted(ids, key=lambda x: -(by_id[x]["breakthrough_score"] or 0)))
        _write_managed(root / "Concepts" / f"{safe_name(concept, 50)}.md", "---\ntags: [concept]\n---", f"# {concept}\n\n{n} papers\n\n{links}")
        stats["concepts"] += 1

    # ---- topic maps of content
    for t in TOPICS:
        in_topic = sorted([p for p in papers if p.get("primary_topic") == t.slug], key=lambda p: -(p["breakthrough_score"] or 0))
        links = "\n".join(f"- {_link(p)} ({p['breakthrough_score']})" for p in in_topic) or "_Nothing yet._"
        _write_managed(root / "Topics" / f"{safe_name(t.label)}.md", "---\ntags: [topic]\n---", f"# {t.label}\n\n{t.description}\n\n{links}")
        stats["topics"] += 1

    # ---- ideas
    for i in idea_rows:
        path = root / "Ideas" / f"{idea_note_name(i)}.md"
        fm = "\n".join(["---", f"id: {i['id']}", f"kind: {i['kind']}", f"status: {i['status']}", f"rating: {i['rating'] if i['rating'] is not None else 'null'}",
                        f"tags: {_yaml_list(['idea', *(i.get('tags') or [])])}", "---"])
        sources = "\n".join(f"- {_link(by_id[pid])}" for pid in (i["paper_ids"] or []) if pid in by_id)
        body = f"# {i['title']}\n\n{i['body']}\n\n**Built from**\n{sources}"
        default_tail = f"\n\n## My notes\n\n{i['notes']}\n" if i.get("notes") else "\n\n## My notes\n\n"
        _write_managed(path, fm, body, default_tail)
        stats["ideas"] += 1

    # ---- digests
    for d in db.list_digests(limit=400):
        data = d["data"] or {}
        lines = [f"# {d['kind'].title()} digest {d['day']}", ""]
        if data.get("headline"):
            lines += [f"**{data['headline']}**", ""]
        if data.get("narrative"):
            lines += [data["narrative"], ""]
        for pick in data.get("picks") or []:
            p = by_id.get(pick["id"])
            lines.append(f"- {_link(p) if p else pick['title']} ({pick['score']}): {pick.get('why') or ''}")
        for s in data.get("sections") or []:
            lines += ["", f"## {s['label']}"]
            lines += [f"- {_link(by_id[x['id']]) if x['id'] in by_id else x['title']}" for x in s["papers"]]
        _write_managed(root / "Digests" / f"{d['day']} {d['kind']}.md", f"---\ntags: [digest]\ndate: {d['day']}\n---", "\n".join(lines))
        stats["digests"] += 1

    # ---- PhD supervisor scout
    try:
        from . import scout
        ranked = [r for r in scout.match(db, None, cfg) if r["have_works"]]
        pitches = scout.list_pitches(db)
    except Exception:  # noqa: BLE001  (never let the optional scout break a vault export)
        ranked, pitches = [], []
    if ranked:
        lines = [f"# PhD supervisor scout", "", f"{cfg.scout.program}. Ranked by overlap of their recent work with your interests and reading.", ""]
        for i, r in enumerate(ranked, 1):
            lines += [f"## {i}. {r['name']} (score {r['score']})", f"Listed areas: {r['areas']}  ", f"Domains seen in their work: {', '.join(r['domains']) or 'n/a'}"]
            lines += [f"- ({w['year']}) {w['title']}" for w in r["recent_works"][:4]]
            lines += [f"- You read [[{safe_name(b['paper_title'] or b['paper_id'])}]] ↔ their *{b['work_title']}* ({b['similarity']})" for b in r["bridges"][:2]]
            lines.append("")
        if pitches:
            lines += ["# Pitch angles", ""]
            for pt in pitches:
                a = pt["data"]
                lines += [f"## {pt['title']} → {pt['supervisor']}", f"**Problem**: {a.get('problem', '')}", f"**Approach**: {a.get('approach', '')}",
                          f"**Why them**: {a.get('why_this_supervisor', '')}", f"**First year**: {a.get('first_year_plan', '')}", f"**Risks**: {a.get('risks', '')}", ""]
        _write_managed(root / "PhD Supervisor Scout.md", "---\ntags: [phd]\n---", "\n".join(lines), "\n\n## My notes\n")
        stats["supervisors"] = len(ranked)

    # ---- home
    top = sorted(papers, key=lambda p: -(p["breakthrough_score"] or 0))[:15]
    home = f"""# Chimera

Generated {datetime.now():%Y-%m-%d %H:%M}. Papers: {len(papers)} · Ideas: {len(idea_rows)}

## Highest scoring
{chr(10).join(f'- {_link(p)} ({p["breakthrough_score"]})' for p in top)}

## Areas
{chr(10).join(f'- {s.label}: ' + ', '.join(f'[[{safe_name(t.label)}]]' for t in TOPICS if t.section == s.slug) for s in SECTIONS)}

## Open ideas (needs the Dataview plugin)
```dataview
TABLE status, rating FROM "Ideas" WHERE status != "dropped" SORT rating DESC
```
"""
    _write_managed(root / "Chimera Home.md", "---\ntags: [home]\n---", home)
    return stats


def sync_ideas_from_vault(db: DB, cfg: Config) -> dict[str, int]:
    """Pull status/rating/notes (and brand-new idea notes) back from Obsidian into the database."""
    folder = cfg.vault_path / "Ideas"
    stats = {"updated": 0, "created": 0}
    if not folder.exists():
        return stats
    for path in sorted(folder.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        meta, body = parse_frontmatter(text)
        notes = body.split(END, 1)[1].strip() if END in body else ""
        notes = re.sub(r"^#+\s*My notes\s*", "", notes, flags=re.IGNORECASE).strip()
        idea_id = meta.get("id")
        if idea_id and db.get_idea(str(idea_id)):
            cur = db.get_idea(str(idea_id))
            changes: dict[str, Any] = {}
            if meta.get("status") and meta["status"] != cur["status"]:
                changes["status"] = meta["status"]
            if "rating" in meta and meta["rating"] != cur["rating"]:
                changes["rating"] = meta["rating"]
            if notes != (cur.get("notes") or "").strip():
                changes["notes"] = notes
            if changes:
                db.update_idea(str(idea_id), **changes)
                stats["updated"] += 1
        elif not idea_id:  # a note the user dropped into Ideas/ by hand
            title = path.stem
            new_id = "idea-" + re.sub(r"[^a-z0-9]+", "", title.lower())[:10] + f"{int(path.stat().st_mtime) % 100000}"
            db.save_idea({"id": new_id, "title": title, "kind": "user", "body": body.strip(), "paper_ids": [],
                          "tags": [t for t in (meta.get("tags") or []) if t != "idea"], "status": meta.get("status") or "new",
                          "rating": meta.get("rating"), "notes": "", "data": {}})
            path.write_text(f"---\nid: {new_id}\nkind: user\nstatus: {meta.get('status') or 'new'}\nrating: {meta.get('rating') if meta.get('rating') is not None else 'null'}\ntags: [idea]\n---\n{body.lstrip()}", encoding="utf-8")
            stats["created"] += 1
    return stats
