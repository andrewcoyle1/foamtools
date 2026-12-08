"""Mesh-refinement studies: one config built at several ``mesh.refinement_offset``s,
then a grid-convergence estimate (results/gci.py) from the finished cases.

Layout written by :func:`build_study`::

    <out>/<name>_mesh/study.json
    <out>/<name>_mesh/<name>_m0/       offset 0: the config as given
    <out>/<name>_mesh/<name>_m1/       offset 1: ratio times finer
    <out>/<name>_mesh/<name>_m2/       ...  (a negative offset k gives <name>_mn<|k|>)

Each case is a normal case with its own foamtools.json; the config stored there has
``mesh.refinement_offset`` and ``mesh.refinement_ratio`` set. Later steps read only
study.json and the cases, so a study can be moved, pushed to the Mac and pulled back.
"""

from __future__ import annotations

import csv
import json
import math
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from foamtools import __version__
from foamtools.config.schema import CaseConfig
from foamtools.provenance import config_hash
from foamtools.recipes.base import RecipeError
from foamtools.results.gci import GridConvergence, cell_size, grid_convergence

STUDY_FILE = "study.json"
DEFAULT_RATIO = 1.5  # Celik et al. ask for r > 1.3; 2 makes 3D cases 8x bigger per level
DEFAULT_OFFSETS = (0, 1, 2)  # the given config is the coarsest mesh


def case_name(name: str, offset: int) -> str:
    return f"{name}_m{offset}" if offset >= 0 else f"{name}_mn{-offset}"


def study_dir(out: Path, name: str) -> Path:
    return Path(out) / f"{name}_mesh"


def build_study(
    raw: dict[str, Any],
    config_path: Path,
    base_dir: Path,
    out: Path,
    *,
    ratio: float = DEFAULT_RATIO,
    offsets: tuple[int, ...] = DEFAULT_OFFSETS,
    overwrite: bool = False,
    git: dict[str, Any] | None = None,
) -> Path:
    """Build every case of the study and write study.json. Returns the study folder."""
    from foamtools.recipes import get_recipe

    if len(set(offsets)) != len(offsets) or len(offsets) < 3:
        raise RecipeError("study mesh: give at least three different offsets")
    if ratio <= 1:
        raise RecipeError("study mesh: --ratio must be above 1")
    if raw.get("mesh", {}).get("refinement_offset", 0) != 0:
        raise RecipeError(
            "study mesh: the config already sets mesh.refinement_offset; the study sets "
            "it per case, so leave it out (or 0)"
        )
    recipe = get_recipe(str(raw.get("recipe")))
    base_cfg = recipe.validate(raw)
    folder = study_dir(out, base_cfg.name)  # type: ignore[attr-defined]
    variants: dict[int, dict[str, Any]] = {}
    for k in sorted(offsets):
        variant = {**raw, "mesh": {**raw.get("mesh", {}), "refinement_offset": k,
                                   "refinement_ratio": ratio}}  # fmt: skip
        try:
            recipe.validate(variant)  # every mesh before any is written
        except RecipeError as exc:
            raise RecipeError(f"offset {k}:\n{exc}") from None
        variants[k] = variant
    cases = {str(k): case_name(base_cfg.name, k) for k in variants}  # type: ignore[attr-defined]
    prepare_folder(folder, list(cases.values()), overwrite, "study")
    for k, variant in variants.items():
        recipe.generate(
            variant, folder / cases[str(k)], overwrite=overwrite, git=git, base_dir=base_dir
        )
    record = {
        "kind": "mesh",
        "config": Path(config_path).as_posix(),
        "config_hash": config_hash(base_cfg.model_dump(mode="json")),
        "recipe": {"name": recipe.name, "version": recipe.version},
        "ratio": ratio,
        "offsets": sorted(offsets),
        "cases": cases,
        "foamtools_version": __version__,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    text = json.dumps(record, indent=2, sort_keys=True) + "\n"
    (folder / STUDY_FILE).write_text(text, encoding="utf-8", newline="\n")
    return folder


def read_study(folder: Path) -> dict[str, Any]:
    path = Path(folder) / STUDY_FILE
    if not path.is_file():
        raise RecipeError(
            f"{folder}: no {STUDY_FILE} (build it with foamtools study mesh or study sweep)"
        )
    try:
        study = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise RecipeError(f"{path}: not readable ({exc}); rebuild the study") from None
    sweep = isinstance(study, dict) and study.get("kind") == "sweep"
    need = ("cases",) if sweep else ("cases", "offsets", "ratio")
    if not isinstance(study, dict) or any(k not in study for k in need):
        raise RecipeError(f"{path}: not a foamtools study file; rebuild the study")
    if sweep and not (
        isinstance(study["cases"], list)
        and all(
            isinstance(c, dict) and isinstance(c.get("name"), str)
            and isinstance(c.get("settings"), dict)
            for c in study["cases"]
        )
    ):  # fmt: skip
        raise RecipeError(f"{path}: a sweep case without a name or settings; rebuild the study")
    return study


def prepare_folder(folder: Path, names: list[str], overwrite: bool, what: str) -> None:
    """Make way for a study's cases in ``folder``: refuse an existing one unless
    ``overwrite``; then drop its old study.json and the cases it listed that the new
    study doesn't have (they would be pushed with it), so a failed rebuild leaves no
    study.json describing other cases. Cases being rebuilt are replaced by generate."""
    folder = Path(folder)
    if not folder.exists():
        return
    if not overwrite:
        raise RecipeError(f"{folder} already exists; pass --overwrite to rebuild the {what}")
    if not folder.is_dir():
        raise RecipeError(f"{folder} is a file, not a study folder")
    try:
        from foamtools.studies.sweep import case_names

        old = case_names(read_study(folder))
    except (RecipeError, KeyError, TypeError, AttributeError):
        old = []
    for name in old:
        case = folder / name
        if name not in names and "/" not in name and (case / "foamtools.json").is_file():
            shutil.rmtree(case)
    (folder / STUDY_FILE).unlink(missing_ok=True)


# -- mesh size --------------------------------------------------------------------------


@dataclass(frozen=True)
class MeshSize:
    """A finished case's total cells N and the measure its h is built from: volume in
    3D, area (volume / thickness) in 2D, length in 1D (``dims`` 3, 2, 1)."""

    cells: int
    measure: float
    dims: int

    @property
    def h(self) -> float:
        return cell_size(self.cells, self.measure, self.dims)


def _check_mesh_log(path: Path) -> tuple[int, float]:
    """(cells, total volume) from a checkMesh log."""
    cells = volume = None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if s.startswith("cells:") and cells is None:
            cells = int(s.split()[1])
        if "Total volume = " in s:
            volume = float(s.split("Total volume = ", 1)[1].split()[0].rstrip("."))
    if cells is None or volume is None:
        raise RecipeError(f"{path}: no 'cells:' or 'Total volume' line")
    return cells, volume


def mesh_size(case: Path, cfg: CaseConfig) -> MeshSize:
    """Cells and meshed measure over all regions. Blocks mode: exact from the config
    (cells per region after refinement; box volumes). stl mode: each region's
    log.checkMesh.<region> (cells and total volume as meshed)."""
    thin = cfg.thin_axes()
    dims = 3 - sum(thin)
    if dims == 0:
        raise RecipeError(f"{case}: one cell on every axis; no mesh to refine")
    if cfg.blocks:
        cells = cfg.refined_cells()
        n = sum(math.prod(c) for c in cells.values())
        measure = 0.0
        for r in cfg.regions.values():
            lo, hi = r.box_m  # type: ignore[misc]
            ext = [hi[i] - lo[i] for i in range(3)]
            measure += math.prod(ext[i] for i in range(3) if not thin[i])
        return MeshSize(n, measure, dims)
    d = cfg.geometry.domain  # type: ignore[union-attr]
    thickness = math.prod(d.max_m[i] - d.min_m[i] for i in range(3) if thin[i])
    n, volume = 0, 0.0
    for name in cfg.regions:
        log = Path(case) / f"log.checkMesh.{name}"
        if not log.is_file():
            raise RecipeError(f"{log} not found: stl-mode cell counts come from checkMesh")
        c, v = _check_mesh_log(log)
        n, volume = n + c, volume + v
    return MeshSize(n, volume / thickness, dims)


# -- results ----------------------------------------------------------------------------


@dataclass
class StudyCase:
    offset: int
    folder: Path
    mesh: MeshSize
    values: dict[str, float]  # outputs (and measured quantities with --problem)
    earlier: dict[str, float]  # one write interval before the end, where known
    balance_rel: float
    balance_limit: float
    finished: bool | None


@dataclass
class StudyResult:
    cases: list[StudyCase]  # fine first
    estimates: dict[str, GridConvergence] = field(default_factory=dict)
    units: dict[str, str] = field(default_factory=dict)


def estimate(cases: list[StudyCase], names: list[str], formal_order: float = 2.0) -> StudyResult:
    """GCI for every named quantity, from the three finest meshes that have it. With
    more than three meshes, the finest three are used (Celik et al. use three)."""
    cases = sorted(cases, key=lambda c: c.mesh.h)
    result = StudyResult(cases)
    for name in names:
        have = [c for c in cases if name in c.values][:3]
        if len(have) < 3:
            continue
        noise = max(
            (abs(c.values[name] - c.earlier[name]) for c in have if name in c.earlier),
            default=0.0,
        )
        result.estimates[name] = grid_convergence(
            [(c.mesh.h, c.values[name]) for c in have], formal_order=formal_order, noise=noise
        )
    return result


def format_result(result: StudyResult) -> str:
    lines = ["mesh   offset  cells        h            energy balance  case"]
    for i, c in enumerate(result.cases, 1):
        ok = "OK" if c.balance_rel <= c.balance_limit else "NOT CLOSED"
        lines.append(
            f"{i:<6d} {c.offset:<7d} {c.mesh.cells:<12d} {c.mesh.h:<12.5g} "
            f"{c.balance_rel:8.1e} {ok:9s} {c.folder.name}"
        )
    lines.append("")
    head = (
        f"{'quantity':24s} {'phi1 (fine)':>16s} {'phi2':>16s} {'phi3 (coarse)':>16s} "
        f"{'p':>6s} {'phi_ext':>16s} {'GCI_fine':>10s}"
    )
    lines.append(head)
    for name, g in result.estimates.items():
        p = f"{g.p:6.3f}" if math.isfinite(g.p) else f"{'-':>6s}"
        ext = f"{g.phi_ext:16.10g}" if math.isfinite(g.phi_ext) else f"{'-':>16s}"
        gci = f"{f'{100 * g.gci_fine:.3g}%':>10s}" if math.isfinite(g.gci_fine) else f"{'-':>10s}"
        lines.append(
            f"{name:24s} {g.phi[0]:16.10g} {g.phi[1]:16.10g} {g.phi[2]:16.10g} {p} {ext} {gci}"
        )
        for flag in g.flags:
            lines.append(f"{'':24s}   ! {flag}")
    return "\n".join(lines)


CSV_COLUMNS = [
    "quantity", "unit", "mesh", "offset", "case", "cells", "h_m", "value", "drift",
    "p", "phi_ext", "e_a", "e_ext", "gci_fine", "flags",
]  # fmt: skip


def write_csv(result: StudyResult, path: Path) -> None:
    """One tidy table: a row per quantity per mesh (mesh 1 is the finest), with the
    quantity's grid-convergence columns repeated on each of its rows. Comma-separated,
    UTF-8 with a byte-order mark so Excel reads it as UTF-8."""

    def num(x: float | None) -> str:
        return "" if x is None or not math.isfinite(x) else repr(float(x))

    with Path(path).open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(CSV_COLUMNS)
        for name, g in result.estimates.items():
            for i, c in enumerate(result.cases, 1):
                if name not in c.values:
                    continue
                drift = c.values[name] - c.earlier[name] if name in c.earlier else None
                w.writerow([
                    name, result.units.get(name, ""), i, c.offset, c.folder.name,
                    c.mesh.cells, num(c.mesh.h), num(c.values[name]), num(drift),
                    num(g.p), num(g.phi_ext), num(g.e_a), num(g.e_ext), num(g.gci_fine),
                    "; ".join(g.flags),
                ])  # fmt: skip


# -- acceptance against a reference ----------------------------------------------------


@dataclass(frozen=True)
class Acceptance:
    """The five criteria of docs/plans/2026-12-07-mesh-studies-gci.md for one quantity."""

    quantity: str
    reference: float
    finished: bool  # every case finished, settled and in energy balance
    monotonic: bool  # s > 0
    order_ok: bool  # 1 <= p <= 3
    in_band: bool  # |ref - phi1| <= GCI_fine |phi1|
    extrapolation_helps: bool  # |phi_ext - ref| < |phi1 - ref|

    @property
    def passed(self) -> bool:
        return all((self.finished, self.monotonic, self.order_ok, self.in_band,
                    self.extrapolation_helps))  # fmt: skip


def accept(name: str, g: GridConvergence, reference: float, all_settled: bool) -> Acceptance:
    finite = math.isfinite(g.p) and math.isfinite(g.gci_fine)
    return Acceptance(
        quantity=name,
        reference=reference,
        finished=all_settled,
        monotonic=g.s > 0,
        order_ok=finite and 1.0 <= g.p <= 3.0,
        in_band=finite and abs(reference - g.phi[0]) <= g.gci_fine * abs(g.phi[0]),
        extrapolation_helps=finite and abs(g.phi_ext - reference) < abs(g.phi[0] - reference),
    )


def format_acceptance(a: Acceptance, g: GridConvergence) -> str:
    def mark(ok: bool) -> str:
        return "PASS" if ok else "FAIL"

    fin = math.isfinite
    band = g.gci_fine * abs(g.phi[0]) if fin(g.gci_fine) else math.nan
    rows = [
        ("1 finished, settled, energy balance", a.finished),
        (f"2 monotonic convergence (s = {g.s:+.0f})", a.monotonic),
        (f"3 observed order 1 <= p <= 3 (p = {g.p:.3f})", a.order_ok),
        (
            f"4 |ref - phi1| = {abs(a.reference - g.phi[0]):.4g} <= GCI |phi1| = {band:.4g}",
            a.in_band,
        ),
        (
            f"5 |phi_ext - ref| = {abs(g.phi_ext - a.reference):.4g} < |phi1 - ref| = "
            f"{abs(g.phi[0] - a.reference):.4g}",
            a.extrapolation_helps,
        ),
    ]
    width = max(len(text) for text, _ in rows)
    lines = [f"{a.quantity}: reference {a.reference:.10g}"]
    lines += [f"  {text:{width}s}  {mark(ok)}" for text, ok in rows]
    lines.append(f"  {'ACCEPTED' if a.passed else 'NOT ACCEPTED'}")
    return "\n".join(lines)
