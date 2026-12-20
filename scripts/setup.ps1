# One-time setup on Windows. Requires Python 3.11+, Node 20+, pnpm, and Ollama (https://ollama.com).
$ErrorActionPreference = "Stop"
Set-Location "$PSScriptRoot\.."
python -m venv .venv
.\.venv\Scripts\python -m pip install -U pip
.\.venv\Scripts\pip install -e ".[dev,mineru]"
ollama pull qwen3:8b
ollama pull nomic-embed-text
.\.venv\Scripts\chimera init
.\.venv\Scripts\chimera doctor
Push-Location web; pnpm install; Pop-Location
Write-Host "Done. Try: scripts\run.ps1 (fetch + analyse), scripts\serve.ps1 (API), scripts\dashboard.ps1 (UI)"
