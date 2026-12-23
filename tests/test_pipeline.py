from __future__ import annotations

from datetime import date

from chimera import collide, digest, pipeline, siteexport, vault
from chimera.analyze import compute_score, normalise_analysis
from chimera.config import AnalysisConfig
from chimera.parse import clean_markdown, pdf_bytes_to_markdown, split_chunks
from chimera.sources.arxiv import build_query, parse_feed
from tests.conftest import PAPERS, WILD, _atom, make_pdf


def test_arxiv_parse_and_query():
    papers = parse_feed(_atom(PAPERS), wildcard=False)
    assert len(papers) == 4
    p = papers[0]
    assert p["id"] == "arxiv-2612.00001" and p["arxiv_id"] == "2612.00001"
    assert p["authors"] == ["Ada Lovelace", "Alan Turing"]
    assert p["categories"][0] == "cs.LG"
    assert p["pdf_url"].startswith("http://arxiv.org/pdf/")
    q = build_query(["cs.CL", "cs.LG"], ["memory"])
    assert q == '(cat:cs.CL OR cat:cs.LG) AND (abs:"memory")'


def test_pdf_to_markdown_and_chunks():
    md = pdf_bytes_to_markdown(make_pdf("My Paper Title", "Alpha beta gamma. Delta epsilon zeta. " * 5))
    assert "My Paper Title" in md
    assert "![" not in md
    long = "\n\n".join(f"## Section {i}\n" + ("word " * 400) for i in range(10))
    chunks = split_chunks(long, 3000)
    assert all(len(c) <= 3200 for c in chunks) and len(chunks) > 3
    assert clean_markdown("intro\n" + "x" * 200 + "\n# References\n[1] foo").endswith("x" * 200 + "\n")


def test_scoring_is_harsh_and_bounded():
    cfg = AnalysisConfig()
    low = {"novelty": 2, "local_impact": 2, "architecture_shift": 1, "agentic_leverage": 1, "cross_domain": 1, "evidence": 5}
    high = {"novelty": 9, "local_impact": 9, "architecture_shift": 7, "agentic_leverage": 6, "cross_domain": 5, "evidence": 8}
    assert compute_score(low, cfg) < 4
    assert compute_score(high, cfg) > 7.5
    assert compute_score(high, cfg, upvotes=10**6, stars=10**6) <= 10.0
    flimsy = {**high, "evidence": 1}
    assert compute_score(flimsy, cfg) < compute_score(high, cfg)
    n = normalise_analysis({"summary": "s", "primary_topic": "nonsense", "scores": {"novelty": 99}, "concepts": ["A  B", "a b", "x" * 99]})
    assert n["primary_topic"] == "other-ai" and n["scores"]["novelty"] == 10 and n["concepts"] == ["a b"]


def test_full_pipeline(loaded):
    core = loaded
    stats = core.stats()
    assert stats["papers"] == 5            # 4 core + 1 wildcard, HF duplicate merged
    assert stats["by_status"].get("analyzed") == 5
    hf = core.db.get_paper("arxiv-2612.00002")
    assert hf["upvotes"] == 42 and hf["github_stars"] == 310 and hf["org"] == "Example Lab"
    wild = core.db.get_paper("arxiv-2612.10001")
    assert wild["is_wildcard"] == 1 and wild["md_chars"]
    p = core.db.get_paper("arxiv-2612.00001")
    assert p["primary_topic"] == "quantization" and p["summary"] and p["problem"] and p["mechanism"]
    assert 0 <= p["breakthrough_score"] <= 10
    assert core.db.concept_counts()


def test_search_hybrid(loaded):
    hits = loaded.search("quantization phone", limit=3)
    assert hits and hits[0]["id"] == "arxiv-2612.00001"
    assert loaded.search("hippocampal replay", analyzed_only=True)[0]["id"] == "arxiv-2612.10001"
    assert loaded.get_paper("2612.00003")["related"]
    assert loaded.get_paper("nope") is None


def test_idempotent_reingest(loaded, mock_http):
    before = loaded.stats()["papers"]
    stats = pipeline.ingest(loaded.db, loaded.cfg, mock_http, days=2, sleep=lambda s: None)
    assert stats["new"] == 0 and loaded.stats()["papers"] == before
    assert pipeline.process(loaded.db, loaded.llm, loaded.cfg, mock_http)["queued"] == 0


def test_digest_and_whats_new(loaded):
    d = digest.build_digest(loaded.db, loaded.llm, loaded.cfg, day=date.today())
    assert d["paper_count"] == 5 and d["picks"] and "Breakthrough" in digest.render_markdown(d) or "Top picks" in digest.render_markdown(d)
    assert loaded.db.get_digest(date.today().isoformat())
    first = loaded.whats_new(consumer="t")
    assert first["new_count"] == 5
    assert loaded.whats_new(consumer="t")["new_count"] == 0


def test_collisions(loaded):
    cands = loaded.find_collisions(k=3)
    assert cands and "supplies the MECHANISM" in cands[0]["brief"]
    a, b = cands[0]["mechanism_from"]["id"], cands[0]["problem_from"]["id"]
    from chimera.service import Chimera
    assert collide.candidate_pairs(loaded.db, loaded.cfg, k=1, paper_id=a)
    made = loaded.collide(a, b)
    assert made[0]["kind"] == "collision" and made[0]["paper_ids"] == [a, b] and "first experiment" in made[0]["body"].lower()
    # the same pair is never proposed twice
    assert all({c["mechanism_from"]["id"], c["problem_from"]["id"]} != {a, b} for c in loaded.find_collisions(k=20))
    single = loaded.collide(a="2612.00003")
    assert single and "arxiv-2612.00003" in single[0]["paper_ids"]
    targeted = loaded.collide(target="run a capable model on a phone", n=1)
    assert targeted and "targeted" in targeted[0]["tags"]


def test_ideas_and_memory(loaded):
    idea = loaded.save_idea("My idea", "Body", paper_ids=["2612.00001"], tags=["x"])
    assert idea["paper_ids"] == ["arxiv-2612.00001"]
    updated = loaded.update_idea(idea["id"], status="promising", rating=4, notes="try it")
    assert updated["status"] == "promising" and updated["rating"] == 4
    for bad in ({"status": "wat"}, {"rating": 9}, {"id": "x"}):
        try:
            loaded.update_idea(idea["id"], **bad)
            raise AssertionError("should have failed")
        except ValueError:
            pass
    assert loaded.search_ideas("my idea")[0]["id"] == idea["id"]
    mid = loaded.memory.add("insight", "Ternary weights pair well with SSM memory", tags=["hybrid"])
    assert loaded.memory.search("ternary weights")[0]["id"] == mid
    assert loaded.memory.seed_from_profile(loaded.cfg.profile_path) == 0  # already seeded by triage: idempotent


def test_vault_roundtrip(loaded):
    made = loaded.collide(n=1)
    stats = vault.export_vault(loaded.db, loaded.cfg)
    assert stats["papers"] == 5 and stats["ideas"] >= 1
    root = loaded.cfg.vault_path
    note = next((root / "Papers").glob("*Ternary*"))
    text = note.read_text()
    assert "[[" in text and "chimera:start" in text and "## My notes" in text
    note.write_text(text + "\nmy own thoughts about ternary\n")
    vault.export_vault(loaded.db, loaded.cfg)           # re-export must preserve the user's tail
    assert "my own thoughts about ternary" in note.read_text()
    # edit an idea in Obsidian, sync back
    idea_file = next((root / "Ideas").glob("*.md"))
    t = idea_file.read_text().replace("status: new", "status: promising").replace("rating: null", "rating: 5")
    idea_file.write_text(t.rstrip() + "\nthis could be big\n")
    res = vault.sync_ideas_from_vault(loaded.db, loaded.cfg)
    assert res["updated"] == 1
    idea = loaded.db.list_ideas()[0]
    assert idea["status"] == "promising" and idea["rating"] == 5 and "this could be big" in idea["notes"]
    # a brand new hand-written note becomes an idea
    (root / "Ideas" / "Hand written.md").write_text("---\nstatus: exploring\n---\nSSM memory on a phone\n")
    assert vault.sync_ideas_from_vault(loaded.db, loaded.cfg)["created"] == 1
    assert any(i["title"] == "Hand written" for i in loaded.db.list_ideas())


def test_site_export(loaded, tmp_path):
    out = tmp_path / "site"
    res = siteexport.write_static(loaded.db, loaded.cfg, out)
    assert res["papers"] == 5
    import json
    home = json.loads((out / "homepage.json").read_text())
    assert home["stats"]["analyzed"] == 5 and home["breakthroughs"] and home["trending"][0]["upvotes"] == 42
    cat = json.loads((out / "catalog.json").read_text())
    slugs = [p["slug"] for p in cat["papers"]]
    assert len(set(slugs)) == len(slugs) and "ternary-quantization-for-on-device-language-models" in slugs
    import gzip

    from chimera import snapshot
    n = json.loads((out / "shards.json").read_text())["papers"]
    slug = next(p["slug"] for p in cat["papers"] if p["id"] == "arxiv-2612.00001")
    detail = json.loads(gzip.decompress((out / "p" / f"{snapshot.fnv1a(slug) % n}.json.gz").read_bytes()))[slug]
    assert detail["paper"]["problem"] and detail["relatedPapers"]


def test_mineru_backend_and_fallback(tmp_path, monkeypatch):
    from chimera import parse
    from chimera.config import ParserConfig
    from tests.conftest import make_pdf
    pdf = make_pdf("Ternary weights", "We study ternary quantization of language models. " * 20)
    cfg = ParserConfig(backend="mineru")
    # a stand-in `mineru-kit` that writes markdown to -o
    fake = tmp_path / "mineru-kit"
    fake.write_text("#!/usr/bin/env python3\nimport sys\nout = sys.argv[sys.argv.index('-o') + 1]\n"
                    "open(out, 'w').write('# From MinerU\\n\\n' + 'Body text about quantization. ' * 30 + '\\n\\n## References\\n[1] x')\n")
    fake.chmod(0o755)
    monkeypatch.setattr(parse, "_mineru_exe", lambda: str(fake))
    md = parse.pdf_to_markdown(pdf, cfg)
    assert "From MinerU" in md and "References" not in md
    # missing binary -> falls back to pymupdf4llm
    monkeypatch.setattr(parse, "_mineru_exe", lambda: None)
    assert "ternary" in parse.pdf_to_markdown(pdf, cfg).lower()
    cfg.fallback = False
    import pytest
    with pytest.raises(RuntimeError):
        parse.pdf_to_markdown(pdf, cfg)


def test_triage_rerank_and_avoid_list(loaded):
    """Off-topic papers are filtered by the LLM stage; 'Not interested' bullets become avoid memories."""
    from chimera import pipeline
    from chimera.memory import Memory
    core = loaded
    mem = Memory(core.db, core.llm)
    kinds = {m["kind"] for m in core.db.list_memory(limit=500)}
    assert "interest" in kinds and "avoid" in kinds
    judged = core.db.list_papers(where="triage_llm=1")
    assert judged and all(p["triage_relevance"] is not None for p in judged)
    # a video paper must never be picked, whatever its popularity
    core.db.upsert_paper({"id": "arxiv-2699.00001", "arxiv_id": "2699.00001", "title": "Video generation with robot data",
                          "abstract": "We generate video for robot manipulation.", "authors": [], "published_at": "2026-12-19T00:00:00Z",
                          "landing_url": "x", "pdf_url": "x", "upvotes": 500})
    pipeline.embed_abstracts(core.db, core.llm)
    pipeline.triage(core.db, core.llm, core.cfg)
    assert core.db.get_paper("arxiv-2699.00001")["status"] == "indexed"
    assert pipeline.retriage(core.db) >= 1


def test_supervisor_scout(loaded, tmp_path):
    import json as _json
    import httpx
    from chimera import scout, siteexport
    core = loaded
    (core.cfg.root / "profile" / "supervisors.json").write_text(_json.dumps([
        {"name": "Ada Farmer", "areas": "computational agriculture, computer vision"},
        {"name": "Nobody Here", "areas": "x"}]))

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/authors" in url:
            if "Ada" in url:
                return httpx.Response(200, json={"results": [
                    {"id": "https://openalex.org/A1", "display_name": "Ada Farmer", "works_count": 30,
                     "last_known_institutions": [{"display_name": "University of Saskatchewan"}],
                     "topics": [{"display_name": "Smart Agriculture and AI"}]},
                    {"id": "https://openalex.org/A2", "display_name": "Ada Farmer", "works_count": 900,
                     "last_known_institutions": [{"display_name": "Somewhere Else"}], "topics": []}]})
            return httpx.Response(200, json={"results": []})
        if "/works" in url:
            return httpx.Response(200, json={"results": [
                {"id": "https://openalex.org/W1", "title": "Ternary quantization of crop disease models on edge devices",
                 "publication_year": 2026, "doi": "https://doi.org/10.1/x", "primary_location": {"source": {"display_name": "Plant Phenomics"}},
                 "abstract_inverted_index": {"Edge": [0], "crop": [1], "monitoring": [2], "with": [3], "quantization": [4], "and": [5], "agents": [6]}},
                {"id": "https://openalex.org/W2", "title": "Agent memory for greenhouse sensors", "publication_year": 2025,
                 "primary_location": None, "abstract_inverted_index": None}]})
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    res = scout.sync(core.db, core.llm, core.cfg, http)
    assert res["supervisors"] == 1 and res["not_found"] == 1 and res["works"] == 2
    ranked = core.scout_match()
    ada = next(r for r in ranked if r["name"] == "Ada Farmer")
    assert ada["have_works"] == 2 and ada["bridges"] and "agriculture" in ada["domains"]
    assert ada["recent_works"][0]["title"].startswith("Ternary")
    pitches = core.scout_pitch("farmer", domain="agriculture", n=2)
    assert len(pitches) == 2 and pitches[0]["supervisor"] == "Ada Farmer"
    assert core.scout_pitches("ada")
    export = siteexport.export_file(core.db, core.cfg, "supervisors.json", core.llm)
    assert export["supervisors"][0]["name"] == "Ada Farmer" and export["pitches"]


def test_scout_shared_papers_belong_to_both(loaded):
    import json as _json
    import httpx
    from chimera import scout
    core = loaded
    (core.cfg.root / "profile" / "supervisors.json").write_text(_json.dumps([{"name": "Ann One", "areas": "a"}, {"name": "Bo Two", "areas": "b"}]))

    def handler(request: httpx.Request) -> httpx.Response:
        if "/authors" in str(request.url):
            n = request.url.params["search"]
            return httpx.Response(200, json={"results": [{"id": "https://openalex.org/A" + n[:2], "display_name": n, "works_count": 5,
                                                          "last_known_institutions": [{"display_name": "University of Saskatchewan"}], "topics": []}]})
        return httpx.Response(200, json={"results": [{"id": "https://openalex.org/W9", "title": "A jointly written paper", "publication_year": 2026,
                                                      "primary_location": None, "abstract_inverted_index": None}]})

    scout.sync(core.db, core.llm, core.cfg, httpx.Client(transport=httpx.MockTransport(handler)))
    assert core.db.conn.execute("SELECT COUNT(*) FROM supervisor_works").fetchone()[0] == 2
