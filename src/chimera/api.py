"""Local REST API: feeds the dashboard and lets you save/rate ideas and trigger collisions from the browser."""
from __future__ import annotations

import os
import time
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import siteexport
from .llm import LLMError
from . import profiles as profiles_mod
from .registry import CoreProxy, Registry
from .service import Chimera
from .lineage import commands as lineage_commands


class IdeaIn(BaseModel):
    title: str
    body: str = ""
    paper_ids: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class IdeaPatch(BaseModel):
    title: str | None = None
    body: str | None = None
    status: str | None = None
    rating: int | None = None
    notes: str | None = None
    tags: list[str] | None = None


class CollideIn(BaseModel):
    a: str | None = None
    b: str | None = None
    target: str | None = None
    n: int = Field(default=1, ge=1, le=5)


class ProfileIn(BaseModel):
    name: str
    slug: str | None = None
    template: str | None = None
    description: str | None = None
    goal: str | None = None
    accent: str | None = None
    interests: list[str] = Field(default_factory=list)
    avoid: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    wildcard_categories: list[str] = Field(default_factory=list)
    terms: list[str] = Field(default_factory=list)
    boost_terms: list[str] = Field(default_factory=list)
    use_hf: bool | None = None
    wildcards_per_run: int | None = Field(default=None, ge=0, le=50)
    deep_per_run: int | None = Field(default=None, ge=1, le=100)
    activate: bool = True
    overwrite: bool = False


class ActiveIn(BaseModel):
    slug: str


class MemoryIn(BaseModel):
    kind: str = "insight"
    content: str
    tags: list[str] = Field(default_factory=list)
    importance: float = 0.5


def create_app(core: Chimera, registry: Registry | None = None) -> FastAPI:
    registry = registry or Registry(core)
    app_core = CoreProxy(registry)
    app = FastAPI(title="Chimera", version="0.1.0")
    app.add_middleware(CORSMiddleware, allow_origins=app_core.cfg.server.cors_origins, allow_methods=["*"], allow_headers=["*"])
    token = os.environ.get("CHIMERA_API_TOKEN")
    cache: dict[str, tuple[float, Any]] = {}

    @app.middleware("http")
    async def pick_profile(request, call_next):
        """?profile=<slug> or X-Chimera-Profile picks the profile for this request; otherwise the active one."""
        slug = request.query_params.get("profile") or request.headers.get("x-chimera-profile")
        if slug and not registry.known(slug):
            return JSONResponse({"detail": f"Unknown profile {slug}"}, status_code=404)
        tok = registry.use(slug)
        try:
            return await call_next(request)
        finally:
            registry.reset(tok)

    def guard(authorization: str | None = Header(default=None)) -> None:
        if token and authorization != f"Bearer {token}":
            raise HTTPException(401, "Missing or wrong bearer token")

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "stats": app_core.stats()}

    @app.get("/export/{path:path}")
    def export(path: str) -> JSONResponse:
        path_key = f"{app_core.cfg.profile.slug}:{path}"
        hit = cache.get(path_key)
        if hit and time.time() - hit[0] < 20:
            return JSONResponse(hit[1])
        data = siteexport.export_file(app_core.db, app_core.cfg, path, app_core.llm)
        if data is None:
            raise HTTPException(404, f"No export named {path}")
        cache[path_key] = (time.time(), data)
        return JSONResponse(data)

    @app.get("/api/profiles", dependencies=[Depends(guard)])
    def list_profiles() -> Any:
        return {"profiles": registry.listing(), "active": registry.active, "templates": profiles_mod.template_names()}

    @app.get("/api/profiles/{slug}", dependencies=[Depends(guard)])
    def get_profile(slug: str) -> Any:
        try:
            return profiles_mod.read_profile(registry.root, slug)
        except KeyError:
            raise HTTPException(404, "Unknown profile")
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.post("/api/profiles", dependencies=[Depends(guard)])
    def create_profile(body: ProfileIn) -> Any:
        data = body.model_dump(exclude={"activate"}, exclude_none=True)
        data = {k: v for k, v in data.items() if v != [] and v != ""} | {"overwrite": body.overwrite}
        try:
            made = profiles_mod.save_profile(registry.root, **data)
        except FileExistsError as exc:
            raise HTTPException(409, str(exc))
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        registry.forget(made["slug"])
        core_new = registry.get(made["slug"])
        core_new.initialise()
        if body.activate:
            registry.switch(made["slug"])
            cache.clear()
        return {**made, "active": registry.active}

    @app.post("/api/profiles/active", dependencies=[Depends(guard)])
    def switch_profile(body: ActiveIn) -> Any:
        try:
            registry.switch(body.slug)
        except KeyError:
            raise HTTPException(404, "Unknown profile")
        cache.clear()
        return {"active": registry.active}

    @app.get("/api/lineage", dependencies=[Depends(guard)])
    def lineage() -> Any:
        try:
            return lineage_commands.build_graph(app_core)
        except ValueError as exc:  # a mistake in concepts.toml or seeds.toml
            raise HTTPException(422, str(exc))

    @app.get("/api/search", dependencies=[Depends(guard)])
    def search(q: str = Query(min_length=1), topic: str | None = None, limit: int = Query(10, le=50), analyzed_only: bool = False) -> Any:
        return app_core.search(q, topic=topic, limit=limit, analyzed_only=analyzed_only)

    @app.get("/api/papers/{ref}", dependencies=[Depends(guard)])
    def paper(ref: str) -> Any:
        p = app_core.get_paper(ref)
        if not p:
            raise HTTPException(404, "Unknown paper")
        return p

    @app.get("/api/supervisors", dependencies=[Depends(guard)])
    def supervisors(domain: str | None = None) -> Any:
        return {"supervisors": app_core.scout_match(domain), "pitches": app_core.scout_pitches()}

    @app.post("/api/supervisors/{name}/pitch", dependencies=[Depends(guard)])
    def make_pitch(name: str, domain: str | None = None, n: int = 3) -> Any:
        cache.clear()
        try:
            return app_core.scout_pitch(name, domain=domain, n=n)
        except KeyError:
            raise HTTPException(404, f"unknown supervisor {name}; run `chimera scout sync` first")
        except LLMError as exc:
            raise HTTPException(503, str(exc))

    @app.get("/api/ideas", dependencies=[Depends(guard)])
    def ideas(status: str | None = None) -> Any:
        return siteexport.build_ideas(app_core.db) if not status else {"ideas": [i for i in siteexport.build_ideas(app_core.db)["ideas"] if i["status"] == status]}

    @app.post("/api/ideas", dependencies=[Depends(guard)])
    def create_idea(body: IdeaIn) -> Any:
        cache.clear()
        return app_core.save_idea(body.title, body.body, paper_ids=body.paper_ids, tags=body.tags)

    @app.patch("/api/ideas/{idea_id}", dependencies=[Depends(guard)])
    def patch_idea(idea_id: str, body: IdeaPatch) -> Any:
        cache.clear()
        try:
            return app_core.update_idea(idea_id, **body.model_dump(exclude_unset=True))
        except KeyError:
            raise HTTPException(404, "Unknown idea")
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.post("/api/collide", dependencies=[Depends(guard)])
    def collide(body: CollideIn) -> Any:
        cache.clear()
        try:
            return app_core.collide(body.a, body.b, target=body.target, n=body.n)
        except LLMError as exc:
            raise HTTPException(503, str(exc))
        except KeyError as exc:
            raise HTTPException(404, f"Unknown paper: {exc}")

    @app.get("/api/memory", dependencies=[Depends(guard)])
    def memory(q: str | None = None, kind: str | None = None) -> Any:
        return app_core.memory.search(q, kind=kind) if q else app_core.db.list_memory(kind)

    @app.post("/api/memory", dependencies=[Depends(guard)])
    def add_memory(body: MemoryIn) -> Any:
        try:
            return {"id": app_core.memory.add(body.kind, body.content, tags=body.tags, importance=body.importance, source="api")}
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    return app
