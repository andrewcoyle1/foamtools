"""Parameter sweeps: one base config built with a set of changes per case (named
variants, a grid of values, or both), then a side-by-side table of the outputs.

A sweep file (YAML)::

    foamtools: 1
    sweep: tray_emissivity            # the study folder: <out>/tray_emissivity
    base: enclosure.yaml              # relative to this file
    variants:                         # named sets of changes, by dotted key
      a: {}
      b: { physics.gravity_m_per_s2: [0, 0, -9.81] }
    parameters:                       # every combination of these values
      regions.tray.emissivity: [0.1, 0.5, 0.9]

With both, every variant is built at every grid point. Layout written by
:func:`build_sweep`::

    <out>/<sweep>/study.json
    <out>/<sweep>/<sweep>_a/          variants only: one case per variant
    <out>/<sweep>/<sweep>_0/          a grid only: one case per point, numbered
    <out>/<sweep>/<sweep>_a_0/        both

Each case is a normal case (its config's ``name`` is the case name) with its own
foamtools.json. A dotted key's parent must exist in the base config (so a misspelt
region name is an error, not a new region); list items are numbered from 0
(``interfaces.0.contact.R_m2K_per_W``). STL paths in a change are relative to the base
config's folder, as in the base config itself.

A variant may start from a config of its own (``base: other.yaml`` among its changes,
relative to the sweep file, same recipe): another geometry, say, rendered from the same
choices (the SOLIDWORKS add-in's What If dimension parameters). Its changes then apply to
that config, and its STL paths are relative to that config's folder.
"""

from __future__ import annotations

import copy
import csv
import fnmatch
import itertools
import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from foamtools import __version__
from foamtools.config.load import read_yaml, resolve_config
from foamtools.provenance import config_hash
from foamtools.recipes.base import RecipeError
from foamtools.studies.mesh import STUDY_FILE, prepare_folder

# Case names follow the config's name rule (lower case, digits, _), so these do too.
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_VARIANT = re.compile(r"^[a-z0-9_]+$")
_TOP = {"foamtools", "sweep", "base", "variants", "parameters", "description"}


@dataclass(frozen=True)
class SweepCase:
    name: str
    variant: str | None
    settings: dict[str, Any]  # dotted key -> value, variant's then the grid point's
    base: Path | None = None  # the variant's own base config (None: the sweep's)


@dataclass(frozen=True)
class Sweep:
    name: str
    base: Path  # the base config file
    parameters: tuple[str, ...]  # grid keys, in file order
    cases: tuple[SweepCase, ...]

    @property
    def keys(self) -> list[str]:
        """Every dotted key any case sets, variants' first, in file order."""
        seen: dict[str, None] = {}
        for c in self.cases:
            for k in c.settings:
                if k not in self.parameters:
                    seen.setdefault(k, None)
        return [*seen, *self.parameters]


def read_sweep(path: Path) -> Sweep:
    """Parse and check a sweep file (not the configs it makes: :func:`build_sweep`)."""
    path = Path(path)
    doc = read_yaml(path)
    if not isinstance(doc, dict):
        raise RecipeError(f"{path}: the top level must be a mapping")
    unknown = sorted(set(doc) - _TOP)
    if unknown:
        raise RecipeError(f"{path}: unknown key(s) {', '.join(unknown)}; allowed: {sorted(_TOP)}")
    if doc.get("foamtools") != 1 or isinstance(doc.get("foamtools"), bool):
        raise RecipeError(f"{path}: foamtools: 1 is required (the sweep file format version)")
    name = doc.get("sweep")
    if not isinstance(name, str) or not _NAME.match(name):
        raise RecipeError(
            "sweep: the study folder's name: lower-case letters, digits and _, starting "
            "with a letter (case names start with it)"
        )
    base = doc.get("base")
    if not isinstance(base, str):
        raise RecipeError("base: the config file every case starts from, relative to the sweep")
    base_path = path.resolve().parent / base
    if not base_path.is_file():
        raise RecipeError(f"base: {base_path} not found")

    variants = doc.get("variants")
    if variants is None:
        variants = {}
    if not isinstance(variants, dict):
        raise RecipeError("variants: a mapping of variant name -> {dotted.key: value}")
    bases: dict[str, Path] = {}
    for v, changes in variants.items():
        if not isinstance(v, str) or not _VARIANT.match(v):
            raise RecipeError(f"variants.{v}: lower-case letters, digits and _ only (a, b)")
        if changes is None:
            variants[v] = changes = {}
        if not isinstance(changes, dict):
            raise RecipeError(f"variants.{v}: a mapping of dotted.key -> value ({{}} for none)")
        if "base" in changes:
            own = changes["base"]
            if not isinstance(own, str) or not own:
                raise RecipeError(
                    f"variants.{v}.base: the config this variant starts from, relative to the sweep"
                )
            own_path = path.resolve().parent / own
            if not own_path.is_file():
                raise RecipeError(f"variants.{v}.base: {own_path} not found")
            bases[v] = own_path
            variants[v] = changes = {k: x for k, x in changes.items() if k != "base"}
        for key in changes:
            _check_key(f"variants.{v}", key)

    params = doc.get("parameters")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise RecipeError("parameters: a mapping of dotted.key -> list of values")
    for key, values in params.items():
        _check_key("parameters", key)
        if not isinstance(values, list) or not values:
            raise RecipeError(f"parameters.{key}: a non-empty list of values")
        if any(k in params for k in _ancestors(key)):
            raise RecipeError(f"parameters.{key}: inside another parameter's key")
    for v, changes in variants.items():
        both = sorted(set(changes) & set(params))
        if both:
            raise RecipeError(f"variants.{v}: {', '.join(both)} is also a parameter")
    if not variants and not params:
        raise RecipeError(f"{path}: give variants, parameters or both")

    keys = list(params)
    points = list(itertools.product(*(params[k] for k in keys))) if keys else [()]
    width = len(str(len(points) - 1))
    cases = []
    for v, changes in variants.items() if variants else [(None, {})]:
        for i, point in enumerate(points):
            parts = [name] + ([v] if v is not None else []) + ([f"{i:0{width}d}"] if keys else [])
            settings = {**changes, **dict(zip(keys, point, strict=True))}
            cases.append(SweepCase("_".join(parts), v, settings, bases.get(v or "")))
    return Sweep(name, base_path, tuple(keys), tuple(cases))


def _check_key(where: str, key: Any) -> None:
    if not isinstance(key, str) or not key or any(not p for p in key.split(".")):
        raise RecipeError(f"{where}: {key!r} is not a dotted key such as regions.tray.emissivity")
    if key.split(".")[0] in ("name", "recipe", "foamtools"):
        raise RecipeError(f"{where}.{key}: a sweep can't change the case's {key.split('.')[0]}")


def _ancestors(key: str) -> list[str]:
    parts = key.split(".")
    return [".".join(parts[:i]) for i in range(1, len(parts))]


def apply(raw: dict[str, Any], key: str, value: Any, where: str) -> None:
    """Set ``raw[a][b]...[last] = value`` for ``key`` "a.b...last", in place. Every
    level but the last must exist; list levels take an index."""
    parts = key.split(".")
    node: Any = raw
    for depth, part in enumerate(parts[:-1]):
        node = _child(node, part, ".".join(parts[: depth + 1]), where, key)
    last = parts[-1]
    if isinstance(node, list):
        index = _index(node, last, key, where)
        node[index] = copy.deepcopy(value)
    elif isinstance(node, dict):
        node[last] = copy.deepcopy(value)
    else:
        raise RecipeError(f"{where}: {key}: {'.'.join(parts[:-1])} is a value, not a mapping")


def _child(node: Any, part: str, so_far: str, where: str, key: str) -> Any:
    if isinstance(node, dict):
        if part not in node:
            have = ", ".join(str(k) for k in node) or "nothing"
            raise RecipeError(f"{where}: {key}: the base config has no {so_far} (it has {have})")
        return node[part]
    if isinstance(node, list):
        return node[_index(node, part, key, where)]
    raise RecipeError(f"{where}: {key}: {so_far} is inside a value, not a mapping")


def _index(node: list, part: str, key: str, where: str) -> int:
    if not part.isdigit() or int(part) >= len(node):
        raise RecipeError(f"{where}: {key}: {part!r} is not an item number 0-{len(node) - 1}")
    return int(part)


def case_config(base_raw: dict[str, Any], case: SweepCase) -> dict[str, Any]:
    """The base config (as read, before materials are merged) with a case's changes."""
    raw = copy.deepcopy(base_raw)
    for key, value in case.settings.items():
        apply(raw, key, value, case.name)
    raw["name"] = case.name
    return raw


def build_sweep(
    sweep_path: Path,
    out: Path,
    *,
    overwrite: bool = False,
    git: dict[str, Any] | None = None,
) -> Path:
    """Build every case of a sweep and write study.json. Returns the study folder.
    Every case is validated before any is written."""
    from foamtools.recipes import get_recipe

    sweep = read_sweep(sweep_path)
    bases: dict[Path, tuple[dict[str, Any], Path]] = {}

    def base_of(path: Path) -> tuple[dict[str, Any], Path]:
        """A base config as read, and its folder (once per file)."""
        if path not in bases:
            raw = read_yaml(path)
            if not isinstance(raw, dict):
                raise RecipeError(f"{path}: the top level must be a mapping")
            bases[path] = (raw, path.resolve().parent)
        return bases[path]

    base_raw, base_dir = base_of(sweep.base)
    recipe = get_recipe(str(base_raw.get("recipe")))
    folder = Path(out) / sweep.name
    if folder.exists() and not overwrite:
        raise RecipeError(f"{folder} already exists; pass --overwrite to rebuild the sweep")
    raws = {}
    for case in sweep.cases:
        own_raw, own_dir = base_of(case.base or sweep.base)
        if own_raw.get("recipe") != base_raw.get("recipe"):
            raise RecipeError(
                f"case {case.name}: its base {case.base} is a {own_raw.get('recipe')} config, "
                f"the sweep's base a {base_raw.get('recipe')} one"
            )
        raw = resolve_config(case_config(own_raw, case), own_dir)
        try:
            recipe.validate(raw)
        except RecipeError as exc:
            raise RecipeError(f"case {case.name} ({_describe(case)}):\n{exc}") from None
        raws[case.name] = (raw, own_dir)
    base_cfg = recipe.validate(resolve_config(base_raw, base_dir))
    prepare_folder(folder, [c.name for c in sweep.cases], overwrite, "sweep")
    for case in sweep.cases:
        raw, own_dir = raws[case.name]
        recipe.generate(raw, folder / case.name, overwrite=overwrite, git=git, base_dir=own_dir)
    record = {
        "kind": "sweep",
        "sweep": sweep.name,
        "sweep_file": Path(sweep_path).as_posix(),
        "config": sweep.base.as_posix(),
        "config_hash": config_hash(base_cfg.model_dump(mode="json")),
        "recipe": {"name": recipe.name, "version": recipe.version},
        "parameters": list(sweep.parameters),
        "keys": sweep.keys,
        "cases": [
            {"name": c.name, "variant": c.variant, "settings": c.settings}
            | ({"base": c.base.as_posix()} if c.base is not None else {})
            for c in sweep.cases
        ],
        "foamtools_version": __version__,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    text = json.dumps(record, indent=2, sort_keys=True) + "\n"
    (folder / STUDY_FILE).write_text(text, encoding="utf-8", newline="\n")
    return folder


def _describe(case: SweepCase) -> str:
    bits = (
        ([f"variant {case.variant}"] if case.variant else [])
        + ([f"from {case.base.name}"] if case.base is not None else [])
        + [f"{k} = {_fmt(v)}" for k, v in case.settings.items()]
    )
    return ", ".join(bits) or "the base config"


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:g}"
    if isinstance(v, (dict, list)):
        return json.dumps(v, separators=(",", ":"))
    return str(v)


def case_names(study: dict[str, Any]) -> list[str]:
    """Every case of a study, mesh or sweep, in build order."""
    if study.get("kind") == "sweep":
        return [c["name"] for c in study["cases"]]
    return [study["cases"][str(k)] for k in study["offsets"]]


# -- results ----------------------------------------------------------------------------


@dataclass
class SweepRow:
    name: str
    variant: str | None
    settings: dict[str, Any]
    state: str  # "finished", "running" (no End), "missing", "error: ..."
    values: dict[str, float] = field(default_factory=dict)
    earlier: dict[str, float] = field(default_factory=dict)
    units: dict[str, str] = field(default_factory=dict)
    balance_rel: float = math.nan
    balance_limit: float = math.nan

    @property
    def finished(self) -> bool:
        return self.state == "finished"


def select(names: list[str], patterns: str | None) -> list[str]:
    """Output names matching any of the comma-separated globs (all if none given)."""
    if not patterns:
        return names
    globs = [p.strip() for p in patterns.split(",") if p.strip()]
    return [n for n in names if any(fnmatch.fnmatchcase(n, g) for g in globs)]


def format_sweep(
    study: dict[str, Any], rows: list[SweepRow], names: list[str], celsius: bool = False
) -> str:
    """Two tables: the cases (what each changes, state, energy balance), then each output
    across the cases; with two cases, a last column holds the second minus the first."""
    keys = study.get("keys", [])
    widths = {k: max(len(k), 8) for k in keys}
    for r in rows:
        for k in keys:
            widths[k] = max(widths[k], len(_setting(r, k)))
    cw = max([len(r.name) for r in rows] + [4])
    lines = [
        f"{'case':{cw}s}  "
        + "  ".join(f"{k:>{widths[k]}s}" for k in keys)
        + f"  {'state':>9s}  {'energy balance':>18s}"
    ]
    for r in rows:
        bal = "-"
        if r.finished:
            ok = "OK" if r.balance_rel <= r.balance_limit else "NOT CLOSED"
            bal = f"{r.balance_rel:.1e} {ok}"
        state = "error" if r.state.startswith("error") else r.state
        cells = "  ".join(f"{_setting(r, k):>{widths[k]}s}" for k in keys)
        lines.append(f"{r.name:{cw}s}  {cells}  {state:>9s}  {bal:>18s}")
    lines += [f"  {r.name}: {r.state}" for r in rows if r.state.startswith("error")]
    lines.append("")
    w = max([len(_short(r.name, study)) for r in rows] + [14])
    nw = max([len(n) for n in names] + [6])
    two = len(rows) == 2
    unit_of: dict[str, str] = {}
    for r in rows:
        unit_of.update(r.units)
    head = f"{'output':{nw}s} {'unit':5s} "
    head += " ".join(f"{_short(r.name, study):>{w}s}" for r in rows)
    lines.append(head + (f" {'difference':>{w}s}" if two else ""))
    for n in names:
        unit = unit_of.get(n, "")
        kelvin = celsius and unit == "K"
        offset = 273.15 if kelvin else 0.0
        vals = [r.values.get(n) for r in rows]
        cells = " ".join(f"{v - offset:{w}.6g}" if v is not None else f"{'-':>{w}s}" for v in vals)
        line = f"{n:{nw}s} {'degC' if kelvin else unit:5s} {cells}"
        if two:
            a, b = vals
            diff = f"{b - a:+{w}.4g}" if a is not None and b is not None else f"{'-':>{w}s}"
            line += " " + diff
        lines.append(line)
    return "\n".join(lines)


def _setting(row: SweepRow, key: str) -> str:
    return _fmt(row.settings[key]) if key in row.settings else "(base)"


def _short(case: str, study: dict[str, Any]) -> str:
    """A case's column heading: its name without the sweep's prefix."""
    prefix = study.get("sweep", "") + "_"
    return case[len(prefix) :] if case.startswith(prefix) else case


SWEEP_CSV_COLUMNS = ["case", "variant", "state", "quantity", "unit", "value", "drift",
                     "balance_rel"]  # fmt: skip


def write_sweep_csv(study: dict[str, Any], rows: list[SweepRow], names: list[str], path: Path):
    """A tidy table: one row per case per output, with a column per swept key."""
    keys = study.get("keys", [])

    def num(x: float | None) -> str:
        return "" if x is None or not math.isfinite(x) else repr(float(x))

    with Path(path).open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(SWEEP_CSV_COLUMNS[:2] + keys + SWEEP_CSV_COLUMNS[2:])
        for r in rows:
            settings = [_fmt(r.settings[k]) if k in r.settings else "" for k in keys]
            for n in names:
                if n not in r.values:
                    continue
                drift = r.values[n] - r.earlier[n] if n in r.earlier else None
                w.writerow([r.name, r.variant or "", *settings, r.state, n, r.units.get(n, ""),
                            num(r.values[n]), num(drift), num(r.balance_rel)])  # fmt: skip
