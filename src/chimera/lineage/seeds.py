"""The hand-curated inputs of a lineage profile: a fixed concept list and the landmark (seed) papers."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

FAMILIES = ("architecture", "attention", "training", "alignment", "reasoning", "efficiency", "data", "knowledge")


@dataclass
class Concept:
    id: str
    name: str
    definition: str
    family: str


@dataclass
class Seed:
    key: str
    title: str
    year: int
    concept: str
    arxiv_id: str | None = None
    doi: str | None = None
    authors: list[str] = field(default_factory=list)
    abstract: str = ""
    pdf_url: str | None = None
    pdf_approved: bool = False
    aliases: list[str] = field(default_factory=list)


def paper_id(seed: Seed) -> str:
    return f"arxiv-{seed.arxiv_id}" if seed.arxiv_id else f"seed-{seed.key}"


def _entries(path: Path, table: str, cls, key: str) -> list:
    out, seen = [], set()
    for raw in tomllib.loads(path.read_text(encoding="utf-8")).get(table, []):
        label = raw.get(key, "?")
        try:
            item = cls(**raw)
        except TypeError as exc:
            raise ValueError(f"{path.name}: {table} '{label}': {exc}") from None
        if getattr(item, key) in seen:
            raise ValueError(f"{path.name}: {table} '{label}' appears twice")
        seen.add(getattr(item, key))
        out.append(item)
    return out


def load_concepts(path: Path) -> list[Concept]:
    out = _entries(path, "concept", Concept, "id")
    for c in out:
        if c.family not in FAMILIES:
            raise ValueError(f"{path.name}: concept '{c.id}' has unknown family '{c.family}'")
    return out


def load_seeds(path: Path, concepts: list[Concept]) -> list[Seed]:
    out = _entries(path, "seed", Seed, "key")
    known = {c.id for c in concepts}
    for s in out:
        if s.concept not in known:
            raise ValueError(f"{path.name}: seed '{s.key}' uses unknown concept '{s.concept}'")
    return out
