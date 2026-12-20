from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pymupdf
import pytest

from chimera.config import Config
from chimera.db import DB
from chimera.llm import FakeLLM
from chimera.service import Chimera

NOW = datetime.now(timezone.utc)

PAPERS = [
    # arxiv_id, title, abstract, categories
    ("2612.00001", "Ternary Quantization for On-Device Language Models",
     "We introduce a ternary quantization scheme that lets a seven billion parameter language model run on a phone. Memory drops fourfold with small accuracy loss.",
     ["cs.LG", "cs.CL"]),
    ("2612.00002", "Selective State Space Memory for Long Agent Trajectories",
     "An agent memory built on a state space model compresses very long trajectories into a fixed size state, improving long horizon tool use agents.",
     ["cs.AI", "cs.MA"]),
    ("2612.00003", "KV Cache Eviction with Learned Importance",
     "We propose a KV cache eviction policy driven by learned token importance, halving memory for long context inference.",
     ["cs.CL", "cs.LG"]),
    ("2612.00004", "Speculative Decoding with Tree Drafts",
     "A speculative decoding method with tree structured drafts accelerates generation by three times without changing outputs.",
     ["cs.CL"]),
]
WILD = [
    ("2612.10001", "Hippocampal Replay as Sparse Associative Memory",
     "Neuroscience study showing that hippocampal replay implements sparse associative memory with energy efficient retrieval and continual learning.",
     ["q-bio.NC"]),
]


def _atom(entries: list[tuple]) -> str:
    items = []
    for i, (aid, title, abstract, cats) in enumerate(entries):
        published = (NOW - timedelta(hours=3 + i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        cat_xml = "".join(f'<category term="{c}" scheme="http://arxiv.org/schemas/atom"/>' for c in cats)
        items.append(f"""<entry><id>http://arxiv.org/abs/{aid}v1</id><published>{published}</published><updated>{published}</updated>
<title>{title}</title><summary>{abstract}</summary><author><name>Ada Lovelace</name></author><author><name>Alan Turing</name></author>
<link href="http://arxiv.org/abs/{aid}v1" rel="alternate" type="text/html"/><link title="pdf" href="http://arxiv.org/pdf/{aid}v1" rel="related" type="application/pdf"/>
<arxiv:primary_category xmlns:arxiv="http://arxiv.org/schemas/atom" term="{cats[0]}"/>{cat_xml}</entry>""")
    return f'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">{"".join(items)}</feed>'


def make_pdf(title: str, body: str, pages: int = 2) -> bytes:
    doc = pymupdf.open()
    for n in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), title if n == 0 else f"Section {n}", fontsize=18)
        y = 110
        for line in body.split(". "):
            page.insert_text((72, y), line[:90], fontsize=10)
            y += 14
    out = doc.tobytes()
    doc.close()
    return out


@pytest.fixture
def mock_http() -> httpx.Client:
    pdfs = {aid: make_pdf(title, abstract * 3) for aid, title, abstract, _ in PAPERS + WILD}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "export.arxiv.org/api/query" in url:
            q = request.url.params.get("search_query", "")
            return httpx.Response(200, text=_atom(WILD if "q-bio" in q else PAPERS))
        if "huggingface.co/api/daily_papers" in url:
            day = request.url.params.get("date")
            if day == NOW.date().isoformat():
                return httpx.Response(200, json=[{"paper": {
                    "id": "2612.00002", "title": PAPERS[1][1], "summary": PAPERS[1][2], "upvotes": 42,
                    "githubRepo": "https://github.com/example/ssm-mem", "githubStars": 310, "publishedAt": NOW.isoformat(),
                    "authors": [{"name": "Ada Lovelace"}], "organization": {"fullname": "Example Lab"}}}])
            return httpx.Response(200, json=[])
        if "arxiv.org/pdf/" in url:
            aid = url.rsplit("/pdf/", 1)[1].removesuffix(".pdf").split("v")[0]
            return httpx.Response(200, content=pdfs[aid], headers={"content-type": "application/pdf"})
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    c = Config(root=tmp_path)
    c.llm.provider = "fake"
    c.arxiv.request_delay_s = 0
    c.collide.min_sim = -1.0
    c.collide.max_sim = 1.0
    c.collide.min_score = 0.0
    c.triage.deep_per_run = 10
    c.analysis.breakthrough_threshold = 5.0
    (tmp_path / "profile").mkdir()
    (tmp_path / "profile" / "interests.md").write_text(
        "# interests\n- Running language models on a phone with quantization\n- Agent memory and tool use\n- Neuroscience memory mechanisms\n\n## Not interested\n- Video generation and robot learning\n")
    return c


@pytest.fixture
def core(cfg: Config) -> Chimera:
    return Chimera(cfg, llm=FakeLLM(cfg.llm), db=DB(cfg.db_path))


@pytest.fixture
def loaded(core: Chimera, mock_http: httpx.Client) -> Chimera:
    """A knowledge base that has been through the whole pipeline once."""
    from chimera import pipeline
    pipeline.ingest(core.db, core.cfg, mock_http, days=2, sleep=lambda s: None)
    pipeline.embed_abstracts(core.db, core.llm)
    pipeline.triage(core.db, core.llm, core.cfg)
    pipeline.process(core.db, core.llm, core.cfg, mock_http)
    return core
