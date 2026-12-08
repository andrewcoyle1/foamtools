"""Which regions and patches a case has, and which boundary belongs where.

Blocks mode knows every patch before meshing; stl mode doesn't (snappyHexMesh decides
which regions touch which faces), so some patches are "maybe empty" and their outputs
optional."""

from __future__ import annotations

from typing import Any

from foamtools.config.schema import CaseConfig, DomainFaces, RegionFaces

DEFAULT_P_Pa = 1.0e5  # pressure level when no ambient is given
FALLBACK_T_K = 300.0


def initial_temperature(cfg: CaseConfig) -> float:
    """Starting temperature for every region. Doesn't affect a converged steady result.

    The ambient temperature if there is one, else the mean of the fixed temperatures,
    else 300 K.
    """
    ambient = getattr(cfg.physics, "ambient", None)
    if ambient is not None:
        return ambient.T_K
    fixed = [
        b.condition.T_K  # type: ignore[union-attr]
        for b in cfg.boundaries.values()
        if b.condition.type == "fixed_temperature"
    ]
    return sum(fixed) / len(fixed) if fixed else FALLBACK_T_K


def sealed(cfg: CaseConfig, name: str) -> bool:
    """A fluid enclosed by STL bodies (``sealed: true``, stl mode; 0.14.0)."""
    return bool(cfg.regions[name].sealed)


def outer_fluid(cfg: CaseConfig) -> str | None:
    """stl mode: the fluid that isn't sealed (the air outside), else the first fluid."""
    fluids = cfg.fluids()
    unsealed = [f for f in fluids if not sealed(cfg, f)]
    return (unsealed or fluids or [None])[0]


def boundary_regions(cfg: CaseConfig, b: Any) -> list[str]:
    """Regions a boundary's condition applies to. Blocks mode: its region. stl mode:
    domain faces apply to every region (any of them may touch the domain; a patch with
    no faces in a region is harmless), except that an open face never applies to a
    sealed fluid; surfaces bound the outside fluid.

    A sealed fluid's piece of an open face is an adiabatic wall (with no faces). As an
    open face its fixed-value p_rgh condition might count as holding the pressure level
    even with no faces (not tested), switching off the pressure reference (pRefCell)
    that sealed air needs; as a wall it can't."""
    if isinstance(b.where, RegionFaces):
        return [b.where.region]
    if isinstance(b.where, DomainFaces):
        if b.condition.type == "open":
            return [r for r in cfg.regions if not sealed(cfg, r)]
        return list(cfg.regions)
    return [outer_fluid(cfg)]  # type: ignore[list-item]


def split_boundaries(cfg: CaseConfig) -> dict[str, list[str]]:
    """stl mode with solids: {domain boundary: [<boundary>_<region>, ...]}, the
    per-region pieces its outputs are reported in."""
    if cfg.blocks or not cfg.solids():
        return {}
    return {
        bname: [f"{bname}_{r}" for r in cfg.regions]
        for bname, b in cfg.boundaries.items()
        if isinstance(b.where, DomainFaces) and b.condition.type != "empty"
    }


def patch_outputs(cfg: CaseConfig) -> list[tuple[str, str, str, bool]]:
    """(output suffix, patch, region, optional) for every T and Q output."""
    maybe_empty = maybe_empty_patches(cfg)
    split = split_boundaries(cfg)
    found = []
    for patch, region in temperature_patches(cfg):
        if patch in split:
            for r in cfg.regions:
                found.append((f"{patch}_{r}", patch, r, True))
        else:
            found.append((patch, patch, region, patch in maybe_empty))
    return found


def boundary_region(cfg: CaseConfig, b: Any) -> str:
    """The region a boundary's patch belongs to. In stl mode domain faces and surfaces
    bound the outside fluid (the one not sealed); in a solids-only stl case the first
    region (with several solids, domain-face outputs are split per region)."""
    if isinstance(b.where, RegionFaces):
        return b.where.region
    return outer_fluid(cfg) or next(iter(cfg.regions))


def maybe_empty_patches(cfg: CaseConfig) -> set[str]:
    """stl mode: domain-face patches. snappyHexMesh removes a patch whose faces all lie
    outside the fluid (and createPatch can't put an empty one back), so these may not
    exist in the mesh."""
    if cfg.blocks:
        return set()
    found = {n for n, b in cfg.boundaries.items() if isinstance(b.where, DomainFaces)}
    return found | {f"{a}_to_{b}" for (a, _), b in neighbours(cfg).items()}


def neighbours(cfg: CaseConfig) -> dict[tuple[str, str], str]:
    """{(region, key): neighbour}. stl mode: which regions touch is only known after
    meshing, so every pair is listed; coupled-patch entries for pairs that don't
    touch are unused, and their outputs are optional."""
    if cfg.blocks:
        return cfg.block_neighbours()
    names = list(cfg.regions)
    return {(a, b): b for a in names for b in names if a != b}


def temperature_patches(cfg: CaseConfig) -> list[tuple[str, str]]:
    """(patch, region) for every non-empty external patch and every interface side."""
    found = [
        (bname, boundary_region(cfg, b))
        for bname, b in cfg.boundaries.items()
        if b.condition.type != "empty"
    ]
    for (owner, _), nbr in sorted(neighbours(cfg).items()):
        found.append((f"{owner}_to_{nbr}", owner))
    return found


def open_boundaries(cfg: CaseConfig) -> list[str]:
    """Names of the boundaries with an ``open`` condition."""
    return [n for n, b in cfg.boundaries.items() if b.condition.type == "open"]


def reference_pressure(cfg: CaseConfig) -> float:
    """Ambient pressure if given, else 1 bar. Solids carry a p field they don't use."""
    ambient = getattr(cfg.physics, "ambient", None)
    return ambient.p_Pa if ambient is not None else DEFAULT_P_Pa
