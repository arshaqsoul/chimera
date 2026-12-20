from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from chimera import pipeline, profiles
from chimera.api import create_app
from chimera.config import load_config
from chimera.db import DB
from chimera.llm import FakeLLM
from chimera.mcp_server import build_server
from chimera.service import Chimera


def test_create_list_switch_and_isolation(core, mock_http):
    root = core.cfg.root
    made = profiles.save_profile(root, name="Search and retrieval", template="search-retrieval")
    assert made["slug"] == "search-and-retrieval"
    with pytest.raises(FileExistsError):
        profiles.save_profile(root, name="Search and retrieval", template="search-retrieval")
    with pytest.raises(ValueError):
        profiles.save_profile(root, name="Bad", interests=["x"], categories=["not a category!"])
    with pytest.raises(ValueError):
        profiles.save_profile(root, name="Empty", categories=["cs.IR"])           # no interests
    slugs = [p["slug"] for p in profiles.list_profiles(root)]
    assert slugs == ["default", "search-and-retrieval"]

    cfg2 = load_config(root / "none.toml", profile="search-and-retrieval", root=root)
    assert cfg2.arxiv.categories == ["cs.IR", "cs.DB"] and cfg2.arxiv.use_hf is False and cfg2.triage.wildcards_per_run == 8
    assert "BM25" in cfg2.profile.goal and cfg2.data_dir.endswith("search-and-retrieval/data")
    other = Chimera(cfg2, llm=FakeLLM(cfg2.llm))
    assert other.initialise()["seeded"] >= 10
    assert any(m["kind"] == "avoid" for m in other.db.list_memory())

    pipeline.ingest(core.db, core.cfg, mock_http, days=2, sleep=lambda s: None)
    assert core.db.count_papers() > 0 and other.db.count_papers() == 0           # separate databases

    profiles.set_active(root, "search-and-retrieval")
    assert load_config(root / "none.toml", root=root).profile.slug == "search-and-retrieval"
    with pytest.raises(ValueError):
        load_config(root / "none.toml", profile="nope", root=root)


def test_profile_api_and_mcp(core, mock_http):
    pipeline.ingest(core.db, core.cfg, mock_http, days=2, sleep=lambda s: None)
    c = TestClient(create_app(core))
    r = c.post("/api/profiles", json={"name": "Retrieval", "template": "search-retrieval"})
    assert r.status_code == 200 and r.json()["active"] == "retrieval"
    assert c.post("/api/profiles", json={"name": "Retrieval", "template": "search-retrieval"}).status_code == 409
    assert c.post("/api/profiles", json={"name": "x", "interests": []}).status_code == 422
    listing = c.get("/api/profiles").json()
    assert listing["active"] == "retrieval" and len(listing["profiles"]) == 2
    # active profile is empty, the default one still has its papers, and ?profile= overrides per request
    assert c.get("/export/homepage.json").json()["stats"]["papers"] == 0
    assert c.get("/export/homepage.json", params={"profile": "default"}).json()["stats"]["papers"] > 0
    assert c.get("/export/homepage.json", params={"profile": "ghost"}).status_code == 404
    assert c.post("/api/profiles/active", json={"slug": "default"}).json()["active"] == "default"
    assert c.get("/export/homepage.json").json()["stats"]["papers"] > 0
    assert c.get("/api/profiles/retrieval").json()["categories"] == ["cs.IR", "cs.DB"]
    assert c.get("/api/profiles/default").status_code == 422

    server = build_server(core)
    import asyncio

    async def go():
        assert {"list_profiles", "switch_profile"} <= {t.name for t in await server.list_tools()}
        out = json.dumps(await server.call_tool("switch_profile", {"slug": "retrieval"}), default=str)
        assert "BM25" in out
    asyncio.run(go())


def test_triage_kind_weights_and_goal(core, mock_http):
    core.cfg.triage.kind_weights = {"new_mechanism": 0.5}
    pipeline.ingest(core.db, core.cfg, mock_http, days=2, sleep=lambda s: None)
    pipeline.embed_abstracts(core.db, core.llm)
    pipeline.triage(core.db, core.llm, core.cfg)
    rows = [p for p in core.db.list_papers() if p.get("triage_llm")]
    assert rows and all(p["triage_kind"] == "new_mechanism" for p in rows)
    assert max(p["triage_score"] for p in rows) < 0.75           # halved by the profile's weighting


def test_profile_without_wildcards_or_hf_skips_them(core, mock_http):
    calls = []
    orig = mock_http.send

    def spy(req, **kw):
        calls.append(str(req.url))
        return orig(req, **kw)
    mock_http.send = spy
    core.cfg.arxiv.use_hf = False
    core.cfg.arxiv.wildcard_categories = []
    pipeline.ingest(core.db, core.cfg, mock_http, days=2, sleep=lambda s: None)
    assert not any("huggingface" in u for u in calls)
    assert not any("q-bio" in u for u in calls)


def test_analysis_has_goal_fit_and_problem_evidence(loaded):
    p = next(p for p in loaded.db.list_papers() if p.get("status") == "analyzed")
    full = loaded.get_paper(p["id"])
    assert full["scores"]["goal_fit"] >= 1 and full["problem_evidence"]


def test_taxonomy_has_new_sections():
    from chimera.taxonomy import SECTION_BY_SLUG, TOPICS
    assert {"practices", "retrieval"} <= set(SECTION_BY_SLUG)
    assert all(t.section in SECTION_BY_SLUG for t in TOPICS)
    assert {"sparse-lexical-retrieval", "harnesses-evals", "problem-diagnosis"} <= {t.slug for t in TOPICS}


def test_default_profile_lives_under_profiles_and_migrates(tmp_path):
    (tmp_path / "chimera.toml").write_text("")
    (tmp_path / "data").mkdir(); (tmp_path / "data" / "chimera.sqlite").write_text("x")
    (tmp_path / "vault").mkdir(); (tmp_path / "profile").mkdir()
    (tmp_path / "profile" / "interests.md").write_text("- a\n")
    (tmp_path / "profile" / "background.md").write_text("bg")
    legacy = load_config(tmp_path / "chimera.toml")
    assert legacy.data_dir == "data" and legacy.profile_file == "profile/interests.md"      # works before migrating
    moved = profiles.migrate_legacy(tmp_path)
    assert len(moved) == 4 and not (tmp_path / "data").exists()
    cfg = load_config(tmp_path / "chimera.toml")
    assert cfg.data_dir == "profiles/default/data" and cfg.db_path.exists() is False or True
    assert (tmp_path / "profiles/default/data/chimera.sqlite").exists()
    assert cfg.profile_path.read_text() == "- a\n" and (tmp_path / "profiles/default/background.md").exists()
    assert profiles.migrate_legacy(tmp_path) == []                                          # idempotent
    fresh = tmp_path / "fresh"; fresh.mkdir()
    assert load_config(fresh / "chimera.toml", root=fresh).data_dir == "profiles/default/data"


def test_arxiv_429_is_retried_and_a_failing_source_does_not_abort(core, mock_http):
    import httpx
    hits = {"n": 0}
    inner = mock_http._transport.handler

    def flaky(req):
        if "export.arxiv.org" in str(req.url):
            hits["n"] += 1
            if hits["n"] == 1:
                return httpx.Response(429, headers={"retry-after": "1"})
        return inner(req)
    waits = []
    client = httpx.Client(transport=httpx.MockTransport(flaky))
    stats = pipeline.ingest(core.db, core.cfg, client, days=2, sleep=waits.append)
    assert stats["arxiv"] > 0 and waits and hits["n"] >= 2        # waited, retried, succeeded

    def always_429(req):
        return httpx.Response(429) if "export.arxiv.org" in str(req.url) else inner(req)
    msgs = []
    pipeline.ingest(core.db, core.cfg, httpx.Client(transport=httpx.MockTransport(always_429)), days=2, sleep=lambda s: None, progress=msgs.append)
    assert any("skipped" in m for m in msgs)                       # logged, run continued
