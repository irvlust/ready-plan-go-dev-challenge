# Backend

Python 3.12 backend for the RPG dev challenge.

## API with .env support

Create local env file from the example:

```bash
cp .env.example .env
```

Run API (loads `HOST`, `PORT`, and optional `RPG_PROJECT_ROOT` from `.env`):

```bash
UV_CACHE_DIR=../.uv-cache uv run rpg-api
```

Optional receipt OCR fallback via Ollama/Qwen (disabled by default):
- set `OCR_FALLBACK_PROVIDER=qwen_vl`
- ensure Ollama is running and `OLLAMA_MODEL` exists
- CLI/API both read these from `backend/.env`

Optional notes LLM interpreter via Ollama (disabled by default):
- set `NOTES_LLM_PROVIDER=ollama`
- set `NOTES_OLLAMA_MODEL=qwen2.5:3b-instruct`
- conservative gating via `NOTES_LLM_MIN_CONFIDENCE` (default `0.8`)
- optional toggle `NOTES_RULES_ENABLED=false` to run LLM-only note signals (default is `true`)

See top-level project README for full pipeline/frontend/test commands.
