from __future__ import annotations

import os
from pathlib import Path

import uvicorn

from rpg_backend.config.env import load_env_defaults


def main() -> None:
    backend_root = Path(__file__).resolve().parents[2]
    load_env_defaults(backend_root / ".env")

    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))

    uvicorn.run("rpg_backend.api_app:app", host=host, port=port)


if __name__ == "__main__":
    main()
