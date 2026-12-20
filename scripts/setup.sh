#!/usr/bin/env bash
# One-time setup on macOS / Linux. Requires Python 3.11+, Node 22+, pnpm, and Ollama (https://ollama.com).
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv .venv
.venv/bin/python -m pip install -U pip
.venv/bin/pip install -e ".[dev,mineru]"
ollama pull qwen3:8b
ollama pull nomic-embed-text
.venv/bin/chimera init
(cd web && pnpm install)
echo "Done. Activate with: source .venv/bin/activate   then: chimera run | chimera serve | (cd web && pnpm dev)"
