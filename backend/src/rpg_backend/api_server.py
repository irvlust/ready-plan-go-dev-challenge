from __future__ import annotations

import os
from pathlib import Path

import uvicorn


def _parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


def _load_env_defaults(env_path: Path) -> None:
    file_values = _parse_env_file(env_path)
    for key, value in file_values.items():
        os.environ.setdefault(key, value)


def main() -> None:
    backend_root = Path(__file__).resolve().parents[2]
    _load_env_defaults(backend_root / ".env")

    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))

    uvicorn.run("rpg_backend.api_app:app", host=host, port=port)


if __name__ == "__main__":
    main()
