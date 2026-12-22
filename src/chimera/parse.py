"""PDF -> AI-friendly markdown with a lightweight parser (PyMuPDF), plus chunking for small local models."""
from __future__ import annotations

import logging
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx

from .sources.arxiv import USER_AGENT

_REF_HEADING = re.compile(r"^#{1,4}\s*\**\s*(references|bibliography)\b.*$", re.IGNORECASE | re.MULTILINE)
_APPENDIX_HEADING = re.compile(r"^#{1,4}\s*\**\s*(appendix|appendices|supplementary)\b.*$", re.IGNORECASE | re.MULTILINE)


def fetch_pdf(client: httpx.Client, url: str) -> bytes:
    r = client.get(url, headers={"User-Agent": USER_AGENT}, follow_redirects=True)
    r.raise_for_status()
    if not r.content.startswith(b"%PDF"):
        raise ValueError(f"{url} did not return a PDF")
    return r.content


log = logging.getLogger("chimera.parse")


def _mineru_exe() -> str | None:
    """Find `mineru-kit`: on PATH, or next to the running interpreter (venv Scripts/bin)."""
    found = shutil.which("mineru-kit")
    if found:
        return found
    for name in ("mineru-kit.exe", "mineru-kit"):
        cand = Path(sys.executable).parent / name
        if cand.exists():
            return str(cand)
    return None


def pdf_bytes_to_markdown_mineru(data: bytes, cfg) -> str:
    exe = _mineru_exe()
    if not exe:
        raise RuntimeError("MinerU is not installed (pip install -e .[mineru])")
    with tempfile.TemporaryDirectory(prefix="chimera-mineru-") as tmp:
        src, out = Path(tmp) / "paper.pdf", Path(tmp) / "paper.md"
        src.write_bytes(data)
        cmd = [exe, "parse", str(src), "-o", str(out), "--tier", cfg.tier, "--ocr-mode", cfg.ocr_mode]
        if cfg.max_pages:
            cmd += ["-p", f"1-{cfg.max_pages}"]
        if cfg.remote:
            cmd += ["--remote"]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=cfg.timeout_s, encoding="utf-8", errors="replace")
        # MinerU may write a file, or a folder named after the output; accept either.
        candidates = [out] if out.is_file() else sorted(Path(tmp).rglob("*.md"))
        if proc.returncode != 0 or not candidates:
            tail = (proc.stderr or proc.stdout or "").strip()[-400:]
            raise RuntimeError(f"mineru-kit failed (exit {proc.returncode}): {tail}")
        md = candidates[0].read_text(encoding="utf-8", errors="replace")
    if len(md.strip()) < 200:
        raise RuntimeError("MinerU produced almost no text")
    return clean_markdown(md, getattr(cfg, "keep_references", False))


def pdf_to_markdown(data: bytes, cfg=None) -> str:
    """Convert PDF bytes to markdown using the configured backend (MinerU by default, pymupdf4llm as fallback)."""
    backend = getattr(cfg, "backend", "pymupdf")
    if backend == "mineru":
        try:
            return pdf_bytes_to_markdown_mineru(data, cfg)
        except Exception as exc:
            if not getattr(cfg, "fallback", True):
                raise
            log.warning("MinerU failed (%s); falling back to pymupdf4llm", exc)
    return pdf_bytes_to_markdown(data, getattr(cfg, "keep_references", False))


def pdf_bytes_to_markdown(data: bytes, keep_references: bool = False) -> str:
    import pymupdf  # imported lazily so the rest of the package works without it
    import pymupdf4llm

    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        try:
            md = pymupdf4llm.to_markdown(doc, show_progress=False)
        except TypeError:
            md = pymupdf4llm.to_markdown(doc)
    finally:
        doc.close()
    return clean_markdown(md, keep_references)


_REF_LINE = re.compile(r"^(?:#{1,4}[ \t]*)?\**[ \t]*(?:\d+\.?[ \t]*)?(?:references|bibliography)[ \t]*\**[ \t]*$", re.IGNORECASE | re.MULTILINE)


def split_references(md: str) -> tuple[str, str]:
    """(text before the reference list, the list itself). The list is empty when no heading is found."""
    found = [m for m in _REF_LINE.finditer(md) if m.start() > len(md) * 0.3]
    return (md[: found[-1].start()], md[found[-1].end():]) if found else (md, "")


def clean_markdown(md: str, keep_references: bool = False) -> str:
    md = md.replace("\r\n", "\n")
    md = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", md)                # image placeholders
    md = re.sub(r"\n{3,}", "\n\n", md)
    md = re.sub(r"[ \t]+\n", "\n", md)
    # Drop the bibliography, it is noise for summarisation. Keep appendices out of the main pass only.
    ref = _REF_HEADING.search(md)
    if not keep_references and ref and ref.start() > len(md) * 0.3:
        md = md[: ref.start()]
    return md.strip() + "\n"


def main_body(md: str) -> str:
    """The paper without reference list and appendices (used for the first summarisation pass)."""
    md = split_references(md)[0]
    m = _APPENDIX_HEADING.search(md)
    if m and m.start() > len(md) * 0.4:
        return md[: m.start()].strip() + "\n"
    return md


def split_chunks(md: str, max_chars: int) -> list[str]:
    """Split on headings first, then on paragraphs, never mid-sentence if avoidable."""
    if len(md) <= max_chars:
        return [md]
    parts = re.split(r"(?m)^(?=#{1,3}\s)", md)
    chunks: list[str] = []
    current = ""
    for part in parts:
        if len(part) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            para_buf = ""
            for para in part.split("\n\n"):
                if len(para_buf) + len(para) + 2 > max_chars and para_buf:
                    chunks.append(para_buf)
                    para_buf = ""
                if len(para) > max_chars:  # pathological single paragraph
                    for i in range(0, len(para), max_chars):
                        chunks.append(para[i : i + max_chars])
                else:
                    para_buf += ("\n\n" if para_buf else "") + para
            if para_buf:
                chunks.append(para_buf)
            continue
        if len(current) + len(part) > max_chars and current:
            chunks.append(current)
            current = ""
        current += part
    if current:
        chunks.append(current)
    return [c for c in chunks if c.strip()]


def save_markdown(base: Path, paper_id: str, md: str) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"{paper_id}.md"
    path.write_text(md, encoding="utf-8")
    return path
