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

from foamtools.config.schema import SolidMaterial, SurfaceFaces
from foamtools.recipes.base import Output, Recipe, RecipeError, register
from foamtools.recipes.cht_steady import radiation, stl_mesh, template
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
from foamtools.recipes.cht_steady.schema import ChtSteadyConfig
from foamtools.recipes.cht_steady.scripts import (
    ALLCLEAN,
    ALLRUN,
    CHECK_REGION_STL,
    CHECK_SEALED,
    HYDROSTATIC_START,
    MAP_FIELDS,
    MESH_MULTI,
    MESH_SINGLE,
    MESH_STL_MULTI,
    MESH_STL_SINGLE,
    OPEN_PRESSURE,
    OUTSIDE_TOUCHES_SOME,
    RESET_STOP,
    SEALED_TOUCHES_NONE,
    SOLVE_PARALLEL,
    SOLVE_SERIAL,
    START_FROM,
)
from foamtools.recipes.cht_steady.topology import (
    initial_temperature,
    neighbours,
    open_boundaries,
    outer_fluid,
    reference_pressure,
)


@register
class ChtSteady(Recipe):
    name = "cht-steady"
    version = "0.14.0"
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
                    if b.condition.type == "open" or isinstance(b.where, SurfaceFaces)
                ]
                if needs:
                    problems.append(
                        f"boundaries.{needs[0]}: open boundaries and surfaces bound the air "
                        "outside, and every fluid is sealed"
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
        for bname, b in cfg.boundaries.items():
            if b.condition.type == "open" and isinstance(b.where, SurfaceFaces):
                problems.append(
                    f"boundaries.{bname}.where: open boundaries go on domain faces, "
                    "not on STL surfaces"
                )
        for name, mat in cfg.materials.items():
            if isinstance(mat, SolidMaterial) and mat.orthotropic:
                problems.append(
                    f"materials.{name}: orthotropic conductivity isn't supported yet "
                    "(no v2512 tutorial to derive it from)"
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
            if region.heat_sources:
                write(
                    case_dir / "system" / name / "fvOptions",
                    {
                        f"{name}_heat": {
                            "type": "scalarSemiImplicitSource",
                            "active": True,
                            "selectionMode": "all",
                            "volumeMode": "absolute",
                            "sources": {"h": [region.power_W, 0]},
                        }
                    },
                )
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
            mesh = MESH_STL_MULTI.format(checks=checks, features=features)
        else:
            mesh = MESH_SINGLE.format(region=single) if single else MESH_MULTI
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

    @staticmethod
    def _sealed_checks(cfg: ChtSteadyConfig) -> str:
        """Allrun lines checking, once meshed, that sealed fluids touch no open face
        and the outside fluid does (empty without a sealed fluid and an open face)."""
        opened = open_boundaries(cfg)
        shut = [f for f in cfg.fluids() if cfg.regions[f].sealed]
        if not opened or not shut:
            return ""
        lines = [SEALED_TOUCHES_NONE.format(region=f, patch=p) for f in shut for p in opened]
        outside = outer_fluid(cfg)
        if outside is not None and outside not in shut:
            lines.append(OUTSIDE_TOUCHES_SOME.format(region=outside, patches=" ".join(opened)))
        return "\n" + CHECK_SEALED.format(checks="\n".join(lines))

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
        return {
            o.function_object: function_object(o, every_step=every_step)
            for o in self.outputs(cfg)
            if o.function_object  # not sums or log-file outputs
        }

    def input_files(self, cfg: ChtSteadyConfig) -> list[str]:  # type: ignore[override]
        if cfg.blocks:
            return []
        files = {s.stl for s in cfg.geometry.surfaces.values()}  # type: ignore[union-attr]
        files |= {r.stl for r in cfg.regions.values() if r.stl is not None}
        return sorted(files)

    def outputs(self, cfg: ChtSteadyConfig) -> list[Output]:  # type: ignore[override]
        return case_outputs(cfg)
