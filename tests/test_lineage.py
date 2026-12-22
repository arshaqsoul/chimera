from __future__ import annotations

import json
from datetime import date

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


# ---------------------------------------------------------------- review findings
REAL = ("# Title\n\n" + "Intro sentence about the problem at hand. " * 20 + "\n\nOur model extends the architecture of [2] to long documents.\n\n"
        "**References**\n\n\n[1] Some Other Author. A different paper. 2016.\n\n\n[2] Ashish Vaswani et al. Attention is all\n\nyou need. 2017.\n")


def test_reference_list_survives_cleaning_when_asked_and_numbers_match():
    from chimera.lineage.quotes import passages_mentioning
    from chimera.parse import clean_markdown, main_body
    md = clean_markdown(REAL.replace("**References**", "# References"), keep_references=True)
    assert len(passages_mentioning(md, {**CITED, "aliases": []})) == 1
    assert "Some Other Author" not in main_body(md)
    assert "Some Other Author" not in clean_markdown(REAL.replace("**References**", "# References"))


def test_dot_numbered_and_bold_heading_reference_list():
    from chimera.lineage.quotes import passages_mentioning
    md = REAL.replace("[1] Some", "1. Some").replace("[2] Ashish", "2. Ashish")
    assert len(passages_mentioning(md, {**CITED, "aliases": []})) == 1


def test_curly_quotes_dashes_and_hyphen_space_still_match():
    from chimera.lineage.quotes import quote_in
    text = "We call this \u201cattention\u201d and build the Trans- former on it \u2014 as before."
    assert quote_in('We call this "attention" and build the Transformer on it - as before', text)


def test_author_year_uses_the_year_in_the_reference_entry():
    from chimera.lineage.quotes import passages_mentioning
    gpt = {"title": "Improving Language Understanding", "authors": ["Alec Radford"], "year": 2018, "aliases": []}
    md = "# T\n\nWe follow Radford et al. (2019) for scale.\n\nFiller one. Filler two. Radford et al. (2018) pretrain first."
    got = " ".join(passages_mentioning(md, gpt))
    assert "pretrain first" in got and "for scale" not in got


def test_server_error_is_not_a_rejection_and_redo_keeps_human_verdicts(core, tmp_path):
    from chimera.lineage.judge import export_review, import_review, judge
    from chimera.llm import LLMError

    class Broken:
        def chat(self, *a, **k):
            raise LLMError("Ollama returned 500")

    pair(core, tmp_path)
    assert judge(core.db, Broken())["rejected"] == 0
    assert run_judge(core, {"relation": "mentions", "quote": "nothing like the text at all, not even close"})[0]["rejected"] == 1
    judge(core.db, StubLLM({"relation": "builds_on", "quote": SENTENCE}), redo=True)
    assert edges(core)[0][2] == "builds_on"
    path = tmp_path / "review.json"
    export_review(core.db, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["edges"][0]["verdict"] = "wrong"
    path.write_text(json.dumps(data), encoding="utf-8")
    import_review(core.db, path)
    assert judge(core.db, StubLLM({"relation": "builds_on", "quote": SENTENCE}), redo=True)["edges"] == 0


def test_review_export_will_not_overwrite_verdicts(core, tmp_path):
    from chimera.lineage.judge import export_review
    path = tmp_path / "review.json"
    path.write_text(json.dumps({"edges": [{"verdict": "ok"}]}), encoding="utf-8")
    with pytest.raises(ValueError):
        export_review(core.db, path)


def test_cite_keeps_good_batches_when_one_fails_and_lists_empty(core, monkeypatch):
    from chimera.lineage import s2
    monkeypatch.setattr(s2, "BATCH", 1)
    for i in ("1", "2", "3"):
        core.db.upsert_paper({"id": f"arxiv-{i}", "arxiv_id": i, "title": f"P{i}", "published_at": "2018-01-01"})

    def handler(request):
        pid = json.loads(request.content)["ids"][0]
        if pid == "ARXIV:1":
            return httpx.Response(504)
        refs = [{"externalIds": {"ArXiv": "1"}}] if pid == "ARXIV:2" else []
        return httpx.Response(200, json=[{"references": refs}])

    res = s2.store_citations(core.db, s2.fetch_references(core.db, httpx.Client(transport=httpx.MockTransport(handler)), sleep=lambda s: None))
    assert res["citations"] == 1 and sorted(res["unavailable"]) == ["arxiv-1", "arxiv-3"]


def test_one_bad_concept_answer_does_not_stop_the_rest(core):
    from chimera.lineage.concepts import assign

    class Flaky(StubLLM):
        def chat(self, system, user, **k):
            return "not json" if "TITLE: Bad" in user else super().chat(system, user, **k)

    paper(core, "p1", title="Bad", year=2001, status="analyzed")
    paper(core, "p2", title="Good", year=2002, status="analyzed")
    assert assign(core.db, Flaky({"main": "a", "others": []}), concept_list(), [])["assigned"] == 1


def test_concepts_redone_after_analysis_and_after_seed_edit(core):
    from chimera.lineage.concepts import assign
    paper(core, "seed-k", status="indexed")
    s = seed(key="k", arxiv_id=None, concept="f")
    assign(core.db, StubLLM({"main": "a", "others": ["b"]}), concept_list(), [s])
    core.db.update_paper("seed-k", status="analyzed")
    assign(core.db, StubLLM({"main": "a", "others": ["b"]}), concept_list(), [s])
    assert concept_rows(core) == [("seed-k", "f", 1), ("seed-k", "b", 0)]
    s.concept = "c"
    assign(core.db, StubLLM({"main": "a", "others": ["b"]}), concept_list(), [s])
    assert concept_rows(core) == [("seed-k", "c", 1), ("seed-k", "b", 0)]


def test_abstract_added_later_queues_the_paper(core):
    add(core, [seed(key="lstm", arxiv_id=None)])
    add(core, [seed(key="lstm", arxiv_id=None, abstract="Gates.")])
    p = core.db.get_paper("seed-lstm")
    assert p["status"] == "selected" and p["abstract"] == "Gates."


def test_unknown_concept_and_same_year_reversal_are_flagged(core):
    with_concept(core, "nov", 2024)
    with_concept(core, "feb", 2024)
    with_concept(core, "gone", 2020, concept="removed")
    core.db.update_paper("nov", published_at="2024-11-01T00:00:00Z")
    core.db.update_paper("feb", published_at="2024-02-02T00:00:00Z")
    with core.db.tx() as c:
        c.execute("INSERT INTO lineage_edges VALUES ('feb','nov','builds_on','q','model')")
    g = graph_data(core)
    assert g["edges"] == [] and g["flagged"]["backwards"] == [{"src": "nov", "dst": "feb"}]
    assert {n["id"] for n in g["nodes"]} == {"nov", "feb"} and "gone" in g["flagged"]["unmatched"]


def test_expand_keeps_earlier_keep_marks(tmp_path):
    from chimera.lineage.expand import load_kept, write_candidates
    path = tmp_path / "candidates.toml"
    cands = [{"id": "2001.00001", "title": "T", "year": 2020, "citations": 9, "links": 2, "concept": "a"}]
    write_candidates(path, cands)
    path.write_text(path.read_text(encoding="utf-8").replace("keep = false", "keep = true"), encoding="utf-8")
    write_candidates(path, cands)
    assert len(load_kept(path)) == 1


def test_malformed_judge_answer_is_a_rejection(core, tmp_path):
    from chimera.lineage.judge import judge

    class Garbled:
        def chat(self, *a, **k):
            return "I cannot say"

    pair(core, tmp_path)
    assert judge(core.db, Garbled())["rejected"] == 1


def test_citations_read_from_saved_reference_lists(core, tmp_path):
    from chimera.lineage.local_refs import store_local_citations
    md = tmp_path / "new.md"
    md.write_text("# T\n\n" + "Body text goes here. " * 30 + "\n\n**References**\n\n[1] A. Vaswani. Attention is all\nyou need. In NeurIPS, 2017.\n\n"
                  "[2] J. Cheng. Long short-term memory-networks for machine reading. 2016.\n\n[3] X. Y. Long short-term memory for tagging. 2015.\n",
                  encoding="utf-8")
    paper(core, "att", title="Attention Is All You Need", year=2017)
    paper(core, "lstm", title="Long Short-Term Memory", year=1997)
    paper(core, "new", title="Newer", year=2020, md_path=str(md))
    assert store_local_citations(core.db) == {"citations": 1, "without_list": ["att", "lstm"]}
    assert citation_rows(core) == [("new", "att")]


def test_strong_relation_needs_a_quote_that_names_the_earlier_paper(core, tmp_path):
    neighbour = "This neighbouring sentence is real but says nothing about that older work."
    pair(core, tmp_path, SENTENCE + " " + neighbour)
    run_judge(core, {"relation": "builds_on", "quote": neighbour})
    assert edges(core)[0][2] == "mentions"


def test_judge_is_told_what_each_paper_did(core, tmp_path):
    pair(core, tmp_path)
    core.db.update_paper("arxiv-1", mechanism="Replaces recurrence with attention.")
    _, llm = run_judge(core, {"relation": "builds_on", "quote": SENTENCE})
    assert "Replaces recurrence with attention." in llm.prompts[0]


# ---------------------------------------------------------------- static snapshot
def test_static_snapshot_includes_the_lineage_graph(core, tmp_path):
    from chimera import siteexport
    siteexport.write_static(core.db, core.cfg, tmp_path / "out")
    got = json.loads((tmp_path / "out" / "lineage.json").read_text(encoding="utf-8"))
    assert got == siteexport.export_file(core.db, core.cfg, "lineage.json")
    assert {"concepts", "nodes", "edges", "error_rate", "flagged"} <= set(got)


def test_static_snapshot_skips_papers_that_get_no_page(core, tmp_path):
    from chimera import siteexport
    for pid, when in (("arxiv-old", "2001-01-01"), ("arxiv-new", date.today().isoformat())):
        core.db.upsert_paper({"id": pid, "title": pid, "published_at": when, "status": "indexed"})
    siteexport.write_static(core.db, core.cfg, tmp_path / "out")
    search = json.loads((tmp_path / "out" / "search-index.json").read_text(encoding="utf-8"))
    assert [p["id"] for p in search["papers"]] == ["arxiv-new"]
    assert sorted(d.name for d in (tmp_path / "out" / "papers").iterdir()) == ["arxiv-new"]
