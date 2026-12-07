"""Writing case files: dictionaries with foamlib, fields, and shell scripts."""

from __future__ import annotations

import stat
from pathlib import Path
from typing import Any

from foamlib import DimensionSet, FoamFieldFile, FoamFile


def dimensions_T() -> DimensionSet:
    return DimensionSet(temperature=1)


def dimensions_p() -> DimensionSet:
    return DimensionSet(mass=1, length=-1, time=-2)


def write(path: Path, content: dict[str, Any], cls: str = "dictionary") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    f = FoamFile(path)
    with f:
        for key, value in content.items():
            f[key] = value
    if cls != "dictionary":
        with f:
            f["FoamFile"] = {**f["FoamFile"], "class": cls}  # type: ignore[dict-item]


def write_field(path: Path, dims: DimensionSet, internal: float, bcs: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    f = FoamFieldFile(path)
    with f:
        f["dimensions"] = dims
        f["internalField"] = internal
        f["boundaryField"] = bcs


def write_script(path: Path, text: str) -> None:
    path.write_bytes(text.encode("utf-8"))  # LF endings, whatever the OS
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
