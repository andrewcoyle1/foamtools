"""Read a config file: YAML in, plain dict out, ready for a recipe's Config model.

Loading does three things the schema can't:
- rejects duplicate keys (PyYAML would silently keep the last one),
- merges the shared materials library with the config's own materials, keeping only
  the materials the regions use, so ``foamtools.json`` records exactly what was used,
- checks that every STL the config names exists, relative to the config file.
"""

from __future__ import annotations

from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from foamtools.recipes.base import RecipeError


class _UniqueKeyLoader(yaml.SafeLoader):
    pass


def _construct_mapping(loader: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False):
    keys: set[Any] = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in keys:
            mark = key_node.start_mark
            raise RecipeError(f"duplicate key '{key}' at line {mark.line + 1}")
        keys.add(key)
    return loader.construct_mapping(node, deep=deep)


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def read_yaml(path: Path) -> Any:
    """Parse YAML, refusing duplicate keys."""
    text = Path(path).read_text(encoding="utf-8")
    try:
        return yaml.load(text, Loader=_UniqueKeyLoader)  # noqa: S506 (SafeLoader subclass)
    except yaml.YAMLError as exc:
        raise RecipeError(f"{path}: not valid YAML: {exc}") from None


def material_library() -> dict[str, Any]:
    """The shared materials library shipped with foamtools."""
    text = resources.files("foamtools.data").joinpath("materials.yaml").read_text("utf-8")
    return yaml.load(text, Loader=_UniqueKeyLoader)


def resolve_materials(raw: dict[str, Any]) -> dict[str, Any]:
    """Return ``raw`` with ``materials`` = library + local, filtered to those in use.

    Names that aren't defined anywhere are left out; the schema then reports them.
    """
    local = raw.get("materials") or {}
    if not isinstance(local, dict):
        raise RecipeError("materials: must be a mapping of name -> properties")
    merged = {**material_library(), **local}
    regions = raw.get("regions") or {}
    used = {
        r.get("material")
        for r in regions.values()
        if isinstance(r, dict) and isinstance(r.get("material"), str)
    }
    return {**raw, "materials": {name: merged[name] for name in sorted(used) if name in merged}}


def check_stl_paths(raw: dict[str, Any], base_dir: Path) -> None:
    """Every ``regions.<name>.stl`` and ``geometry.surfaces.<name>.stl`` must exist
    relative to the config file."""
    missing = []
    for name, region in (raw.get("regions") or {}).items():
        stl = region.get("stl") if isinstance(region, dict) else None
        if stl is not None and not (base_dir / stl).is_file():
            missing.append(f"regions.{name}.stl: {base_dir / stl} not found")
    geometry = raw.get("geometry") if isinstance(raw.get("geometry"), dict) else {}
    for name, surface in (geometry.get("surfaces") or {}).items():
        stl = surface.get("stl") if isinstance(surface, dict) else None
        if stl is not None and not (base_dir / stl).is_file():
            missing.append(f"geometry.surfaces.{name}.stl: {base_dir / stl} not found")
    if missing:
        raise RecipeError("\n".join(missing))


def load_config(path: Path) -> tuple[dict[str, Any], Path]:
    """Read and resolve a config file. Returns (raw dict, directory of the file)."""
    path = Path(path)
    raw = read_yaml(path)
    if not isinstance(raw, dict):
        raise RecipeError(f"{path}: the top level must be a mapping")
    base_dir = path.resolve().parent
    raw = resolve_materials(raw)
    check_stl_paths(raw, base_dir)
    return raw, base_dir
