# Chimera

**A private, local-first radar for AI research, with an idea collider.**

Chimera pulls new papers (arXiv and Hugging Face Daily Papers), picks the few worth your time, converts them to clean Markdown
with [MinerU](https://github.com/opendatalab/mineru), and has a **local LLM** (via [Ollama](https://ollama.com)) read, score and
connect them. Everything lands in one SQLite file you own, an Obsidian vault, a web dashboard, and an MCP server so Claude can
search and brainstorm over your reading. No paper text or notes leave your machine unless you choose to publish a snapshot.

Its signature move is **"combinamatrix"**: take the *mechanism* of one paper and the *problem* of an unrelated one, and draft a
hybrid that solves a third problem.

```
arXiv / HF -> two-stage triage (embeddings, then a local LLM judges the abstract)
           -> PDF -> Markdown (MinerU) -> local LLM analysis (harsh 0-10 scores, sceptic pass)
           -> SQLite (full text + vectors + agent memory) -> digest / collider / vault / dashboard / MCP
```

## What you get

| | |
|---|---|
| **Profiles** | Several research focuses in one app (say "AI frontier" and "Search and retrieval"), each with its own interests, sources, scoring rules, database and vault. Switch in the dashboard header or with `chimera profile use`. |
| **Smarter triage** | Scores relevance, novelty and *problem clarity*, and classifies each paper (problem-and-solution, new mechanism, standard or practice, harness or eval, benchmark, survey...). Each profile weights those kinds. Interests you do not want push papers down. |
| **Deep analysis** | Summary, the problem and how it was shown to be real, mechanism, limitations, scores, and a sceptic second read on top candidates. |
| **Collider** | Finds paper pairs whose mechanism and problem fit, and drafts a hybrid idea you can rate, edit and keep. |
| **Dashboard** | A Next.js UI (derived from [1kpapers](https://github.com/Nutlope/1kpapers), MIT): radar, breakthroughs, trending, topics, ideas, digests, profile switcher and creator. |
| **Obsidian vault** | Papers, topics, concepts, digests and ideas as linked notes. Your own text below the managed block is never overwritten. |
| **API and MCP** | `chimera serve` (REST) and `chimera mcp` so Claude can search, see what is new, and save ideas. |
| **Supervisor Scout** (optional) | Built for a PhD search: reads supervisors' recent work from OpenAlex, ranks fit against your interests and reading, drafts pitch angles. Seeded with the University of Saskatchewan Applied Computing list; the roster is configurable. |

## Quick start

You need Python 3.11+, Node 22+, [pnpm](https://pnpm.io), and [Ollama](https://ollama.com). Full step-by-step guides for
Windows, macOS and Linux are in **[docs/INSTALL.md](docs/INSTALL.md)**. The short version:

```bash
git clone <this repo> chimera && cd chimera
python -m venv .venv && source .venv/bin/activate        # Windows: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev,mineru]"                           # drop ",mineru" for the light PDF parser only
ollama pull qwen3:8b && ollama pull nomic-embed-text
chimera init            # creates your profile files, seeds interests, checks everything
chimera doctor          # tells you exactly what is missing
chimera run             # fetch -> triage -> analyse -> digest -> collisions -> vault
chimera serve           # API on http://127.0.0.1:8787  (leave running)
cd web && pnpm install && pnpm dev     # dashboard on http://localhost:3000
```

The first `chimera run` reads a few days of papers and is slow on a local model. Let it finish once, then it is incremental.
Make it yours by editing `profiles/default/interests.md` (created from an example on `chimera init`), then
`chimera triage --redo` to re-score.

## Everyday commands

```bash
chimera run                      # the daily loop (add --limit 5 to try it small)
chimera search "ternary quantization"
chimera digest                   # build and print today's digest
chimera collide --target "run a capable model on a phone"
chimera vault                    # write the Obsidian vault
chimera stats
chimera daemon --at 06:30        # run the daily loop every day
```

## Profiles

A profile is a separate research focus. Layout: `profiles/<id>/profile.toml`, `interests.md`, `data/`, `vault/`.

```bash
chimera profile templates                                       # ready-made starting points
chimera profile new "Search and retrieval" --template search-retrieval
chimera profile list
chimera profile use search-and-retrieval                        # default for every command and the dashboard
chimera --profile default run                                   # any command, one profile
```

In the dashboard, the header dropdown switches what you see, `/profiles` lists, edits and sets the CLI default, and
**+ New profile** is a form (goal, interests, things to avoid, arXiv categories, keywords). A new profile starts empty:
run `chimera --profile <id> run` to fill it. Details: **[docs/PROFILES.md](docs/PROFILES.md)**.

## How triage works

1. **Stage 1, cheap.** Every new paper is scored by embedding similarity to your interest bullets, minus a penalty for the
   "Not interested" section, plus a small keyword boost. Popularity is only a tie-breaker.
2. **Stage 2, local LLM.** The top ~100 (plus some cross-domain wildcards) are judged from the abstract for relevance, novelty,
   problem clarity and kind. Only papers above `min_relevance` can be picked, within a daily deep-read budget.
3. Each paper keeps the model's one-line reason. Tune everything in `[triage]` of `chimera.toml` or per profile in `profile.toml`.

## Claude (MCP)

```bash
claude mcp add chimera -- /path/to/chimera/.venv/bin/chimera mcp        # Claude Code
```

For Claude Desktop add this to its config (adjust the paths; on Windows use `.venv\\Scripts\\chimera.exe`):

```json
{ "mcpServers": { "chimera": { "command": "/path/to/chimera/.venv/bin/chimera", "args": ["mcp"],
  "env": { "CHIMERA_CONFIG": "/path/to/chimera/chimera.toml" } } } }
```

Then ask: "what's new since yesterday?", "find collisions between quantization and agent memory", "switch to my search profile".
Tools: `whats_new`, `recent_breakthroughs`, `search_papers`, `get_paper`, `related_papers`, `find_collisions`, `collide_local`,
`save_idea`, `list_ideas`, `update_idea`, `search_ideas`, `memory_add`, `memory_search`, `list_topics`, `kb_stats`, `get_digest`,
`list_profiles`, `switch_profile` (plus the Supervisor Scout tools).

## Hosting a snapshot (optional)

Everything runs locally. If you want to read it from other devices, publish a **read-only static snapshot** to Cloudflare Workers.
See [deploy/cloudflare/README.md](deploy/cloudflare/README.md). Put it behind Cloudflare Access, because it contains your ideas and notes.
Nothing is deployed by default.

## Privacy and compliance

- Papers, notes, memory and scores stay in `profiles/<id>/` on your machine, git-ignored. Your interests and background files are
  git-ignored too.
- The LLM runs locally through Ollama. MinerU runs locally (`remote = false`); setting `remote = true` would upload PDFs to mineru.net.
- arXiv metadata is CC0, but full texts are not redistributable. Chimera links to arXiv and keeps PDFs and Markdown local.
  The dashboard footer carries arXiv's requested attribution.
- Fetching is polite: spaced requests, and retry with back-off when arXiv answers 429. Re-check each source's terms before turning
  this into a public service. Semantic Scholar's free API, for example, is non-commercial.
- MinerU has its own licence (Apache-2.0 based with extra conditions). Check it for anything beyond personal use.
- LLM scores are hypotheses, not verdicts. Ideas say "check prior art". Read the paper before you act on a summary.

## Status

Automated tests cover the pipeline with mocked arXiv and Hugging Face, retry and rate-limit handling, search, the collider, the vault
round trip, the REST API, MCP, profiles and migrations, and the dashboard type-checks and builds (live and static).
Not covered by automated tests: real Ollama output quality and real MinerU parses (they depend on your hardware and models), so
expect to tune thresholds and prompts for your model. `chimera doctor` is your first live check.

```bash
pytest                                  # backend
cd web && pnpm typecheck && pnpm build  # dashboard (needs `chimera serve` running for the live build)
```

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Credits and licence

MIT, see [LICENSE](LICENSE). The dashboard layout and styling derive from [1kpapers](https://github.com/Nutlope/1kpapers)
(MIT, see `web/LICENSE-1kpapers`). PDF conversion by [MinerU](https://github.com/opendatalab/mineru). Local models via
[Ollama](https://ollama.com). Thank you to arXiv for use of its open access interoperability.
