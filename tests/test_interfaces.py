from __future__ import annotations

import asyncio
import json

from fastapi.testclient import TestClient

from chimera.api import create_app
from chimera.mcp_server import build_server


def test_api(loaded):
    c = TestClient(create_app(loaded))
    assert c.get("/health").json()["ok"]
    home = c.get("/export/homepage.json").json()
    assert home["stats"]["analyzed"] == 5
    assert c.get("/export/nope.json").status_code == 404
    assert c.get("/export/papers/arxiv-2612.00001/summary.json").json()["paper"]["title"].startswith("Ternary")
    assert c.get("/api/search", params={"q": "quantization"}).json()[0]["id"] == "arxiv-2612.00001"
    r = c.post("/api/ideas", json={"title": "From browser", "body": "x", "paper_ids": ["2612.00001"]})
    assert r.status_code == 200
    iid = r.json()["id"]
    assert c.patch(f"/api/ideas/{iid}", json={"status": "promising", "rating": 3}).json()["rating"] == 3
    assert c.patch(f"/api/ideas/{iid}", json={"status": "bogus"}).status_code == 422
    assert c.patch("/api/ideas/missing", json={"rating": 1}).status_code == 404
    ideas = c.get("/export/ideas.json").json()["ideas"]       # cache must have been invalidated by the writes
    assert any(i["id"] == iid and i["status"] == "promising" for i in ideas)
    col = c.post("/api/collide", json={"target": "run a model on a phone"})
    assert col.status_code == 200 and col.json()
    assert c.post("/api/collide", json={"a": "nope", "b": "nada"}).status_code == 404
    assert c.post("/api/memory", json={"kind": "insight", "content": "hello"}).status_code == 200
    assert c.post("/api/memory", json={"kind": "bogus", "content": "hello"}).status_code == 422


def test_api_token(loaded, monkeypatch):
    monkeypatch.setenv("CHIMERA_API_TOKEN", "s3cret")
    c = TestClient(create_app(loaded))
    assert c.get("/api/search", params={"q": "x"}).status_code == 401
    assert c.get("/api/search", params={"q": "x"}, headers={"Authorization": "Bearer s3cret"}).status_code == 200
    assert c.get("/export/homepage.json").status_code == 200   # read-only dashboard data stays open on localhost


def test_mcp_tools(loaded):
    server = build_server(loaded)

    async def go():
        tools = {t.name for t in await server.list_tools()}
        expected = {"whats_new", "recent_breakthroughs", "search_papers", "get_paper", "related_papers", "find_collisions",
                    "collide_local", "save_idea", "list_ideas", "update_idea", "search_ideas", "memory_add", "memory_search",
                    "list_topics", "kb_stats", "get_digest"}
        assert expected <= tools, expected - tools
        async def call(name, **args):
            res = await server.call_tool(name, args)
            return res
        r = await call("search_papers", query="quantization", limit=2)
        assert "arxiv-2612.00001" in json.dumps(r, default=str)
        r = await call("find_collisions", k=2)
        assert "MECHANISM" in json.dumps(r, default=str)
        r = await call("save_idea", title="From Claude", body="hybrid", paper_ids=["2612.00001"])
        assert "From Claude" in json.dumps(r, default=str)
        r = await call("memory_add", content="User wants local-first")
        r = await call("memory_search", query="local-first")
        assert "local-first" in json.dumps(r, default=str)
        r = await call("whats_new")
        assert "new_count" in json.dumps(r, default=str)
    asyncio.run(go())
