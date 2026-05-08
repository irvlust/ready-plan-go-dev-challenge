from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ProjectPaths:
    """Filesystem paths for inputs and generated artifacts."""

    project_root: Path
    given_data_dir: Path
    shoebox_dir: Path
    output_dir: Path

    @classmethod
    def from_project_root(cls, project_root: Path) -> "ProjectPaths":
        given_data = project_root / "given_data"
        shoebox = given_data / "shoebox"
        output = project_root / "artifacts"
        return cls(
            project_root=project_root,
            given_data_dir=given_data,
            shoebox_dir=shoebox,
            output_dir=output,
        )
