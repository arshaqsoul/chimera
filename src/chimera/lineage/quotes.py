"""Find where a paper talks about an earlier one, and check that a quote really is in the text."""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Callable

from ..parse import main_body, split_references

MIN_QUOTE = 40
_PUNCT = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-"})


def normalise(text: str) -> str:
    """Undo PDF noise: ligatures, line-break hyphens, markdown marks, spacing and case."""
    t = unicodedata.normalize("NFKC", text).translate(_PUNCT)
    t = re.sub(r"(?<=\w)-\s+(?=[a-z])", "", t)
    t = re.sub(r"[*_#`\-]", "", t)
    return " ".join(t.split()).lower()


def quote_in(quote: str, text: str) -> bool:
    q = normalise(quote).strip(" \"'.")
    return len(q) >= MIN_QUOTE and q in normalise(text)


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", normalise(text))


def _entry(refs: str, title: str) -> tuple[int | None, str]:
    """(number, text) of the reference-list entry holding the cited title; number is None for unnumbered lists."""
    key = _key(title)
    if not key or not refs:
        return None, ""
    parts = re.split(r"(?m)^[ \t]*(?:[-*][ \t]*)?(?:\[(\d{1,3})\]|(\d{1,3})\.(?=[ \t]))", refs)
    for square, dotted, entry in zip(parts[1::3], parts[2::3], parts[3::3]):
        if key in _key(entry):
            return int(square or dotted), entry
    for block in re.split(r"\n\s*\n", refs):
        if key in _key(block):
            return None, block
    return None, ""


def _cites_number(sentence: str, numbers: set[int]) -> bool:
    for group in re.findall(r"\[([\d\s,;\-\u2013]+)\]", sentence):
        for part in re.split(r"[,;]", group):
            bounds = [int(x) for x in re.findall(r"\d+", part)]
            if bounds and any(bounds[0] <= n <= bounds[-1] for n in numbers):
                return True
    return False


def _author_year(surname: str, years: list[int]) -> re.Pattern:
    alt = "|".join(map(str, years))
    return re.compile(rf"{re.escape(surname)}[^.;\]\)]{{0,20}}(?:et al\.)?[^;\]]{{0,20}}(?:{alt})")


def mention_test(markdown: str, cited: dict[str, Any]) -> Callable[[str], bool]:
    """True for text that itself cites `cited`: by number, author-year or a known short name."""
    refs = split_references(markdown)[1]
    body = main_body(markdown)
    number, entry = _entry(refs, cited["title"])
    numbers = {number} if number else set()
    patterns = [re.compile(rf"(?<![\w-]){re.escape(a)}(?![\w])") for a in cited.get("aliases") or []]
    if cited.get("authors") and cited.get("year"):
        surname, year = cited["authors"][0].split()[-1], cited["year"]
        listed = [int(y) for y in re.findall(r"(?<![\d.])((?:19|20)\d\d)(?![\d.])", entry)]
        if listed:
            patterns.append(_author_year(surname, [listed[-1]]))  # the citing paper's own year for this work
        elif _author_year(surname, [year]).search(body):
            patterns.append(_author_year(surname, [year]))
        else:
            patterns.append(_author_year(surname, [year - 1, year + 1]))
    return lambda text: _cites_number(text, numbers) or any(p.search(text) for p in patterns)


def passages_mentioning(markdown: str, cited: dict[str, Any], limit: int = 6) -> list[str]:
    """Sentences (with one neighbour each side) that cite `cited`."""
    names = mention_test(markdown, cited)
    body = main_body(markdown)
    out: list[str] = []
    for block in re.split(r"\n\s*\n", body):
        sentences = re.split(r"(?<!et al\.)(?<=[.!?])\s+(?=[A-Z\[])", block.strip())
        covered = -1
        for i, s in enumerate(sentences):
            if i <= covered or not names(s):
                continue
            out.append(" ".join(sentences[max(i - 1, 0):i + 2]))
            covered = i + 1
            if len(out) >= limit:
                return out
    return out
