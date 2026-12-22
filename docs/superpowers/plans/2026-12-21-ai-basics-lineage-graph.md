# AI Basics Lineage Graph Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An `ai-basics` profile and a dashboard page that shows which paper built on which, with a quoted sentence behind every arrow.

**Architecture:** A new `chimera.lineage` package adds chosen papers, assigns concepts from a fixed list, fetches citations from Semantic Scholar, and asks the local model to judge each citation; code rejects quotes that are not in the text. The existing analysis pipeline is reused. The API serves one graph document that a Next.js page draws as SVG.

**Tech Stack:** Python, SQLite, httpx, FastAPI, Ollama; Next.js 16 and React 19. No new dependencies.

**Spec:** [docs/superpowers/specs/2026-12-21-ai-basics-lineage-graph-design.md](../specs/2026-12-21-ai-basics-lineage-graph-design.md)

## Global Constraints

- Profile slug `ai-basics`, name "AI basics", about 200 to 300 papers, 1986 to today; about 50 seeds first.
- About 60 concepts; families exactly: `architecture, attention, training, alignment, reasoning, efficiency, data, knowledge`.
- One main concept and at most three others per paper. Unmatched papers are flagged, never given an invented concept.
- Relations exactly: `builds_on, improves, replaces, mentions`. `mentions` is stored but hidden by default.
- Review states exactly: `reviewed, model`.
- An edge runs `src` (earlier paper) to `dst` (later paper): "dst builds on src".
- A quote must appear word for word (after normalisation) in the `dst` paper's text, or there is no edge.
- No new Python or JavaScript dependency. No paid API. Other profiles behave as before.
- PDFs from non-arXiv sources are downloaded only when the seed entry has `pdf_approved = true`.
- Read `web/AGENTS.md` and the guides in `node_modules/next/dist/docs/` before writing web code.
- Branch `feature/lineage-graph`. Commit only if the user has approved commits.
- Python tests: `python -m pytest -q`. Existing tests stay green after every task.

## Review Focus

1. A seed's arXiv id points at a different paper: it is refused and reported, not added (Task 2).
2. PDF text has hyphenated line breaks, ligatures or markdown marks: a true quote still matches, a paraphrase does not (Task 5).
3. A run is interrupted and repeated: no duplicates, and `reviewed` edges are never overwritten (Task 6).
4. The citation service returns nothing, or withholds references, for a paper: the run continues and lists it (Task 4).
5. The "earlier" paper is dated after the "later" one (arXiv revisions, late publication): the edge is not drawn backwards; it is flagged (Task 7).

---

## Interfaces shared by all tasks

```python
# src/chimera/lineage/seeds.py
@dataclass
class Seed:   # key, title, year:int, concept, arxiv_id|None, authors:list[str], abstract:str, pdf_url|None, pdf_approved:bool=False, aliases:list[str]
@dataclass
class Concept:  # id, name, definition, family
def load_seeds(path: Path) -> list[Seed]
def load_concepts(path: Path) -> list[Concept]
```

Tables (added to `SCHEMA` in `src/chimera/db.py`):

```
lineage_concepts(paper_id, concept, is_main, PK(paper_id, concept))
citations(dst, src, PK(dst, src))
lineage_edges(dst, src, relation, quote, review, PK(dst, src))
```

Paper ids: `arxiv-<id>` as now; hand-entered papers are `seed-<key>`.

### Task 1: Profile, concept list, seed list

**Files:** Create `profiles/ai-basics/{profile.toml,interests.md,concepts.toml,seeds.toml}`, `src/chimera/lineage/{__init__.py,seeds.py}`, `tests/test_lineage.py`. Modify `src/chimera/config.py` (arXiv section: `collect: bool = True`), `src/chimera/pipeline.py` (`ingest`).

**Produces:** `Seed`, `Concept`, `load_seeds`, `load_concepts` as above. Both raise `ValueError` naming the bad entry.

- [ ] Write failing tests:
  - `test_load_concepts_rejects_unknown_family` and `..._duplicate_id`: `pytest.raises(ValueError)`.
  - `test_load_seeds_rejects_unknown_concept_and_duplicate_key`.
  - `test_collect_false_ingests_nothing`: with `cfg.arxiv.collect = False`, `ingest(...)` returns all zeros and the mock receives no request.
- [ ] Run `python -m pytest tests/test_lineage.py -q`: expect failures.
- [ ] Implement. `load_seeds(path, concepts)` may take the concept list to validate ids.
- [ ] Write the profile (`collect = false`, categories `["cs.CL","cs.LG"]`), about 60 concepts, about 50 seeds. Every seed has a `title`.
- [ ] Run tests: pass. **Show the user `concepts.toml` and `seeds.toml`; wait for their edits.** Commit.

### Task 2: `chimera add`

**Files:** Modify `src/chimera/sources/arxiv.py`, `src/chimera/pipeline.py` (`process_paper`), `src/chimera/cli.py`. Create `src/chimera/lineage/add.py`.

**Produces:** `arxiv.fetch_ids(client, ids: list[str], *, delay_s: float = 3.0, sleep=time.sleep) -> list[dict]`; `add.add_seeds(db, http, seeds, progress) -> {"added": int, "existing": int, "refused": list[str], "no_text": list[str]}`; CLI `chimera add --seeds` and `chimera add <arxiv-id>...`.

- [ ] Failing tests:
  - `test_add_seeds_adds_and_queues`: status `selected`, `triage_score == 10`.
  - `test_add_refuses_title_mismatch`: seed title unlike the fetched title; `refused == [key]`, `db.count_papers() == 0`.
  - `test_add_twice_is_idempotent`: second call `added == 0`, and an `analyzed` paper keeps its status.
  - `test_hand_entry_without_pdf_or_abstract_not_queued`: status `indexed`, key in `no_text`.
  - `test_unapproved_pdf_url_not_fetched`: no request to that URL.
- [ ] Implement. `id_list` query in batches of 50. Titles match after lowercasing and removing non-alphanumerics (equal, or one starts with the other). `process_paper` skips the PDF fetch when there is neither `pdf_url` nor `arxiv_id`.
- [ ] Tests pass. Commit.

### Task 3: Concept assignment

**Files:** Create `src/chimera/lineage/concepts.py`. Modify `cli.py` (`chimera lineage concepts`).

**Produces:** `assign(db, llm, concepts, seeds, progress) -> {"assigned": int, "unmatched": list[str]}`; rows in `lineage_concepts`.

- [ ] Failing tests (a stub LLM returning fixed JSON):
  - `test_assign_keeps_only_listed_ids_max_four`: stub returns one main, five others including an invented one; stored rows are 4, none invented.
  - `test_assign_unlisted_main_is_unmatched`: no rows, id in `unmatched`.
  - `test_seed_concept_wins_as_main`.
- [ ] Implement with `chat_json`, giving the model id, name and definition, plus the paper's title, summary and mechanism.
- [ ] Tests pass. Commit.

### Task 4: Citations

**Files:** Create `src/chimera/lineage/s2.py`. Modify `cli.py` (`chimera lineage cite`).

**Produces:** `fetch_references(client, ids: list[str], *, sleep) -> dict[str, list[str] | None]` (keys are our paper ids; `None` means unavailable); `store_citations(db, refs) -> {"citations": int, "unavailable": list[str]}`. Only pairs with both papers in the database are stored.

- [ ] Failing tests with `httpx.MockTransport`: `test_references_stored_only_within_set`; `test_retries_on_429`; `test_withheld_or_missing_listed_not_fatal` (a `null` batch entry and a `references: null` entry); `test_rerun_no_duplicates`.
- [ ] Implement with `POST https://api.semanticscholar.org/graph/v1/paper/batch`, ids as `ARXIV:<id>` or `DOI:<doi>`, waiting 8, 16, 24... seconds on 429, up to 6 tries. Send paper ids only. Match references by `externalIds.ArXiv`, DOI, then normalised title.
- [ ] Tests pass. Commit.

### Task 5: Finding mentions and checking quotes

**Files:** Create `src/chimera/lineage/quotes.py`.

**Produces:** `normalise(text: str) -> str`; `quote_in(quote: str, text: str) -> bool`; `passages_mentioning(markdown: str, cited: Seed | dict, limit: int = 6) -> list[str]`.

- [ ] Failing tests:

```python
def test_quote_survives_pdf_noise():
    text = "We build on the Trans-\nformer of **Vaswani** et al., which is eﬃcient for long inputs."
    assert quote_in("We build on the Transformer of Vaswani et al., which is efficient", text)
def test_paraphrase_rejected():
    assert not quote_in("Our work extends the Transformer architecture by Vaswani and others", "We build on the Transformer of Vaswani et al.")
def test_short_quote_rejected():        # under 40 normalised characters
    assert not quote_in("the Transformer", "we use the Transformer")
def test_passages_by_number_and_by_author_year():
    # "[7]" found via the reference list entry holding the cited title; "(Vaswani et al., 2017)" found directly
```

- [ ] Implement. `normalise`: NFKC, join hyphen line breaks, drop `*_#`, collapse spaces, lowercase. Mentions come from the reference number, `Surname ... year`, or an alias; search the body, not the reference list.
- [ ] Tests pass. Commit.

### Task 6: Judging arrows, review and sampling

**Files:** Create `src/chimera/lineage/judge.py`. Modify `cli.py`.

**Produces:** `judge(db, llm, progress) -> {"edges": int, "rejected": int, "no_text": int, "no_mention": int}`; `export_review(db, path, *, seeds_only: bool, sample: int | None)`; `import_review(db, path) -> {"reviewed": int, "wrong": int}`. CLI `chimera lineage judge | review-export | review-import`. Sample results are kept in `meta` key `lineage_error_rate` as `{"checked": int, "wrong": int}`.

- [ ] Failing tests (stub LLM): `test_valid_quote_makes_model_edge`; `test_unquoted_or_bad_relation_rejected`; `test_quote_must_come_from_a_mentioning_passage`; `test_rerun_skips_judged_and_keeps_reviewed`; `test_import_review_marks_reviewed_deletes_wrong_and_records_rate`.
- [ ] Implement. For each row in `citations`: passages, then `chat_json` with schema `{relation, quote}`. Check `quote_in` against the passages. Keep rejected pairs out of later reruns with a `meta` list. Review file is JSON with a `verdict` field: `ok`, a relation name, or `wrong`.
- [ ] Tests pass. Commit.

### Task 7: Graph API

**Files:** Create `src/chimera/lineage/graph.py`. Modify `src/chimera/api.py`.

**Produces:** `GET /api/lineage` (same `guard` as other `/api` routes):

```json
{"concepts":[{"id","name","definition","family"}],
 "nodes":[{"id","title","year","concept","others":[],"from_abstract":true,"limitations":"","url":""}],
 "edges":[{"src","dst","relation","quote","review"}],
 "error_rate":{"checked":0,"wrong":0},
 "flagged":{"unmatched":[],"backwards":[]}}
```

- [ ] Failing tests: `test_lineage_api_shape`; `test_backwards_edge_flagged_not_listed` (src year greater than dst year); `test_empty_profile_returns_empty_lists`.
- [ ] Implement. `year` comes from the seed if present, else `published_at`.
- [ ] Tests pass. Commit.

### Task 8: `/lineage` page

**Files:** Create `web/app/lineage/page.tsx`, `web/components/lineage-graph.tsx`, `web/lib/lineage-layout.ts`, `web/lib/lineage-layout.test.ts`. Modify `web/components/site-header.tsx`, `web/app/chimera.css`.

**Produces:** `layout(nodes, concepts) -> Map<id, {x: number, y: number}>`: x grows with year; y is the band of the concept's family; no two nodes share a point.

- [ ] Failing test with `node --test --experimental-strip-types lib/lineage-layout.test.ts`: later year has larger x; same family shares a band; positions unique for ten nodes of one year and family.
- [ ] Implement the layout, then the page: SVG with arrows; family filter; "show mentions" toggle (off); click a concept for its definition, history oldest first, newest papers with their limitations, and "save as idea" (existing `POST /api/ideas`); click an arrow for relation, quote and review state; show the error rate, or "not yet checked". Fetch `withProfile(API_BASE_URL + "/api/lineage")` in the browser. Static export shows "available in the local app".
- [ ] `pnpm typecheck` and the node test pass. Check in the browser pane with sample data: click a concept, click an arrow, toggle mentions. Commit.

### Task 9: Run on the seeds

- [ ] `chimera --profile ai-basics init`, `add --seeds`, `process`, `lineage concepts`, `lineage cite`, `lineage judge`.
- [ ] Claude reviews every seed-to-seed edge against the text (`review-export --seeds-only`, `review-import`).
- [ ] Check 30 random `model` edges (all, if fewer). **If more than 1 in 5 is wrong, fix the judge before Task 10.**
- [ ] Open `/lineage` in the browser. Report counts, unmatched, unavailable, error rate. **User looks at the small graph before expansion.**

### Task 10: Expansion

**Files:** Create `src/chimera/lineage/expand.py`. Modify `s2.py`, `cli.py`.

**Produces:** `s2.fetch_citers(client, paper_id, *, max_pages: int = 1) -> list[dict]`; `expand.rank(seed_links: dict[str, set[str]], info: dict[str, dict]) -> list[dict]` ordered by number of seeds linked, then citation count; CLI `chimera lineage expand` writes `profiles/ai-basics/candidates.toml` (seed format, with `keep = false`) and `chimera add --candidates` adds those marked `keep = true`.

- [ ] Failing tests: `test_rank_order`; `test_rank_skips_papers_already_in_db`; `test_add_candidates_only_keep`.
- [ ] Implement; tests pass; commit.
- [ ] Run; Claude marks `keep` up to 300 total, with papers from 2025 and 2026 in every concept that has them; **user reviews the list**; then repeat Task 9's run and checks.
