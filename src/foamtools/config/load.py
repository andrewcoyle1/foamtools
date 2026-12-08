"""Read a config file: YAML in, plain dict out, ready for a recipe's Config model.

Loading does three things the schema can't:
- rejects duplicate keys (PyYAML would silently keep the last one),
- merges the shared materials library with the config's own materials, keeping only
  the materials the regions use, so ``foamtools.json`` records exactly what was used,
- checks that every STL the config names exists, relative to the config file.
"""

from __future__ import annotations

import codecs
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from foamtools.recipes.base import RecipeError


class _UniqueKeyLoader(yaml.SafeLoader):
    pass


class _DuplicateKey(yaml.YAMLError):
    pass


def _construct_mapping(loader: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False):
    keys: list[Any] = []
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in keys:  # a list, not a set: a key may be unhashable (then YAML says so)
            mark = key_node.start_mark
            raise _DuplicateKey(f"duplicate key '{key}' at line {mark.line + 1}")
        keys.append(key)
    return loader.construct_mapping(node, deep=deep)


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def read_yaml(path: Path) -> Any:
    """Parse YAML, refusing duplicate keys."""
    data = Path(path).read_bytes()
    # PowerShell 5.1 writes UTF-16 (with a BOM) for `>` and UTF-8 with a BOM for
    # Set-Content -Encoding utf8: read both.
    encoding = "utf-16" if data[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE) else "utf-8-sig"
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError:
        raise RecipeError(f"{path}: not UTF-8 text; save it as UTF-8") from None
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
    regions = raw.get("regions") if isinstance(raw.get("regions"), dict) else {}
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
    regions = raw.get("regions") if isinstance(raw.get("regions"), dict) else {}
    for name, region in regions.items():
        stl = region.get("stl") if isinstance(region, dict) else None
        if isinstance(stl, str) and not (base_dir / stl).is_file():
            missing.append(f"regions.{name}.stl: {base_dir / stl} not found")
    geometry = raw.get("geometry") if isinstance(raw.get("geometry"), dict) else {}
    surfaces = geometry.get("surfaces") if isinstance(geometry.get("surfaces"), dict) else {}
    for name, surface in surfaces.items():
        stl = surface.get("stl") if isinstance(surface, dict) else None
        if isinstance(stl, str) and not (base_dir / stl).is_file():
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
    return resolve_config(raw, base_dir), base_dir


def resolve_config(raw: dict[str, Any], base_dir: Path) -> dict[str, Any]:
    """The materials merge and STL check of :func:`load_config`, for a config that was
    read (and perhaps changed, as a sweep does) already. STL paths are relative to
    ``base_dir``."""
    raw = resolve_materials(raw)
    check_stl_paths(raw, base_dir)
    return raw
