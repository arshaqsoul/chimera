"""Topic taxonomy. Single source of truth; ``chimera export-taxonomy`` writes the web copy."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Section:
    slug: str
    label: str
    accent: str


@dataclass(frozen=True)
class Topic:
    slug: str
    section: str
    label: str
    description: str


SECTIONS = [
    Section("efficient", "Efficient and local inference", "cyan"),
    Section("architectures", "Beyond-transformer architectures", "violet"),
    Section("agents", "Agents and agentic workflows", "orange"),
    Section("practices", "Practices, standards and evaluation", "red"),
    Section("retrieval", "Search and information retrieval", "blue"),
    Section("wildcards", "Cross-domain wildcards", "pink"),
    Section("other", "Other AI research", "blue"),
]

TOPICS = [
    Topic("quantization", "efficient", "Quantization and low-bit models",
          "Post-training and quantization-aware methods, 1-bit and ternary weights, mixed precision, weight/activation/KV quantization."),
    Topic("kv-cache-long-context", "efficient", "KV cache and long-context efficiency",
          "Cache compression, eviction, paging, sparse or windowed attention, and cheap long-context serving."),
    Topic("speculative-decoding", "efficient", "Speculative decoding and fast sampling",
          "Draft models, parallel or multi-token decoding, early exit, and other ways to cut per-token latency."),
    Topic("distillation-small-models", "efficient", "Distillation, pruning and small models",
          "Shrinking capable models: distillation, pruning, sparsity, merging, and strong small language models."),
    Topic("on-device-runtimes", "efficient", "On-device and edge runtimes",
          "Running models on phones, laptops and edge hardware: runtimes, memory-bandwidth tricks, offloading, flash/NPU inference."),
    Topic("efficient-training", "efficient", "Efficient training and fine-tuning",
          "LoRA and adapters, low-memory optimizers, data efficiency, and cheap post-training."),
    Topic("energy-hardware-codesign", "efficient", "Energy, cost and hardware co-design",
          "Energy per token, datacenter footprint, accelerator and algorithm co-design, carbon accounting."),
    Topic("state-space-recurrent", "architectures", "State-space and recurrent models",
          "Mamba-style SSMs, modern RNNs, linear recurrences, and hybrids with attention."),
    Topic("attention-variants", "architectures", "Attention variants and linear attention",
          "Sub-quadratic attention, new attention mechanisms, positional encodings, and transformer-internals changes."),
    Topic("mixture-of-experts", "architectures", "Mixture-of-experts and conditional compute",
          "Routing, expert specialization, dynamic depth, adaptive computation."),
    Topic("memory-architectures", "architectures", "Memory and test-time learning architectures",
          "Neural memory modules, fast weights, test-time training, continual learning, retrieval built into the architecture."),
    Topic("diffusion-nonautoregressive", "architectures", "Diffusion and non-autoregressive language models",
          "Diffusion LMs, parallel generation, masked or any-order decoding."),
    Topic("representation-tokenization", "architectures", "Tokenization and representation",
          "Byte-level and tokenizer-free models, latent reasoning, embeddings, representation geometry."),
    Topic("scaling-training-recipes", "architectures", "Scaling laws and training recipes",
          "Scaling laws, data mixtures, optimizers, pretraining recipes, new training paradigms."),
    Topic("interpretability", "architectures", "Interpretability and mechanistic analysis",
          "Circuits, sparse autoencoders, probing, and understanding what models compute."),
    Topic("agent-architectures", "agents", "Agent architectures and planning",
          "Planning, control loops, hierarchical agents, world models for agents."),
    Topic("tool-use-computer-use", "agents", "Tool use, MCP and computer use",
          "Function calling, tool protocols, GUI and computer-use agents, code execution."),
    Topic("agent-memory-skills", "agents", "Agent memory and skills",
          "Long-term memory systems, skill libraries, procedural memory, context management."),
    Topic("multi-agent", "agents", "Multi-agent systems",
          "Coordination, debate, role specialization, agent economies and protocols."),
    Topic("agent-evaluation", "agents", "Agent evaluation and reliability",
          "Benchmarks, failure analysis, safety, verification and robustness of agents."),
    Topic("self-improving-agents", "agents", "Self-improving and self-evolving agents",
          "Agents that rewrite prompts, tools or themselves; automated research and discovery loops."),
    Topic("agentic-workflows", "agents", "Agentic workflows and orchestration",
          "Pipelines, routing between models, workflow design, human-in-the-loop systems."),
    Topic("reasoning-test-time-compute", "agents", "Reasoning and test-time compute",
          "Chain-of-thought, RL for reasoning, thinking budgets, search at inference time."),
    Topic("problem-diagnosis", "practices", "Problem diagnosis and bottleneck analysis",
          "Empirical studies that expose why current AI systems are slow, costly, brittle or wrong, and the fixes that follow from them."),
    Topic("agent-standards-practices", "practices", "Standards, practices and manifestos for AI and agents",
          "Guidelines, protocols, design patterns, governance, process and engineering discipline for using AI and agentic systems well."),
    Topic("harnesses-evals", "practices", "Harnesses, evals and testing",
          "Agent harness design, evaluation methodology, test suites, LLM-as-judge, regression testing and measurement of AI behaviour."),
    Topic("human-ai-workflows", "practices", "Human-AI workflows and misuse",
          "How people use AI at work, common failure patterns, over-reliance, prompting and process improvement with AI."),
    Topic("sparse-lexical-retrieval", "retrieval", "Lexical and sparse retrieval",
          "BM25, term weighting, learned sparse retrieval (SPLADE and relatives), query and document expansion, inverted indexes."),
    Topic("dense-semantic-retrieval", "retrieval", "Dense and semantic retrieval",
          "Bi-encoders, embeddings for search, late interaction (ColBERT-style), multilingual and domain-specific retrievers."),
    Topic("hybrid-reranking", "retrieval", "Hybrid search and reranking",
          "Fusing lexical and semantic signals, rank fusion, cross-encoder and LLM rerankers, learning to rank."),
    Topic("indexing-storage", "retrieval", "Indexing, storage and data systems",
          "ANN and vector indexes, inverted-index compression, columnar storage, data warehousing, query engines and search infrastructure."),
    Topic("rag-systems", "retrieval", "Retrieval-augmented generation systems",
          "RAG pipelines, chunking, context selection, grounding and citation, retrieval for agents and memory."),
    Topic("search-evaluation-relevance", "retrieval", "Search evaluation and relevance",
          "Relevance judgments, test collections, offline and online metrics, query understanding, click models, e-commerce and enterprise search."),
    Topic("neuroscience-inspired", "wildcards", "Neuroscience-inspired computing",
          "Brain-inspired learning rules, predictive coding, hippocampal memory, spiking and sparse coding."),
    Topic("physics-dynamics", "wildcards", "Physics and dynamical systems",
          "Statistical mechanics, energy-based models, dynamical systems, thermodynamic computing."),
    Topic("biology-evolution", "wildcards", "Biology and evolution-inspired",
          "Evolutionary search, immune and swarm systems, morphogenesis, biological self-organization."),
    Topic("information-theory-compression", "wildcards", "Information theory and compression",
          "Coding theory, rate-distortion, compression as intelligence, error-correcting ideas."),
    Topic("hardware-neuromorphic-analog", "wildcards", "Hardware, neuromorphic and analog compute",
          "In-memory, analog, photonic and neuromorphic computing; novel substrates for inference."),
    Topic("math-optimization", "wildcards", "Math, optimization and algorithms",
          "Optimization theory, sketching, randomized algorithms, graph and numerical methods."),
    Topic("cross-domain-other", "wildcards", "Other cross-domain ideas",
          "Anything from outside machine learning with a plausible mechanism-level link to AI systems."),
    Topic("other-ai", "other", "Other AI research",
          "Relevant AI research that fits none of the areas above."),
]

TOPIC_BY_SLUG = {t.slug: t for t in TOPICS}
SECTION_BY_SLUG = {s.slug: s for s in SECTIONS}


def section_of(topic_slug: str | None) -> str | None:
    t = TOPIC_BY_SLUG.get(topic_slug or "")
    return t.section if t else None


def topic_menu() -> str:
    return "\n".join(f"- {t.slug}: {t.label}. {t.description}" for t in TOPICS)
