"""LLM analysis of one paper: summary, problem/mechanism split, topics, concepts and breakthrough scoring."""
from __future__ import annotations

import math
from typing import Any

from .config import DEFAULT_GOAL, AnalysisConfig
from .llm import LLM, LLMError, chat_json
from .parse import main_body, split_chunks
from .taxonomy import TOPIC_BY_SLUG, topic_menu

SCORE_AXES = ["novelty", "local_impact", "architecture_shift", "agentic_leverage", "cross_domain", "goal_fit", "evidence"]
IMPACT_AXES = ["local_impact", "architecture_shift", "agentic_leverage", "cross_domain", "goal_fit"]

ANALYSIS_SCHEMA = {
    "title": "PaperAnalysis",
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "key_points": {"type": "array", "items": {"type": "string"}},
        "problem": {"type": "string"},
        "problem_evidence": {"type": "string"},
        "mechanism": {"type": "string"},
        "limitations": {"type": "string"},
        "primary_topic": {"type": "string"},
        "secondary_topics": {"type": "array", "items": {"type": "string"}},
        "concepts": {"type": "array", "items": {"type": "string"}},
        "scores": {"type": "object", "properties": {a: {"type": "number"} for a in SCORE_AXES}, "required": SCORE_AXES},
        "why": {"type": "string"},
    },
    "required": ["summary", "key_points", "problem", "mechanism", "primary_topic", "concepts", "scores", "why"],
}

SKEPTIC_SCHEMA = {
    "title": "SkepticReview",
    "type": "object",
    "properties": {
        "novelty": {"type": "number"}, "impact": {"type": "number"}, "evidence": {"type": "number"},
        "objection": {"type": "string"},
    },
    "required": ["novelty", "impact", "evidence", "objection"],
}

SYSTEM = """You are a sharp, sceptical AI-research analyst helping one builder spot genuinely new, system-changing work.
The reader's goal:
{goal}
Rules:
- Use ONLY information in the supplied text. If something is not stated, do not invent it.
- Plain English, no hype. Numbers only if they appear in the text.
- `problem_evidence`: how the paper shows the problem is real and matters (a measurement, a failure analysis, a user study, a cost or
  latency number). If the paper only asserts the problem without evidence, write "Asserted, not demonstrated."
- `problem` and `mechanism` must be written in domain-neutral language (what bottleneck, what core trick) so they can be
  matched against papers from other fields. Example mechanism: "Replaces a growing cache with a fixed-size state updated by a learned decay."
- Scores are integers 0-10 and must be HARSH. Most papers are incremental: novelty 2-4. Reserve 8+ for work that would change how
  people build systems. Evidence reflects the strength of the experiments actually shown, not the claims.
  local_impact = helps run strong models on local/consumer/mobile hardware or cuts inference cost/energy.
  architecture_shift = challenges or replaces the transformer/attention/training paradigm.
  agentic_leverage = materially improves agents, tool use, memory or workflows.
  cross_domain = brings a mechanism from another field, or offers one other fields could reuse.
  goal_fit = how directly the paper advances the reader's goal above, whatever the area. A paper can score 0 on the four axes
  above and still score high here if it is exactly what the reader is looking for.
- primary_topic must be one slug from this list:
{topics}
"""

MAP_SYSTEM = ("You are condensing one part of a research paper for a downstream analyst. Write terse bullet notes: the claims, "
              "the method, the key numbers, the limitations. Use only this text. No preamble.")


def _paper_header(paper: dict[str, Any]) -> str:
    return f"TITLE: {paper['title']}\nCATEGORIES: {', '.join(paper.get('categories') or [])}\nABSTRACT: {paper.get('abstract') or ''}\n"


def build_context(llm: LLM, paper: dict[str, Any], markdown: str | None, cfg: AnalysisConfig) -> str:
    """Single pass if the paper fits; otherwise map-reduce into notes (never silent truncation)."""
    header = _paper_header(paper)
    if not markdown:
        return header
    body = main_body(markdown)
    if len(body) <= cfg.max_chars_single_pass:
        return f"{header}\nFULL TEXT (markdown):\n{body}"
    notes: list[str] = []
    for i, chunk in enumerate(split_chunks(body, cfg.chunk_chars), 1):
        note = llm.chat(MAP_SYSTEM, f"{header}\nPART {i}:\n{chunk}", max_tokens=700)
        notes.append(f"[part {i}]\n{note}")
    return f"{header}\nNOTES FROM THE FULL TEXT (condensed part by part):\n" + "\n\n".join(notes)


def _clamp(x: Any, lo: float = 0.0, hi: float = 10.0) -> float:
    try:
        return max(lo, min(hi, float(x)))
    except (TypeError, ValueError):
        return 0.0


def normalise_analysis(raw: dict[str, Any]) -> dict[str, Any]:
    scores = {a: _clamp((raw.get("scores") or {}).get(a, 0)) for a in SCORE_AXES}
    primary = raw.get("primary_topic")
    if primary not in TOPIC_BY_SLUG:
        primary = "other-ai"
    secondary = [t for t in (raw.get("secondary_topics") or []) if t in TOPIC_BY_SLUG and t != primary][:2]
    concepts: list[str] = []
    for c in raw.get("concepts") or []:
        c = " ".join(str(c).lower().split())
        if c and len(c) <= 60 and c not in concepts:
            concepts.append(c)
    return {
        "summary": str(raw.get("summary", "")).strip(),
        "key_points": [str(x).strip() for x in (raw.get("key_points") or []) if str(x).strip()][:6],
        "problem": str(raw.get("problem", "")).strip(),
        "problem_evidence": str(raw.get("problem_evidence", "")).strip(),
        "mechanism": str(raw.get("mechanism", "")).strip(),
        "limitations": str(raw.get("limitations", "")).strip(),
        "primary_topic": primary,
        "topics": [primary, *secondary],
        "concepts": concepts[:8],
        "scores": scores,
        "why": str(raw.get("why", "")).strip(),
    }


def community_signal(upvotes: int | None, stars: int | None) -> float:
    """0..1 popularity bump from HF upvotes and GitHub stars (log-scaled)."""
    u = math.log10(1 + max(0, upvotes or 0)) / 2.5   # ~250 upvotes saturates
    s = math.log10(1 + max(0, stars or 0)) / 4.0     # ~10k stars saturates
    return min(1.0, max(u, s))


def compute_score(scores: dict[str, float], cfg: AnalysisConfig, upvotes: int | None = None, stars: int | None = None) -> float:
    impact_axes = [scores.get(a, 0) for a in IMPACT_AXES]
    impact = 0.6 * max(impact_axes) + 0.4 * (sum(impact_axes) / len(impact_axes))
    base = cfg.w_novelty * scores.get("novelty", 0) + cfg.w_impact * impact + cfg.w_evidence * scores.get("evidence", 0)
    if scores.get("evidence", 0) < 3:
        base *= 0.85  # big claims without evidence
    base += 0.8 * community_signal(upvotes, stars)
    return round(min(10.0, max(0.0, base)), 1)


def analyze_paper(llm: LLM, paper: dict[str, Any], markdown: str | None, cfg: AnalysisConfig, goal: str | None = None) -> dict[str, Any]:
    context = build_context(llm, paper, markdown, cfg)
    raw = chat_json(llm, SYSTEM.format(topics=topic_menu(), goal=goal or DEFAULT_GOAL), context, ANALYSIS_SCHEMA, max_tokens=1400)
    result = normalise_analysis(raw)
    if not result["summary"]:
        raise LLMError("Empty summary from model")
    score = compute_score(result["scores"], cfg, paper.get("upvotes"), paper.get("github_stars"))
    result["critique"] = None
    if cfg.second_opinion and score >= cfg.breakthrough_threshold - 1.0:
        score, result["critique"] = skeptic_pass(llm, paper, result, score, cfg)
    result["breakthrough_score"] = score
    return result


def skeptic_pass(llm: LLM, paper: dict[str, Any], result: dict[str, Any], score: float, cfg: AnalysisConfig) -> tuple[float, str | None]:
    """A second, adversarial read for candidates. Averages novelty/impact/evidence with the first opinion."""
    system = ("You are a hostile peer reviewer. Given a paper summary and a first analyst's scores, decide whether the paper is "
              "really that new and important, or incremental, or already common knowledge. Scores are integers 0-10. Be harsh and specific.")
    user = (f"{_paper_header(paper)}\nANALYST SUMMARY: {result['summary']}\nPROBLEM: {result['problem']}\nMECHANISM: {result['mechanism']}\n"
            f"FIRST-PASS SCORES: {result['scores']}\nGive your own novelty, impact (overall importance to builders), evidence, and the single strongest objection.")
    try:
        review = chat_json(llm, system, user, SKEPTIC_SCHEMA, max_tokens=400)
    except LLMError:
        return score, None
    s = result["scores"]
    impact_axes = [s[k] for k in IMPACT_AXES]
    s["novelty"] = round((s["novelty"] + _clamp(review.get("novelty"))) / 2, 1)
    s["evidence"] = round((s["evidence"] + _clamp(review.get("evidence"))) / 2, 1)
    # blend the reviewer's overall impact into the strongest impact axis
    key = IMPACT_AXES[max(range(len(IMPACT_AXES)), key=lambda i: impact_axes[i])]
    s[key] = round((s[key] + _clamp(review.get("impact"))) / 2, 1)
    new_score = compute_score(s, cfg, paper.get("upvotes"), paper.get("github_stars"))
    return new_score, str(review.get("objection", "")).strip() or None
