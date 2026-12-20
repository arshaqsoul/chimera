# Profiles

A profile is one research focus. Each has its own database, vault, interests, arXiv sources and scoring rules, so switching profiles
shows only that profile's papers.

```
profiles/
  default/                    your first profile (name and goal come from chimera.toml)
    interests.md  background.md  data/  vault/
  search-and-retrieval/       any profile you create
    profile.toml  interests.md  data/  vault/
```

Only `profiles/default/*.example.md` is tracked in git. Your own files are ignored.

## Create one

Dashboard: header dropdown -> **+ New profile**, or `/profiles/new`. Command line:

```bash
chimera profile templates
chimera profile new "My topic" --template blank \
  --interest "learned sparse retrieval" --interest "rank fusion" \
  --avoid "image generation" --category cs.IR --category cs.DB --no-hf
chimera profile use my-topic
chimera --profile my-topic run
```

## profile.toml

```toml
[profile]
name = "Search and retrieval"
description = "One line shown on the dashboard"
goal = "What counts as a great paper, in plain words. The local model reads this when it scores every paper."

[arxiv]
categories = ["cs.IR", "cs.DB"]           # watched fully
wildcard_categories = ["cs.CL", "cs.LG"]  # cross-domain: only papers matching wildcard_terms
wildcard_terms = ["retrieval", "ranking"]
use_hf = false                            # Hugging Face Daily Papers adds a popularity signal, mostly ML

[triage]
deep_per_run = 20
wildcards_per_run = 8
min_relevance = 5.5
boost_terms = ["bm25", "splade"]

[triage.kind_weights]                     # what kinds of paper this profile values
problem_and_solution = 1.15
benchmark_or_dataset = 0.7
```

Edit `interests.md` too: bullets are interests, and bullets under a "Not interested" heading push papers down.
After changing a profile run `chimera --profile <id> triage --redo`.

## Which profile is active?

Order of precedence: `--profile` flag, `CHIMERA_PROFILE` environment variable, the `.chimera-profile` file (written by
`chimera profile use`), then `default`. The dashboard remembers its own choice in a browser cookie, so you can view one profile
while the command line works on another.

## Upgrading from the older layout

Older installs kept `data/`, `vault/` and `profile/` at the project root. They keep working, and `chimera profile migrate` moves
them into `profiles/default/` (a rename, nothing is deleted).
