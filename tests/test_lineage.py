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


# ---------------------------------------------------------------- Task 3: concepts
import json


class StubLLM:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def chat(self, system, user, *, schema=None, max_tokens=None):
        self.prompts.append(user)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return json.dumps(reply)


def paper(core, pid, title="T", year=2020, **fields):
    core.db.upsert_paper({"id": pid, "title": title, "published_at": f"{year}-01-01", "abstract": fields.pop("abstract", "A.")})
    if fields:
        core.db.update_paper(pid, **fields)


def concept_list():
    return [seeds_mod.Concept(i, i.upper(), "d", "architecture") for i in ("a", "b", "c", "d", "e", "f")]


def concept_rows(core):
    return [tuple(r) for r in core.db.conn.execute("SELECT paper_id, concept, is_main FROM lineage_concepts ORDER BY is_main DESC, concept")]


def test_assign_keeps_only_listed_ids_max_four(core):
    from chimera.lineage.concepts import assign
    paper(core, "p1", status="analyzed")
    llm = StubLLM({"main": "a", "others": ["b", "invented", "c", "d", "e"]})
    assert assign(core.db, llm, concept_list(), [])["assigned"] == 1
    assert concept_rows(core) == [("p1", "a", 1), ("p1", "b", 0), ("p1", "c", 0), ("p1", "d", 0)]


def test_assign_unlisted_main_is_unmatched(core):
    from chimera.lineage.concepts import assign
    paper(core, "p1", status="analyzed")
    res = assign(core.db, StubLLM({"main": "nope", "others": ["b"]}), concept_list(), [])
    assert res["unmatched"] == ["p1"] and concept_rows(core) == []


def test_seed_concept_wins_as_main_even_unanalysed(core):
    from chimera.lineage.concepts import assign
    paper(core, "seed-k", status="indexed")
    assign(core.db, StubLLM({"main": "a", "others": []}), concept_list(), [seed(key="k", arxiv_id=None, concept="f")])
    assert concept_rows(core) == [("seed-k", "f", 1)]


# ---------------------------------------------------------------- Task 4: citations
def s2_http(answers, fails=0):
    state = {"fails": fails}

    def handler(request):
        if state["fails"]:
            state["fails"] -= 1
            return httpx.Response(429)
        return httpx.Response(200, json=[answers.get(i) for i in json.loads(request.content)["ids"]])
    return httpx.Client(transport=httpx.MockTransport(handler))


def cite(core, answers, fails=0, waits=None):
    from chimera.lineage import s2
    refs = s2.fetch_references(core.db, s2_http(answers, fails), sleep=(waits.append if waits is not None else lambda s: None))
    return s2.store_citations(core.db, refs)


def citation_rows(core):
    return sorted(tuple(r) for r in core.db.conn.execute("SELECT dst, src FROM citations"))


def test_references_stored_only_within_set_with_retry_and_rerun(core):
    core.db.upsert_paper({"id": "arxiv-2", "arxiv_id": "2", "title": "Newer", "published_at": "2020-01-01"})
    core.db.upsert_paper({"id": "arxiv-1", "arxiv_id": "1", "title": "Older", "published_at": "2018-01-01"})
    core.db.upsert_paper({"id": "seed-x", "title": "An Old Classic", "published_at": "1990-01-01"})
    answers = {"ARXIV:2": {"references": [{"externalIds": {"ArXiv": "1"}, "title": "Older"}, {"externalIds": None, "title": "An old classic."},
                                         {"externalIds": {"ArXiv": "77"}, "title": "Outside"}]},
               "ARXIV:1": {"references": []}}
    waits: list[float] = []
    cite(core, answers, fails=2, waits=waits)
    cite(core, answers)
    assert waits == [8, 16] and citation_rows(core) == [("arxiv-2", "arxiv-1"), ("arxiv-2", "seed-x")]


def test_withheld_or_missing_listed_not_fatal(core):
    for i in ("1", "2"):
        core.db.upsert_paper({"id": f"arxiv-{i}", "arxiv_id": i, "title": f"P{i}", "published_at": "2018-01-01"})
    res = cite(core, {"ARXIV:2": {"references": None}})
    assert sorted(res["unavailable"]) == ["arxiv-1", "arxiv-2"] and res["citations"] == 0


# ---------------------------------------------------------------- Task 5: quotes
def test_quote_survives_pdf_noise():
    from chimera.lineage.quotes import quote_in
    text = "We build on the Trans-\nformer of **Vaswani** et al., which is e\ufb03cient for long inputs."
    assert quote_in("We build on the Transformer of Vaswani et al., which is efficient", text)


def test_paraphrase_and_short_quote_rejected():
    from chimera.lineage.quotes import quote_in
    text = "We build on the Transformer of Vaswani et al."
    assert not quote_in("Our work extends the Transformer architecture by Vaswani and others", text)
    assert not quote_in("the Transformer", text)


CITED = {"title": "Attention Is All You Need", "authors": ["Ashish Vaswani"], "year": 2017, "aliases": ["Transformer"]}


def test_passages_by_number():
    from chimera.lineage.quotes import passages_mentioning
    md = ("# Intro\n\nOur model extends the architecture of [3, 7] to images. Other text here.\n\nNothing relevant [17].\n\n"
          "## References\n\n[7] A. Vaswani. Attention is all you need. 2017.\n")
    got = passages_mentioning(md, {**CITED, "aliases": []})
    assert len(got) == 1 and "extends the architecture of [3, 7]" in got[0]


def test_passages_by_author_year_and_alias_not_from_reference_list():
    from chimera.lineage.quotes import passages_mentioning
    md = ("# Intro\n\nAs shown by Vaswani et al. (2017), attention suffices.\n\nMore.\n\nFiller one. Filler two. "
          "We replace the Transformer decoder.\n\n## References\n\nVaswani, A. Transformer. Attention is all you need. 2017.\n")
    got = " ".join(passages_mentioning(md, CITED))
    assert "Vaswani et al. (2017)" in got and "replace the Transformer" in got and "Vaswani, A." not in got
