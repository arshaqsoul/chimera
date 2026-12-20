# Installation guide

Chimera runs on Windows, macOS and Linux. Nothing needs an account or an API key.

## 1. What you need

| Tool | Version | Why |
|---|---|---|
| Python | 3.11 or newer | the backend |
| Node.js and pnpm | Node 22+, pnpm 9+ | the dashboard |
| Ollama | current | runs the local language and embedding models |
| Git | any | to clone |

Hardware, honestly: the default chat model `qwen3:8b` wants roughly 6 GB of GPU memory, or 16 GB of RAM if it runs on CPU (slow but
works). On a smaller machine use `qwen3:4b`; on a bigger one `qwen3:14b`. Set `chat_model` under `[llm]` in `chimera.toml`.
MinerU (PDF conversion) needs about 2 GB of RAM at the default tier and downloads 1-3 GB of models the first time it runs.
Allow 5-10 GB of disk in total. Skip MinerU if you want something light (see "Light install" below).

## 2. Install the prerequisites

### Windows (PowerShell)
```powershell
winget install Python.Python.3.12
winget install OpenJS.NodeJS.LTS
winget install Ollama.Ollama
npm install -g pnpm
```
Open a new terminal afterwards so the commands are on your PATH.

### macOS
```bash
brew install python@3.12 node pnpm git
brew install --cask ollama      # or download it from https://ollama.com
```

### Linux
```bash
sudo apt install python3 python3-venv python3-pip git nodejs npm   # Node must be 22+; use https://github.com/nvm-sh/nvm if apt's is older
npm install -g pnpm
curl -fsSL https://ollama.com/install.sh | sh
```

## 3. Get the code and install

```bash
git clone <this repo> chimera
cd chimera
python -m venv .venv
```
Activate the virtual environment. You must do this in every new terminal before using the `chimera` command:

- Windows PowerShell: `.\.venv\Scripts\Activate.ps1` (if blocked, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once)
- macOS / Linux: `source .venv/bin/activate`

```bash
pip install -U pip
pip install -e ".[dev,mineru]"
```

**Light install:** `pip install -e ".[dev]"` and set `backend = "pymupdf"` under `[parser]` in `chimera.toml`. Conversion is faster and
lighter, but formulas and tables come out worse.

Pull the models (needs Ollama running; it starts with the desktop app, or run `ollama serve`):
```bash
ollama pull qwen3:8b
ollama pull nomic-embed-text
```

On Windows you can do steps 3 and the model pulls with `pwsh scripts\setup.ps1`; on macOS/Linux use `bash scripts/setup.sh`.

## 4. First run

```bash
chimera init       # creates profiles/default/ from the examples, embeds your interests
chimera doctor     # checks Ollama, models, MinerU, network. Fix anything it flags.
```
Now edit `profiles/default/interests.md`. This is the single most important file: bullets are what the triage looks for, and
anything under "Not interested" is pushed down. Then:

```bash
chimera run --limit 5      # a small trial: fetch, triage, analyse 5 papers, digest
chimera run                # the real thing; the first time takes a while
```

## 5. See it

Two terminals, both with the venv active for the first:

```bash
chimera serve                       # API at http://127.0.0.1:8787
cd web && pnpm install && pnpm dev  # dashboard at http://localhost:3000
```
Open http://localhost:3000. Use the header dropdown to switch profiles and **+ New profile** to add one.
If you run the dashboard on another port, add that origin to `cors_origins` under `[server]` in `chimera.toml`.

Optional: open `profiles/default/vault/` as a vault in [Obsidian](https://obsidian.md).

## 6. Keep it fresh

```bash
chimera daemon --at 06:30      # runs the daily loop once a day while it stays open
```
Windows: `scripts\daemon.ps1` can be registered in Task Scheduler "At log on". Linux/macOS: a cron entry such as
`30 6 * * * cd /path/to/chimera && .venv/bin/chimera run` does the same.

## 7. Use it from Claude

See "Claude (MCP)" in the [README](../README.md).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `chimera` is not recognised | Activate the venv (step 3), or call `.venv/bin/chimera` / `.\.venv\Scripts\chimera.exe` directly. |
| `429 Too Many Requests` from arXiv | You asked too often. Chimera now waits and retries; if it still skips a source, wait a few minutes and run again. Do not re-run in a loop. |
| `doctor` says the model is missing | `ollama pull <name>` for the name in `[llm]`; `ollama list` shows what you have. |
| Model errors or timeouts | Use a smaller model, or lower `num_ctx` in `[llm]`. |
| MinerU fails or is slow the first time | It is downloading models. If it cannot run, Chimera falls back to the light parser per paper. |
| Dashboard shows "could not reach the API" | Start `chimera serve`, and check the port matches `[server]`. |
| Old install with `data/` at the project root | `chimera profile migrate` moves it into `profiles/default/`. |
| Start over for a profile | Close everything and delete `profiles/<id>/data/chimera.sqlite`. |

## Uninstall

Delete the folder. Ollama models are removed with `ollama rm <name>`.
