"""Radiation in fluid regions (``physics.radiation.model: fvDOM``; 0.12.0).

Surface-to-surface radiation through transparent air, solved with fvDOM in each fluid
region. No v2512 tutorial couples fvDOM across regions, so the pieces come from two:

- fvDOM itself (radiationProperties coefficients, the ``Ii`` solver, ``div(Ji,Ii_h)``,
  ``ILambda.*`` relaxation, ``IDefault`` with ``greyDiffusiveRadiation`` on every
  patch, ``lookup`` emissivities in boundaryRadiationProperties):
  buoyantSimpleFoam/hotRadiationRoomFvDOM.
- The coupling: chtMultiRegionSimpleFoam/multiRegionHeaterRadiation. The fluid side
  of each coupled wall carries the radiative flux (``qr qr``), the solid side reads it
  from the fluid (``qrNbr qr``), and air has no absorption or emission
  (``absorptionEmissionModel none``).

Deviations, with reasons (also in README.md):
- hotRadiationRoomFvDOM's medium absorbs (0.5 1/m); air here is transparent (none),
  as multiRegionHeaterRadiation's air.
- Interface emissivities are ``lookup`` entries in the fluid's
  boundaryRadiationProperties (one per patch, from the solid's ``emissivity``) instead
  of multiRegionHeaterRadiation's ``opaqueDiffusive``/``solidAbsorption``, which reads
  them from a radiation model in each solid; one place for each value, and no radiation
  files in solids.
- Open boundaries are black (emissivity 1) at the face temperature: still ambient air
  where air enters, the leaving air's temperature where it leaves.
- The rays start at the black-body intensity of the initial temperature,
  sigma T0^4 / pi (``IDefault``), not the tutorial's 0 (0.13.1): see
  :func:`initial_intensity`.
"""

from __future__ import annotations

import math
from typing import Any

from foamtools.recipes.cht_steady.schema import ChtSteadyConfig
from foamtools.recipes.cht_steady.topology import boundary_regions, face_zones, neighbours

# hotRadiationRoomFvDOM constant/radiationProperties (fvDOMCoeffs, solverFreq)
DEFAULT_N_PHI = 3
DEFAULT_N_THETA = 5
DEFAULT_SOLVER_FREQ = 10
FVDOM_TOLERANCE = 1e-3
FVDOM_MAX_ITER = 10
QR_RELAXATION = 0.002  # adiabatic walls' qrRelaxation: see adiabatic_wall_T
SIGMA = 5.670374419e-8  # W/(m2 K4), CODATA 2018 (OpenFOAM's physicoChemical::sigma)


def radiating(cfg: ChtSteadyConfig) -> bool:
    rad = cfg.physics.radiation
    return bool(cfg.fluids()) and rad is not None and rad.model != "off"


def problems(cfg: ChtSteadyConfig) -> list[str]:
    """What cht-steady can't build about this case's radiation (empty if fine)."""
    if not radiating(cfg):
        return []
    rad = cfg.physics.radiation
    assert rad is not None
    found = []
    if rad.model != "fvDOM":
        found.append(
            f"physics.radiation.model: {rad.model} isn't supported yet (fvDOM is); a view-"
            "factor matrix grows with the square of the surface faces"
        )
    ambient = cfg.physics.ambient
    if rad.environment_T_K is not None and ambient is not None:
        if abs(rad.environment_T_K - ambient.T_K) > 1e-9:
            found.append(
                "physics.radiation.environment_T_K: open boundaries radiate at their face "
                "temperature (ambient where air enters); a different environment "
                "temperature isn't supported yet"
            )
    for name in sorted(_solids_facing_fluid(cfg)):
        if cfg.regions[name].emissivity is None:
            found.append(
                f"regions.{name}.emissivity: required with radiation (the solid may face the air)"
            )
    for bname, b in cfg.boundaries.items():
        kind = b.condition.type
        fluid_side = [r for r in boundary_regions(cfg, b) if cfg.regions[r].type == "fluid"]
        if not fluid_side or kind in ("empty", "open"):
            continue
        if kind == "convective":  # 0.22.0: stl domain faces
            found.append(
                f"boundaries.{bname}.condition: a convective domain face isn't supported with "
                "radiation in the air yet; use a wall (adiabatic or at a temperature)"
            )
            continue
        if kind != "wall":
            if cfg.blocks:  # stl domain faces also apply to solids: only blocks is sure
                found.append(
                    f"boundaries.{bname}.condition: a fluid's boundaries need `wall` (with "
                    "emissivity) or `open` with radiation"
                )
        elif b.condition.emissivity is None:  # type: ignore[union-attr]
            found.append(f"boundaries.{bname}.condition.emissivity: required with radiation")
    return found


def _solids_facing_fluid(cfg: ChtSteadyConfig) -> set[str]:
    """Solids that may touch a fluid: their neighbours in blocks mode; in stl mode
    every solid (which regions touch is known only after meshing)."""
    if not cfg.blocks:
        return set(cfg.solids())
    fluids = set(cfg.fluids())
    return {
        nbr
        for (owner, _), nbr in neighbours(cfg).items()
        if owner in fluids and cfg.regions[nbr].type == "solid"
    }


def radiation_properties(cfg: ChtSteadyConfig) -> dict[str, Any]:
    """constant/<fluid>/radiationProperties."""
    rad = cfg.physics.radiation
    assert rad is not None
    return {
        "radiation": True,
        "radiationModel": "fvDOM",
        "fvDOMCoeffs": {
            "nPhi": rad.n_phi or DEFAULT_N_PHI,
            "nTheta": rad.n_theta or DEFAULT_N_THETA,
            "tolerance": FVDOM_TOLERANCE,
            "maxIter": FVDOM_MAX_ITER,
        },
        "solverFreq": rad.solver_freq or DEFAULT_SOLVER_FREQ,
        "absorptionEmissionModel": "none",
        "scatterModel": "none",
        "sootModel": "none",
    }


def emissivities(cfg: ChtSteadyConfig, fluid: str) -> dict[str, float]:
    """Emissivity of every patch the fluid region may have (empty ones excluded)."""
    found: dict[str, float] = {}
    for bname, b in cfg.boundaries.items():
        kind = b.condition.type
        if kind == "empty":
            continue
        if kind == "open":
            found[bname] = 1.0  # black: the surroundings
        else:
            eps = getattr(b.condition, "emissivity", None)
            # a patch the fluid doesn't have, or a solid's piece of a domain face: any
            # value; 1 keeps the dictionary complete
            found[bname] = eps if eps is not None and fluid in boundary_regions(cfg, b) else 1.0
    zones = face_zones(cfg)
    for (owner, _), nbr in sorted(neighbours(cfg).items()):
        if owner == fluid:
            eps = cfg.regions[nbr].emissivity
            found[f"{fluid}_to_{nbr}"] = eps if eps is not None else 1.0
            # 0.16.0: a face group's own patch, at the group's emissivity if it has one
            for zone, solid, group in zones:
                own = cfg.regions[solid].faces[group].emissivity  # type: ignore[index]
                e = own if solid == nbr and own is not None else eps
                found[f"{zone}_{fluid}_to_{nbr}"] = e if e is not None else 1.0
    if not cfg.blocks:  # stray patches named after STL solids (fields.py, 0.10.1)
        for name in cfg.solids():
            if cfg.regions[name].stl is not None and name not in found:
                eps = cfg.regions[name].emissivity
                found[name] = eps if eps is not None else 1.0
    return found


def boundary_radiation_properties(cfg: ChtSteadyConfig, fluid: str) -> dict[str, Any]:
    """constant/<fluid>/boundaryRadiationProperties: grey, opaque, diffuse surfaces
    (``lookup``, as hotRadiationRoomFvDOM) with absorptivity = emissivity."""
    return {
        patch: {
            "type": "lookup",
            "emissivity": eps,
            "absorptivity": eps,
            "transmissivity": 0.0,
        }
        for patch, eps in emissivities(cfg, fluid).items()
    }


def initial_intensity(T0: float) -> float:
    """IDefault's value (0.13.1): the black-body intensity sigma T0^4 / pi at the initial
    temperature, which every region, wall and open face starts at, so the rays start in
    equilibrium with the initial fields (qr = 0 everywhere at the first iteration).

    Each ray starts as a copy of IDefault, internal field and patch values (v2412
    radiativeIntensityRay.C). The tutorials' 0 starts the enclosure dark: one fvDOM call
    (maxIter 10 sweeps) doesn't build up what low-emissivity walls reflect, so for ~40
    iterations every wall emits more than it receives (an enclosure's adiabatic mounting
    wall: 151 W net emission at iteration 1, about 1 W by iteration 41). 0.13.0's
    adiabatic walls must conduct their qr, and drew that 151 W out of still air: negative
    T at iteration 5.
    """
    return SIGMA * T0**4 / math.pi


def intensity_bcs(cfg: ChtSteadyConfig, fluid: str, I0: float) -> dict[str, Any]:
    """0/<fluid>/IDefault boundary conditions (hotRadiationRoomFvDOM 0.orig/IDefault),
    with value ``I0`` (:func:`initial_intensity`) instead of 0."""
    bcs: dict[str, Any] = {
        patch: {"type": "greyDiffusiveRadiation", "value": I0} for patch in emissivities(cfg, fluid)
    }
    for bname, b in cfg.boundaries.items():
        if b.condition.type == "empty":
            bcs[bname] = {"type": "empty"}
    return bcs


def adiabatic_wall_T(T0: float) -> dict[str, Any]:
    """T on an adiabatic wall of a radiating fluid (0.13.0): the wall conducts back into
    the air the radiation it absorbs, kappa dT/dn = q + qr with q = 0, so its net heat
    (wallHeatFlux: conduction - qr) is zero. zeroGradient instead lets the wall absorb
    qr and keep it: an enclosure's adiabatic mounting wall swallowed 0.18 W of 25 W.

    Entries as tutorial chtMultiRegionSimpleFoam/cpuCabinet's adiabatic fluid walls
    (externalWallHeatFluxTemperature, mode flux, q 0, kappaMethod fluidThermo), plus
    ``qr``, which no v2412 tutorial sets on it: v2412 source (externalWallHeatFlux-
    TemperatureFvPatchScalarField, read 7 Dec 2026, same in v2512), flux mode
    refGrad = (q + qr)/kappa, qr the named field's patch values (positive into the wall).

    ``qrRelaxation`` (0.13.2): the qr the wall uses moves a fraction QR_RELAXATION of the
    way to fvDOM's qr each time the condition updates (v2412 source: qr =
    lerp(qrPrevious, qr, qrRelaxation), from qrPrevious = 0). Undamped, the lagged qr
    (fvDOM solves every solverFreq iterations) is a fixed flux the air beside a coarse
    cell can't carry: it over- or under-heats, the wall's emission overshoots the other
    way at the next ray solve, and the swing grows (an enclosure floor in 12 mm cells:
    x -2.2 per ray solve, negative T at iteration 51; reradiating_walls_coarse crashed at
    iteration 11). Converged, the damped qr equals fvDOM's, so the answer is unchanged.
    """
    return {
        "type": "externalWallHeatFluxTemperature",
        "mode": "flux",
        "q": ("uniform", 0.0),
        "kappaMethod": "fluidThermo",
        "qr": "qr",
        "qrRelaxation": QR_RELAXATION,
        "value": T0,
    }


def fv_solution_entries(residual: float) -> tuple[dict[str, Any], dict[str, Any]]:
    """(solvers, equation relaxation) entries fvDOM adds to the fluid's fvSolution,
    from hotRadiationRoomFvDOM system/fvSolution, except the tolerance (0.13.0):
    ``run.convergence.residual`` x 1e-2 as the fluid's other solvers (0.8.0), not the
    tutorial's 1e-4. At 1e-4 each ray froze once its normalised residual dipped below it
    ("No Iterations 0" at 9.4e-5), unconverged: the radiation leaving the walls of
    reradiating_walls then summed to 2.6e-3 of the heat, not zero. maxIter 5 still
    bounds each solve; the next solve (solverFreq) carries on from there."""
    solver = {
        "solver": "GAMG",
        "tolerance": residual * 1e-2,
        "relTol": 0,
        "smoother": "symGaussSeidel",
        "maxIter": 5,
        "nPostSweeps": 1,
    }
    return {"Ii": solver}, {'"ILambda.*"': 0.7}


# hotRadiationRoomFvDOM system/fvSchemes
INTENSITY_DIV = ("div(Ji,Ii_h)", ("bounded", "Gauss", "linearUpwind", "grad(Ii_h)"))
