"""Perforated plates on open faces and fan inlets (0.25.0): Flow Simulation's Perforated
Plate, an infinitely thin porous medium.

A perforated plate is a porous baffle one background cell inside its face (as thin as Flow
Simulation's): `createBaffles -region <fluid>` (system/<region>/createBafflesDict, as tutorial
multiphase/interFoam/RAS/damBreakPorousBaffle: a searchableSurface plate, two cyclic halves)
with p_rgh `porousBafflePressure` (D 0, I the loss coefficient, length 1). v2412's
porousBafflePressureFvPatchField.C: the jump is -(D mu + I rho |Un| / 2) Un length, face by face
(uniformJump false), so the plate drops zeta rho Un^2 / 2 for the flow through it. A plate made
of one cell layer of explicit porosity (fvOptions explicitPorositySource) was tried first
(perforated_column's first run): the cell-centred velocity in that cell swung by 8 % (the
face fluxes' interpolation across a jump in the resistance) and the drop came out 22 % low.
"""

from __future__ import annotations

from typing import Any

from foamtools.config.schema import CaseConfig, DomainFaces, RegionFaces

AXIS_OF = {"x": 0, "y": 1, "z": 2}


def plates(cfg: CaseConfig) -> list[tuple[str, str, list[float], list[float], float]]:
    """(baffle name, fluid region, plate origin, plate span, loss coefficient): one per face
    of each boundary with a perforated plate, one cell (the region's block cell in blocks
    mode, the background cell in stl mode) inside the face."""
    from foamtools.recipes.cht_steady.topology import outer_fluid

    out = []
    for bname, b in cfg.boundaries.items():
        plate = getattr(b.condition, "perforated_plate", None)
        if plate is None:
            continue
        if isinstance(b.where, RegionFaces):
            region = b.where.region
            box, cells = cfg.regions[region].box_m, cfg.refined_cells()[region]
            faces = b.where.face
        elif isinstance(b.where, DomainFaces):
            from foamtools.recipes.cht_steady.stl_mesh import background_cells

            region = outer_fluid(cfg)  # type: ignore[assignment]
            d = cfg.geometry.domain  # type: ignore[union-attr]
            box, cells = (tuple(d.min_m), tuple(d.max_m)), background_cells(cfg)
            faces = b.where.domain
        else:
            continue  # refused by problems()
        for face in faces:
            i = AXIS_OF[face[0]]
            lo, hi = box  # type: ignore[misc]
            t = (hi[i] - lo[i]) / cells[i]  # type: ignore[index]
            origin = list(lo)
            span = [hi[k] - lo[k] for k in range(3)]
            origin[i] = lo[i] + t if face[1] == "-" else hi[i] - t
            span[i] = 0.0
            tag = f"{face[0]}_{'minus' if face[1] == '-' else 'plus'}"
            out.append((f"{bname}_plate_{tag}", region, origin, span, plate.zeta()))
    return out


def baffles_dict(cfg: CaseConfig, region: str) -> dict[str, Any] | None:
    """system/<region>/createBafflesDict for the region's perforated plates, else None."""
    mine = [p for p in plates(cfg) if p[1] == region]
    if not mine:
        return None
    baffles: dict[str, Any] = {}
    for name, _, origin, span, zeta in mine:
        jump = {
            "type": "porousBafflePressure",
            "patchType": "cyclic",
            "D": 0,
            "I": zeta,
            "length": 1.0,
            "uniformJump": False,
            "jump": ("uniform", 0.0),
            "value": ("uniform", 0.0),
        }
        baffles[name] = {
            "type": "searchableSurface",
            "surface": "plate",
            "origin": origin,
            "span": span,
            "patches": {
                "master": {
                    "name": f"{name}_half0",
                    "type": "cyclic",
                    "neighbourPatch": f"{name}_half1",
                    "patchFields": {"p_rgh": jump},
                },
                "slave": {
                    "name": f"{name}_half1",
                    "type": "cyclic",
                    "neighbourPatch": f"{name}_half0",
                    "patchFields": {"p_rgh": jump},
                },
            },
        }
    return {"internalFacesOnly": True, "baffles": baffles}


def problems(cfg: CaseConfig) -> list[str]:
    out = []
    for bname, b in cfg.boundaries.items():
        if getattr(b.condition, "perforated_plate", None) is not None and not isinstance(
            b.where, (RegionFaces, DomainFaces)
        ):
            out.append(f"boundaries.{bname}: a perforated plate goes on region or domain faces")
    return out
