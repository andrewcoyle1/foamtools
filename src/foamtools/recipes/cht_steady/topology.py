"""Which regions and patches a case has, and which boundary belongs where.

Blocks mode knows every patch before meshing; stl mode doesn't (snappyHexMesh decides
which regions touch which faces), so some patches are "maybe empty" and their outputs
optional."""

from __future__ import annotations

from typing import Any

from foamtools.config.schema import FLOWS, INLETS, CaseConfig, DomainFaces, RegionFaces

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
        if b.condition.type in FLOWS:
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


def surface_goals(cfg: CaseConfig) -> list[tuple[str, str, list[str]]]:
    """(goal, solid, patches) for every surface goal (``regions.<solid>.faces.<group>.goal``,
    0.18.0), by goal name: the patches its groups may have on the solid's side after the
    split, ``<zone>_<solid>_to_<nbr>`` for each group and every other region."""
    found: dict[str, tuple[str, list[str]]] = {}
    for zone, region, group in face_zones(cfg):
        goal = cfg.regions[region].faces[group].goal  # type: ignore[index]
        if goal is not None:
            sides = found.setdefault(goal, (region, []))[1]
            sides += [f"{zone}_{region}_to_{n}" for n in cfg.regions if n != region]
    return [(g, r, sides) for g, (r, sides) in sorted(found.items())]


def face_zones(cfg: CaseConfig) -> list[tuple[str, str, str]]:
    """(zone, region, group) for every face group a solid's STL names in
    ``regions.<solid>.faces`` (stl mode; 0.16.0), in region order, then by group.

    After snappyHexMesh, topoSet puts the mesh faces on each group's triangles into a
    faceZone named ``<region>_<group>``; ``splitMeshRegions -useFaceZones`` then gives
    those faces their own interface patches, ``<zone>_<a>_to_<b>`` (both sides), beside
    the ``<a>_to_<b>`` that holds the rest. One emissivity per patch is what fvDOM's
    boundaryRadiationProperties takes (``lookup``), so a face with its own emissivity
    needs a patch of its own."""
    if cfg.blocks:
        return []
    return [
        (f"{name}_{group}", name, group)
        for name in cfg.solids()
        for group in sorted(cfg.regions[name].faces or {})
    ]


def cooled_zones(cfg: CaseConfig) -> dict[str, tuple[str, float, float]]:
    """{zone: (solid, h, T_ambient)} for every face group with a heat transfer
    coefficient (0.22.0). Its patches on the solid's side lose heat to the outside
    fluid; the other side of each is adiabatic."""
    found = {}
    for zone, region, group in face_zones(cfg):
        g = cfg.regions[region].faces[group]  # type: ignore[index]
        if g.h_W_per_m2K is not None:
            found[zone] = (region, g.h_W_per_m2K, g.T_ambient_K)
    return found


def face_sources(cfg: CaseConfig) -> list[tuple[str, str, float]]:
    """(zone, region, power_W) for every face group with a surface heat source (0.17.0).

    The power goes into the solid's cells beside the group's faces: once split, the
    group's faces are the patches ``<zone>_<region>_to_<nbr>``; topoSet in the region
    takes their owner cells into a cellZone ``<zone>_source`` (``source_set_dict``),
    and a scalarSemiImplicitSource on that zone generates the power (as volume sources
    do, on a zone instead of the whole region). Half a cell of conduction lies between
    where the power is generated and the face: the face runs about q dx / 2k off the
    exact surface source's temperature on the solid's side."""
    return [
        (zone, region, power)
        for zone, region, group in face_zones(cfg)
        if (power := cfg.regions[region].faces[group].power_W) is not None  # type: ignore[index]
    ]


def interface_pieces(cfg: CaseConfig, owner: str, nbr: str) -> list[str]:
    """The face-group patches that hold part of the interface <owner>_to_<nbr> (with
    face groups; empty without). Every zone, not only the owner's or the neighbour's:
    a group's faces lie on its solid, but castellation can hand a sliver of a solid to
    another region, and a patch that exists without a field entry stops the solver."""
    return [f"{zone}_{owner}_to_{nbr}" for zone, _, _ in face_zones(cfg)]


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


def flow_boundaries(cfg: CaseConfig) -> list[str]:
    """Boundaries air crosses: open faces and (0.23.0) inlets. Each reports the mass flow
    out (m_), the heat carried in (H_, relative to ambient with H_amb_) and what it
    conducts (Q_cond_)."""
    return [n for n, b in cfg.boundaries.items() if b.condition.type in FLOWS]


def inlet_boundaries(cfg: CaseConfig) -> list[str]:
    """Boundaries with an inlet condition (velocity or mass flow), 0.23.0."""
    return [n for n, b in cfg.boundaries.items() if b.condition.type in INLETS]


def reference_pressure(cfg: CaseConfig) -> float:
    """Ambient pressure if given, else 1 bar. Solids carry a p field they don't use."""
    ambient = getattr(cfg.physics, "ambient", None)
    return ambient.p_Pa if ambient is not None else DEFAULT_P_Pa


def orthotropic_regions(cfg: CaseConfig) -> list[str]:
    """Solid regions whose material has k along x, y, z (0.15.0)."""
    from foamtools.config.schema import SolidMaterial

    found = []
    for name, r in cfg.regions.items():
        mat = cfg.materials.get(r.material) if r.type == "solid" else None
        if isinstance(mat, SolidMaterial) and mat.orthotropic:
            found.append(name)
    return found


def two_resistor_sides(cfg: CaseConfig) -> dict[str, tuple[str, str]]:
    """{zone: (region, "top" | "bottom")} for the face groups that carry a two-resistor
    component's resistances (0.21.0)."""
    out: dict[str, tuple[str, str]] = {}
    for zone, region, group in face_zones(cfg):
        tr = cfg.regions[region].two_resistor
        if tr is not None and group in (tr.top, tr.bottom):
            out[zone] = (region, "top" if group == tr.top else "bottom")
    return out


def two_resistor_regions(cfg: CaseConfig) -> list[str]:
    return [n for n in cfg.solids() if cfg.regions[n].two_resistor is not None]
