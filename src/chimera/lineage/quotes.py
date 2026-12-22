"""Find where a paper talks about an earlier one, and check that a quote really is in the text."""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from ..parse import main_body

MIN_QUOTE = 40
_REF_HEADING = re.compile(r"^#{0,4}\s*\**\s*(references|bibliography)\s*\**\s*$", re.IGNORECASE | re.MULTILINE)


def normalise(text: str) -> str:
    """Undo PDF noise: ligatures, line-break hyphens, markdown marks, spacing and case."""
    t = unicodedata.normalize("NFKC", text)
    t = re.sub(r"-\s*\n\s*", "", t)
    t = re.sub(r"[*_#`\-]", "", t)
    return " ".join(t.split()).lower()


def quote_in(quote: str, text: str) -> bool:
    q = normalise(quote).strip(" \"'.")
    return len(q) >= MIN_QUOTE and q in normalise(text)


def _numbers(refs: str, title: str) -> set[int]:
    """Reference-list numbers whose entry contains the cited title."""
    key = re.sub(r"[^a-z0-9]", "", normalise(title))
    parts = re.split(r"(?m)^\s*(?:[-*]\s*)?\[(\d{1,3})\]", refs)
    return {int(n) for n, entry in zip(parts[1::2], parts[2::2]) if key and key in re.sub(r"[^a-z0-9]", "", normalise(entry))}


def _cites_number(sentence: str, numbers: set[int]) -> bool:
    for group in re.findall(r"\[([\d\s,;\-\u2013]+)\]", sentence):
        for part in re.split(r"[,;]", group):
            bounds = [int(x) for x in re.findall(r"\d+", part)]
            if bounds and any(bounds[0] <= n <= bounds[-1] for n in numbers):
                return True
    return False


def passages_mentioning(markdown: str, cited: dict[str, Any], limit: int = 6) -> list[str]:
    """Sentences (with one neighbour each side) that cite `cited` by number, author-year or a known short name."""
    body = main_body(markdown)
    heading = _REF_HEADING.search(markdown)
    if heading:
        body = body.split(heading.group(0))[0]
    numbers = _numbers(markdown[heading.end():], cited["title"]) if heading else set()
    patterns = [re.compile(rf"(?<![\w-]){re.escape(a)}(?![\w])") for a in cited.get("aliases") or []]
    if cited.get("authors") and cited.get("year"):
        surname = cited["authors"][0].split()[-1]
        years = "|".join(str(cited["year"] + d) for d in (-1, 0, 1))
        patterns.append(re.compile(rf"{re.escape(surname)}[^.;\]\)]{{0,20}}(?:et al\.)?[^;\]]{{0,20}}(?:{years})"))
    out: list[str] = []
    for block in re.split(r"\n\s*\n", body):
        sentences = re.split(r"(?<!et al\.)(?<=[.!?])\s+(?=[A-Z\[])", block.strip())
        covered = -1
        for i, s in enumerate(sentences):
            if i <= covered or not (_cites_number(s, numbers) or any(p.search(s) for p in patterns)):
                continue
            out.append(" ".join(sentences[max(i - 1, 0):i + 2]))
            covered = i + 1
            if len(out) >= limit:
                return out
    return out
