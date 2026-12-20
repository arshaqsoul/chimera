"""MCP server: lets Claude (or any MCP client) read the knowledge base, remember things and help you ideate."""
from __future__ import annotations

from typing import Any

from .service import Chimera

INSTRUCTIONS = """Chimera is the user's personal AI-research knowledge base (papers on efficient/local inference, post-transformer
architectures, agents, and cross-domain wildcards). Typical flow: call `whats_new` first to see what arrived since you last looked,
`memory_search` to recall the user's goals and past insights, then `find_collisions` to get paper pairs (mechanism of A vs problem of B)
and ideate hybrids with the user yourself. Save good results with `save_idea` and durable facts with `memory_add`.
Everything here is LLM-generated analysis of public papers: verify claims against the source before relying on them."""


def _server_class():
    try:  # mcp >= 2
        from mcp.server.mcpserver import MCPServer
        return MCPServer
    except ImportError:  # mcp 1.x
        from mcp.server.fastmcp import FastMCP
        return FastMCP


def build_server(base: Chimera, registry=None):
    from .registry import CoreProxy, Registry
    registry = registry or Registry(base)
    core = CoreProxy(registry)
    Server = _server_class()
    mcp = Server("chimera", instructions=INSTRUCTIONS)

    @mcp.tool()
    def list_profiles() -> dict[str, Any]:
        """The research profiles (separate interests, sources and paper collections) and which one is active."""
        return {"active": registry.active, "profiles": registry.listing()}

    @mcp.tool()
    def switch_profile(slug: str) -> dict[str, Any]:
        """Switch every other tool (and the dashboard) to another profile, e.g. 'default' or 'search-retrieval'."""
        try:
            registry.switch(slug)
        except KeyError:
            return {"error": f"unknown profile {slug}", "profiles": [p["slug"] for p in registry.listing()]}
        return {"active": slug, "goal": core.cfg.profile.goal, "stats": core.stats()}

    @mcp.tool()
    def whats_new(mark_seen: bool = True, limit: int = 25) -> dict[str, Any]:
        """Papers analysed since you last called this (highest score first). Start here every session."""
        return core.whats_new(consumer="mcp", mark_seen=mark_seen, limit=limit)

    @mcp.tool()
    def match_supervisors(domain: str | None = None, limit: int = 8) -> list[dict[str, Any]]:
        """PhD Supervisor Scout: supervisors ranked by overlap between their recent publications, the user's interests and what the user has read, with bridging papers. `domain`: agriculture, health, iot, agents or software."""
        return core.scout_match(domain)[:limit]

    @mcp.tool()
    def pitch_angles(supervisor: str, domain: str | None = None, n: int = 3) -> list[dict[str, Any]]:
        """Draft PhD research angles for one supervisor (name or part of it), grounded in their real recent works and the user's reading. Saved as pitches."""
        try:
            return core.scout_pitch(supervisor, domain=domain, n=n)
        except KeyError:
            return [{"error": f"unknown supervisor {supervisor}; the user must run `chimera scout sync` first"}]

    @mcp.tool()
    def list_pitches(supervisor: str | None = None) -> list[dict[str, Any]]:
        """Saved PhD pitch angles."""
        return core.scout_pitches(supervisor)

    @mcp.tool()
    def recent_breakthroughs(days: int = 7, min_score: float = 6.0, limit: int = 15, topic: str | None = None) -> list[dict[str, Any]]:
        """Highest-scoring recently analysed papers. `topic` can be a topic slug or one of: efficient, architectures, agents, wildcards."""
        return core.recent(days=days, min_score=min_score, limit=limit, topic=topic)

    @mcp.tool()
    def search_papers(query: str, topic: str | None = None, since_days: int | None = None, min_score: float | None = None,
                      limit: int = 10, analyzed_only: bool = False) -> list[dict[str, Any]]:
        """Hybrid keyword + semantic search over every paper in the knowledge base."""
        return core.search(query, topic=topic, since_days=since_days, min_score=min_score, limit=limit, analyzed_only=analyzed_only)

    @mcp.tool()
    def get_paper(paper_id: str, include_markdown: bool = False, max_chars: int = 30000) -> dict[str, Any]:
        """Full record for one paper (id like 'arxiv-2512.02556' or just '2512.02556'): summary, problem, mechanism, scores, related papers, linked ideas."""
        out = core.get_paper(paper_id, include_markdown=include_markdown, max_chars=max_chars)
        return out or {"error": f"unknown paper {paper_id}"}

    @mcp.tool()
    def related_papers(paper_id: str, k: int = 6) -> list[dict[str, Any]]:
        """Nearest papers by meaning."""
        return core.related(paper_id, k=k)

    @mcp.tool()
    def find_collisions(k: int = 5, target: str | None = None, paper_id: str | None = None, section_a: str | None = None,
                        section_b: str | None = None) -> list[dict[str, Any]]:
        """Candidate paper pairs for hybrid ideas, with a ready-to-use brief for each (mechanism of paper A applied to problem of paper B).
        This does NOT call the local model; use the briefs to ideate with the user. Sections: efficient, architectures, agents, wildcards."""
        sections = (section_a, section_b) if section_a and section_b else None
        return core.find_collisions(k=k, target=target, paper=paper_id, sections=sections)

    @mcp.tool()
    def collide_local(paper_a: str | None = None, paper_b: str | None = None, target: str | None = None, n: int = 1) -> list[dict[str, Any]]:
        """Generate and save hybrid ideas with the LOCAL model (Ollama). Give two paper ids, or a target problem, or nothing for automatic pairs."""
        return core.collide(paper_a, paper_b, target=target, n=n)

    @mcp.tool()
    def save_idea(title: str, body: str, paper_ids: list[str] | None = None, tags: list[str] | None = None, status: str = "new") -> dict[str, Any]:
        """Save an idea (yours or one developed with the user). Status: new | exploring | promising | parked | dropped | built."""
        return core.save_idea(title, body, paper_ids=paper_ids, tags=tags, kind="claude", status=status)

    @mcp.tool()
    def list_ideas(status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        """Saved ideas, newest first."""
        return core.list_ideas(status=status, limit=limit)

    @mcp.tool()
    def update_idea(idea_id: str, status: str | None = None, rating: int | None = None, notes: str | None = None, title: str | None = None) -> dict[str, Any]:
        """Change an idea's status, 0-5 rating, notes or title."""
        fields = {k: v for k, v in dict(status=status, rating=rating, notes=notes, title=title).items() if v is not None}
        return core.update_idea(idea_id, **fields)

    @mcp.tool()
    def search_ideas(query: str, k: int = 8) -> list[dict[str, Any]]:
        """Semantic search over saved ideas (to avoid reinventing one)."""
        return core.search_ideas(query, k=k)

    @mcp.tool()
    def memory_add(content: str, kind: str = "insight", tags: list[str] | None = None, importance: float = 0.5) -> dict[str, str]:
        """Remember something durable. kind: interest | insight | decision | fact | preference | todo. 'interest' entries steer paper triage."""
        return {"id": core.memory.add(kind, content, tags=tags, importance=importance, source="mcp")}

    @mcp.tool()
    def memory_search(query: str, k: int = 8, kind: str | None = None) -> list[dict[str, Any]]:
        """Recall stored memories by meaning."""
        return [{k2: v for k2, v in m.items() if k2 != "emb"} for m in core.memory.search(query, k=k, kind=kind)]

    @mcp.tool()
    def list_topics() -> list[dict[str, Any]]:
        """The topic taxonomy with paper counts."""
        return core.topics()

    @mcp.tool()
    def kb_stats() -> dict[str, Any]:
        """Counts and model configuration."""
        return core.stats()

    @mcp.tool()
    def get_digest(day: str | None = None, kind: str = "daily") -> dict[str, Any]:
        """A saved digest (markdown). Omit `day` for the latest."""
        d = core.db.get_digest(day, kind) if day else (core.db.list_digests(kind, limit=1) or [None])[0]
        return {"day": d["day"], "kind": d["kind"], "markdown": d["markdown"]} if d else {"error": "no digest yet"}

    @mcp.resource("chimera://digest/latest")
    def latest_digest() -> str:
        """Latest digest as markdown."""
        d = (core.db.list_digests(limit=1) or [None])[0]
        return d["markdown"] if d else "No digest yet. Run `chimera run`."

    return mcp


def run_stdio(core: Chimera, config_path=None) -> None:
    from .registry import Registry
    build_server(core, Registry(core, config_path)).run()  # stdio is the default transport
