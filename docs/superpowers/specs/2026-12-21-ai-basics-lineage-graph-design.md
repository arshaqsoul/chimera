# AI basics profile and lineage graph: design

Date: 21 December 2026. Status: waiting for approval. Nothing here is built.

## Why

To understand language models from their roots: how each method started, how it evolved, which paper built on which, what the current state is, and what is still unsolved. The last part is where new ideas come from.

## Goals

1. A new profile, `ai-basics` (name "AI basics"), holding the line of work from 1986 to today, about 200 to 300 papers, each deeply analysed.
2. A graph page in the dashboard: time runs left to right, concepts are rows, papers are dots, arrows mean "builds on".
3. Click a concept: its history in order, its newest papers, and what they say is still open.
4. Click an arrow: the sentence from the later paper that justifies it.
5. From a concept, save an idea to the existing idea board.

## Not doing

- Every related paper (that is tens of thousands).
- Automatic daily collection of new papers for this profile.
- The graph on the static public site.
- Changing how other profiles work.

## Failure even if it runs

- Arrows that are only citations, or that the text does not support.
- A hairball that cannot be read.
- A concept list so fragmented that nothing connects (today 625 of 653 concepts in the agentic profile appear in one paper).

## Approaches

| Approach | For | Against |
|---|---|---|
| **Lineage graph in the app (chosen)** | Shows direction, time and evidence | Needs new code |
| Obsidian graph view only | Little code | No direction or time; hairball at this size |
| Thousands of papers, grouped automatically from citations | Broad | Nothing read deeply |

## Which papers

1. **Seed:** about 50 landmark papers in a file, `profiles/ai-basics/seeds.toml`, with identifier, short name, year and concept. Claude drafts it; you can edit it.
2. **Expand:** fetch each seed's references and citing papers from Semantic Scholar. Rank candidates by how many seeds they connect to. Claude picks from the ranked list up to the size limit, keeping recent work so every concept reaches the present.
3. **Review:** you see the list before the long analysis run.

Older papers that are not on arXiv are entered with their details by hand. Their PDFs are downloaded only from sources you approve; without a PDF they are analysed from the abstract and marked so.

## Concepts

A fixed list of about 60 in `profiles/ai-basics/concepts.toml`, each with a name, a one-line plain-English definition, and a family (architecture, attention, training, alignment, reasoning, efficiency, data, knowledge updating). Each paper gets one main concept and up to three others from this list. Anything that fits none is flagged for you to add or ignore, not invented silently.

## Arrows

Tested on 21 December on six landmark papers:

- Semantic Scholar's "influential" flag mostly picks datasets and side references, so it cannot draw the arrows.
- References for the 1986 and 1997 papers are withheld by their publishers. Links into them from later papers still work.

So:

1. **Candidates** come from citations: A cites B, both in the set.
2. **Judging:** the local model reads the passages of A that mention B and answers: does A build on, improve, replace or merely mention B? It must quote a sentence.
3. **Check in code:** the quote must appear word for word in A's text, or the arrow is dropped.
4. **Main line:** Claude reviews the arrows between seed papers against the text. Each arrow shows whether it was `reviewed` or `model only`.

"Merely mentions" arrows are stored but hidden by default.

## Parts

| Part | What it does |
|---|---|
| `chimera add` | Adds chosen papers by arXiv id or hand-entered details, queued for analysis |
| `chimera lineage expand` | Gets citation data and ranks candidates |
| `chimera lineage concepts` | Assigns concepts from the fixed list |
| `chimera lineage judge` | Builds and checks the arrows |
| Two database tables | Citation links; judged arrows with relation, quote and review state |
| `GET /api/lineage` | Nodes, arrows, concepts for the active profile |
| `/lineage` page | The graph, filters by family, concept panel, arrow panel |

The existing analysis step is reused unchanged. The graph is drawn as SVG with a fixed layout (year across, concept family down), with no new library.

**State of the art view:** for a concept, the panel lists its newest papers with their stated limitations, so every claim traces to a paper. A written summary per concept comes later, if wanted.

## Errors

- Citation service busy: wait and retry; results are saved, so a rerun continues where it stopped.
- A paper with no PDF: analysed from its abstract and marked.
- A judge answer that is malformed or unquoted: no arrow, logged.

## Testing

- Unit tests with recorded responses for adding papers, citation expansion and the quote check.
- A hand check of 30 random `model only` arrows. The result is shown on the page as the error rate. If more than 1 in 5 is wrong, the judge is fixed before the graph is relied on.
- The page is checked in the browser with the real data.

## Cost and time

- Money: none. Public data and the local model.
- Analysis: earlier papers took about 53 seconds each on average, so 250 is about 4 hours. Long papers such as GPT-3 will take longer. Judging arrows is extra and not yet measured.
- A free Semantic Scholar key would speed up collection but is not needed.

## Build order

1. Profile, concept list, seed list: you review.
2. Add and analyse the seeds; judge their arrows; show the graph page on just these.
3. Expand to full size once the small graph reads well.

## Left to the builder

Table and column names, layout spacing, colours, prompt wording.
