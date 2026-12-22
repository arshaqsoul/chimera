"""Configuration. Everything lives in ``chimera.toml`` next to the project root.

Paths in the file are resolved relative to the file's folder, so the whole project
can be moved or synced without edits.
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any


@dataclass
class LLMConfig:
    provider: str = "ollama"  # ollama | openai (any OpenAI-compatible server, e.g. LM Studio) | fake
    host: str = "http://localhost:11434"
    chat_model: str = "qwen3:8b"
    embed_model: str = "nomic-embed-text"
    api_key: str = ""  # only for provider = "openai"
    timeout_s: float = 600.0
    num_ctx: int = 16384
    temperature: float = 0.2


DEFAULT_GOAL = """Genuinely new, system-changing AI research the reader can build on. In particular:
(a) running capable models locally on phones and PCs: quantization, KV cache, distillation, speculative decoding, efficient inference;
(b) architectures beyond the transformer, and transformer internals;
(c) agents and agentic workflows: harnesses, memory, skills, tool use, evals and reliability;
(d) PROBLEM-FINDING work: papers that diagnose a real bottleneck or failure of current AI systems with evidence AND build the fix
    (the way a latency problem in LLM decision-making led to fast "System 1" decision models);
(e) standards, practices, manifestos and strategies for using AI and agents well (the reader is a process improver);
(f) mechanisms from other fields that could be transplanted into AI systems."""

DEFAULT_KIND_WEIGHTS = {
    "problem_and_solution": 1.15,   # diagnoses a real problem with evidence and builds the fix
    "new_mechanism": 1.10,
    "problem_diagnosis": 1.05,
    "practice_or_standard": 1.05,
    "harness_or_eval": 1.05,
    "application": 0.90,
    "other": 0.80,
    "benchmark_or_dataset": 0.70,
    "survey": 0.70,
}


@dataclass
class ProfileConfig:
    slug: str = "default"
    name: str = "AI frontier"
    description: str = "Local and efficient AI, post-transformer architectures, agents, practices and evals, cross-domain ideas."
    accent: str = "orange"
    goal: str = DEFAULT_GOAL


@dataclass
class ArxivConfig:
    categories: list[str] = field(default_factory=lambda: [
        "cs.CL", "cs.LG", "cs.AI", "cs.MA", "cs.NE", "stat.ML", "cs.AR", "cs.DC",
    ])
    wildcard_categories: list[str] = field(default_factory=lambda: [
        "q-bio.NC", "q-bio.PE", "physics.bio-ph", "cond-mat.dis-nn", "nlin.AO", "cs.IT", "math.OC", "eess.SP", "cs.ET",
    ])
    wildcard_terms: list[str] = field(default_factory=lambda: [
        "memory", "attention", "sparse", "energy", "compression", "spiking", "predictive coding",
        "continual learning", "dynamical system", "error correction", "associative", "self-organizing",
    ])
    terms: list[str] = field(default_factory=list)   # optional: only core-category papers whose abstract has one of these
    use_hf: bool = True                              # Hugging Face Daily Papers (popularity + code links)
    collect: bool = True                             # False: never harvest new papers (hand-curated profiles)
    lookback_days: int = 3
    max_results_per_query: int = 200
    request_delay_s: float = 3.0  # arXiv asks for one request every 3 seconds


@dataclass
class TriageConfig:
    deep_per_run: int = 25          # papers fully parsed + analysed per run
    wildcards_per_run: int = 5      # guaranteed slots for cross-domain wildcard papers
    min_upvotes_auto_select: int = 15
    community_weight: float = 0.10  # popularity is a tie-breaker, not a driver
    avoid_weight: float = 0.6       # embedding penalty for 'not interested' topics
    rerank: bool = True             # second stage: local LLM judges relevance + novelty from the abstract
    rerank_pool: int = 100          # top papers (by embedding score) that get the LLM check
    rerank_wildcard_pool: int = 25  # extra pool for cross-domain wildcard papers
    min_relevance: float = 5.5      # papers below this (0-10) are never picked for a deep read
    kind_weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_KIND_WEIGHTS))
    boost_terms: list[str] = field(default_factory=lambda: [
        "quantization", "on-device", "edge", "mobile", "distillation", "kv cache", "speculative decoding",
        "state space", "mamba", "linear attention", "mixture of experts", "test-time", "agentic",
        "memory", "tool use", "mcp", "1-bit", "ternary", "low-bit", "sparsity", "inference efficiency",
        "harness", "evals", "evaluation harness", "guardrail", "best practices", "design patterns", "latency bottleneck",
        "system 1", "fast path", "reliability", "failure modes", "agent standards",
    ])


@dataclass
class AnalysisConfig:
    max_chars_single_pass: int = 28000
    chunk_chars: int = 14000
    breakthrough_threshold: float = 7.0
    second_opinion: bool = True
    # weights of the final score (see analyze.compute_score)
    w_novelty: float = 0.45
    w_impact: float = 0.35
    w_evidence: float = 0.20


@dataclass
class ParserConfig:
    backend: str = "mineru"        # "mineru" | "pymupdf"
    tier: str = "basic"            # mineru tiers: flash, basic, standard, advanced
    ocr_mode: str = "auto"         # auto | txt | ocr
    timeout_s: int = 600
    fallback: bool = True          # fall back to pymupdf4llm if MinerU is missing or fails
    max_pages: int = 0             # 0 = all pages
    remote: bool = False           # True sends the PDF to mineru.net: off by default (privacy)
    keep_references: bool = False    # keep the reference list in saved text (lineage profiles need it to resolve "[7]")


@dataclass
class ScoutConfig:
    program: str = "Applied Computing PhD, University of Saskatchewan"
    institution_match: str = "Saskatchewan"   # an OpenAlex author must be affiliated with this to be accepted
    years_back: int = 4
    works_per_supervisor: int = 40
    mailto: str = ""                          # optional: your email, gives you OpenAlex's faster "polite pool"
    background_file: str = "profiles/default/background.md"
    supervisors_file: str = "profiles/default/supervisors.json"   # optional override of the built-in list
    domains: list[str] = field(default_factory=lambda: ["agriculture", "health", "iot"])


@dataclass
class CollideConfig:
    ideas_per_run: int = 3
    min_score: float = 5.0           # only collide papers with at least this breakthrough score
    min_sim: float = 0.30            # mechanism(A) vs problem(B) cosine band
    max_sim: float = 0.80
    cross_section_only: bool = True  # force the two papers to come from different topic sections


@dataclass
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 8787
    cors_origins: list[str] = field(default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"])


@dataclass
class Config:
    root: Path = field(default_factory=Path.cwd)
    data_dir: str = "data"
    vault_dir: str = "vault"
    profile_file: str = "profile/interests.md"
    profile: ProfileConfig = field(default_factory=ProfileConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    arxiv: ArxivConfig = field(default_factory=ArxivConfig)
    triage: TriageConfig = field(default_factory=TriageConfig)
    analysis: AnalysisConfig = field(default_factory=AnalysisConfig)
    parser: ParserConfig = field(default_factory=ParserConfig)
    scout: ScoutConfig = field(default_factory=ScoutConfig)
    collide: CollideConfig = field(default_factory=CollideConfig)
    server: ServerConfig = field(default_factory=ServerConfig)

    @property
    def data_path(self) -> Path:
        return self._resolve(self.data_dir)

    @property
    def vault_path(self) -> Path:
        return self._resolve(self.vault_dir)

    @property
    def db_path(self) -> Path:
        return self.data_path / "chimera.sqlite"

    @property
    def markdown_path(self) -> Path:
        return self.data_path / "papers_md"

    @property
    def profile_path(self) -> Path:
        return self._resolve(self.profile_file)

    def _resolve(self, value: str) -> Path:
        p = Path(value).expanduser()
        return p if p.is_absolute() else (self.root / p).resolve()


def _merge(obj: Any, data: dict[str, Any]) -> None:
    names = {f.name for f in fields(obj)}
    for key, value in data.items():
        if key not in names:
            raise ValueError(f"Unknown config key '{key}' in section for {type(obj).__name__}")
        current = getattr(obj, key)
        if is_dataclass(current) and isinstance(value, dict):
            _merge(current, value)
        else:
            setattr(obj, key, value)


def find_config(start: Path | None = None) -> Path | None:
    env = os.environ.get("CHIMERA_CONFIG")
    if env:
        return Path(env)
    here = (start or Path.cwd()).resolve()
    for folder in [here, *here.parents]:
        candidate = folder / "chimera.toml"
        if candidate.exists():
            return candidate
    return None


ACTIVE_FILE = ".chimera-profile"


def active_profile(root: Path, explicit: str | None = None) -> str:
    """explicit argument > CHIMERA_PROFILE > <root>/.chimera-profile > 'default'."""
    for cand in (explicit, os.environ.get("CHIMERA_PROFILE")):
        if cand:
            return cand
    f = root / ACTIVE_FILE
    if f.exists():
        text = f.read_text(encoding="utf-8").strip()
        if text:
            return text
    return "default"


def load_config(path: str | Path | None = None, profile: str | None = None, root: Path | None = None) -> Config:
    cfg = Config()
    if root is not None:
        cfg.root = Path(root)
    cfg_path = Path(path) if path else find_config()
    if cfg_path and cfg_path.exists():
        cfg.root = cfg_path.resolve().parent
        with open(cfg_path, "rb") as fh:
            _merge(cfg, tomllib.load(fh))
    slug = active_profile(cfg.root, profile)
    pdir = cfg.root / "profiles" / slug
    if slug != "default":
        if not (pdir / "profile.toml").exists():
            raise ValueError(f"Unknown profile '{slug}'. Create it with `chimera profile new` or pick one from `chimera profile list`.")
        with open(pdir / "profile.toml", "rb") as fh:
            _merge(cfg, tomllib.load(fh))
        cfg.profile.slug = slug
    # Every profile, the first one included, lives in profiles/<slug>/{data,vault,interests.md}.
    cfg.data_dir = f"profiles/{slug}/data"
    cfg.vault_dir = f"profiles/{slug}/vault"
    cfg.profile_file = f"profiles/{slug}/interests.md"
    if slug == "default" and not (pdir / "data").exists():
        # Not migrated yet (older layout with data/, vault/, profile/interests.md at the root): keep working until `chimera profile migrate`.
        if (cfg.root / "data" / "chimera.sqlite").exists():
            cfg.data_dir, cfg.vault_dir, cfg.profile_file = "data", "vault", "profile/interests.md"
    # Environment overrides keep secrets and per-machine settings out of the file.
    if os.environ.get("CHIMERA_LLM_PROVIDER"):
        cfg.llm.provider = os.environ["CHIMERA_LLM_PROVIDER"]
    if os.environ.get("CHIMERA_LLM_HOST"):
        cfg.llm.host = os.environ["CHIMERA_LLM_HOST"]
    if os.environ.get("CHIMERA_CHAT_MODEL"):
        cfg.llm.chat_model = os.environ["CHIMERA_CHAT_MODEL"]
    if os.environ.get("CHIMERA_EMBED_MODEL"):
        cfg.llm.embed_model = os.environ["CHIMERA_EMBED_MODEL"]
    if os.environ.get("CHIMERA_API_KEY"):
        cfg.llm.api_key = os.environ["CHIMERA_API_KEY"]
    return cfg
