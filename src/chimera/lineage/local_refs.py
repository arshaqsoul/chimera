"""Who cites whom, read from the reference lists saved with each paper. No outside service needed."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..db import DB
from ..parse import split_references
from .quotes import normalise

_BEFORE = r"(?:^|[.,:\"'\]\)])\s*"
_AFTER = r"(?=\s*(?:$|[.,;:\"'\(\[]|in |arxiv|corr|(?:19|20)\d\d))"


def _title_pattern(title: str) -> re.Pattern:
    """The whole title as an entry's title: 'Long Short-Term Memory' must not match 'Long short-term memory-networks ...'."""
    return re.compile(_BEFORE + re.escape(normalise(title).rstrip(".")) + _AFTER)


def store_local_citations(db: DB) -> dict[str, Any]:
    papers = db.list_papers(order="id")
    patterns = {p["id"]: _title_pattern(p["title"]) for p in papers}
    rows, without = set(), []
    for p in papers:
        md = p.get("md_path")
        refs = split_references(Path(md).read_text(encoding="utf-8"))[1] if md and Path(md).exists() else ""
        if not refs:
            without.append(p["id"])
            continue
        listed = normalise(refs)
        rows |= {(p["id"], src) for src, pattern in patterns.items() if src != p["id"] and pattern.search(listed)}
    with db.tx() as c:
        c.executemany("INSERT OR IGNORE INTO citations VALUES (?,?)", sorted(rows))
    return {"citations": len(rows), "without_list": without}
