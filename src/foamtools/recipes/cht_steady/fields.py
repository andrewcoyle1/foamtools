"""Per-region files: thermophysical properties and initial/boundary fields."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from foamlib import DimensionSet

from foamtools.config.schema import CaseConfig, SolidMaterial
from foamtools.geometry.stl import area, read_stl
from foamtools.recipes.base import RecipeError
from foamtools.recipes.cht_steady import radiation, template
from foamtools.recipes.cht_steady.io import dimensions_p, dimensions_T, write_field
from foamtools.recipes.cht_steady.topology import (
    boundary_regions,
    cooled_zones,
    face_zones,
    interface_pieces,
    reference_pressure,
    two_resistor_regions,
    two_resistor_sides,
)


def temperature_bc(
    condition: Any, T0: float, kappa: dict[str, Any] | None = None
) -> dict[str, Any]:
    """A boundary's T condition. ``kappa``: how externalWallHeatFluxTemperature gets
    the region's conductivity (kappa_method; solidThermo by default). 0.22.0: a
    convective stl domain face also bounds fluids (fluidThermo)."""
    kappa = kappa or {"kappaMethod": "solidThermo"}
    t = condition.type
    if t == "adiabatic" or (t == "wall" and condition.T_K is None):
        return {"type": "zeroGradient"}
    if t == "fixed_temperature" or t == "wall":
        return {"type": "fixedValue", "value": condition.T_K}
    if t == "heat_flux":
        return {
            "type": "externalWallHeatFluxTemperature",
            "mode": "flux",
            "q": ("uniform", condition.q_W_per_m2),
            **kappa,
            "value": T0,
        }
    if t == "convective":
        bc: dict[str, Any] = {
            "type": "externalWallHeatFluxTemperature",
            "mode": "coefficient",
            "h": ("uniform", condition.h_W_per_m2K),
            "Ta": ("constant", condition.T_ambient_K),
            **kappa,
        }
        if condition.emissivity is not None:
            bc["emissivity"] = condition.emissivity
        bc["value"] = T0
        return bc
    raise RecipeError(f"condition type '{t}' isn't supported on a solid by cht-steady")


def solid_thermo(mat: SolidMaterial) -> dict[str, Any]:
    thermo_type = dict(template.SOLID_THERMO_TYPE)
    kappa: Any = mat.k_W_per_mK
    extra: dict[str, Any] = {}
    if mat.orthotropic:
        # 0.15.0: constAnIsoSolidTransport reads transport/kappa as a vector (v2412
        # src/thermophysicalModels/solidSpecie, constAnIsoSolidTransport.C); the solver
        # turns it into the field Anialpha along a coordinate system read from this
        # dictionary ("Adding coordinateSystems"): the global axes here.
        thermo_type["transport"] = "constAnIso"
        kappa = list(mat.k_W_per_mK)  # type: ignore[arg-type]
        extra = {"coordinateSystem": dict(template.GLOBAL_AXES)}
    return {
        "thermoType": thermo_type,
        "mixture": {
            "specie": {"molWeight": 1},  # unused by hConst/rhoConst solids
            "transport": {"kappa": kappa},
            "thermodynamics": {"Hf": 0, "Sf": 0, "Cp": mat.cp_J_per_kgK},
            "equationOfState": {"rho": mat.rho_kg_per_m3},
        },
        **extra,
    }


def kappa_method(cfg: CaseConfig, region: str) -> dict[str, Any]:
    """How a coupled wall gets its region's conductivity. An orthotropic solid's is
    directional: n . K . n from the solver's Anialpha field (temperatureCoupledBase,
    kappaMethod directionalSolidThermo, which needs alphaAni)."""
    if cfg.regions[region].type == "fluid":
        return {"kappaMethod": "fluidThermo"}
    mat = cfg.materials[cfg.regions[region].material]
    if isinstance(mat, SolidMaterial) and mat.orthotropic:
        return {"kappaMethod": "directionalSolidThermo", "alphaAni": "Anialpha"}
    return {"kappaMethod": "solidThermo"}


def fluid_thermo(mat: Any, p_ref: float) -> dict[str, Any]:
    return {
        "thermoType": dict(template.FLUID_THERMO_TYPE),
        "mixture": {
            "specie": {"molWeight": mat.molar_mass_kg_per_kmol},
            "equationOfState": {"pRef": p_ref},
            "thermodynamics": {"Cp": mat.cp_J_per_kgK, "Hf": 0},
            "transport": {"mu": mat.mu_Pa_s, "Pr": mat.Pr},
        },
    }


def write_fields(
    cfg: CaseConfig,
    case_dir: Path,
    region: str,
    neighbours: dict[tuple[str, str], str],
    T0: float,
) -> None:
    fluid = cfg.regions[region].type == "fluid"
    # Fluids solve gauge pressure (incompressiblePerfectGas, see template.py);
    # solids carry a p field they don't use, kept at the reference pressure.
    p0 = 0.0 if fluid else reference_pressure(cfg)
    T_bc: dict[str, Any] = {}
    p_bc: dict[str, Any] = {}
    U_bc: dict[str, Any] = {}
    prgh_bc: dict[str, Any] = {}

    def wall(name: str, T: dict[str, Any]) -> None:
        T_bc[name] = T
        p_bc[name] = {"type": "calculated", "value": p0}
        U_bc[name] = {"type": "noSlip"}
        prgh_bc[name] = {"type": "fixedFluxPressure", "value": p0}

    def open_face(name: str, T_amb: float) -> None:
        # As tutorial chtMultiRegionFoam/externalSolarLoad (air), pressureInletOutletVelocity
        # and inletOutlet T, but prghTotalPressure on p_rgh (tutorial
        # buoyantSimpleFoam/simpleCarSolarPanel) with p0 the ambient pressure face by
        # face, set by the Allrun (open_pressure_dict); see README.md, "Open boundaries".
        T_bc[name] = {
            "type": "inletOutlet",
            "inletValue": T_amb,
            "value": T_amb,
        }
        p_bc[name] = {"type": "calculated", "value": p0}
        U_bc[name] = {"type": "pressureInletOutletVelocity", "value": [0.0, 0.0, 0.0]}
        prgh_bc[name] = {"type": "prghTotalPressure", "p0": ("uniform", p0), "value": p0}

    def inlet(name: str, condition: Any) -> None:
        # 0.23.0. A velocity inlet: surfaceNormalFixedValue, refValue negative = into the
        # domain (tutorial adjointOptimisationFoam/.../3DBox/losses, refValue -10); a mass
        # flow: flowRateInletVelocity massFlowRate (rhoPorousSimpleFoam/angledDuct). T
        # fixedValue and p_rgh fixedFluxPressure as tutorial buoyantSimpleFoam/comfortHotRoom
        # (its inlet: U fixedValue, T fixedValue 290, p_rgh fixedFluxPressure).
        p_bc[name] = {"type": "calculated", "value": p0}
        if condition.type == "fan_inlet":
            # 0.24.0, Flow Simulation's External Inlet Fan. fanPressure on p_rgh, direction
            # in, the curve an inline table (tutorial incompressible/pimpleFoam/RAS/
            # TJunctionFan/0.orig/p; `type table; values`: combustion/rhoReactingFoam/
            # groundAbsorption/0.orig/T): total pressure p0 + rise(Q), Q = sum(phi/rho);
            # static p_rgh = p0 + rise - rho|U|^2/2 on inflow faces (v2412
            # totalPressureFvPatchScalarField.C). p0 0: ambient air drawn in has the
            # ambient density, so p_rgh = p - rho_a g.x is the rise over still ambient air
            # at every height. U and T as an open face (still ambient air coming in).
            T_amb = cfg.physics.ambient.T_K  # type: ignore[attr-defined]
            T_bc[name] = {"type": "inletOutlet", "inletValue": T_amb, "value": T_amb}
            U_bc[name] = {"type": "pressureInletOutletVelocity", "value": [0.0, 0.0, 0.0]}
            prgh_bc[name] = {
                "type": "fanPressure",
                "direction": "in",
                "fanCurve": {
                    "type": "table",
                    "values": [[q, dp] for q, dp in condition.curve_m3_per_s_Pa],
                },
                "p0": ("uniform", 0.0),
                "value": p0,
            }
            return
        T_bc[name] = {"type": "fixedValue", "value": condition.T_K}
        if condition.type == "velocity_inlet":
            U_bc[name] = {
                "type": "surfaceNormalFixedValue",
                "refValue": -condition.speed_m_per_s,  # foamlib adds `uniform`
                "value": [0.0, 0.0, 0.0],
            }
        else:
            U_bc[name] = {
                "type": "flowRateInletVelocity",
                "massFlowRate": ("constant", condition.mass_flow_kg_per_s),
                "value": [0.0, 0.0, 0.0],
            }
        prgh_bc[name] = {"type": "fixedFluxPressure", "value": p0}

    radiating = radiation.radiating(cfg)

    def own_wall_T(condition: Any) -> dict[str, Any]:
        bc = temperature_bc(condition, T0, kappa_method(cfg, region))
        if fluid and radiating and bc["type"] == "zeroGradient":
            return radiation.adiabatic_wall_T(T0)  # 0.13.0: gives back what it absorbs
        return bc

    # Every config boundary gets an entry in every region. Patches belonging to
    # another region either don't exist here or have no faces; their entries are
    # placeholders of a type compatible with the patch type.
    for bname, b in cfg.boundaries.items():
        if b.condition.type == "empty":
            for bcs in (T_bc, p_bc, U_bc, prgh_bc):
                bcs[bname] = {"type": "empty"}
            continue
        own = region in boundary_regions(cfg, b)
        if b.condition.type == "open":
            if fluid and own:
                open_face(bname, cfg.physics.ambient.T_K)  # type: ignore[attr-defined]
            else:  # a solid's piece of an open domain face (stl mode): adiabatic
                wall(bname, {"type": "zeroGradient"})
            continue
        if b.condition.type in ("velocity_inlet", "mass_flow_inlet", "fan_inlet"):
            if fluid and own:
                inlet(bname, b.condition)
            else:  # a solid's piece of the face (stl mode): adiabatic
                wall(bname, {"type": "zeroGradient"})
            continue
        wall(bname, own_wall_T(b.condition) if own else {"type": "zeroGradient"})

    contacts = {frozenset(i.between): i.contact.R for i in cfg.interfaces}
    components = set(two_resistor_regions(cfg))
    sides = two_resistor_sides(cfg)
    cooled = cooled_zones(cfg)
    zones = [zone for zone, _, _ in face_zones(cfg)]
    areas = {
        zone: area(read_stl(case_dir / "constant" / "triSurface" / f"{zone}.stl")) for zone in sides
    }

    def adiabatic() -> dict[str, Any]:
        if fluid and radiating:
            return radiation.adiabatic_wall_T(T0)  # gives back the radiation it absorbs
        return {"type": "zeroGradient"}

    for (owner, _face), nbr in sorted(neighbours.items()):
        if owner != region:
            continue
        # radiation (multiRegionHeaterRadiation): the fluid side carries the radiative
        # flux, the solid side reads it from the fluid
        nbr_fluid = cfg.regions[nbr].type == "fluid"
        bc: dict[str, Any] = {
            "type": template.COUPLED_WALL_TYPE,
            "Tnbr": "T",
            "qrNbr": "qr" if radiating and nbr_fluid and not fluid else "none",
            "qr": "qr" if radiating and fluid and not nbr_fluid else "none",
            **kappa_method(cfg, region),
        }
        R = contacts.get(frozenset((region, nbr)))
        if R is not None:
            # One layer of conductivity 1 W/(m K) and thickness R gives R exactly.
            # Set identically on both sides, as in tutorial multiRegionHeater.
            bc["thicknessLayers"] = [R]
            bc["kappaLayers"] = [1.0]
        bc["value"] = T0
        # 0.21.0: a two-resistor component touches its neighbours only through its top
        # and bottom face groups, each a layer of the package's resistance (theta x the
        # group's area, per m2); every other face of it is adiabatic, on both sides.
        component = region in components or nbr in components
        wall(f"{region}_to_{nbr}", adiabatic() if component else bc)
        for zone, piece in zip(zones, interface_pieces(cfg, region, nbr), strict=True):
            side = sides.get(zone)
            if zone in cooled:
                # 0.22.0: a face group with a heat transfer coefficient: its solid loses
                # heat there to the outside fluid (as a convective boundary), the other
                # side is adiabatic
                owner, h, Ta = cooled[zone]
                if owner == region:
                    cond = SimpleNamespace(
                        type="convective", h_W_per_m2K=h, T_ambient_K=Ta, emissivity=None
                    )
                    wall(piece, temperature_bc(cond, T0, kappa_method(cfg, region)))
                else:
                    wall(piece, adiabatic())
            elif side is not None and side[0] in (region, nbr):
                tr = cfg.regions[side[0]].two_resistor
                theta = tr.theta_jc_K_per_W if side[1] == "top" else tr.theta_jb_K_per_W  # type: ignore[union-attr]
                wall(piece, {**bc, "thicknessLayers": [theta * areas[zone]], "kappaLayers": [1.0]})
            else:
                wall(piece, adiabatic() if component else dict(bc))

    # stl mode (0.10.1): snappyHexMesh names a patch after each STL solid for any of its
    # surface faces that end up with cells of one other region on both sides (a sliver
    # of the solid lost in castellation: 40 faces of a pedestal's thin edge came out
    # inside the enclosure's air). Which region gets them is known only after meshing,
    # so every region has an entry: an adiabatic wall (decomposePar and the solver stop
    # on a patch with no entry). Usually the patch has no faces at all.
    if cfg.geometry.mode == "stl":
        for name in cfg.solids():
            if cfg.regions[name].stl is not None and name not in T_bc:
                stray = {"type": "zeroGradient"}
                wall(name, radiation.adiabatic_wall_T(T0) if fluid and radiating else stray)

    out = case_dir / "0.orig" / region
    write_field(out / "T", dimensions_T(), T0, T_bc)
    write_field(out / "p", dimensions_p(), p0, p_bc)
    if fluid:
        write_field(out / "U", DimensionSet(length=1, time=-1), [0.0, 0.0, 0.0], U_bc)
        write_field(out / "p_rgh", dimensions_p(), p0, prgh_bc)
        if radiating:
            I0 = radiation.initial_intensity(T0)
            write_field(
                out / "IDefault",
                DimensionSet(mass=1, time=-3),
                I0,
                radiation.intensity_bcs(cfg, region, I0),
            )


R_UNIVERSAL = 8314.46261815324  # J/(kmol K), OpenFOAM's physicoChemical::RR


def open_pressure_dict(cfg: CaseConfig, region: str) -> dict[str, Any] | None:
    """setExprBoundaryFieldsDict giving each open face of a fluid region its p0: the
    pressure of still ambient air there, p = rho_a g.x (gauge, ghRef 0: no hRef file).

    prghTotalPressure sets p_rgh = p0 - 0.5 rho |U|^2 (inflow) - rho g.x, so the static
    pressure on the face is the ambient one whatever the density of the air crossing
    it. A uniform p0 would instead give p = rho g.x with the local rho: warm air
    leaving through a face sees too low a pressure and is drawn out (it was, at the
    inlet of verification/buoyant_channel). None if the region has no open faces.
    """
    names = _open_faces(cfg, region)
    if not names:
        return None
    expression = _ambient_pressure(cfg, region)
    return {
        "ambientPressure": {
            "field": "p_rgh",
            "expressions": [{"patch": n, "target": "p0", "expression": expression} for n in names],
        }
    }


def hydrostatic_start_dict(cfg: CaseConfig, region: str) -> dict[str, Any] | None:
    """setExprFieldsDict starting a fluid region with open faces from still ambient air:
    initial gauge p = rho_a g.x in every cell, the pressure the open faces hold.

    The solver starts p_rgh from p (createFluidFields.H: p_rgh = p - rho gh), so a
    uniform p = 0 starts the air with p_rgh = -rho g.x inside while the open faces hold
    p_rgh = 0: a step of rho g H at the faces (4.6 Pa on a 0.85 m enclosure domain) that
    still-air SIMPLE turned into 1500 m/s and a negative temperature (cht-steady 0.12.1,
    README "Open boundaries"). The ESI tutorials don't meet it: their p0 is uniform and
    equal to their uniform initial p. Only the cell values are set; patch types and
    values stay (every p_rgh patch is set by its own condition). None without open faces.
    """
    if not _open_faces(cfg, region):
        return None
    return {
        "expressions": [
            ("hydrostatic", {"field": "p", "expression": _ambient_pressure(cfg, region)})
        ]
    }


def _open_faces(cfg: CaseConfig, region: str) -> list[str]:
    if cfg.regions[region].type != "fluid":
        return []
    return [
        n
        for n, b in cfg.boundaries.items()
        if b.condition.type == "open" and region in boundary_regions(cfg, b)
    ]


def _ambient_pressure(cfg: CaseConfig, region: str) -> str:
    """Expression for the gauge pressure of still ambient air, rho_a g.x (ghRef 0)."""
    mat = cfg.materials[cfg.regions[region].material]
    T_a = cfg.physics.ambient.T_K  # type: ignore[attr-defined]
    rho_a = reference_pressure(cfg) * mat.molar_mass_kg_per_kmol / (R_UNIVERSAL * T_a)
    g = cfg.physics.gravity_m_per_s2 or (0.0, 0.0, 0.0)  # type: ignore[attr-defined]
    gx = " + ".join(f"({c!r})*pos().{a}()" for c, a in zip(g, "xyz", strict=True) if c != 0) or "0"
    return f'"{rho_a!r}*({gx})"'
