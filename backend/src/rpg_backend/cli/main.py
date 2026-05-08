from __future__ import annotations

import argparse
from pathlib import Path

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


def main(argv: list[str] | None = None) -> int:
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
        _print_result(stages.ingest(project_root=paths.project_root, output_dir=paths.output_dir))
        _print_result(stages.normalize(output_dir=paths.output_dir))
        _print_result(stages.reconcile(output_dir=paths.output_dir))
        _print_result(stages.report(output_dir=paths.output_dir))
        return 0

    parser.error(f"Unknown command: {args.command}")
    return 2
