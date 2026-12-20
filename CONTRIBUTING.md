# Contributing

Thanks for helping. Chimera is a small, local-first project, so changes should keep it easy to run on one machine.

1. Fork, create a branch, and set up as in [docs/INSTALL.md](docs/INSTALL.md) (`pip install -e ".[dev]"`).
2. Run the tests before and after your change: `pytest` (they use a fake model and mocked network, no Ollama needed).
3. For dashboard changes: `cd web && pnpm typecheck`, and `pnpm build:static` if you touched pages or data loading.
4. Add a test for new behaviour. Keep scores and summaries honest: nothing in the UI should present a model guess as a fact.
5. Never commit personal data: your `profiles/*` files, databases, vaults, tokens or API keys are git-ignored. Keep them that way.

Good first areas: more profile templates (`src/chimera/profiles.py`), new paper sources (`src/chimera/sources/`), vault and dashboard polish.
