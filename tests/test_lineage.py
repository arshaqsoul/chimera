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


# ---------------------------------------------------------------- Task 2: adding chosen papers
ARXIV_TITLES = {"1706.03762": "Attention Is All You Need", "2203.02155": "Training language models to follow instructions with human feedback"}


def atom_http(seen: list[str] | None = None):
    def handler(request):
        url = str(request.url)
        if seen is not None:
            seen.append(url)
        if "api/query" not in url:
            return httpx.Response(404)
        entries = "".join(
            f'<entry><id>http://arxiv.org/abs/{i}v1</id><published>2017-06-12T00:00:00Z</published><title>{ARXIV_TITLES[i]}</title>'
            f'<summary>Abstract of {i}.</summary><author><name>A B</name></author><category term="cs.CL"/></entry>'
            for i in request.url.params["id_list"].split(",") if i in ARXIV_TITLES)
        return httpx.Response(200, text=f'<feed xmlns="http://www.w3.org/2005/Atom">{entries}</feed>')
    return httpx.Client(transport=httpx.MockTransport(handler))


def seed(**kw):
    base = {"key": "attention", "title": "Attention Is All You Need", "year": 2017, "concept": "transformer", "arxiv_id": "1706.03762"}
    return seeds_mod.Seed(**{**base, **kw})


def add(core, seeds, **kw):
    from chimera.lineage.add import add_seeds
    return add_seeds(core.db, kw.pop("http", None) or atom_http(), seeds, sleep=lambda s: None)


def test_add_seeds_adds_and_queues(core):
    assert add(core, [seed()])["added"] == 1
    p = core.db.get_paper("arxiv-1706.03762")
    assert (p["status"], p["triage_score"]) == ("selected", 10)


@pytest.mark.parametrize("arxiv_id", ["2203.02155", "9999.99999"])
def test_add_refuses_wrong_or_missing_id(core, arxiv_id):
    res = add(core, [seed(arxiv_id=arxiv_id)])
    assert res["refused"] == ["attention"] and core.db.count_papers() == 0


def test_add_twice_is_idempotent(core):
    add(core, [seed()])
    core.db.update_paper("arxiv-1706.03762", status="analyzed")
    res = add(core, [seed()])
    assert (res["added"], res["existing"]) == (0, 1)
    assert core.db.get_paper("arxiv-1706.03762")["status"] == "analyzed"


def test_hand_entry_without_pdf_or_abstract_not_queued(core):
    res = add(core, [seed(key="lstm", title="Long Short-Term Memory", arxiv_id=None, year=1997)])
    p = core.db.get_paper("seed-lstm")
    assert p["status"] == "indexed" and p["published_at"].startswith("1997") and res["no_text"] == ["lstm"]


def test_unapproved_pdf_url_not_stored(core):
    seen: list[str] = []
    add(core, [seed(key="lstm", arxiv_id=None, pdf_url="https://example.org/lstm.pdf", abstract="Gates.")], http=atom_http(seen))
    p = core.db.get_paper("seed-lstm")
    assert p["pdf_url"] is None and p["status"] == "selected" and not seen


def test_process_hand_entry_makes_no_pdf_request(core):
    add(core, [seed(key="lstm", arxiv_id=None, abstract="Gates keep a memory.")])

    def handler(request):
        raise AssertionError(f"unexpected {request.url}")

    res = pipeline.process(core.db, core.llm, core.cfg, httpx.Client(transport=httpx.MockTransport(handler)))
    assert res["analyzed"] == 1
