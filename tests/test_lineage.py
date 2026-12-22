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


# ---------------------------------------------------------------- Task 6: arrows
SENTENCE = "Our model extends the Transformer of Vaswani et al. (2017) to long documents."


def pair(core, tmp_path, text=SENTENCE):
    md = tmp_path / "dst.md"
    md.write_text(f"# Intro\n\n{text}\n\nUnrelated closing sentence about nothing in particular at all.", encoding="utf-8")
    paper(core, "arxiv-1", title="Attention Is All You Need", year=2017, authors=["Ashish Vaswani"])
    paper(core, "arxiv-2", title="Longer", year=2020, md_path=str(md))
    with core.db.tx() as c:
        c.execute("INSERT INTO citations VALUES ('arxiv-2','arxiv-1')")


def edges(core):
    return [tuple(r) for r in core.db.conn.execute("SELECT dst, src, relation, review FROM lineage_edges")]


def run_judge(core, reply):
    from chimera.lineage.judge import judge
    llm = StubLLM(reply)
    return judge(core.db, llm), llm


def test_valid_quote_makes_model_edge(core, tmp_path):
    pair(core, tmp_path)
    res, _ = run_judge(core, {"relation": "builds_on", "quote": SENTENCE})
    assert res["edges"] == 1 and edges(core) == [("arxiv-2", "arxiv-1", "builds_on", "model")]


@pytest.mark.parametrize("reply", [
    {"relation": "builds_on", "quote": "Our model is a direct descendant of that famous architecture."},
    {"relation": "inspired_by", "quote": SENTENCE},
    {"relation": "builds_on", "quote": "Unrelated closing sentence about nothing in particular at all."},
])
def test_bad_answers_rejected_and_not_asked_again(core, tmp_path, reply):
    pair(core, tmp_path, SENTENCE + " Filler sentence one here. Filler sentence two here.")
    res, _ = run_judge(core, reply)
    assert res["rejected"] == 1 and edges(core) == []
    _, llm = run_judge(core, reply)
    assert llm.prompts == []


def test_rerun_keeps_reviewed_edges(core, tmp_path):
    pair(core, tmp_path)
    run_judge(core, {"relation": "builds_on", "quote": SENTENCE})
    core.db.conn.execute("UPDATE lineage_edges SET review='reviewed', relation='improves'")
    _, llm = run_judge(core, {"relation": "replaces", "quote": SENTENCE})
    assert llm.prompts == [] and edges(core) == [("arxiv-2", "arxiv-1", "improves", "reviewed")]


@pytest.mark.parametrize("verdict,expected,wrong", [
    ("ok", [("arxiv-2", "arxiv-1", "builds_on", "reviewed")], 0),
    ("mentions", [("arxiv-2", "arxiv-1", "mentions", "reviewed")], 1),
    ("wrong", [], 1),
])
def test_review_round_trip_records_error_rate(core, tmp_path, verdict, expected, wrong):
    from chimera.lineage.judge import export_review, import_review
    pair(core, tmp_path)
    run_judge(core, {"relation": "builds_on", "quote": SENTENCE})
    path = tmp_path / "review.json"
    export_review(core.db, path, sample=30)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["edges"][0]["verdict"] = verdict
    path.write_text(json.dumps(data), encoding="utf-8")
    assert import_review(core.db, path) == {"reviewed": 1, "wrong": wrong}
    assert edges(core) == expected
    assert json.loads(core.db.get_meta("lineage_error_rate")) == {"checked": 1, "wrong": wrong}


# ---------------------------------------------------------------- Task 7: graph
def graph_data(core):
    from chimera.lineage.graph import build
    return build(core.db, concept_list(), [])


def with_concept(core, pid, year, concept="a"):
    paper(core, pid, year=year)
    with core.db.tx() as c:
        c.execute("INSERT INTO lineage_concepts VALUES (?,?,1)", (pid, concept))


def test_graph_shape_and_backwards_edge_flagged(core):
    with_concept(core, "old", 2017)
    with_concept(core, "new", 2020)
    with core.db.tx() as c:
        c.execute("INSERT INTO lineage_edges VALUES ('new','old','builds_on','q','model')")
        c.execute("INSERT INTO lineage_edges VALUES ('old','new','mentions','q','model')")
    g = graph_data(core)
    assert set(g) == {"concepts", "nodes", "edges", "error_rate", "flagged"}
    assert [(n["id"], n["year"], n["concept"], n["from_abstract"]) for n in g["nodes"]] == [("old", 2017, "a", True), ("new", 2020, "a", True)]
    assert [(e["src"], e["dst"]) for e in g["edges"]] == [("old", "new")]
    assert g["flagged"]["backwards"] == [{"src": "new", "dst": "old"}]


def test_api_lineage_empty_profile(core):
    from fastapi.testclient import TestClient
    from chimera.api import create_app
    g = TestClient(create_app(core)).get("/api/lineage").json()
    assert g["nodes"] == [] and g["edges"] == [] and g["concepts"] == []


# ---------------------------------------------------------------- commands
@pytest.mark.parametrize("argv", [
    ["add", "--seeds"], ["add", "1706.03762"], ["add", "--candidates"], ["lineage", "concepts"], ["lineage", "cite"], ["lineage", "judge"],
    ["lineage", "review-export", "--seeds-only"], ["lineage", "review-export", "--sample", "30"], ["lineage", "review-import"], ["lineage", "expand"],
])
def test_commands_parse(argv):
    from chimera.cli import build_parser
    assert callable(build_parser().parse_args(argv).fn)


# ---------------------------------------------------------------- Task 10: expansion
def test_rank_orders_by_seed_links_then_citations_and_skips_held():
    from chimera.lineage.expand import rank
    links = {"x": {"s1"}, "y": {"s1", "s2"}, "z": {"s1"}, "held": {"s1", "s2", "s3"}}
    info = {k: {"title": k, "year": 2020, "citations": c} for k, c in {"x": 5, "y": 1, "z": 50, "held": 9}.items()}
    assert [c["id"] for c in rank(links, info, held={"held"})] == ["y", "z", "x"]


def test_candidates_round_trip_only_keep(tmp_path):
    from chimera.lineage.expand import load_kept, write_candidates
    path = tmp_path / "candidates.toml"
    write_candidates(path, [{"id": "2001.00001", "title": 'A "quoted" title', "year": 2020, "citations": 9, "links": 2, "concept": "a"},
                            {"id": "2001.00002", "title": "Other", "year": 2021, "citations": 1, "links": 1, "concept": "a"}])
    assert load_kept(path) == []
    path.write_text(path.read_text(encoding="utf-8").replace("keep = false", "keep = true", 1), encoding="utf-8")
    assert [(s.arxiv_id, s.title, s.concept) for s in load_kept(path)] == [("2001.00001", 'A "quoted" title', "a")]


def test_collect_candidates_from_references_and_citers(core):
    from chimera.lineage.expand import collect

    def handler(request):
        key = "citedPaper" if request.url.path.endswith("references") else "citingPaper"
        aid = "1409.0473" if key == "citedPaper" else "1810.04805"
        return httpx.Response(200, json={"data": [{key: {"externalIds": {"ArXiv": aid}, "title": aid, "year": 2018, "citationCount": 3}}]})

    got = collect(core.db, httpx.Client(transport=httpx.MockTransport(handler)), [seed()], sleep=lambda s: None)
    assert [(c["id"], c["concept"], c["links"]) for c in got] == [("1409.0473", "transformer", 1), ("1810.04805", "transformer", 1)]
