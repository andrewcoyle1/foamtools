"""The ``cht-steady`` recipe: steady conjugate heat transfer, chtMultiRegionSimpleFoam.

Builds blocks-mode cases (blockMesh, one box per region) and stl-mode cases
(snappyHexMesh around STL surfaces and solids; one outside fluid region, and sealed
fluid regions enclosed by STL bodies, 0.14.0), with solid regions
and laminar buoyant air, open to the ambient through `open` boundaries. Radiation in
fluid cases, turbulence and orthotropic conductivity aren't supported yet; configs that
need them are rejected at build time rather than producing a case that silently ignores
them.
See README.md for scope, deviations from the tutorials and verification.

The work is split across modules: topology (which patches and regions), fields
(per-region files), outputs (reported quantities), scripts (Allrun/Allclean),
blocks and stl_mesh (meshing), template (dictionaries from the tutorials), io.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from foamlib import DimensionSet

from foamtools.config.schema import FLOWS, SurfaceFaces
from foamtools.recipes.base import Output, Recipe, RecipeError, register
from foamtools.recipes.cht_steady import plates, radiation, stl_mesh, template
from foamtools.recipes.cht_steady.blocks import block_mesh_dict
from foamtools.recipes.cht_steady.fields import (
    fluid_thermo,
    hydrostatic_start_dict,
    open_pressure_dict,
    solid_thermo,
    write_fields,
)
from foamtools.recipes.cht_steady.io import write, write_script
from foamtools.recipes.cht_steady.outputs import function_object, settle_spec
from foamtools.recipes.cht_steady.outputs import outputs as case_outputs
from foamtools.recipes.cht_steady.plots import plot_functions
from foamtools.recipes.cht_steady.schema import ChtSteadyConfig
from foamtools.recipes.cht_steady.scripts import (
    ALLCLEAN,
    ALLRUN,
    CHECK_REGION_STL,
    CHECK_SEALED,
    FACE_SOURCE,
    FACE_ZONES,
    HYDROSTATIC_START,
    MAP_FIELDS,
    MESH_MULTI,
    MESH_SINGLE,
    MESH_STL_MULTI,
    MESH_STL_SINGLE,
    OPEN_PRESSURE,
    ORTHO_TOUCHES_NONE,
    OUTSIDE_TOUCHES_SOME,
    PLATE_BAFFLES,
    RESET_STOP,
    SEALED_TOUCHES_NONE,
    SOLVE_PARALLEL,
    SOLVE_SERIAL,
    START_FROM,
)
from foamtools.recipes.cht_steady.topology import (
    face_sources,
    face_zones,
    flow_boundaries,
    initial_temperature,
    inlet_boundaries,
    neighbours,
    open_boundaries,
    outer_fluid,
    reference_pressure,
)


@register
class ChtSteady(Recipe):
    name = "cht-steady"
    version = "0.25.0"
    solver = "chtMultiRegionSimpleFoam"
    transient_solver = "chtMultiRegionFoam"  # run.transient
    base_tutorial = "heatTransfer/chtMultiRegionSimpleFoam/cpuCabinet"
    Config = ChtSteadyConfig

    def solver_for(self, cfg: ChtSteadyConfig) -> str:  # type: ignore[override]
        return self.transient_solver if cfg.run.transient is not None else self.solver

    def _check_supported(self, cfg: ChtSteadyConfig) -> None:
        problems = []
        if not cfg.blocks:
            unsealed = [f for f in cfg.fluids() if not cfg.regions[f].sealed]
            if len(unsealed) > 1:
                problems.append(
                    f"regions: {', '.join(unsealed)}: stl mode takes one fluid that isn't "
                    "sealed (the air outside); mark the others `sealed: true` (air enclosed "
                    "by STL bodies)"
                )
            if cfg.fluids() and not unsealed:
                needs = [
                    n
                    for n, b in cfg.boundaries.items()
                    if b.condition.type in FLOWS or isinstance(b.where, SurfaceFaces)
                ]
                if needs:
                    problems.append(
                        f"boundaries.{needs[0]}: open boundaries, inlets and surfaces bound "
                        "the air outside, and every fluid is sealed"
                    )
            if not cfg.fluids() and cfg.geometry.surfaces:  # type: ignore[union-attr]
                problems.append(
                    "geometry.surfaces: surfaces bound the fluid; with no fluid region, "
                    "use domain faces or make the part a solid"
                )

        if cfg.fluids():
            if cfg.physics.flow != "laminar":
                problems.append("physics.flow: only laminar flow is supported yet")
            problems += radiation.problems(cfg)
        problems += plates.problems(cfg)  # 0.25.0
        for bname, b in cfg.boundaries.items():
            if b.condition.type == "open" and isinstance(b.where, SurfaceFaces):
                problems.append(
                    f"boundaries.{bname}.where: open boundaries go on domain faces, "
                    "not on STL surfaces"
                )
        problems += _inlet_problems(cfg)
        problems += _orthotropic_problems(cfg)
        problems += _two_resistor_problems(cfg)
        problems += _cooled_group_problems(cfg)
        if face_zones(cfg) and len(cfg.regions) < 2:
            problems.append(
                "regions: face groups (regions.<solid>.faces) set the faces between two "
                "regions; this case has one"
            )
        if cfg.run.transient is not None and cfg.fluids():
            problems.append(
                "run.transient: transient runs support solid regions only for now; with "
                "a fluid the pressure solve degrades within a second even from a steady "
                "solution (README.md, 'Transient runs')"
            )
        if cfg.run.parallel is not None and cfg.run.parallel.processes < 2:
            problems.append("run.parallel.processes: at least 2 (omit run.parallel for serial)")
        problems += self._check_refinement(cfg)
        if cfg.mesh.max_cells is not None and cfg.blocks:
            problems.append("mesh.max_cells: snappyHexMesh's limit, stl mode only")
        problems += self._check_levels_2d(cfg)
        if problems:
            raise RecipeError(
                f"{self.name} {self.version} can't build this case:\n  " + "\n  ".join(problems)
            )

    @staticmethod
    def _check_refinement(cfg: ChtSteadyConfig) -> list[str]:
        """A coarsened mesh must still be a mesh: at least 2 cells on every axis that
        isn't thin. (Checked only when refining, so given configs build as before.)"""
        problems: list[str] = []
        if cfg.mesh.refinement_offset == 0:
            return problems
        thin = cfg.thin_axes()
        counts = (
            cfg.refined_cells() if cfg.blocks else {"background": stl_mesh.background_cells(cfg)}
        )
        for name, cells in counts.items():
            few = [f"{'xyz'[i]}: {n}" for i, n in enumerate(cells) if not thin[i] and n < 2]
            if few:
                problems.append(
                    f"mesh.refinement_offset: {cfg.mesh.refinement_offset} leaves {name} "
                    f"with fewer than 2 cells ({', '.join(few)}); use a smaller coarsening"
                )
        return problems

    @staticmethod
    def _check_levels_2d(cfg: ChtSteadyConfig) -> list[str]:
        """No snappy refinement levels in a 2D stl case: snappyHexMesh splits cells in
        all three directions, so the one-cell slab stops being 2D and the Allrun's
        checkMesh fails ("not 1D or 2D"). Caught here, at build time, instead."""
        if cfg.blocks or not stl_mesh.two_d(cfg):
            return []
        problems = []
        for name, surface in cfg.geometry.surfaces.items():  # type: ignore[union-attr]
            if surface.level != (0, 0):
                problems.append(
                    f"geometry.surfaces.{name}.level: refinement levels aren't supported in "
                    "2D cases (snappyHexMesh would split the one-cell slab); use a smaller "
                    "mesh.background_cell_size_m"
                )
        for name, region in cfg.regions.items():
            if region.mesh is not None and region.mesh.level != (0, 0):
                problems.append(
                    f"regions.{name}.mesh.level: refinement levels aren't supported in 2D "
                    "cases (snappyHexMesh would split the one-cell slab); use a smaller "
                    "mesh.background_cell_size_m"
                )
        return problems

    def build(self, cfg: ChtSteadyConfig, case_dir: Path) -> None:  # type: ignore[override]
        self._check_supported(cfg)
        regions = list(cfg.regions)
        nbrs = neighbours(cfg)
        T0 = initial_temperature(cfg)

        single = regions[0] if len(regions) == 1 else None
        if cfg.blocks:
            mesh_dict = case_dir / "system" / (single or "") / "blockMeshDict"
            write(mesh_dict, block_mesh_dict(cfg))
        else:
            write(case_dir / "system" / "blockMeshDict", stl_mesh.background_block_mesh(cfg))
            points = stl_mesh.write_surfaces(cfg, case_dir, self.source)
            write(
                case_dir / "system" / "snappyHexMeshDict",
                stl_mesh.snappy_dict(cfg, cfg.fluids(), points),
            )
        write(case_dir / "system" / "controlDict", self._control_dict(cfg))
        write(case_dir / "system" / "fvSchemes", template.TOP_FV_SCHEMES)
        transient = cfg.run.transient is not None
        write(
            case_dir / "system" / "fvSolution",
            template.TRANSIENT_TOP_FV_SOLUTION if transient else template.TOP_FV_SOLUTION,
        )
        write(
            case_dir / "constant" / "regionProperties",
            {"regions": ["fluid", sorted(cfg.fluids()), "solid", sorted(cfg.solids())]},
        )
        g = cfg.physics.gravity_m_per_s2 or (0.0, 0.0, 0.0)
        write(
            case_dir / "constant" / "g",
            {"dimensions": DimensionSet(length=1, time=-2), "value": list(g)},
            cls="uniformDimensionedVectorField",
        )
        open_step = ""
        mapped = cfg.run.transient is not None and cfg.run.transient.start_from is not None
        for name in cfg.fluids():
            exprs = open_pressure_dict(cfg, name)
            if exprs is not None:
                write(case_dir / "system" / name / "setExprBoundaryFieldsDict", exprs)
                open_step += OPEN_PRESSURE.format(region=name)
            start_exprs = hydrostatic_start_dict(cfg, name)
            if start_exprs is not None and not mapped:  # 0.12.1; a mapped p is kept
                write(case_dir / "system" / name / "setExprFieldsDict", start_exprs)
                open_step += HYDROSTATIC_START.format(region=name)

        p0 = reference_pressure(cfg)
        residual = cfg.run.convergence.residual
        for name in regions:
            region = cfg.regions[name]
            mat = cfg.materials[region.material]
            const, system = case_dir / "constant" / name, case_dir / "system" / name
            if region.type == "fluid":
                write(const / "thermophysicalProperties", fluid_thermo(mat, p0))
                write(const / "turbulenceProperties", {"simulationType": "laminar"})
                schemes = template.fluid_fv_schemes(not cfg.blocks)
                if transient:
                    schemes = template.transient_schemes(schemes)
                    solution = template.fluid_fv_solution_transient(residual, 0.0)
                else:
                    solution = template.fluid_fv_solution(residual, 0.0)
                if radiation.radiating(cfg):  # 0.12.0: fvDOM in the air
                    key, scheme = radiation.INTENSITY_DIV
                    schemes["divSchemes"][key] = scheme
                    solvers, relax = radiation.fv_solution_entries(residual)
                    solution["solvers"].update(solvers)
                    solution["relaxationFactors"]["equations"].update(relax)
                    write(const / "radiationProperties", radiation.radiation_properties(cfg))
                    write(
                        const / "boundaryRadiationProperties",
                        radiation.boundary_radiation_properties(cfg, name),
                    )
                write(system / "fvSchemes", schemes)
                write(system / "fvSolution", solution)
            else:
                write(const / "thermophysicalProperties", solid_thermo(mat))
                if transient:
                    schemes = template.transient_schemes(template.SOLID_FV_SCHEMES)
                    solution = template.solid_fv_solution_transient(residual)
                else:
                    schemes = template.SOLID_FV_SCHEMES
                    solution = template.solid_fv_solution(residual)
                write(system / "fvSchemes", schemes)
                write(system / "fvSolution", solution)
            options: dict[str, Any] = {}
            if region.heat_sources:
                options[f"{name}_heat"] = {
                    "type": "scalarSemiImplicitSource",
                    "active": True,
                    "selectionMode": "all",
                    "volumeMode": "absolute",
                    "sources": {"h": [region.power_W, 0]},
                }
            # surface sources (0.17.0): on the cells beside a face group, as tutorial
            # cpuCabinet's system/v_CPU/fvOptions puts a source on a cellZone
            for zone, _, power in (s for s in face_sources(cfg) if s[1] == name):
                options[f"{zone}_heat"] = {
                    "type": "scalarSemiImplicitSource",
                    "active": True,
                    "selectionMode": "cellZone",
                    "cellZone": f"{zone}_source",
                    "volumeMode": "absolute",
                    "sources": {"h": [power, 0]},
                }
            if options:
                write(case_dir / "system" / name / "fvOptions", options)
            sets = stl_mesh.source_set_dict(cfg, name) if not cfg.blocks else None
            if sets is not None:
                write(case_dir / "system" / name / "topoSetDict", sets)
            baffles = plates.baffles_dict(cfg, name)  # 0.25.0: perforated plates
            if baffles is not None:
                write(case_dir / "system" / name / "createBafflesDict", baffles)
            write_fields(cfg, case_dir, name, nbrs, T0)

        features = ""
        if not cfg.blocks and not stl_mesh.two_d(cfg):
            write(
                case_dir / "system" / "surfaceFeatureExtractDict",
                stl_mesh.feature_extract_dict(cfg),
            )
            features = "runApplication surfaceFeatureExtract || exit 1\n"
        if not cfg.blocks and single:
            mesh = MESH_STL_SINGLE.format(region=single, features=features)
        elif not cfg.blocks:
            checks = "\n".join(CHECK_REGION_STL.format(region=r) for r in regions)
            checks += self._sealed_checks(cfg)
            zones = stl_mesh.face_zone_dict(cfg)
            if zones is not None:
                write(case_dir / "system" / "topoSetDict.faceGroups", zones)
            mesh = MESH_STL_MULTI.format(
                checks=checks,
                features=features,
                zones=FACE_ZONES if zones is not None else "",
                use_zones=" -useFaceZones" if zones is not None else "",
            )
            sourced = sorted({r for _, r, _ in face_sources(cfg)}, key=regions.index)
            mesh += "".join(f"\n{FACE_SOURCE.format(region=r)}" for r in sourced)
        else:
            mesh = MESH_SINGLE.format(region=single) if single else MESH_MULTI
        # 0.25.0: perforated plates, as porous baffles
        for r in regions:
            names = [p[0] for p in plates.plates(cfg) if p[1] == r]
            if names:
                halves = " ".join(f"{n}_half0" for n in names)
                mesh += "\n" + PLATE_BAFFLES.format(region=r, patches=halves)
        start = ""
        source = cfg.run.transient.start_from if cfg.run.transient is not None else None
        if source is not None:
            start = START_FROM.format(source=source) + "".join(
                MAP_FIELDS.format(region=r, source=source) for r in regions
            )
        settle = ""
        if cfg.run.convergence.stop_when_settled is not None:
            # LF on every OS: foam-remote.sh reads this with bash on the Mac
            (case_dir / "system/settle").write_text(
                settle_spec(cfg, self.outputs(cfg)), encoding="utf-8", newline="\n"
            )
            settle = RESET_STOP
        solve = SOLVE_SERIAL
        if cfg.run.parallel is not None:
            # decomposePar -allRegions reads each region's own; runParallel reads the
            # top one for the process count (as tutorial cpuCabinet)
            decompose = {"numberOfSubdomains": cfg.run.parallel.processes, "method": "scotch"}
            for folder in ("", *regions):
                write(case_dir / "system" / folder / "decomposeParDict", decompose)
            solve = SOLVE_PARALLEL
        allrun = ALLRUN.format(
            recipe=self.name,
            version=self.version,
            mesh=mesh + start + open_step,
            settle=settle,
            solve=solve,
        )
        write_script(case_dir / "Allrun", allrun)
        write_script(case_dir / "Allclean", ALLCLEAN)
        # 0.20.0: ParaView's OpenFOAM reader opens a case by an empty <name>.foam in it
        # (foamtools paraview <case> opens it; Allclean keeps it)
        (case_dir / f"{case_dir.name}.foam").write_bytes(b"")

    @staticmethod
    def _sealed_checks(cfg: ChtSteadyConfig) -> str:
        """Allrun lines checking, once meshed, that sealed fluids touch no open face
        and the outside fluid does (empty without a sealed fluid and an open face).
        0.23.0: inlets count as open faces here."""
        lines = []
        opened = flow_boundaries(cfg)
        shut = [f for f in cfg.fluids() if cfg.regions[f].sealed]
        if opened and shut:
            lines += [SEALED_TOUCHES_NONE.format(region=f, patch=p) for f in shut for p in opened]
            outside = outer_fluid(cfg)
            if outside is not None and outside not in shut:
                lines.append(OUTSIDE_TOUCHES_SOME.format(region=outside, patches=" ".join(opened)))
        # 0.15.0: an orthotropic solid's heat flows are read from its neighbours, so it
        # may not touch an stl domain face that carries heat (which solid touches one is
        # known only once meshed).
        from foamtools.recipes.cht_steady.topology import orthotropic_regions, split_boundaries

        for bname in split_boundaries(cfg):
            kind = cfg.boundaries[bname].condition.type
            if kind not in NO_HEAT:
                lines += [ORTHO_TOUCHES_NONE.format(region=r, patch=bname, kind=kind)
                          for r in orthotropic_regions(cfg)]  # fmt: skip
        return "\n" + CHECK_SEALED.format(checks="\n".join(lines)) if lines else ""

    def _control_dict(self, cfg: ChtSteadyConfig) -> dict[str, Any]:
        t = cfg.run.transient
        if t is not None:  # as tutorial chtMultiRegionFoam/snappyMultiRegionHeater
            return {
                "application": self.transient_solver,
                "startFrom": "startTime",
                "startTime": 0,
                "stopAt": "endTime",
                "endTime": t.end_time_s,
                "deltaT": t.initial_time_step_s,
                "writeControl": "adjustable",
                "writeInterval": t.write_interval_s,
                "purgeWrite": 2,
                "writeFormat": "ascii",
                "writePrecision": 8,
                "writeCompression": False,
                "timeFormat": "general",
                "timePrecision": 8,
                "runTimeModifiable": True,
                "maxCo": t.max_co,
                "maxDi": t.max_di,
                "adjustTimeStep": True,
                "functions": self._functions(cfg),
            }
        return {
            "application": self.solver,
            "startFrom": "startTime",
            "startTime": 0,
            "stopAt": "endTime",
            "endTime": cfg.run.iterations,
            "deltaT": 1,
            "writeControl": "timeStep",
            "writeInterval": cfg.run.write_every,
            "purgeWrite": 2,
            "writeFormat": "ascii",
            "writePrecision": 8,
            "writeCompression": False,
            "timeFormat": "general",
            "timePrecision": 8,
            "runTimeModifiable": True,
            "functions": self._functions(cfg),
        }

    def _functions(self, cfg: ChtSteadyConfig) -> dict[str, Any]:
        # every time step: for stop_when_settled, and for a transient run's averages
        every_step = (
            cfg.run.convergence.stop_when_settled is not None or cfg.run.transient is not None
        )
        functions = {
            o.function_object: function_object(o, every_step=every_step)
            for o in self.outputs(cfg)
            if o.function_object  # not sums or log-file outputs
        }
        return {**functions, **plot_functions(cfg)}

    def input_files(self, cfg: ChtSteadyConfig) -> list[str]:  # type: ignore[override]
        if cfg.blocks:
            return []
        files = {s.stl for s in cfg.geometry.surfaces.values()}  # type: ignore[union-attr]
        files |= {r.stl for r in cfg.regions.values() if r.stl is not None}
        return sorted(files)

    def outputs(self, cfg: ChtSteadyConfig) -> list[Output]:  # type: ignore[override]
        return case_outputs(cfg)


# Boundaries that carry no heat through a solid (open, inlets: a solid's piece is adiabatic).
NO_HEAT = {"adiabatic", "empty", "open", "velocity_inlet", "mass_flow_inlet", "fan_inlet"}


def _orthotropic_problems(cfg: Any) -> list[str]:
    """0.15.0: orthotropic solids. OpenFOAM's wallHeatFlux rates a solid's walls with an
    isotropic conductivity (|k|, wallHeatFlux.C: thermo.alpha()), so an orthotropic
    solid's heat flows are read from its neighbours' sides. Hence: no heat-carrying
    boundary of its own, and no two orthotropic solids that may touch."""
    from foamtools.recipes.cht_steady.topology import (
        boundary_regions,
        orthotropic_regions,
        split_boundaries,
    )

    problems = []
    ortho = orthotropic_regions(cfg)
    split = split_boundaries(cfg)  # stl domain faces: checked by the Allrun once meshed
    for bname, b in cfg.boundaries.items():
        owners = [r for r in boundary_regions(cfg, b) if r in ortho]
        if owners and bname not in split and b.condition.type not in NO_HEAT:
            problems.append(
                f"boundaries.{bname}: {b.condition.type} on the orthotropic solid "
                f"{owners[0]} isn't supported (its heat flow couldn't be reported: "
                "wallHeatFlux rates solids isotropically); only adiabatic"
            )
    if len(ortho) > 1:
        if cfg.blocks:
            touching = [(a, b) for (a, _), b in cfg.block_neighbours().items()
                        if a in ortho and b in ortho and a < b]  # fmt: skip
        else:  # which STL solids touch is only known after meshing
            touching = [(ortho[0], ortho[1])]
        for a, b in touching:
            problems.append(
                f"regions.{a}, regions.{b}: two orthotropic solids that may touch aren't "
                "supported (the heat between them couldn't be reported)"
            )
    return problems


def _inlet_problems(cfg: ChtSteadyConfig) -> list[str]:
    """0.23.0: inlets blow air in; it leaves through an open face (Flow Simulation's
    Environment Pressure), which also holds the pressure level."""
    inlets = inlet_boundaries(cfg)
    if not inlets:
        return []
    problems = []
    if not open_boundaries(cfg):
        problems.append(
            f"boundaries.{inlets[0]}: an inlet needs an open boundary for the air to leave by "
            "(the environment pressure)"
        )
    if radiation.radiating(cfg):
        problems.append(
            f"boundaries.{inlets[0]}: inlets aren't supported with radiation in the air yet"
        )
    return problems


def _cooled_group_problems(cfg: Any) -> list[str]:
    """0.22.0: face groups with a heat transfer coefficient. On an orthotropic solid
    wallHeatFlux would rate the heat lost with |k| (and it can't be read from the other
    side, which is adiabatic)."""
    problems = []
    for name, region in cfg.regions.items():
        for group, g in (region.faces or {}).items():
            if g.h_W_per_m2K is None:
                continue
            if getattr(cfg.materials[region.material], "orthotropic", False):
                problems.append(
                    f"regions.{name}.faces.{group}.h_W_per_m2K: not on an orthotropic solid "
                    "(the heat it loses couldn't be reported)"
                )
    return problems


def _two_resistor_problems(cfg: Any) -> list[str]:
    """0.21.0: two-resistor components. Their top and bottom face groups carry the
    package's resistances; a contact resistance on the same faces would add to them,
    and an orthotropic junction isn't the high-conductivity body the model needs."""
    problems = []
    for name, region in cfg.regions.items():
        if region.two_resistor is None:
            continue
        where = f"regions.{name}.two_resistor"
        if cfg.blocks or region.stl is None:
            problems.append(f"{where}: needs an STL with the top and bottom face groups")
        mat = cfg.materials[region.material]
        if getattr(mat, "orthotropic", False):
            problems.append(f"{where}: the junction is isotropic (a high-k body)")
        for i in cfg.interfaces:
            if name in i.between and i.contact is not None:
                problems.append(
                    f"interfaces: a contact resistance on {'/'.join(i.between)} would add "
                    f"to {name}'s theta_jc/theta_jb; leave it out"
                )
    return problems
