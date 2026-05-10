from __future__ import annotations

import argparse
import itertools
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from rpg_backend.config.env import load_env_defaults
from rpg_backend.config.paths import ProjectPaths
from rpg_backend.pipeline import stages


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rpg",
        description="RPG backend CLI for data ingestion, normalization, reconciliation, and reporting.",
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        default=Path.cwd(),
        help="Project root path (default: current directory).",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    for cmd in ["ingest", "normalize", "reconcile", "report", "run-all"]:
        subparsers.add_parser(cmd)

    return parser


def _print_result(result: stages.StageResult) -> None:
    status = "OK" if result.ok else "FAIL"
    print(f"[{status}] {result.stage_name}: {result.message}")
    if result.artifact_path:
        print(f"  artifact: {result.artifact_path}")


def _run_with_spinner(label: str, fn: Callable[[], stages.StageResult]) -> stages.StageResult:
    if not sys.stdout.isatty():
        return fn()

    stop = threading.Event()

    def spin() -> None:
        for ch in itertools.cycle("|/-\\"):
            if stop.is_set():
                return
            print(f"\r{ch} {label}...", end="", flush=True)
            time.sleep(0.1)

    thread = threading.Thread(target=spin, daemon=True)
    thread.start()
    try:
        result = fn()
    finally:
        stop.set()
        thread.join(timeout=0.2)
        print("\r", end="", flush=True)
        print(" " * (len(label) + 6), end="", flush=True)
        print("\r", end="", flush=True)
    return result


def main(argv: list[str] | None = None) -> int:
    backend_root = Path(__file__).resolve().parents[3]
    load_env_defaults(backend_root / ".env")

    parser = build_parser()
    args = parser.parse_args(argv)

    paths = ProjectPaths.from_project_root(args.project_root)

    if args.command == "ingest":
        _print_result(stages.ingest(project_root=paths.project_root, output_dir=paths.output_dir))
        return 0

    if args.command == "normalize":
        _print_result(stages.normalize(output_dir=paths.output_dir))
        return 0

    if args.command == "reconcile":
        _print_result(stages.reconcile(output_dir=paths.output_dir))
        return 0

    if args.command == "report":
        _print_result(stages.report(output_dir=paths.output_dir))
        return 0

    if args.command == "run-all":
        _print_result(
            _run_with_spinner(
                "Running ingest",
                lambda: stages.ingest(project_root=paths.project_root, output_dir=paths.output_dir),
            )
        )
        _print_result(_run_with_spinner("Running normalize", lambda: stages.normalize(output_dir=paths.output_dir)))
        _print_result(_run_with_spinner("Running reconcile", lambda: stages.reconcile(output_dir=paths.output_dir)))
        _print_result(_run_with_spinner("Running report", lambda: stages.report(output_dir=paths.output_dir)))
        return 0

    parser.error(f"Unknown command: {args.command}")
    return 2
