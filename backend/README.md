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

See top-level project README for full pipeline/frontend/test commands.
