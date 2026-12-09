"""stl mode: background blockMesh from the domain box, and snappyHexMesh settings.

Each boundary that selects surfaces becomes one STL file in constant/triSurface named
after the boundary (its surfaces merged), so snappyHexMesh makes one patch per
boundary with the boundary's name, the same naming as blocks mode and domain faces.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from foamtools.config.schema import CaseConfig, DomainFaces, SurfaceFaces
from foamtools.geometry.stl import (
    interior_point,
    open_edges,
    read_stl,
    read_stl_groups,
    scaled,
    write_stl,
)
from foamtools.recipes.base import RecipeError
from foamtools.recipes.cht_steady import template
from foamtools.recipes.cht_steady.blocks import FACE_VERTICES
from foamtools.recipes.cht_steady.topology import face_sources, face_zones


def background_cells(cfg: CaseConfig) -> tuple[int, int, int]:
    """Background cells per axis: extent / cell size (refined by mesh.refinement_offset),
    except thin axes (2D cases), which stay one cell whatever the refinement."""
    d = cfg.geometry.domain  # type: ignore[union-attr]
    size = cfg.background_cell_size()
    thin = cfg.thin_axes()
    return tuple(  # type: ignore[return-value]
        1 if thin[i] else max(1, round((d.max_m[i] - d.min_m[i]) / size))  # type: ignore[operator]
        for i in range(3)
    )


def background_block_mesh(cfg: CaseConfig) -> dict[str, Any]:
    d = cfg.geometry.domain  # type: ignore[union-attr]
    (x0, y0, z0), (x1, y1, z1) = d.min_m, d.max_m
    vertices = [
        [x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
        [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1],
    ]  # fmt: skip
    boundary = []
    for bname, b in cfg.boundaries.items():
        if not isinstance(b.where, DomainFaces):
            continue
        kind = "empty" if b.condition.type == "empty" else "wall"
        faces = [list(FACE_VERTICES[f]) for f in b.where.domain]
        boundary.append((bname, {"type": kind, "faces": faces}))  # tuple: keyed entry
    return {
        "convertToMeters": 1,
        "vertices": vertices,
        "blocks": [
            "hex",
            list(range(8)),
            list(background_cells(cfg)),
            "simpleGrading",
            [1, 1, 1],
        ],  # fmt: skip
        "edges": [],
        "boundary": boundary,
        "mergePatchPairs": [],
    }


def surface_boundaries(cfg: CaseConfig) -> dict[str, tuple[str, ...]]:
    """{boundary name: surfaces it selects} for boundaries on STL surfaces."""
    return {
        bname: b.where.surface
        for bname, b in cfg.boundaries.items()
        if isinstance(b.where, SurfaceFaces)
    }


def write_surfaces(cfg: CaseConfig, case_dir: Path, source) -> dict[str, list[float]]:
    """constant/triSurface/<boundary>.stl: each surface boundary's surfaces, and
    <region>.stl: each solid region's STL, all scaled to metres. Returns a point
    inside each solid (within the domain), for snappyHexMesh's locationsInMesh: computed
    for an STL body, the configured point_inside_m for a solid without an STL."""
    geo = cfg.geometry
    out = case_dir / "constant" / "triSurface"
    out.mkdir(parents=True, exist_ok=True)
    for bname, names in surface_boundaries(cfg).items():
        tris = []
        for n in names:
            tris.extend(scaled(read_stl(source(geo.surfaces[n].stl)), geo.scale))  # type: ignore[union-attr]
        write_stl(out / f"{bname}.stl", bname, tris)
    points: dict[str, list[float]] = {}
    domain = (tuple(geo.domain.min_m), tuple(geo.domain.max_m))  # type: ignore[union-attr]
    for name in cfg.solids():
        region = cfg.regions[name]
        if region.stl is None:  # the space around a point, bounded by the other STLs
            points[name] = list(region.point_inside_m)  # type: ignore[arg-type]
            continue
        tris = scaled(read_stl(source(region.stl)), geo.scale)  # type: ignore[arg-type]
        if not tris:
            raise RecipeError(f"regions.{name}.stl: {region.stl} has no triangles")
        n_open = open_edges(tris)
        if n_open:
            raise RecipeError(
                f"regions.{name}.stl: {region.stl} isn't closed ({n_open} open edges); "
                "a solid needs a watertight surface"
            )
        # nudged off the faces of the (refined) background cells
        p = interior_point(tris, domain, cfg.background_cell_size())  # type: ignore[arg-type]
        if p is None:
            raise RecipeError(f"regions.{name}.stl: no point inside it within the domain")
        write_stl(out / f"{name}.stl", name, tris)
        points[name] = [round(c, 12) for c in p]
        _write_face_groups(cfg, name, source, out)
    return points


def _write_face_groups(cfg: CaseConfig, name: str, source, out: Path) -> None:
    """constant/triSurface/<region>_<group>.stl: the triangles of each face group the
    region names (a named solid in its ASCII STL), scaled to metres, for topoSet."""
    region = cfg.regions[name]
    if not region.faces:
        return
    groups = read_stl_groups(source(region.stl))
    known = ", ".join(sorted(groups)) or "none: a binary STL has no names"
    for zone, owner, group in face_zones(cfg):
        if owner != name:
            continue
        if not groups.get(group):
            raise RecipeError(
                f"regions.{name}.faces.{group}: {region.stl} has no solid named {group!r} "
                f"(its named solids: {known})"
            )
        write_stl(out / f"{zone}.stl", zone, scaled(groups[group], cfg.geometry.scale))  # type: ignore[union-attr]


def face_zone_dict(cfg: CaseConfig) -> dict[str, Any] | None:
    """system/topoSetDict.faceGroups: a faceZone per face group, of the mesh faces whose
    cell-to-cell line crosses the group's triangles (searchableSurfaceToFaceZone; entry
    names as v2412's searchableSurfaceToFaceZone.H and tutorial pisoFoam/RAS/cavity's
    topoSetDict). None without face groups."""
    zones = face_zones(cfg)
    if not zones:
        return None
    return {
        "actions": [
            {
                "name": zone,
                "type": "faceZoneSet",
                "action": "new",
                "source": "searchableSurfaceToFaceZone",
                "surfaceType": "triSurfaceMesh",
                "surfaceName": f"{zone}.stl",
            }
            for zone, _, _ in zones
        ]
    }


def source_set_dict(cfg: CaseConfig, region: str) -> dict[str, Any] | None:
    """system/<region>/topoSetDict (topoSet -region <region>, after splitMeshRegions):
    for each face group of the region with a surface heat source, the cellZone
    ``<zone>_source`` of the cells beside its faces: the group's patches
    (``<zone>_<region>_to_<nbr>``, one per neighbour; patchToFace ``patches``), their
    owner cells (faceToCell ``option owner``: a boundary face's only cell), then
    setToCellZone. Entry names as v2412's patchToFace.H and faceToCell.H and tutorial
    simpleCar's topoSetDict. None if the region has no surface sources."""
    zones = [z for z, r, _ in face_sources(cfg) if r == region]
    if not zones:
        return None
    others = [n for n in cfg.regions if n != region]
    actions: list[dict[str, Any]] = []
    for zone in zones:
        actions += [
            {
                "name": f"{zone}_faces",
                "type": "faceSet",
                "action": "new",
                "source": "patchToFace",
                "patches": [f"{zone}_{region}_to_{n}" for n in others],
            },
            {
                "name": f"{zone}_cells",
                "type": "cellSet",
                "action": "new",
                "source": "faceToCell",
                "set": f"{zone}_faces",
                "option": "owner",
            },
            {
                "name": f"{zone}_source",
                "type": "cellZoneSet",
                "action": "new",
                "source": "setToCellZone",
                "set": f"{zone}_cells",
            },
        ]
    return {"actions": actions}


def stl_solids(cfg: CaseConfig) -> list[str]:
    """Solid regions given as STL bodies (not as the space around a point)."""
    return [n for n in cfg.solids() if cfg.regions[n].stl is not None]


def two_d(cfg: CaseConfig) -> bool:
    return any(cfg.thin_axis(a) for a in "xyz")


def snappy_dict(
    cfg: CaseConfig, fluids: list[str], solid_points: dict[str, list[float]] | None = None
) -> dict[str, Any]:
    """snappyHexMeshDict. With solids, every region gets a ``locationsInMesh`` entry,
    so snappyHexMesh makes a cellZone per region (as tutorial snappyMultiRegionHeater)
    for splitMeshRegions to split; solid STLs are refinement surfaces with no patch."""
    geo = cfg.geometry
    solid_points = solid_points or {}
    surfaces = surface_boundaries(cfg)
    geometry = {f"{b}.stl": {"type": "triSurfaceMesh", "name": b} for b in surfaces}
    for name in stl_solids(cfg):
        geometry[f"{name}.stl"] = {"type": "triSurfaceMesh", "name": name}
    refinement = {}
    for bname, names in surfaces.items():
        levels = [geo.surfaces[n].level for n in names]  # type: ignore[union-attr]
        refinement[bname] = {
            "level": [max(lv[0] for lv in levels), max(lv[1] for lv in levels)],
            "patchInfo": {"type": "wall"},
        }
    for name in stl_solids(cfg):
        level = cfg.regions[name].mesh.level if cfg.regions[name].mesh else (0, 0)
        refinement[name] = {"level": list(level)}
    features = []
    if not two_d(cfg):  # 3D: snap to the sharp edges surfaceFeatureExtract finds
        features = [
            {"file": f"{name}.extendedFeatureEdgeMesh", "level": refinement[name]["level"][1]}
            for name in refinement
        ]
    castellated = {
        **template.SNAPPY_CASTELLATED,
        "features": features,
        "refinementSurfaces": refinement,
        "refinementRegions": {},
    }
    if cfg.mesh.max_cells is not None:  # snappy stops refining once it is reached
        castellated["maxLocalCells"] = castellated["maxGlobalCells"] = cfg.mesh.max_cells
    # One seed point per region: the fluids' from the config (0.14.0: every fluid, the
    # outside one and the sealed ones), the solids' computed.
    seeds = [[list(cfg.regions[f].point_inside_m), f] for f in fluids]  # type: ignore[arg-type]
    seeds += [[solid_points[n], n] for n in cfg.solids()]
    if len(seeds) > 1:
        castellated["locationsInMesh"] = seeds
    else:  # one region: no cellZones needed, the mesh moves into the region
        castellated["locationInMesh"] = seeds[0][0]
    snap = dict(template.SNAPPY_SNAP)
    if two_d(cfg):
        # 2D: no patch smoothing either. Smoothing moved points out of the slab beside
        # two coincident STL surfaces (touching solids), costing 1-3 % of a region's
        # volume on composite_wall_stl; 3D cases were exact with or without it.
        snap["nSmoothPatch"] = 0
        snap.update({"nFeatureSnapIter": 0, "implicitFeatureSnap": False,
                     "explicitFeatureSnap": False})  # fmt: skip
    else:
        snap.update({"nFeatureSnapIter": 10, "implicitFeatureSnap": False,
                     "explicitFeatureSnap": True,
                     "multiRegionFeatureSnap": bool(cfg.solids())})  # fmt: skip
    return {
        "castellatedMesh": True,
        "snap": True,
        "addLayers": False,
        "geometry": geometry,
        "castellatedMeshControls": castellated,
        "snapControls": snap,
        "addLayersControls": template.SNAPPY_LAYERS,
        "meshQualityControls": template.SNAPPY_QUALITY,
        "mergeTolerance": 1e-6,
    }


def feature_extract_dict(cfg: CaseConfig) -> dict[str, Any]:
    """system/surfaceFeatureExtractDict: every STL the mesh uses (3D only)."""
    names = list(surface_boundaries(cfg)) + stl_solids(cfg)
    return {f"{n}.stl": dict(template.FEATURE_EXTRACT) for n in names}
