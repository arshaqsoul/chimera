"""`chimera add` and `chimera lineage ...`."""
from __future__ import annotations

import httpx

from .. import pipeline
from . import add as add_mod
from . import concepts as concepts_mod
from . import expand, graph, judge, local_refs, s2
from .seeds import Concept, Seed, load_concepts, load_seeds, paper_id


def profile_dir(cfg):
    return cfg.root / "profiles" / cfg.profile.slug


def load_lists(cfg) -> tuple[list[Concept], list[Seed]]:
    """A profile without lineage files simply has an empty graph."""
    d = profile_dir(cfg)
    concepts = load_concepts(d / "concepts.toml") if (d / "concepts.toml").exists() else []
    seeds = load_seeds(d / "seeds.toml", concepts) if (d / "seeds.toml").exists() else []
    return concepts, seeds


def build_graph(core):
    return graph.build(core.db, *load_lists(core.cfg))


def _client() -> httpx.Client:
    return httpx.Client(timeout=60, follow_redirects=True)


def cmd_add(core, args) -> int:
    concepts, seeds = load_lists(core.cfg)
    if args.candidates:
        wanted = expand.load_kept(profile_dir(core.cfg) / "candidates.toml")
    elif args.seeds:
        wanted = seeds
    else:
        wanted = None
    with _client() as http:
        if wanted is None:
            found = add_mod.arxiv_src.fetch_ids(http, args.ids)
            wanted = [Seed(key=p["arxiv_id"], title=p["title"], year=int(p["published_at"][:4]), concept="", arxiv_id=p["arxiv_id"]) for p in found]
        res = add_mod.add_seeds(core.db, http, wanted, progress=print)
    print(res)
    print(f"Embedded {pipeline.embed_abstracts(core.db, core.llm, print)} abstracts")
    return 0


def cmd_lineage(core, args) -> int:
    concepts, seeds = load_lists(core.cfg)
    if not concepts:
        print(f"No concepts.toml in {profile_dir(core.cfg)}; use a lineage profile (chimera --profile ai-basics ...).")
        return 1
    review = profile_dir(core.cfg) / "review.json"
    if args.action == "concepts":
        print(concepts_mod.assign(core.db, core.llm, concepts, seeds, print))
    elif args.action == "cite":
        res = local_refs.store_local_citations(core.db)
        print(f"From saved reference lists: {res['citations']} citations. No list for {len(res['without_list'])} papers.")
        if args.online:
            with _client() as http:
                print(s2.store_citations(core.db, s2.fetch_references(core.db, http, progress=print)))
    elif args.action == "judge":
        print(judge.judge(core.db, core.llm, {paper_id(s): s.aliases for s in seeds}, print, redo=args.redo))
    elif args.action == "review-export":
        ids = {paper_id(s) for s in seeds} if args.seeds_only else None
        print(f"{judge.export_review(core.db, review, seed_ids=ids, sample=args.sample)} arrows written to {review}")
    elif args.action == "review-import":
        print(judge.import_review(core.db, review))
    elif args.action == "expand":
        with _client() as http:
            found = expand.collect(core.db, http, seeds, print)
        path = profile_dir(core.cfg) / "candidates.toml"
        expand.write_candidates(path, found[:600])
        print(f"{len(found)} candidates; the top {min(len(found), 600)} are in {path}")
    return 0


def register(sub) -> None:
    s = sub.add_parser("add", help="add chosen papers to this profile and queue them")
    s.add_argument("ids", nargs="*", help="arXiv ids")
    s.add_argument("--seeds", action="store_true", help="everything in the profile's seeds.toml")
    s.add_argument("--candidates", action="store_true", help="entries marked keep = true in candidates.toml")
    s.set_defaults(fn=cmd_add)
    s = sub.add_parser("lineage", help="which paper built on which")
    s.add_argument("action", choices=["concepts", "cite", "judge", "review-export", "review-import", "expand"])
    s.add_argument("--seeds-only", action="store_true")
    s.add_argument("--sample", type=int)
    s.add_argument("--online", action="store_true", help="cite: also ask Semantic Scholar (rate-limited without a key)")
    s.add_argument("--redo", action="store_true", help="judge: ask again about arrows nobody has reviewed")
    s.set_defaults(fn=cmd_lineage)
