from __future__ import annotations

import httpx
import pytest

from chimera import pipeline
from chimera.lineage import seeds as seeds_mod

CONCEPTS = """
[[concept]]
id = "transformer"
name = "Transformer"
definition = "Attention-only network."
family = "architecture"

[[concept]]
id = "rlhf"
name = "RLHF"
definition = "Learning from human preferences."
family = "alignment"
"""


def _write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_load_concepts(tmp_path):
    got = seeds_mod.load_concepts(_write(tmp_path, "c.toml", CONCEPTS))
    assert [c.id for c in got] == ["transformer", "rlhf"]


@pytest.mark.parametrize("bad", [
    CONCEPTS.replace('family = "alignment"', 'family = "magic"'),
    CONCEPTS.replace('id = "rlhf"', 'id = "transformer"'),
])
def test_load_concepts_rejects_bad(tmp_path, bad):
    with pytest.raises(ValueError):
        seeds_mod.load_concepts(_write(tmp_path, "c.toml", bad))


SEED = """
[[seed]]
key = "attention"
title = "Attention Is All You Need"
year = 2017
concept = "transformer"
arxiv_id = "1706.03762"
"""


def test_load_seeds_and_paper_id(tmp_path):
    concepts = seeds_mod.load_concepts(_write(tmp_path, "c.toml", CONCEPTS))
    old = SEED + '\n[[seed]]\nkey = "lstm"\ntitle = "Long Short-Term Memory"\nyear = 1997\nconcept = "transformer"\n'
    got = seeds_mod.load_seeds(_write(tmp_path, "s.toml", old), concepts)
    assert [seeds_mod.paper_id(s) for s in got] == ["arxiv-1706.03762", "seed-lstm"]


@pytest.mark.parametrize("bad,word", [
    (SEED.replace('concept = "transformer"', 'concept = "nope"'), "attention"),
    (SEED + SEED, "attention"),
    (SEED.replace("year = 2017\n", ""), "attention"),
])
def test_load_seeds_rejects_bad(tmp_path, bad, word):
    concepts = seeds_mod.load_concepts(_write(tmp_path, "c.toml", CONCEPTS))
    with pytest.raises(ValueError, match=word):
        seeds_mod.load_seeds(_write(tmp_path, "s.toml", bad), concepts)


def test_collect_false_ingests_nothing(core):
    core.cfg.arxiv.collect = False

    def handler(request):
        raise AssertionError(f"no request expected, got {request.url}")

    stats = pipeline.ingest(core.db, core.cfg, httpx.Client(transport=httpx.MockTransport(handler)), days=2, sleep=lambda s: None)
    assert stats == {"arxiv": 0, "wildcard": 0, "hf": 0, "new": 0}
