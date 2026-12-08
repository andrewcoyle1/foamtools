"""Provenance for generated cases: what produced this case, from which inputs.

Every generated case gets a ``foamtools.json``. It is deterministic (no timestamps),
so regenerating from the same config and the same commit gives an identical file.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from foamtools import OPENFOAM_TARGET, __version__

PROVENANCE_FILE = "foamtools.json"
_REPO_ROOT = Path(__file__).resolve().parents[2]


def canonical_json(data: Any) -> str:
    """JSON with sorted keys and fixed separators, so equal data gives equal text."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def without_unset(data: Any) -> Any:
    """``data`` with every None-valued key dropped, recursively. Configs are compared
    this way, so a schema gaining an optional setting (stored as null) doesn't make
    every case built before it look built from a different config."""
    if isinstance(data, dict):
        return {k: without_unset(v) for k, v in data.items() if v is not None}
    if isinstance(data, list):
        return [without_unset(v) for v in data]
    return data


def config_hash(config: dict[str, Any]) -> str:
    """SHA-256 of the canonical JSON of a fully resolved config."""
    return hashlib.sha256(canonical_json(config).encode("utf-8")).hexdigest()


def git_state(repo: Path = _REPO_ROOT) -> dict[str, Any]:
    """Current commit and whether the working tree has uncommitted changes.

    Returns ``{"commit": None, "dirty": None}`` when git or the repo isn't available,
    rather than failing: provenance should never stop a case being generated.
    """
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None}
    return {"commit": commit, "dirty": bool(status.strip())}


def build_provenance(
    *,
    recipe_name: str,
    recipe_version: str,
    solver: str,
    base_tutorial: str,
    config: dict[str, Any],
    git: dict[str, Any] | None = None,
    inputs: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Assemble the provenance record for one generated case. ``inputs`` maps each
    input file the config names (STL surfaces) to its SHA-256."""
    record = {
        "foamtools_version": __version__,
        "git": git if git is not None else git_state(),
        "openfoam_target": OPENFOAM_TARGET,
        "recipe": {
            "name": recipe_name,
            "version": recipe_version,
            "solver": solver,
            "base_tutorial": base_tutorial,
        },
        "config_hash": config_hash(config),
        "config": config,
    }
    if inputs:
        record["inputs"] = dict(sorted(inputs.items()))
    return record


def write_provenance(case_dir: Path, record: dict[str, Any]) -> Path:
    """Write ``foamtools.json`` into ``case_dir`` (LF endings, stable formatting)."""
    path = case_dir / PROVENANCE_FILE
    text = json.dumps(record, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    path.write_bytes(text.encode("utf-8"))
    return path


def read_provenance(case_dir: Path) -> dict[str, Any]:
    """Read a case's ``foamtools.json``."""
    from foamtools.recipes.base import RecipeError  # here: recipes.base imports this module

    path = Path(case_dir) / PROVENANCE_FILE
    if not path.is_file():
        raise RecipeError(f"{case_dir}: no {PROVENANCE_FILE}, so not a case foamtools built")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise RecipeError(f"{path}: not readable ({exc})") from None
    need = ("recipe", "config")
    if not isinstance(record, dict) or any(k not in record for k in need):
        raise RecipeError(f"{path}: not a foamtools provenance record")
    return record
