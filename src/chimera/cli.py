"""`chimera` command line."""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

from . import __version__, digest as digest_mod, pipeline, siteexport, snapshot, vault
from .collide import run_collisions
from . import profiles as profiles_mod
from .config import load_config
from .llm import LLMError, OllamaLLM
from .service import Chimera
from .taxonomy import SECTIONS, TOPICS
from .lineage import commands as lineage_commands


def say(msg: str) -> None:
    print(msg, flush=True)


def http_client() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(60.0, connect=15.0), follow_redirects=True,
                        headers={"User-Agent": "chimera-personal-research-radar/0.1 (local, non-commercial)"})


# ------------------------------------------------------------------ commands
def cmd_doctor(core: Chimera, args) -> int:
    ok = True

    def check(name: str, passed: bool, fix: str = "") -> None:
        nonlocal ok
        ok &= passed
        say(f"  [{'ok' if passed else '!!'}] {name}" + (f"\n       -> {fix}" if not passed and fix else ""))

    cfg = core.cfg
    say(f"chimera {__version__}  root={cfg.root}")
    check("config file", (cfg.root / "chimera.toml").exists(), "create chimera.toml in the project root")
    check("database", cfg.db_path.parent.exists(), f"cannot create {cfg.db_path.parent}")
    check("FTS5 full-text search", core.db.fts_ok, "your Python's SQLite lacks FTS5; keyword search will be basic")
    try:
        import pymupdf4llm  # noqa: F401
        check("PDF parser (pymupdf4llm)", True)
    except ImportError:
        check("PDF parser (pymupdf4llm)", False, "pip install pymupdf4llm")
    if cfg.parser.backend == "mineru":
        from . import parse as _parse
        check("PDF parser (MinerU)", _parse._mineru_exe() is not None,
              'pip install -e ".[mineru]"  (first parse downloads models, ~1-3 GB; falls back to pymupdf4llm until then)')
    if cfg.llm.provider == "ollama":
        try:
            installed = OllamaLLM(cfg.llm).installed_models()
            check(f"Ollama reachable at {cfg.llm.host}", True)
            has = lambda m: any(i == m or i.split(":")[0] == m.split(":")[0] and (":" not in m or i == m) for i in installed)
            check(f"chat model '{cfg.llm.chat_model}' installed", has(cfg.llm.chat_model), f"ollama pull {cfg.llm.chat_model}   (installed: {', '.join(installed) or 'none'})")
            check(f"embedding model '{cfg.llm.embed_model}' installed", has(cfg.llm.embed_model), f"ollama pull {cfg.llm.embed_model}")
        except LLMError as exc:
            check("Ollama reachable", False, f"{exc}")
    else:
        check(f"LLM provider '{cfg.llm.provider}'", True)
    with http_client() as http:
        for name, url in [("arXiv API", "https://export.arxiv.org/api/query?search_query=cat:cs.CL&max_results=1"),
                          ("Hugging Face papers", "https://huggingface.co/api/daily_papers?limit=1")]:
            try:
                r = http.get(url)
                check(f"{name} reachable", r.status_code == 200, f"HTTP {r.status_code}")
            except httpx.HTTPError as exc:
                check(f"{name} reachable", False, str(exc))
    return 0 if ok else 1


def cmd_init(core: Chimera, args) -> int:
    cfg = core.cfg
    res = core.initialise()
    if res["error"]:
        say(f"Could not embed the profile yet ({res['error']}). Start Ollama and re-run `chimera init`.")
    else:
        say(f"[{cfg.profile.slug}] Seeded {res['seeded']} interest memories from {cfg.profile_path}")
    return cmd_doctor(core, args)


def cmd_profile(core: Chimera, args) -> int:
    root = core.cfg.root
    if args.action == "list":
        for p in profiles_mod.list_profiles(root):
            say(f"{'*' if p['active'] else ' '} {p['slug']:<22} {p['name']:<28} {p['papers']:>5} papers  {p['analyzed']:>4} analysed")
        return 0
    if args.action == "show":
        c = core.cfg
        say(f"Profile {c.profile.slug}: {c.profile.name}\n{c.profile.description}\n\nGoal:\n{c.profile.goal}\n\n"
            f"arXiv: {', '.join(c.arxiv.categories)}  wildcards: {', '.join(c.arxiv.wildcard_categories) or 'none'}  HF: {c.arxiv.use_hf}\n"
            f"Data: {c.data_path}\nInterests file: {c.profile_path}")
        return 0
    if args.action == "migrate":
        core.db.close() if hasattr(core.db, "close") else None
        moved = profiles_mod.migrate_legacy(root)
        say("\n".join(moved) if moved else "Nothing to move: already in profiles/default/.")
        return 0
    if args.action == "templates":
        for t in profiles_mod.template_names():
            say(f"{t['id']:<20} {t['description']}")
        return 0
    if not args.name:
        say("Give a profile name or id, e.g. `chimera profile use search-retrieval`.")
        return 1
    if args.action == "use":
        try:
            profiles_mod.set_active(root, args.name)
        except KeyError:
            say(f"No profile '{args.name}'. See `chimera profile list`.")
            return 1
        say(f"Active profile is now '{args.name}'. Every command and the dashboard use it from here (until you switch).")
        return 0
    # new
    try:
        made = profiles_mod.save_profile(
            root, name=args.name, slug=args.slug, template=args.template, description=args.description, goal=args.goal,
            interests=args.interest, avoid=args.avoid, categories=args.category,
            use_hf=None if args.hf is None else args.hf)
    except (ValueError, FileExistsError) as exc:
        say(f"Could not create profile: {exc}")
        return 1
    cfg = load_config(args.config, profile=made["slug"])
    res = Chimera(cfg, llm=core.llm).initialise()
    say(f"Created profile '{made['slug']}' in {made['path']}")
    if res["error"]:
        say(f"(Interests are not embedded yet: {res['error']}. Run `chimera --profile {made['slug']} init` once Ollama is up.)")
    say(f"Switch to it:  chimera profile use {made['slug']}   then   chimera run")
    return 0


def cmd_ingest(core: Chimera, args) -> int:
    with http_client() as http:
        stats = pipeline.ingest(core.db, core.cfg, http, days=args.days, progress=say)
    say(f"Ingested: {stats}")
    say(f"Embedded {pipeline.embed_abstracts(core.db, core.llm, say)} abstracts")
    return 0


def cmd_triage(core: Chimera, args) -> int:
    if getattr(args, "redo", False):
        say(f"Reset triage for {pipeline.retriage(core.db)} unread papers.")
    say(str(pipeline.triage(core.db, core.llm, core.cfg, say)))
    return 0


def cmd_process(core: Chimera, args) -> int:
    with http_client() as http:
        say(str(pipeline.process(core.db, core.llm, core.cfg, http, limit=args.limit, progress=say)))
    return 0


def cmd_run(core: Chimera, args) -> int:
    """The whole daily loop."""
    db, cfg, llm = core.db, core.cfg, core.llm
    run_id = db.start_run("daily")
    stats: dict = {}
    try:
        if args.sync_vault and cfg.vault_path.exists():
            stats["vault_sync"] = vault.sync_ideas_from_vault(db, cfg)
        with http_client() as http:
            if not args.skip_ingest:
                stats["ingest"] = pipeline.ingest(db, cfg, http, days=args.days, progress=say)
            stats["embedded"] = pipeline.embed_abstracts(db, llm, say)
            stats["triage"] = pipeline.triage(db, llm, cfg, say)
            stats["process"] = pipeline.process(db, llm, cfg, http, limit=args.limit, progress=say)
        stats["digest"] = bool(digest_mod.build_digest(db, llm, cfg, kind="daily"))
        if date.today().weekday() == 6 or args.weekly:
            digest_mod.build_digest(db, llm, cfg, kind="weekly")
        if not args.skip_collide:
            stats["collisions"] = len(run_collisions(db, llm, cfg, progress=say))
        stats["vault"] = vault.export_vault(db, cfg)
    finally:
        db.finish_run(run_id, stats)
    say(json.dumps(stats, indent=2, default=str))
    return 0


def cmd_digest(core: Chimera, args) -> int:
    d = digest_mod.build_digest(core.db, core.llm, core.cfg, kind=args.kind, with_narrative=not args.no_narrative)
    say(digest_mod.render_markdown(d))
    return 0


def cmd_scout(core: Chimera, args) -> int:
    if args.action == "sync":
        with http_client() as http:
            say(str(core.scout_sync(http, only=args.name, progress=say)))
        return 0
    if args.action == "match":
        ranked = core.scout_match(args.domain)
        if not ranked or not any(r["have_works"] for r in ranked):
            say("No supervisor data yet. Run `chimera scout sync` first.")
            return 1
        for i, r in enumerate(ranked[: args.n], 1):
            say(f"\n{i}. {r['name']}  score {r['score']}  (interests {r['interest_fit']}, your reading {r['reading_overlap']})  {', '.join(r['domains'])}")
            say(f"   listed: {r['areas']}")
            for w in r["recent_works"][:3]:
                say(f"   - ({w['year']}) {w['title']}")
            for b in r["bridges"][:2]:
                say(f"   ~ you read '{b['paper_title']}'  <->  their '{b['work_title']}'  ({b['similarity']})")
        return 0
    if args.action == "pitch":
        if not args.name:
            say("Give a supervisor name: chimera scout pitch --name Lehnert")
            return 1
        for p in core.scout_pitch(args.name, domain=args.domain, n=args.n):
            a = p["data"]
            say(f"\n## {p['title']}  [{p['id']}]  -> {p['supervisor']}")
            for k in ("problem", "approach", "why_this_supervisor", "first_year_plan", "risks"):
                say(f"**{k.replace('_', ' ')}**: {a.get(k, '')}")
        return 0
    for p in core.scout_pitches(args.name):
        say(f"{p['id']}  {p['supervisor']}: {p['title']}  [{p['status']}]")
    return 0


def cmd_collide(core: Chimera, args) -> int:
    if args.dry_run:
        for c in core.find_collisions(k=args.n, target=args.target):
            say(f"\n=== {c['mechanism_from']['title']}  ->  {c['problem_from']['title']}  (sim {c['similarity']})")
            say(c["brief"])
        return 0
    ideas = core.collide(args.a, args.b, target=args.target, n=args.n)
    if not ideas:
        say("No candidate pairs yet. Analyse more papers (`chimera run`) or lower collide.min_score / min_sim in chimera.toml.")
    for i in ideas:
        say(f"\n## {i['title']}  [{i['id']}]\n{i['body']}")
    return 0


def cmd_search(core: Chimera, args) -> int:
    for r in core.search(args.query, limit=args.limit, analyzed_only=args.analyzed):
        say(f"{r['id']:<22} {r['score'] if r['score'] is not None else '-':>4}  {r['title'][:90]}")
    return 0


def cmd_stats(core: Chimera, args) -> int:
    say(json.dumps(core.stats(), indent=2, default=str))
    return 0


def cmd_serve(core: Chimera, args) -> int:
    import uvicorn
    from .api import create_app
    from .registry import Registry
    cfg = core.cfg.server
    say(f"API on http://{args.host or cfg.host}:{args.port or cfg.port}  (dashboard data at /export/homepage.json)")
    uvicorn.run(create_app(core, Registry(core, args.config)), host=args.host or cfg.host, port=args.port or cfg.port, log_level="info")
    return 0


def cmd_mcp(core: Chimera, args) -> int:
    from .mcp_server import run_stdio
    logging.getLogger().setLevel(logging.WARNING)  # stdout belongs to the protocol
    run_stdio(core, args.config)
    return 0


def cmd_vault(core: Chimera, args) -> int:
    if args.sync:
        say(f"Synced from vault: {vault.sync_ideas_from_vault(core.db, core.cfg)}")
    say(f"Vault written to {core.cfg.vault_path}: {vault.export_vault(core.db, core.cfg)}")
    return 0


def cmd_export_site(core: Chimera, args) -> int:
    out = Path(args.out)
    if not args.all_profiles:
        say(str(siteexport.write_static(core.db, core.cfg, out, core.llm)))
        return 0
    # Every profile goes to <out>/<slug>/, plus <out>/profiles.json for the static site's profile switcher.
    root = core.cfg.root
    infos = profiles_mod.list_profiles(root)
    budget = snapshot.shard_budget({p["slug"]: p["papers"] for p in infos})
    for info in infos:
        cfg = load_config(args.config, profile=info["slug"])
        sub = Chimera(cfg, llm=core.llm)
        paper_shards, search_shards = budget[info["slug"]]
        say(f"[{info['slug']}] {siteexport.write_static(sub.db, cfg, out / info['slug'], core.llm, paper_shards=paper_shards, search_shards=search_shards)}")
    active = next((p["slug"] for p in infos if p["active"]), infos[0]["slug"])
    manifest = {"default": active, "profiles": [{k: p[k] for k in ("slug", "name", "description", "accent", "papers", "analyzed", "ideas")} for p in infos]}
    out.mkdir(parents=True, exist_ok=True)
    (out / "profiles.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    say(f"Wrote {len(infos)} profiles + profiles.json to {out}")
    return 0


def cmd_check_site(core: Chimera, args) -> int:
    problems = snapshot.check_site(Path(args.dir))
    for problem in problems[:20]:
        say(problem)
    if not problems:
        say(f"{args.dir} fits Cloudflare's free limits.")
    return 1 if problems else 0


def cmd_export_taxonomy(core: Chimera, args) -> int:
    lines = ["// Generated by `chimera export-taxonomy` from src/chimera/taxonomy.py. Do not edit by hand.", "",
             "export type TopicSection = { slug: string; label: string; accent: string; artworkSlug: string };",
             "export type TopicDefinition = { slug: string; section: string; label: string; description: string };", "",
             "export const TOPIC_SECTIONS: TopicSection[] = ["]
    for s in SECTIONS:
        lines.append(f"  {{ slug: {json.dumps(s.slug)}, label: {json.dumps(s.label)}, accent: {json.dumps(s.accent)}, artworkSlug: {json.dumps(s.slug)} }},")
    lines += ["];", "", "export const TOPIC_TAXONOMY: TopicDefinition[] = ["]
    for t in TOPICS:
        lines.append(f"  {{ slug: {json.dumps(t.slug)}, section: {json.dumps(t.section)}, label: {json.dumps(t.label)}, description: {json.dumps(t.description)} }},")
    lines.append("];")
    Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    say(f"Wrote {args.out}")
    return 0


def cmd_retry(core: Chimera, args) -> int:
    say(f"Re-queued {pipeline.retry_failed(core.db)} failed papers")
    return 0


def cmd_memory(core: Chimera, args) -> int:
    if args.action == "add":
        say(core.memory.add(args.kind, args.text, source="cli"))
    elif args.action == "list":
        for m in core.db.list_memory(args.kind):
            say(f"{m['id']}  [{m['kind']}] {m['content']}")
    elif args.action == "search":
        for m in core.memory.search(args.text, kind=args.kind):
            say(f"{m['id']}  [{m['kind']}] {m['content']}")
    return 0


def cmd_reembed(core: Chimera, args) -> int:
    """Rebuild every vector after changing the embedding model."""
    import numpy as np
    db, llm = core.db, core.llm
    rows = db.list_papers(columns="id,title,abstract,problem,mechanism")
    say(f"Re-embedding {len(rows)} papers with {core.cfg.llm.embed_model}")
    for i in range(0, len(rows), 16):
        chunk = rows[i : i + 16]
        a = llm.embed([f"{r['title']}. {r['abstract'] or ''}" for r in chunk])
        for r, v in zip(chunk, a):
            db.update_paper(r["id"], emb_abstract=np.asarray(v, dtype=np.float32))
        analysed = [r for r in chunk if r["problem"]]
        if analysed:
            for r, p, m in zip(analysed, llm.embed([r["problem"] for r in analysed]), llm.embed([r["mechanism"] for r in analysed])):
                db.update_paper(r["id"], emb_problem=np.asarray(p, dtype=np.float32), emb_mechanism=np.asarray(m, dtype=np.float32))
    for m in db.list_memory(limit=100000):
        db.conn.execute("UPDATE memory SET emb=? WHERE id=?", (np.asarray(llm.embed([m["content"]])[0], dtype=np.float32).tobytes(), m["id"]))
    db.conn.commit()
    say("Done. (Idea embeddings refresh on next edit.)")
    return 0


def cmd_daemon(core: Chimera, args) -> int:
    hh, mm = (int(x) for x in args.at.split(":"))
    say(f"Daemon: running the daily loop at {args.at} local time. Ctrl+C to stop.")
    while True:
        now = datetime.now()
        nxt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        time.sleep(max(1, (nxt - now).total_seconds()))
        try:
            cmd_run(core, argparse.Namespace(days=None, limit=None, skip_ingest=False, skip_collide=False, sync_vault=True, weekly=False))
        except Exception as exc:  # noqa: BLE001  keep the daemon alive
            say(f"Run failed: {exc}")


# ------------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="chimera", description="Local AI-research radar, knowledge base and idea collider.")
    p.add_argument("--config", help="path to chimera.toml")
    p.add_argument("--profile", help="profile to use for this command (default: the active profile, see `chimera profile list`)")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="create folders, seed your interest profile, run doctor").set_defaults(fn=cmd_init)
    sub.add_parser("doctor", help="check models, network and dependencies").set_defaults(fn=cmd_doctor)

    pf = sub.add_parser("profile", help="research profiles: list, create, switch")
    pf.add_argument("action", choices=["list", "new", "use", "show", "templates", "migrate"])
    pf.add_argument("name", nargs="?", help="profile name (new) or id (use)")
    pf.add_argument("--slug"); pf.add_argument("--template", default=None, help="e.g. search-retrieval (see `profile templates`)")
    pf.add_argument("--description"); pf.add_argument("--goal")
    pf.add_argument("--interest", action="append", default=[], help="repeatable")
    pf.add_argument("--avoid", action="append", default=[], help="repeatable")
    pf.add_argument("--category", action="append", default=[], help="arXiv category, repeatable (cs.IR)")
    pf.add_argument("--hf", dest="hf", action="store_true", default=None); pf.add_argument("--no-hf", dest="hf", action="store_false")
    pf.set_defaults(fn=cmd_profile)

    s = sub.add_parser("ingest", help="pull new papers from arXiv + Hugging Face"); s.add_argument("--days", type=int); s.set_defaults(fn=cmd_ingest)
    sc = sub.add_parser("scout", help="Supervisor Scout: PhD supervisors' recent work vs your interests and reading")
    sc.add_argument("action", choices=["sync", "match", "pitch", "pitches"])
    sc.add_argument("--name", help="supervisor name (or part of it)")
    sc.add_argument("--domain", help="agriculture | health | iot | agents | software")
    sc.add_argument("-n", type=int, default=10)
    sc.set_defaults(fn=cmd_scout)
    sp = sub.add_parser("triage", help="score papers against your interests and pick what to read deeply")
    sp.add_argument("--redo", action="store_true", help="forget earlier triage of unread papers and re-score with current settings")
    sp.set_defaults(fn=cmd_triage)
    s = sub.add_parser("process", help="PDF -> markdown -> local LLM analysis for selected papers"); s.add_argument("--limit", type=int); s.set_defaults(fn=cmd_process)

    s = sub.add_parser("run", help="the full daily loop")
    s.add_argument("--days", type=int); s.add_argument("--limit", type=int)
    s.add_argument("--skip-ingest", action="store_true"); s.add_argument("--skip-collide", action="store_true")
    s.add_argument("--no-sync-vault", dest="sync_vault", action="store_false"); s.add_argument("--weekly", action="store_true")
    s.set_defaults(fn=cmd_run)

    s = sub.add_parser("digest", help="build and print a digest"); s.add_argument("--kind", choices=["daily", "weekly"], default="daily")
    s.add_argument("--no-narrative", action="store_true"); s.set_defaults(fn=cmd_digest)

    s = sub.add_parser("collide", help="generate hybrid ideas")
    s.add_argument("a", nargs="?"); s.add_argument("b", nargs="?"); s.add_argument("--target", help="a problem you care about")
    s.add_argument("-n", type=int, default=1); s.add_argument("--dry-run", action="store_true", help="only show candidate pairs and briefs")
    s.set_defaults(fn=cmd_collide)

    s = sub.add_parser("search", help="search the knowledge base"); s.add_argument("query"); s.add_argument("--limit", type=int, default=10)
    s.add_argument("--analyzed", action="store_true"); s.set_defaults(fn=cmd_search)
    sub.add_parser("stats").set_defaults(fn=cmd_stats)

    s = sub.add_parser("serve", help="start the local API for the dashboard"); s.add_argument("--host"); s.add_argument("--port", type=int); s.set_defaults(fn=cmd_serve)
    sub.add_parser("mcp", help="start the MCP server on stdio (for Claude)").set_defaults(fn=cmd_mcp)

    s = sub.add_parser("vault", help="write the Obsidian vault"); s.add_argument("--sync", action="store_true", help="pull idea edits from the vault first"); s.set_defaults(fn=cmd_vault)
    s = sub.add_parser("export-site", help="write a static JSON snapshot for hosting"); s.add_argument("--out", default="web/public/export"); s.add_argument("--all-profiles", action="store_true", help="export every profile to <out>/<slug>/ and write profiles.json"); s.set_defaults(fn=cmd_export_site)
    s = sub.add_parser("check-site", help="fail if a built site would exceed Cloudflare's free limits"); s.add_argument("dir"); s.set_defaults(fn=cmd_check_site)
    s = sub.add_parser("export-taxonomy", help="regenerate web/lib/topic-taxonomy.ts"); s.add_argument("--out", default="web/lib/topic-taxonomy.ts"); s.set_defaults(fn=cmd_export_taxonomy)
    sub.add_parser("retry", help="re-queue papers that failed analysis").set_defaults(fn=cmd_retry)
    sub.add_parser("reembed", help="rebuild vectors after changing the embedding model").set_defaults(fn=cmd_reembed)

    s = sub.add_parser("memory", help="agentic memory"); s.add_argument("action", choices=["add", "list", "search"]); s.add_argument("text", nargs="?", default="")
    s.add_argument("--kind", default=None); s.set_defaults(fn=cmd_memory)

    lineage_commands.register(sub)

    s = sub.add_parser("daemon", help="run the daily loop every day"); s.add_argument("--at", default="06:30"); s.set_defaults(fn=cmd_daemon)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s", stream=sys.stderr)
    try:
        cfg = load_config(args.config, profile=args.profile)
    except ValueError as exc:
        say(str(exc))
        return 1
    if args.cmd == "memory" and args.action == "add" and not args.kind:
        args.kind = "insight"
    core = Chimera(cfg)
    try:
        return int(args.fn(core, args) or 0)
    except LLMError as exc:
        say(f"Model error: {exc}")
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
