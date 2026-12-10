# Recipe `cht-steady`

Steady conjugate heat transfer with `chtMultiRegionSimpleFoam` (OpenFOAM ESI v2512).

**Status: version 0.22.0 (each version's problems and where they ran: Verification, Changelog).** Blocks mode: solids, all wall conditions, laminar buoyant
air and air-solid coupling, verified on six problems (5 Dec 2026). stl mode: one fluid
region meshed by snappyHexMesh around STL surfaces (as boundaries) and STL solids, 2D
and 3D, verified on six problems (6 Dec 2026). Runs can stop themselves once their
outputs settle (`run.convergence.stop_when_settled`, with `foamtools run`), and run
in parallel (`run.parallel`). Meshes refine by `mesh.refinement_offset` and
`refinement_ratio` (0.7.0), for mesh studies (`foamtools study mesh`). Fluids can
be open to still ambient air through `open` boundaries (0.9.0, verified on
buoyant_channel). A solid can be the space other STLs enclose around a point, with no
STL of its own (0.10.0, verified on composite_wall_fill), e.g. an enclosure's sealed
air as a conducting solid. Solid-only cases can run as transients
(`run.transient`, chtMultiRegionFoam, outputs as means over a time window; 0.11.0,
verified on transient_slab); transient runs with a fluid are rejected (see Transient
runs). Fluid cases can radiate between surfaces through the air (fvDOM, grey diffuse
surfaces, open faces black; 0.12.0, verified on radiating_gap). In stl mode, fluids
enclosed by STL bodies (`sealed: true`) are solved beside the outside air (0.14.0,
verified on sealed_cavity), e.g. an enclosure's internal air as a real fluid.

## Scope of version 0.25

| Supported | Not yet (rejected at build time with a message) |
|---|---|
| `geometry.mode: blocks` (blockMesh, one hex block per region) | More than one fluid in stl mode that isn't sealed |
| `geometry.mode: stl`: one fluid region, STL solid regions (closed STLs), `geometry.surfaces` as boundaries, 2D slabs; domain-face conditions apply to every region touching the face | Surfaces touching a solid (they bound the fluid only) |
| stl mode: solids without an STL (`point_inside_m`: the space the other STLs and the domain enclose; 0.10.0); `mesh.max_cells` sets snappyHexMesh's cell limit (0.10.0) | Refinement levels on a solid without an STL (it takes its neighbours' surface levels) |
| stl mode: sealed fluid regions (`sealed: true`, enclosed by STL bodies; 0.14.0) beside one outside fluid | Surfaces (`geometry.surfaces`) inside a sealed fluid (they bound the outside fluid only) |
| stl mode: face groups (`regions.<solid>.faces.<group>`, a named solid in the body's ASCII STL; 0.16.0): their own emissivity, on patches of their own; a surface heat source (`power_W`, 0.17.0); a surface goal (`goal`, 0.18.0) | Face groups in blocks mode, on a solid without an STL, or from a binary STL (no names); settings other than `emissivity`, `power_W` and `goal`; a goal's faces on a domain face (only faces between regions are reported) or on two solids |
| stl mode: heat transfer coefficients (0.22.0, Flow Simulation's outer wall): `convective` on domain faces (each region touching the face with its own `kappaMethod`: `fluidThermo` on the air), and on face groups (`h_W_per_m2K`, `T_ambient_K`): the solid's side of the group's patches loses h (T − T_a), the other side is adiabatic; `Q_<solid>_<group>` in the energy balance | `convective` domain faces with radiation in the air; a face group's h on an orthotropic solid or a two-resistor component's top/bottom |
| stl mode: two-resistor components (`regions.<solid>.two_resistor`; 0.21.0): Flow Simulation's compact package model; top and bottom face groups carry theta_jc and theta_jb, the component's other faces adiabatic | Two-resistor components in blocks mode, with a contact resistance on them, or with an orthotropic junction |
| | Surface refinement other than per-surface/per-region `level`; any `level` in 2D (0.8.1); feature-edge files; layers |
| Solid regions, constant properties; orthotropic conductivity along x, y, z (`k_W_per_mK: [kx, ky, kz]`; 0.15.0) | Turbulent flow (`k_omega_sst`) |
| Laminar fluid regions: ideal gas, constant mu and cp, gravity | Radiation by `viewFactor`; a radiation environment other than ambient |
| Radiation in fluid cases (`physics.radiation.model: fvDOM`; 0.12.0): transparent air, grey diffuse surfaces (`regions.<solid>.emissivity`, `wall` `emissivity`), open faces black | Participating media (absorbing air), spectral or specular surfaces |
| Volumetric heat sources (total power) | Orthotropic solids with a heat-carrying boundary of their own, or two that may touch (their heat flows couldn't be reported); axes other than x, y, z |
| Contact resistance between solids | Parallel meshing (snappyHexMesh runs serial) |
| Parallel solving (`run.parallel`: decomposePar -allRegions, scotch; reconstructed by Allrun) | |
| Transient runs of solid-only cases (`run.transient`; 0.11.0), warm start from a finished case (`start_from`) | Transient runs with a fluid region |
| Stopping once outputs settle (`system/settle`, watched by `foam-remote.sh`) | |
| Mesh refinement for studies (`mesh.refinement_offset`, `refinement_ratio`): blocks cell counts and the stl background cell, one-cell axes kept | |
| Boundaries: adiabatic, fixed temperature, heat flux, convective (h, T_ambient, optional emissivity to ambient), empty; on fluids `wall` (no-slip, optional T) and `open` (still ambient air, in and out; blocks region faces and stl domain faces) | `open` on STL surfaces; fans with a fan curve |
| Forced inflow (0.23.0): `velocity_inlet` (surfaceNormalFixedValue) and `mass_flow_inlet` (flowRateInletVelocity massFlowRate) on fluid faces, beside an `open` face the air leaves by; external inlet fans with a fan curve (0.24.0, `fan_inlet`: fanPressure); `p_<inlet>` reported; perforated plates on open faces and fans (0.25.0: a porous baffle one cell inside) | Inlets with radiation in the air; inlets on STL surfaces |

## Where it comes from

Base tutorial: `heatTransfer/chtMultiRegionSimpleFoam/cpuCabinet` (v2512). Also used:
- `chtMultiRegionFoam/multiRegionHeater`: contact resistance as `thicknessLayers` /
  `kappaLayers` on **both** sides of a coupled interface,
- `chtMultiRegionSimpleFoam/jouleHeatingSolid`: solid-only region layout, `SIMPLE {}`
  in the top-level `fvSolution`, `constant/g` present even without fluids,
- `chtMultiRegionSimpleFoam/multiRegionHeaterRadiation`: empty top-level `fvSchemes`,
  `restore0Dir` before `splitMeshRegions -cellZones -overwrite`; the fluid region
  (`bottomAir`): `heRhoThermo`/`perfectGas`/`hConst`/`const` thermophysics,
  `simulationType laminar`, fluid `fvSchemes`/`fvSolution`, and the wall conditions
  (U no-slip, `p_rgh` `fixedFluxPressure`, `p` calculated, `kappaMethod fluidThermo`
  on the fluid side of a coupled wall).
- `chtMultiRegionSimpleFoam/cpuCabinet` and `heatExchanger`: a fluid region with no
  `radiationProperties` runs without radiation.
- `buoyantSimpleFoam/hotRadiationRoomFvDOM` (0.12.0): fvDOM itself (see Radiation).

The dictionaries copied from these are in `template.py`.

## How a case is built

1. `system/blockMeshDict`: one `hex` block per region, named after the region, so
   blockMesh creates a cellZone per region. Shared faces share vertices, so they
   become internal faces. External faces get one patch per config boundary
   (`empty` or `wall`).
2. `0.orig/<region>/T, p` (and `U, p_rgh` for fluids) are written complete before meshing (the cpuCabinet
   pattern). Each region's fields have an entry for every config boundary: real
   conditions for its own patches, type-compatible placeholders for the others
   (which have no faces in that region), and a coupled-wall entry for each
   `<region>_to_<neighbour>` patch that `splitMeshRegions` will create.
3. `Allrun`: `blockMesh`, `restore0Dir`, `splitMeshRegions -cellZones -overwrite`,
   then the solver. Each step stops the script on failure. With a single region,
   `splitMeshRegions` does nothing ("Only one region"), so the mesh is written
   straight into the region instead: `system/<region>/blockMeshDict` and
   `blockMesh -region <region>`, as in tutorial `jouleHeatingSolid`.

### stl mode

1. `system/blockMeshDict`: the domain box, cells = extent / `mesh.background_cell_size_m`
   (rounded), one patch per domain boundary.
2. `constant/triSurface/<boundary>.stl`: for each boundary that selects surfaces, its
   surfaces merged and scaled to metres, so snappyHexMesh makes one patch per boundary,
   named after it (as in blocks mode). Provenance records each input STL's SHA-256.
3. `system/snappyHexMeshDict`: castellate and snap, no layers; `locationInMesh` is the
   fluid's `point_inside_m` (with sealed fluids or solids, `locationsInMesh` lists
   every fluid and solid; 0.14.0); level per surface. Feature snapping is off for 2D cases
   (a domain one background cell thick with `empty` faces): snapping to where a surface
   meets the domain would bend the empty faces.
4. `Allrun`: blockMesh, snappyHexMesh, move the mesh into `constant/<fluid>/`,
   `restore0Dir`, checkMesh, which must report `Mesh OK`, then the solver.
5. With STL solids: each solid's STL must be closed (`open_edges` = 0); a point inside
   it, within the domain, is found by ray casting (0.10.0: of the candidate points
   inside, the one where the body is thickest, so it isn't in a thin fin that
   castellation loses; bodies thinner than the sampling grid, like a 1 mm sheet, are
   found by lines along each axis). A solid without an STL is seeded at its
   `point_inside_m` and gets no surface of its own. `locationsInMesh` lists every
   region, so snappyHexMesh makes a cellZone each (tutorial snappyMultiRegionHeater),
   and Allrun then runs checkMesh on the unsplit mesh (must be `Mesh OK`; 0.10.1),
   `restore0Dir`, `splitMeshRegions -cellZones -overwrite` and checkMesh on every
   region. A region passes if it is `Mesh OK`, or if its only failed check is
   skewness of at most 20 (0.10.1): once split, an interface face is a boundary face
   that checkMesh rates from one cell only, so a snapped one can read above 4 where the
   unsplit mesh is fine; every other face was covered by the unsplit check. 20 is
   snappyHexMesh's own `maxBoundarySkewness`. The accepted value is printed. (Don't
   name a region `unsplit`: its log would be overwritten.) Which regions touch is only known after meshing, so
   coupled-patch entries and outputs are written for every pair; outputs for pairs
   that don't touch are optional.
6. Domain-face conditions are written into every region's fields (a patch with no
   faces in a region is harmless). With solids, each domain boundary's T and Q are
   reported per region (`T_<boundary>_<region>`, `Q_<boundary>_<region>`, optional,
   Q = 0 where missing) and `Q_<boundary>` is their sum.
7. 3D: `surfaceFeatureExtract` runs first and snappyHexMesh snaps to its feature
   edges. Every region's meshed volume is reported as `V_<region>`, read from its
   checkMesh log (optional; no history, so no drift).
8. A domain face that lies entirely outside the fluid ends with no faces, and
   snappyHexMesh removes the patch (createPatch can't restore an empty one). Its
   outputs are optional: `Q` = 0, no `T`; the `T_` function object has `errors warn`.
9. Face groups (0.16.0): a solid's STL may hold several named solids (`solid <name>`
   ... `endsolid`), and `regions.<solid>.faces.<name>` gives that group of faces
   settings of its own: `emissivity`, which fvDOM takes per patch (`lookup`), so the
   faces need patches of their own. snappyHexMesh still sees the body whole (one
   `constant/triSurface/<solid>.stl`); each group is written as
   `constant/triSurface/<solid>_<group>.stl`. After the unsplit checkMesh, Allrun
   removes snappyHexMesh's faceZones (one per region pair from `locationsInMesh`:
   with `-useFaceZones` they would rename every interface `<a>_to_<b>_<a>_to_<b>`;
   tried in v2412), runs `topoSet -dict system/topoSetDict.faceGroups` (a faceZone
   `<solid>_<group>` per group: `searchableSurfaceToFaceZone`, the faces whose
   cell-to-cell line crosses the group's triangles; entries as v2412's
   searchableSurfaceToFaceZone.H and tutorial pisoFoam/RAS/cavity's topoSetDict), and
   `splitMeshRegions -cellZones -useFaceZones -overwrite`, which names a zone's faces
   between regions a and b `<zone>_<a>_to_<b>` (both sides) and leaves the rest
   `<a>_to_<b>` (checked in WSL on heated_cube with its top face as a group: 400 faces
   on the group's patches, the other 2000 on `cube_to_air`). Every region gets an
   entry for `<zone>_<region>_to_<nbr>` for every zone and neighbour, a copy of its
   `<region>_to_<nbr>` condition (contact resistance included): a group's faces lie on
   its solid, but a patch the mesh has and the fields lack stops the solver. A
   fluid's patch takes the group's emissivity where the group belongs to that
   neighbour, else the neighbour's own. Outputs keep their names: `T_<a>_to_<b>` is the
   area average over `<a>_to_<b>` and its groups' patches (surfaceFieldValue `names`,
   as tutorial reactingParcelFoam/verticalChannel), `Q_<a>_to_<b>` the sum of their
   wallHeatFlux rows. Cases without face groups are unchanged.
   A group's `goal` (0.18.0) makes it part of a surface goal (Flow Simulation's goal
   on faces): `T_mean_<goal>` and `T_max_<goal>` (surfaceFieldValue `areaAverage` and
   `max`, operations as v2412's surfaceFieldValue.H) over the patches of the solid's
   groups with that goal, on the solid's side, and `Q_<goal>`, their wallHeatFlux rows
   summed (into the solid). An orthotropic solid's `Q_<goal>` is read from each
   neighbour's side and summed (`Q_<goal>_from_<nbr>`, sign turned), as its interface Q
   (0.15.0); on face_emissivity_gap's isotropic run that sum equals the solid's own
   reading (tests). All optional (a group may have no mesh faces) and not watched by
   the settle watcher. A goal is on one solid; its name can't be a region's, a
   boundary's or hold `_to_`.
   A group's `power_W` (0.17.0) is a surface heat source (a heater film, a lumped
   part's footprint). OpenFOAM has no source on a coupled face, so the power goes into
   the solid's cells beside the group's faces: after the split, Allrun runs `topoSet
   -region <solid>` (`system/<solid>/topoSetDict`: patchToFace `patches` on the group's
   `<zone>_<solid>_to_<nbr>` patches, faceToCell `option owner`, setToCellZone; entries
   as v2412's patchToFace.H and faceToCell.H and tutorial simpleCar's topoSetDict), and
   `system/<solid>/fvOptions` gets a `scalarSemiImplicitSource` on that cellZone,
   `volumeMode absolute` (as tutorial cpuCabinet's `system/v_CPU/fvOptions`). A patch
   name the region lacks (a neighbour the group doesn't touch) is only a topoSet
   warning; a zone with no cells at all would drop the power silently, so Allrun stops
   ("found no cells beside its faces"). The power then sits half a cell inside the
   solid: the face runs about q dx / 2k cooler than the exact surface source and that
   much of the heat goes the other way (`face_source_wall`: predicted and measured
   alike, 0.0098 K and 2.04e-8 W of 7.5e-6 W at k 1 and 0.05 mm cells). Small for
   metals at usual cell sizes; refine the solid near the face where its k is low.
10. Sealed fluids (0.14.0): `open` domain faces and surfaces belong to the outside
   fluid only; in a sealed fluid's fields an open face is written as an adiabatic
   no-slip wall (if snappy leaves it any faces, the check below fails first), and it
   gets no open-face set-up (hydrostatic p, setExprBoundaryFields). Other domain-face
   conditions apply to it as to every region. Every fluid gets `pRefCell 0`,
   `pRefValue 0` (unchanged): it is what fixes a sealed fluid's pressure level. After
   checkMesh on the regions, Allrun reads `constant/<region>/polyMesh/boundary`: each
   sealed fluid must have 0 faces on every open patch and the outside fluid more
   than 0 in all, or it stops naming the region (a leaking seal or swapped seeds).

## Deviations from the tutorials, and why

| What | Tutorial | Here | Why |
|---|---|---|---|
| `residualControl` | `default 1e-20` (never stops) | config `run.convergence.residual` | stop when converged |
| `h` linear-solver tolerance | `1e-8` | residual × 1e-2 | the outer iterations, not the linear solver, set convergence |
| `useImplicit` on solid–solid walls | `true` (cpuCabinet) | not set | multiRegionHeater, the tutorial that uses contact layers, doesn't combine them with `useImplicit` |
| Contact resistance | arbitrary layers | one layer: thickness = R, kappa = 1 | gives exactly the configured R |
| `molWeight` | material-specific | 1 | unused by `hConst`/`rhoConst` solids |
| Fluid equation of state | `perfectGas`, absolute pressure ~1e5 Pa | `incompressiblePerfectGas` (pRef = ambient pressure, 1 bar if none); `p`, `p_rgh` gauge, starting at 0 | with absolute pressure the tiny buoyancy-driven pressure differences are lost to round-off: on heated_cavity `p_rgh` hit its iteration cap on 94 % of steps and the run was 80x slower, for the same Nu. Cost: a sealed volume doesn't pressurise as it heats (its mean density follows its mean temperature) |
| Region fields | `#includeEtc setConstraintTypes` | explicit `empty` entries | foamlib writes plain dictionaries; same effect |
| Fluid convection, `div(phi,U)` and `div(phi,h)` | `bounded Gauss upwind` | `bounded Gauss linearUpwind grad(U)` / `grad(h)` | first-order upwind adds numerical diffusion that biases heat transfer; verification compares with second-order benchmarks |
| Fluid `fvSolution` | regex key `"(U\|h\|k\|epsilon)"`, turbulence entries | separate `U`, `h` entries; no turbulence entries | laminar only; explicit keys |
| Fluid `pRefCell`/`pRefValue` | `0` / `100000` | `0` / `0` | gauge pressure (see equation of state) |
| Fluid laplacian and snGrad in stl mode | multiRegionHeaterRadiation: `uncorrected` | snappyMultiRegionHeater (bottomAir): `Gauss linear corrected`, `corrected` | snapped cells are non-orthogonal; `uncorrected` put annulus_conduction's heat flow 0.76 % high, `corrected` 0.04 % low. Blocks mode keeps `uncorrected` (orthogonal cells: no difference) |
| snappyHexMesh mesh quality | `#include "meshQualityDict"` (`#includeEtc caseDicts/meshQualityDict`) | the same values written out | foamlib writes plain dictionaries. Values identical in v2412's and v2512's etc file (v2512 checked on the Mac, 6 Dec 2026) |
| snappyHexMesh `maxLocalCells` | 100000 | 2000000, or `mesh.max_cells` (0.10.0) | serial runs only for now; equal to `maxGlobalCells` |
| snappyHexMesh `nSmoothPatch` in 2D | 3 | 0 | in a one-cell slab, smoothing beside coincident STL surfaces moved points out of the slab (composite_wall_stl lost 3 % of the heater); 3D keeps 3 |
| snappyHexMesh features | feature-edge file from surfaceFeatureExtract, level 1 | the same in 3D (every STL; level = the surface's max level); none in 2D | in 2D, snapping to where a surface meets the domain would bend the empty faces |
| `multiRegionFeatureSnap` | not set (false) | true when there are STL solids | edges shared by several regions; heated_cube's volume came out exact with it |

## Open boundaries

An `open` face lets air in and out to still ambient air at `physics.ambient` (its
temperature, and its density ρ_a = p M/(R T_a) at the reference pressure):

| Field | Condition | From |
|---|---|---|
| `U` | `pressureInletOutletVelocity` | chtMultiRegionFoam/externalSolarLoad (air) |
| `T` | `inletOutlet`, inflow at T_a | the same |
| `p_rgh` | `prghTotalPressure`, p0 = ρ_a g·x face by face | buoyantSimpleFoam/simpleCarSolarPanel; per-face p0 is ours |
| `p` | `calculated` | the same |

`prghTotalPressure` (v2412 source, read 7 Dec 2026) sets
p_rgh = p0 − ½ρ|U|² (inflow faces only) − ρ (g·x − ghRef), with ρ the density **at the
face**. With p0 = ρ_a g·x the static pressure on every open face is the ambient
hydrostatic pressure, whatever the temperature of the air crossing it. p0 is written
after meshing by `setExprBoundaryFields -region <fluid> -time 0` (it reads
`system/<fluid>/setExprBoundaryFieldsDict`; expression `ρ_a*(g_x*pos().x() + ...)`),
because stl-mode faces aren't known before snappyHexMesh. No `hRef` file: the solver
and the BC then both use gh = g·x (they compute ghRef the same way,
ghRef = g·(|g_i|/|g|)·hRef, so an `hRef` would also be consistent).

**Deviation:** the tutorials use a uniform p0 (`totalPressure`, `p0 $internalField`
in externalSolarLoad; `prghTotalPressure` in simpleCarSolarPanel, whose only open face
is horizontal). A uniform p0 gives p = ρ g·x with the *local* density: on
buoyant_channel, air warmed by conduction at the inlet's edges saw up to 1.8 Pa less
than the ambient pressure (Δρ g L), was drawn out downwards, and the carried heat came
out 2.8x too high (the mass flow was still right, +0.16 %). With the per-face p0 both
are within 0.3 %.

**Initial pressure (0.12.1).** The air starts as still ambient air: `p` = ρ_a g·x in
every cell, set by `setExprFields -region <fluid> -time 0` (reads
`system/<fluid>/setExprFieldsDict`, the same expression as p0; patch types and values
are left as they are). The solver starts p_rgh from p (`createFluidFields.H`: "Force
p_rgh to be consistent with p", p_rgh = p − ρ gh), so up to 0.12.0 the uniform initial
p = 0 started the air at p_rgh = −ρ g·x while the open faces held p_rgh = 0: a step of
ρ_a g H at the open faces (±4.5 Pa on a 0.85 m high domain). Still air has almost no
momentum diagonal in SIMPLE, and the first iterations turned that step into 1500 m/s,
p_rgh down to −146 kPa and, through ½|U|² in the energy equation, a negative
temperature at iteration 10 (an enclosure run, 7 Dec 2026). Started hydrostatically,
the same case moved at most 0.001 m/s in 12 iterations, with p_rgh within ±0.003 Pa.
The tutorials don't meet this: their p0 is uniform and equal to their uniform initial
p. Other schemes (cellLimited gradients, limited laplacian), `momentumPredictor no`
and closing the open faces were tried on the same case: only the closed box and the
hydrostatic start stayed sane.

Outputs per open boundary: `m_<name>` (mass flow out, `surfaceFieldValue` sum(phi)),
`H_<name>` (heat carried in by the flow, −Σ φ h: `weightedSum` of h with weight phi;
h is the solver's sensible enthalpy), `Q_cond_<name>` (conduction through it,
`wallHeatFlux`, which v2412 also evaluates on non-wall patches), and
`Q_<name>`, which the energy balance uses:
`Q_cond_<name>` + `H_<name>` + `H_amb_<name>`, where `H_amb_<name>` = h_a Σ φ (h_a the
ambient air's h, from the `m_` file), so the flow's part is −Σ φ (h − h_a), the heat
carried relative to ambient air (0.13.0). With radiation, the radiative part of
`Q_cond_<name>` (one iteration's: wallHeatFlux writes at write times only) is swapped
for its mean, + `Q_rad_last_<name>` + `Q_rad_<name>`.

**Steady means (0.13.0).** `m_`, `H_`, `H_amb_` and `Q_rad_` are read as means over the
last write interval (the settle window), not the last iteration: a plume through an
open face swings them from one iteration to the next. On an enclosure run the heat
carried out swung 17.46–18.15 W and the net mass flow ±2e-5 kg/s (0.5 W at h ≈ 25
kJ/kg from 298.15 K); the energy balance read 1.7 % at the last iteration with raw h
and 0.56 % with these means. Their drift is the mean over the interval against the
mean over its first half (as transient windows). `fixture` keeps these files' rows of
the last interval.

Not yet tried: an stl-mode open domain face with no fluid faces (snappyHexMesh drops
such a patch). `setExprBoundaryFields` names every open patch and will probably stop
the Allrun there; keep open faces where the fluid reaches them.

The energy balance leaves out one term of the solver's energy equation: the work
done against gravity, ρ U·g (the air's potential energy), ṁ g Δz for air rising Δz.
On buoyant_channel that is 1.2e-5 W (ṁ 2.4e-7 kg/s over 5 m), the case's whole 0.41 %
mismatch; on an electronics enclosure it is about 1e-5 of the heat.

## Inlets (0.23.0)

Flow Simulation's Flow Openings (Inlet Velocity, Inlet Mass Flow); `open` is its
Environment Pressure (total pressure for air coming in, static for air going out:
`prghTotalPressure`, which drops the ½ρ|U|² term where the flux leaves). An inlet's
patch gets, per field (keywords from v2412 tutorials, `~/of/tutorials` in WSL):

| Field | `velocity_inlet` | `mass_flow_inlet` | From |
|---|---|---|---|
| U | `surfaceNormalFixedValue`, `refValue uniform -speed` (negative: into the domain) | `flowRateInletVelocity`, `massFlowRate constant m` | adjointOptimisationFoam/topologyOptimisation/monoFluidAero/laminar/3DBox/losses/0.orig/U (refValue −10), simpleFoam/simpleCar; rhoPorousSimpleFoam/angledDuct/common/0.orig/U |
| T | `fixedValue` | `fixedValue` | buoyantSimpleFoam/comfortHotRoom/0.orig/T (inlet) |
| p_rgh | `fixedFluxPressure` | `fixedFluxPressure` | buoyantSimpleFoam/comfortHotRoom/0.orig/p_rgh (inlet) |
| p | `calculated` | `calculated` | as every patch here |

An inlet reports `m_`, `H_`, `H_amb_` and `Q_cond_` as an open face does (the heat it
carries in, relative to ambient air, is in the energy balance through `Q_<inlet>`), and
`p_<inlet>`: the face's mean gauge pressure (`surfaceFieldValue areaAverage(p)`), with
an open outlet at ambient the pressure the flow needs (Flow Simulation's surface goal
Static Pressure). Its T is fixed, so its temperature output isn't watched; nor is p
(the flows are). Rejected: an inlet without an open face (nothing holds the pressure
level), inlets with radiation in the air (its open-face treatment wasn't checked with a
fixed-T inflow), inlets on STL surfaces. Verified on `forced_channel` and
`forced_channel_mass` (plane Poiseuille flow). Not checked against v2512.

**External inlet fans (0.24.0).** `fan_inlet` is Flow Simulation's External Inlet Fan
(help "Create a Fan", `t/98.html`; curves "Define a Fan", `t/16.html`): still ambient air
drawn in, its total pressure raised by the fan curve's rise at the volume flow through the
face (`curve_m3_per_s_Pa`, linear between points; Flow Simulation's Total pressure
increase). Per field:

| Field | `fan_inlet` | From |
|---|---|---|
| p_rgh | `fanPressure`, `direction in`, `fanCurve { type table; values ((Q dp) ...); }`, `p0 uniform 0` | incompressible/pimpleFoam/RAS/TJunctionFan/0.orig/p (fanPressure, its `fanCurve` a csv `table` there); the inline `type table; values`: combustion/rhoReactingFoam/groundAbsorption/0.orig/T |
| U | `pressureInletOutletVelocity` | TJunctionFan/0.orig/U (its fan inlet); as `open` |
| T | `inletOutlet`, ambient | as `open` |

What fanPressure does was read from the v2412 source (`fanPressureFvPatchScalarField.C`,
`totalPressureFvPatchScalarField.C`): Q = Σφ/ρ for a mass flux; total pressure p0 + rise(Q)
(direction in), static p0 + rise − ½ρ|U|² on inflow faces. p0 0 on p_rgh: ambient air
drawn in has the ambient density, so p_rgh = p − ρ_a g·x is the rise over still ambient air
at any height (the open faces' p0 = ρ_a g·x on p is the same datum). Ambient T only (Flow
Simulation's fan takes the environment's); not with radiation in the air; needs an `open`
face. The fan's own flow (Q, m) is `m_<fan>`; `p_<fan>` its static gauge pressure.
Verified on `fan_channel`. Not checked against v2512; in particular the inline `values`
form of `fanCurve` (v2412 reads a `Function1` there: `table` with `values` is its inline
form, read by this run).

**Perforated plates (0.25.0).** `perforated_plate: { loss_coefficient: K }` on an `open` or
`fan_inlet` condition is Flow Simulation's Perforated Plate (help "Perforated Plates",
`t/6g.html`: "an integral model of a thin plate (modeled as infinitely thin)", on
Environment Pressure openings or fans only; "Perforated Plate's Properties", `t/2s.html`)
with Complex holes: its Loss coefficient "regards to the resistance of the perforated plate
to incoming flow", so Δp = K ρ U²/2 for the velocity U through the face. Its Round,
Rectangular and Regular Polygon holes work the loss out from the free area ratio and a
Reynolds number by a relation the help doesn't give: not built (give K).

Built as a porous baffle one cell (the region's block cell; in stl mode the background cell)
inside each face of the boundary, across the whole face, in the region whose face it is (stl
mode: the outside air):

| Piece | Entries | From |
|---|---|---|
| system/<fluid>/createBafflesDict | `internalFacesOnly true`; per plate `type searchableSurface; surface plate; origin; span` (span 0 along the face's normal), `patches { master { name <b>_plate_<face>_half0; type cyclic; neighbourPatch ...; patchFields { p_rgh {...} } } slave {...} }` | multiphase/interFoam/RAS/damBreakPorousBaffle/system/createBafflesDict |
| p_rgh on both halves | `porousBafflePressure`, `patchType cyclic`, `D 0`, `I K`, `length 1`, `uniformJump false`, `jump uniform 0`, `value uniform 0` | damBreakPorousBaffle (and damBreakLeakage/0.orig/p_rgh); entries and their meaning in v2412's porousBafflePressureFvPatchField.H |
| Allrun | `createBaffles -region <fluid> -overwrite` once the region's mesh and 0/ exist; stops if a plate has no faces | damBreakPorousBaffle/Allrun; `-region` as basic/chtMultiRegionFoam/2DImplicitCyclic (system/rightFluid/createBafflesDict) |

v2412's `porousBafflePressureFvPatchField.C`: the jump is −sign(Un)(D ν + I |Un|/2) |Un|
length, times ρ for a pressure in Pa, face by face with `uniformJump false`; Un from the
mass flux over ρ. So the plate drops K ρ Un²/2 for flow either way through it, and the
other fields see a plain cyclic. createBaffles warns "Setting field on boundary faces to
zero": the new faces' values, which a cyclic works out itself.

Tried first: one cell layer of explicit porosity at the face (fvOptions
`explicitPorositySource`, DarcyForchheimer f = K/t along the normal). perforated_column's
first run: the face fluxes right, but the cell-centred velocity in and before that cell
swung by up to 8 % (the flux interpolation across a jump in the resistance), and the drop
came out 22 % low. A baffle's jump is in the face flux itself: exact on that column.

Not checked against v2512. With radiation in the air the baffle is transparent (a cyclic
for the rays too).

## Outputs

Every case reports, through function objects in `system/controlDict`:

| Output | Function object | Column |
|---|---|---|
| `T_max_<region>`, `T_mean_<region>` | `volFieldValue` (max, volAverage) | `max(T)`, `volAverage(T)` |
| `T_<patch>` for each non-empty external patch and each interface side | `surfaceFieldValue` (areaAverage) | `areaAverage(T)` |
| `Q_<patch>` for the same patches | `wallHeatFlux` (one per region, `Q_<region>`), at write times | `integral`, row for the patch |
| `m_<b>`, `H_<b>`, `Q_cond_<b>` for each open boundary (see Open boundaries) | `surfaceFieldValue` sum / weightedSum; `wallHeatFlux` | `sum(phi)`, `weightedSum(h)` (× −1), `integral` |
| `Q_rad_<b>` for each open boundary, with radiation (0.12.0): the radiative part of `Q_cond_<b>`, not added again | `surfaceFieldValue` areaIntegrate of `qr` | `areaIntegrate(qr)` (× −1) |
| `H_amb_<b>` (0.13.0): h_a Σ φ, the ambient air's enthalpy flux out; `Q_rad_last_<b>`, with radiation: `Q_rad_<b>`'s last value with the sign undone (parts of `Q_<b>`, see Open boundaries) | the `m_<b>`, `Q_rad_<b>` files | `sum(phi)` (× h_a), `areaIntegrate(qr)` |

Cut plots (0.19.0): `plots.planes` (name, `normal` x/y/z, `at_m`) adds one `surfaces`
function object per region, `plots_<region>` (`libs (sampling)`, `writeControl onEnd`,
`sampleScheme cell`, a `cuttingPlane` per plane with `interpolate false`, legacy ASCII
`vtk`, field T), copied from the v2412 headers and tutorials' `surfaces` entries (not
yet checked against a v2512 tutorial). They write
`postProcessing/plots_<region>/<time>/<plane>.vtk` once, at the end of the run (also
when the settle watcher stops it: `stopAt writeNow`, tried in WSL); a region the plane
misses writes no file. Each cut face holds its cell's own T (no interpolation), so a
value is the cell centre's, up to half a cell's gradient from the T on the plane
itself. `foamtools plot <case>` draws them as PNGs (one colour scale for all planes);
`results --json` draws them into `<case>/plots` and lists them for the SOLIDWORKS
add-in. Checked in WSL (v2412): composite_wall_stl's two planes against the exact
profile (in-plane 1.4e-3 K, the cell across at its centre to 1e-4 K; the test pins
both), and heated_cube on 4 processes: each plane's faces from both regions cover the
domain's 3600 mm2 cross-section to 0.007 %, so the processors' pieces are merged.

Confirmed on the Mac (composite_wall): files land in
`postProcessing/<region>/<function object>/0/`; `wallHeatFlux` works on solid
regions, and its sign is **positive into the region**.

## Transient runs (0.11.0)

`run.transient` (instead of `run.iterations`) builds a chtMultiRegionFoam case, from
tutorial chtMultiRegionFoam/snappyMultiRegionHeater (checked in v2412; v2512 still to
check): Euler in time, PIMPLE (`nOuterCorrectors 1`), `hFinal` solvers, `maxDi`
(and `maxCo`) with `adjustTimeStep`, `writeControl adjustable`, and every output
written each time step. Deviations (template.py): spatial schemes as the steady
recipe's, without `bounded` (steady-only); linear-solver tolerances two orders below
`run.convergence.residual` as in steady runs, so slow changes per step aren't frozen.

Results (`results`, `verify`, `fixture`, studies) are means over the averaging window
[`average_from_s`, `end_time_s`], each row weighted by its time step (the value at
t_i holds over the step ending at t_i, as implicit Euler integrates it). Each region
also reports `dTdt_<region>`, its mean temperature's rate of change over the window,
and the energy balance counts the heat stored, Σ ρ cp V dT/dt (V: the box, or the
meshed volume in stl mode): in = out + stored. verify's drift is the window mean minus
the first half's mean; an expected value that is the mean of something still changing
is marked `stationary: false` in expected.yaml and has no drift test. `fixture` keeps
block means of the window rows (window means and rates reproduce exactly).

`start_from: <case>` maps a finished case's latest fields (the sibling folder
`../<case>`, same regions and patches) onto this one at time 0 with
`mapFields -consistent`, after meshing and before open faces' p0 is set.

**Fluids are rejected** (7 Dec 2026, v2412 and v2512 alike). On buoyant_channel run
as a transient (dictionaries from the tutorial as above, nCorrectors 2):
- from cold (still air at ambient) the run diverged within 5 steps, first time step
  1e-3 s or 1e-5 s: heating the whole 5 m wall layer at once must push the expanded
  air out of the 5 mm ends, and the p_rgh solve needed 1000 iterations without
  converging (GAMG and PCG alike; the steady run's first solves take 4);
- warm-started from the converged steady run (mapFields worked), stable at Courant
  0.68 but the p_rgh initial residual rose from 0.01 to 0.4–0.6 within about 0.3 s,
  each solve took hundreds to 1000 GAMG iterations, and by 1 s the outlet mass flow was
  2–3 % low with inlet and outlet differing by 1–3 % (tolerance 1 %). The same on the
  Mac (p_rgh 0.6, Ux 0.9 at 3.9 s; 0.007 s of flow per second, 4.6 h to go);
- unchanged with p_rghFinal relTol 0.001 (fast solves, same degradation), with 3
  outer correctors, and worse with `perfectGas` and absolute pressure (the tutorials'
  combination): the mass flow swung 1.4–2.5e-7 kg/s and the inlet flow reversed.
The cause isn't found. The channel is an extreme mesh (5 m by 5 mm, cells 10:1); a
box-shaped domain may behave, but nothing verifies it. The fluid dictionaries stay in
template.py for that work.

## Radiation (0.12.0)

`physics.radiation: {model: fvDOM}` makes each fluid region radiate: surface-to-
surface radiation through transparent air, solved by the finite-volume discrete
ordinates method. No v2512 tutorial couples fvDOM across regions, so it is built from
two (checked in v2412; v2512 still to check):

| Piece | From |
|---|---|
| `constant/<fluid>/radiationProperties`: `fvDOM`, `nPhi 3`, `nTheta 5`, `tolerance 1e-3`, `maxIter 10`, `solverFreq 10` (`n_phi`, `n_theta`, `solver_freq` override nPhi, nTheta, solverFreq) | buoyantSimpleFoam/hotRadiationRoomFvDOM |
| `boundaryRadiationProperties`: `lookup` per patch, emissivity = absorptivity, transmissivity 0 | the same |
| `0/<fluid>/IDefault`: `greyDiffusiveRadiation` on every patch (value σT₀⁴/π, not 0: see below) | the same |
| fvSolution `Ii` (GAMG, maxIter 5; tolerance: see below), relaxation `"ILambda.*" 0.7`; fvSchemes `div(Ji,Ii_h) bounded Gauss linearUpwind grad(Ii_h)` | the same |
| Coupled walls: `qr qr` on the fluid side, `qrNbr qr` on the solid side; `absorptionEmissionModel none` in the air | chtMultiRegionSimpleFoam/multiRegionHeaterRadiation |

Emissivities: a solid's `regions.<solid>.emissivity` sets every face it shows the
air (required for each solid that may face a fluid: its neighbours in blocks mode,
every solid in stl mode, as which regions touch is known only after meshing); a fluid
`wall` boundary's `emissivity` (required); `open` faces are black (1) and radiate at
their own face temperature, ambient where air enters. `wallHeatFlux` on a fluid's
walls includes the radiative flux qr (radiating_gap: the air side of a coupled wall
matched the heat through the solid to 1e-10 W), so walls need no extra output. It does
the same on open faces: `Q_cond_<b>` includes the radiation through the face
(radiating_channel). `Q_rad_<b>` reports that radiative part on its own and is **not**
added into `Q_<b>` (it was at first, and the balance came out 9 % out).

**Adiabatic walls (0.13.0).** A fluid `wall` with no `T_K` (and an stl-mode `adiabatic`
face, and stray STL-solid patches) gets `externalWallHeatFluxTemperature`, `mode
flux`, `q uniform 0`, `kappaMethod fluidThermo` (as cpuCabinet's adiabatic fluid walls)
plus `qr qr`: v2412 source, flux mode sets κ ∂T/∂n = q + qr, so the wall gives back
by conduction the radiation it absorbs and its net heat is zero. Up to 0.12.2 these
walls were `zeroGradient` and kept what they absorbed (an enclosure's adiabatic
mounting wall: 0.18 W of 25 W; reradiating_walls: 4.7e-4 W each on ~0.013 W). No
v2412 tutorial sets `qr` on this condition; verified on reradiating_walls.

**qrRelaxation 0.002 (0.13.2).** fvDOM solves every `solverFreq` iterations, so the
wall conducts a lagged qr: a fixed flux for 10 iterations. Beside coarse cells the air
can't carry it (a wall's radiative conductance 4εσT³ ≈ 8 W/(m² K) against k/d of still
air ≈ 3 for a 20 mm cell, less across a cavity): the air over- or under-heats, the
wall's emission overshoots the other way at the next ray solve, and the swing grows.
An enclosure floor in 12 mm cells swung x −2.2 per ray solve and reached negative T at
iteration 51; reradiating_walls_coarse (20 mm cells) at iteration 11. `qrRelaxation`
(v2412 source: qr = lerp(qrPrevious, qr, qrRelaxation) at each update, from
qrPrevious 0) damps it. Chosen on two coarse cavities (local v2412): 1 crashed both;
0.02 crashed the 200 mm one; 0.01 and 0.005 left a swing of 1e-4–5e-4 W (a slow
oscillation, period ~8000 iterations, at 0.005); 0.002 converged both exactly (1e-17
W, balance 1e-15) in ~7700 iterations. Converged, the damped qr equals fvDOM's, so the
answer doesn't change. Cost: the wall catches up over ~500 iterations;
reradiating_walls settles at 7736 iterations instead of 3949.

**Ray solver tolerance (0.13.0).** `Ii`'s tolerance is `run.convergence.residual` x
1e-2, as the fluid's other solvers (0.8.0), not the tutorial's 1e-4. At 1e-4 each ray
stopped iterating once its normalised residual dipped below it ("No Iterations 0" at
9.4e-5) and froze unconverged: the radiation leaving reradiating_walls' walls summed to
2.6e-3 of the heat instead of zero. Cost: radiating_channel took 154 s against 133 s
(more ray solves run their 5 iterations). In 1D cases the rays parallel to the walls
carry nothing across the gap and never converge (radiating_gap: residual 0.29 after 5
iterations every solve); harmless, they meet no wall face.

**Initial intensity (0.13.1).** `IDefault`, internal field and patch values, is the
black-body intensity of the initial temperature, σT₀⁴/π (T₀ the ambient, else as
the T fields), not the tutorial's 0. Every ray starts as a copy of `IDefault` (v2412
radiativeIntensityRay.C), and every region, wall and open face starts at T₀, so the
rays start in equilibrium with the initial fields: qr = 0 at the first iteration. From
0 the enclosure starts dark, and one fvDOM call (10 sweeps) doesn't build up what
low-emissivity walls reflect: for ~40 iterations every wall emits more than it receives
(an enclosure's adiabatic mounting wall: 151 W net at iteration 1, 34 W at 21, about
1 W at 41, on a 25 W heat load). zeroGradient walls ignored that; 0.13.0's adiabatic
walls conduct their qr, drew 151 W out of still air and stopped the run at iteration 5
(negative T).

**Deviations:**
- `Ii` tolerance, adiabatic walls (with `qrRelaxation`) and initial intensity, above.
- hotRadiationRoomFvDOM's medium absorbs (`constantAbsorptionEmission`, 0.5 1/m);
  the air here is transparent (`none`), as multiRegionHeaterRadiation's air.
- Interface emissivities are `lookup` entries in the fluid's
  boundaryRadiationProperties (one per patch, from the solid's emissivity), not
  multiRegionHeaterRadiation's `opaqueDiffusive`/`solidAbsorption`, which reads them
  from a radiation model in each solid: one place for each value, no radiation files
  in solids.
- Open faces are black at the face temperature rather than an environment
  temperature: still ambient air is where the open face leads. A
  `physics.radiation.environment_T_K` different from ambient is rejected.

A solid-only case ignores `physics.radiation` (as before 0.12.0; radiation from a
solid's outer face to ambient is the convective condition's `emissivity`).
`viewFactor` is rejected: its matrix grows with the square of the surface faces.

Cost: fvDOM solves one intensity per ray, 4 nPhi nTheta in 3D (60 with the
defaults), 4 nPhi in 2D (12: radiating_channel) and 2 in 1D (radiating_gap), each
with a cell field, every `solverFreq` iterations.

## Known issues

- **An STL face lying on a domain face takes it from the boundary.** snappyHexMesh
  gave the domain face the STL's own patch (named after the solid, adiabatic: see
  0.10.1), so a fixed-temperature boundary there vanished without a message (found
  building `face_emissivity_gap`, whose wall B first ended exactly at the domain's
  x+ face: every temperature 400 K). Let bodies run past the domain where they meet
  it, as composite_wall_stl's do; `geometry import`'s mounting face does not yet
  (it puts the domain at the bodies). To do: a check after meshing that each
  heat-carrying domain boundary kept its faces.

- **Air that only conducts converges slowly.** The fluid `h` equation is
  under-relaxed (0.7, from the tutorial); without flow that behaves like a small
  pseudo-time-step. `air_gap` needed about 9000 iterations, and at 3000 it was 0.6 %
  out of balance with residuals near 1e-5. Small residuals don't prove convergence:
  check the energy balance, and the outputs' change between writes.

- **`residualControl` doesn't stop runs** (solid-only, and also the fluid case
  heated_cavity, whose residuals were all below 1e-6 from iteration 3260 of 5000). On composite_wall the residuals
  fell below the 1e-8 target at iteration 24 but the solver ran all 2000 iterations.
  Harmless for small cases; for large ones set `run.iterations` with care. To fix:
  a `runTimeControl` function object on the outputs, after checking its v2512 syntax.

## Verification

| Problem | Tests | Status |
|---|---|---|
| `composite_wall` | conduction, volumetric source, contact resistance, fixed T, adiabatic | **verified** 5 Dec 2026 |
| `heated_cavity` | laminar buoyant fluid, no-slip walls, fixed-T and adiabatic walls on a fluid, `wallHeatFlux` in a fluid (de Vahl Davis 1983, Ra = 1e4) | **verified** 5 Dec 2026 (0.2.0): Nu +0.23 % |
| `air_gap` | solid-to-air and air-to-solid coupled walls (conduction, gravity off), `wallHeatFlux` on coupled fluid patches, balance across three regions | **verified** 5 Dec 2026 (0.2.0): within 0.0005 K |
| `conjugate_cavity` | heat carried by moving air across a coupled wall: thick conducting wall (Kr = 1) on a buoyant cavity (Kaminski & Prakash 1986, Ra = 7e4) | **verified** 5 Dec 2026 (0.2.0): Nu +0.35 % |
| `annulus_conduction` | stl mode: snappyHexMesh on curved STL surfaces, surfaces as boundaries, 2D slab, vanishing domain patches | **verified** 6 Dec 2026 (0.3.0): heat flow −0.04 % |
| `heated_rod` | STL solid region (cellZone, split), heat source in a snapped solid, curved solid-air interface | **verified** 6 Dec 2026 (0.3.0): within 0.004 K |
| `conjugate_cavity_stl` | STL solid on domain faces (conditions on every region, Q summed), buoyant flow in stl mode | **verified** 6 Dec 2026 (0.3.0): Nu identical to the blocks version |
| `buoyant_annulus` | buoyant flow along curved snapped walls (Kuehn & Goldstein 1976, Ra_L = 1e4); stopping once settled | **verified** 6 Dec 2026 (0.3.0): K_eq 1.9793, within 0.07 % of Yuan et al.; (0.5.0) stopped itself at 4628 of 5000, K_eq 1.9797 |
| `composite_wall_stl` | contact resistance between two STL solids with coincident faces, solids-only stl case | exact (0.4.0) |
| `heated_cube` | 3D stl: refinement, feature-edge snapping on a sharp-edged solid cutting the background cells, meshed volumes, energy through a 3D snapped interface; parallel (4 processes) | **verified** 6 Dec 2026 (0.3.0): volume exact to 4e-8, heat −0.004 % |
| `convective_slab` | heat-flux wall, convective wall (h, T_ambient), balance with boundary inflow | **verified** 5 Dec 2026 (0.1.1) |
| `radiating_slab` | convective wall with emissivity (radiation to ambient) | **verified** 5 Dec 2026 (0.1.1) |
| `annulus_conduction_gci` | mesh study, stl mode (2D slab kept one cell): `annulus_conduction` at 1.0, 0.667, 0.444 mm; GCI against the exact heat flow | **not accepted** (0.8.0, local v2412 and Mac v2512): criterion 5 fails (Q_ext +0.018 % vs fine +0.007 %); p = 2.93, exact inside the GCI band (0.0134 %). Two wall errors of opposite sign; see its README |
| `composite_wall_fill` | a solid with no STL (`point_inside_m`), between two STL solids; its coupled walls and meshed volume (exact 1D) | **verified** 7 Dec 2026 (0.10.0, local v2412 only): faces within 2e-6 K, heat exact, volumes exact. Mac (v2512) not yet |
| `buoyant_channel` | `open` boundaries: flow driven only by the hydrostatic pressure the open faces impose; heat carried out through open faces; balance including them (exact fully developed chimney flow, El = 0.11) | **verified** 7 Dec 2026 (0.9.0, local v2412 and Mac v2512): m +0.29 %, Q +0.29 % (tolerance 1 %); 0.12.1 (hydrostatic start, local v2412): m +0.29 %, Q +0.29 %, balance 4.1e-3, settled at 2057 iterations |
| `transient_slab` | `run.transient` on a solid: transient dictionaries, adjustable time step (maxDi), window means, `dTdt_`, heat stored in the balance (exact series solution, window 20–200 s) | **verified** 7 Dec 2026 (0.11.0, local v2412): faces and mean within 7e-4 K (tolerance 0.01 K), heat out and stored within 1e-6 W (2e-4 W), balance 1.9e-8. Mac (v2512) run by the user, not yet read |
| `radiating_gap` | radiation (fvDOM) between two grey solids across transparent air: per-solid emissivities, `qr`/`qrNbr` across coupled walls, wallHeatFlux on fluid walls including radiation (exact: grey parallel plates in series with conduction) | **verified** 7 Dec 2026 (0.12.0, local v2412): faces within 1.4e-5 K (tolerance 0.05 K), heat within 2.8e-7 W (1e-4 W), balance 3.5e-8; also on 2 processes, same digits. **Mac (v2512) 7 Dec 2026, 0.13.3: VERIFIED, identical to the local run in every printed digit.** |
| `radiating_channel` | radiation through `open` faces: black at their face temperature, `Q_rad_<b>` sign and size (buoyant_channel with black walls; exact net radiation out of the inlet) | **verified** 7 Dec 2026 (0.12.0, Mac v2512): m and Q_carried +0.29 % (1 %), radiation ratio 1.000006 (0.01), balance 3.8e-3 after the Q_rad double count was fixed; 0.12.1 (local v2412): same to 4 digits, balance 3.8e-3, settled at 2359 iterations; 0.13.0 (local v2412, means, converged rays): same to 6 digits, balance 3.8e-3. **Mac (v2512) 7 Dec 2026, 0.13.3: VERIFIED, ratio 1.00000602, m and Q_carried +0.29 %, balance 3.81e-3, settled at 2757 iterations.** |
| `reradiating_walls` | adiabatic walls of a radiating fluid give back what they absorb (net heat zero); fixed-T fluid walls exchanging radiation in 2D; ray convergence (balance) | **verified** 7 Dec 2026 (0.13.0, local v2412): Q_top, Q_bottom ~1e-20 W (tolerance 1e-5 W), T_top − T_bottom 0 (0.01 K), balance 9.8e-7 (1e-3). With 0.12.2's walls: −4.7e-4 W each, FAIL. 0.13.2 (qrRelaxation): Q ~2e-12 W, balance 3e-8, settled at 7736 iterations. **Mac (v2512) 7 Dec 2026, 0.13.3: VERIFIED, Q_top, Q_bottom 1.7e-11 W, balance 4.2e-8.** |
| `reradiating_walls_coarse` | the same 10x larger in 10 x 10 cells: adiabatic radiating walls beside coarse cells stay stable (damped qr) | **verified** 7 Dec 2026 (0.13.2, local v2412): Q_top, Q_bottom ~1e-16 W (tolerance 1e-4 W), T_top − T_bottom 0 (0.01 K), balance 1.2e-15 (1e-3). 0.13.1 (undamped): negative T at iteration 11. **Mac (v2512) 7 Dec 2026, 0.13.3: VERIFIED, Q ~1e-16 W, balance 9.3e-16.** |
| `sealed_cavity` | two fluid regions in stl mode: a sealed cavity (conjugate_cavity_stl) beside open air behind an insulating cap; an open face skipped by the sealed air, its own pressure reference, domain faces still applying to it; the Allrun's sealed check | **verified** 8 Dec 2026 (0.14.0, local v2412): Nu_hot 2.08750, Nu_cold 2.08723 (2.08 ± 0.062; conjugate_cavity_stl 2.08735 / 2.08767), balance 6.2e-5. **Mac (v2512) 9 Dec 2026, 0.15.0: VERIFIED, the same digits.** |
| `orthotropic_wall_stl` | an orthotropic STL solid (k 150/100/15, heat along z): `constAnIso` transport, the coupled wall's `directionalSolidThermo`, its heat flows read from the neighbour (exact 1D, composite_wall's solution with k_z) | **verified** 8 Dec 2026 (0.15.0, local v2412): faces within 6e-7 K, heater mean +3.5e-3 K (tolerance 0.01 K), heat −4e-11 W (3.1e-5 W), balance 1.3e-8. With `solidThermo` at the contact: 121 K off. **Mac (v2512) 9 Dec 2026, 0.15.0: VERIFIED, the same digits.** |
| `orthotropic_radiating_gap` | orthotropic solids beside a radiating fluid: `directionalSolidThermo` on `turbulentTemperatureRadCoupledMixed` walls with the air's `qr`, their heat read from the air's side (radiating_gap with each wall's gap-side half orthotropic, k_x unchanged: radiating_gap's exact solution) | **verified** 8 Dec 2026 (0.15.0, local v2412): faces within 1.4e-5 K (tolerance 0.05 K), heat within 2.8e-7 W (1e-4 W), balance 3.4e-8: radiating_gap's digits. With \|k\| in the orthotropic halves: 1.7 K off. **Mac (v2512) 9 Dec 2026, 0.15.0: VERIFIED, the same digits.** |
| `whitebody_gap` | a solid face at emissivity 0 (a white body, Flow Simulation's Whitebody wall) beside a radiating fluid: written as 0, reflects all it receives, no net radiation (radiating_gap with B's face at 0: exact, conduction alone) | **verified** 8 Dec 2026 (0.15.0, local v2412): faces within 6e-7 K (tolerance 0.05 K), heat within 1.2e-9 W (1e-4 W), radiation 1.1e-9 W, balance 8.7e-8. B black or at 0.6: 3.5 / 2.3 K off. **Mac (v2512) 9 Dec 2026, 0.15.0: VERIFIED, the same digits.** |
| `face_emissivity_gap` | face groups (0.16.0): radiating_gap from STL bodies in stl mode (1D), A's gap face a group at 0.8 against A's own 0.3, A's back face a group carrying a contact resistance to A's other half (every face of A's interfaces on group patches), B's gap face at B's own 0.6 beside a group (beyond the domain, no faces) at 0.05; topoSet, `-useFaceZones`, outputs over the pieces (exact: radiating_gap with the resistance in series) | **verified** 9 Dec 2026 (0.16.0, local v2412): faces within 1.6e-5 K (tolerance 0.05 K), heat within 1.7e-10 W (6.25e-8 W), balance 3.7e-8. Without the face groups (run): A's gap face 1.39 K off, heat 232 x the tolerance. Mac (v2512) not yet. 0.18.0 (WSL, 9 Dec 2026): VERIFIED, the same digits; goals on the gap face (T 1.6e-5 K, Q 1.6e-10 W) and the back face (8.9e-6 K, 1.6e-10 W). |
| `face_source_wall` | a surface heat source on a face group (0.17.0): two STL walls (k 1 and 10) between fixed temperatures, 3000 W/m2 on A's face against B; topoSet's zone beside the group's patch, the cellZone fvOptions entry, heat in counted in the balance (exact 1D; controls: no source, the power spread through A: 31-63 x the K tolerance) | **verified** 9 Dec 2026 (0.17.0, local v2412; 0.18.0 the same digits, with the heater's goal: T mean and max 9.8e-3 K low, Q 2.04e-8 W, the same shift): interface 9.8e-3 K low (tolerance 0.05 K), heat split 2.04e-8 W (1e-7 W), heat generated 5e-14 W (7.5e-9 W), balance 5.4e-9: each the half-cell shift predicted (`analytic.py --layer`). The split's first tolerance, 7.5e-9 W, left that shift out and failed by it; widened after the run (its README). **Mac (v2512) 9 Dec 2026, 0.17.0: VERIFIED, the same digits.** |
| `two_resistor_stack` | two-resistor components (0.21.0): a chip (junction k 1000, 20 kW/m2) between a board and a lid (k 1e4: isothermal across) beside a filler (k 1), 2D stl; theta_jc and theta_jb as resistance layers on the top and bottom groups (theta x the STL area), the side against the filler adiabatic (exact: two 1D columns) | **verified** 10 Dec 2026 (0.21.0, local v2412): Tj max 9.0e-5 K and mean 7.5e-5 K low (tolerance 0.01 K), the split 1.7e-8 W (8e-6 W), side 0 W, filler 4.5e-5 K, balance 1.1e-10. Control (the same faces as contact resistances, the side bare): Tj 7.87 K low, 4.2e-3 W through the side. Mac (v2512) not yet. |
| `convective_faces` | heat transfer coefficients (0.22.0): a 2D stl stack of air (h 50 to 300 K on its bottom domain face, fluidThermo), a slab (k 10, 1000 W/m2) whose top face group loses heat through h 30 to 300 K and is adiabatic to the cap above, and a cap (k 5, 500 W/m2; h 100 to 310 K on the top domain face, solidThermo); exact: 1D layers | **verified** 9 Dec 2026 (0.22.0, local v2412): temperatures within 1.7e-4 K (tolerance 0.01 K; the predicted half-cell offsets g dx2/8k), heat flows 1e-13 W (1e-6 W), cap-slab 0 W, balance 0. Control (the group without h): cap 6.39 K high, 0.63 mW into the cap. Mac (v2512) not yet. |
| `forced_channel` | velocity inlet (0.23.0): air blown at 0.05 m/s into a heated 2D channel (5 mm x 1 m, plates 310 K, Re_Dh 32) and out through an open face, no gravity; `p_inlet` (exact: plane Poiseuille + Chen's entrance K) | **verified** 10 Dec 2026 (0.23.0, local v2412): m −2.6e-13 kg/s (tolerance 2.9e-10), Δp −0.34 % (1 %), Q carried −2.8e-9 W (2.9e-6 W), balance 5.1e-6. Mac (v2512) not yet. |
| `forced_channel_mass` | mass-flow inlet (0.23.0): forced_channel at 2e-7 kg/s, plates 320 K (Re_Dh 22) | **verified** 10 Dec 2026 (0.23.0, local v2412): m exact (2e-10), Δp −0.33 % (1 %), Q carried −1.3e-10 W (4e-6 W), balance 4.9e-6. Mac (v2512) not yet. |
| `fan_channel` | external inlet fan (0.24.0): forced_channel's inlet a fan drawing ambient air in along a 3-point curve (0.9 Pa at no flow); the flow where the curve meets the channel | **verified** 10 Dec 2026 (0.24.0, local v2412): m +0.20 % (tolerance 1 %), Δp −0.26 % (1 %), Q carried +0.20 % (1 %), balance 8.2e-5. Mac (v2512) not yet. |
| `heat_pipe_bar` | a heat pipe as Flow Simulation's (no recipe change: the choices render it as k 50000 and a contact resistance at its heat-in face): heater, 2 K/W, a 100 mm pipe, sink at 323.15 K, 1D along z; a 250x conductivity contrast | **verified** 10 Dec 2026 (0.25.0, local v2412): every temperature exact to the printed digits (tolerance 0.01 K; the pipe's drop and the contact's jump 1.000 K each), heat −1e-9 W (5e-3 W), balance 2.0e-9. Mac (v2512) not yet. |
| `perforated_column` | perforated plate (0.25.0): air blown along a 1D column (2 m/s) out through an open face behind a plate of loss coefficient 2.5; Δp = 2.5 ρU²/2 exactly | **verified** 10 Dec 2026 (0.25.0, local v2412): Δp −5.0e-6 Pa (tolerance 5.6e-4 Pa), m −2.0e-12 kg/s (2.25e-10), balance 1.2e-9. The plate as one cell of explicit porosity (first run): −22 %, NOT VERIFIED (section Inlets). Mac (v2512) not yet. |
| `heated_cavity_gci` | mesh study, blocks mode: `heated_cavity` at 40², 60², 90²; GCI against Hortmann et al. 1990 (Nu 2.2448) | **accepted** (0.8.0, local v2412 and Mac v2512): p = 1.98, Nu_ext 2.24517 (+0.016 %), GCI 0.136 % |

**0.8.0 rerun** (7 Dec 2026, local v2412; fluid solver tolerances changed, solid-only
cases unaffected): all eight fluid problems VERIFIED again. annulus_conduction Q
+0.003 %, energy balance 1.1e-7; heated_cavity Nu 2.24824; conjugate_cavity and
conjugate_cavity_stl Nu_hot 2.08735 (identical to 7 digits); buoyant_annulus K_eq
1.9797; heated_cube Q −3.6e-9 W; heated_rod Q −6.6e-10 W; air_gap within 1e-6 K,
balance 7.6e-8. **Confirmed on the Mac** (v2512, 7 Dec 2026): all eight VERIFIED and
both studies identical to local in every printed digit; heated_cavity differs in the
5th digit because it stopped itself once settled (3634 of 5000 iterations; Nu_cold
2.24831), and buoyant_annulus in the 7th (K_eq_outer 1.97968145 against 1.97968173:
4 MPI processes, Open MPI on the Mac and MPICH locally).
## Changelog

- 0.25.0 (10 Dec 2026): perforated plates on `open` and `fan_inlet` faces (section
  Inlets): a porous baffle (createBaffles, porousBafflePressure) one cell inside the face.
  New problem `perforated_column`. Other cases identical to 0.24.0 apart from the version
  (no existing case has a plate); their foamtools.json lists `perforated_plate: null` on
  open boundaries.

- 0.24.0 (10 Dec 2026): external inlet fans: `fan_inlet` with a fan curve (section
  Inlets): fanPressure on p_rgh. New problem `fan_channel`. Other cases identical to
  0.23.0 apart from the version (no existing case has a fan).

- 0.23.0 (10 Dec 2026): forced convection, first slice: `velocity_inlet` and
  `mass_flow_inlet` conditions on fluid faces (section Inlets), each reporting `p_<name>`
  besides the open faces' flows; their T is fixed (not watched). New problems
  `forced_channel` and `forced_channel_mass`. Other cases identical to 0.22.0 apart from
  the version (no existing case has an inlet).

- 0.22.0 (9 Dec 2026): heat transfer coefficients. `convective` on stl domain faces
  (before: solids in blocks mode only), written for each region touching the face with
  its own `kappaMethod` (`fluidThermo` on a fluid: the Usage example in v2412's
  externalWallHeatFluxTemperatureFvPatchScalarField.H; `solidThermo` as tutorials
  chtMultiRegionFoam/windshieldCondensation and reverseBurner). Face groups'
  `h_W_per_m2K`/`T_ambient_K`: the solid's side of the group's patches an
  externalWallHeatFluxTemperature (mode coefficient), the other side adiabatic; the
  group's patches leave its interfaces' outputs on the solid's side and are reported as
  `Q_<solid>_<group>`/`T_<solid>_<group>`, counted in the energy balance and watched by
  the settle watcher (a line per patch). Rejected: convective domain faces with radiation
  in the air, h groups on orthotropic solids or a component's top/bottom. New problem
  `convective_faces` VERIFIED in WSL. Other cases identical to 0.21.0 apart from the
  version (all built at both and compared).

- 0.21.0 (10 Dec 2026): two-resistor components (`regions.<solid>.two_resistor`,
  Flow Simulation's compact chip model): the top and bottom face groups' patches get
  a resistance layer of theta x the group's STL area (`thicknessLayers`/`kappaLayers`,
  on both sides, as contact resistances: tutorial multiRegionHeater), every other
  patch of the component's interfaces is adiabatic on both sides (`zeroGradient`; on a
  radiating fluid's side the re-radiating adiabatic wall of 0.13.0). No new OpenFOAM
  keyword. New problem `two_resistor_stack` VERIFIED in WSL. Cases without
  `two_resistor` identical to 0.20.0 apart from the version (every verification case
  built at both and compared).
- 0.20.0 (9 Dec 2026): every case gets an empty `<case>.foam`, by which ParaView's
  OpenFOAM reader opens it (`foamtools paraview <case>`). Nothing else changes.
- 0.19.0 (9 Dec 2026): cut plots: `plots.planes`, one `surfaces` function object per
  region writing each plane's T as VTK at the end of the run (Outputs). composite_wall_stl
  carries two planes; rerun in WSL: VERIFIED, the same digits, fixture re-recorded with
  the planes. Cases without `plots` identical to 0.18.0 apart from the version.
- 0.18.0 (9 Dec 2026): surface goals: a face group's `goal`, reported as `T_mean_`,
  `T_max_` and `Q_<goal>` over its groups' patches. face_source_wall and
  face_emissivity_gap carry goals now (the heater; the gap and back faces), VERIFIED
  in WSL with the same digits as before for every other quantity. Cases without a
  `goal` identical to 0.17.0 apart from the version.
- 0.17.0 (9 Dec 2026): surface heat sources: a face group's `power_W`, generated in
  the solid's cells beside the group's faces (a cellZone by `topoSet -region` after
  the split, a `scalarSemiImplicitSource` on it); counted in the energy balance's heat
  in. New problem `face_source_wall` VERIFIED in WSL. Cases without a face group's
  `power_W` identical to 0.16.0 apart from the version.
- 0.16.0 (9 Dec 2026): face groups in stl mode (`regions.<solid>.faces.<group>`, a
  named solid in the body's ASCII STL) with their own `emissivity`: a faceZone per
  group by topoSet after snappyHexMesh, split with `-useFaceZones` into
  `<solid>_<group>_<a>_to_<b>` patches beside `<a>_to_<b>`; interface outputs average
  (T) or add (Q) over them under their usual names. New problem `face_emissivity_gap`
  VERIFIED in WSL. Cases without face groups identical to 0.15.0 apart from the
  version (all 25 verification cases checked).
- 0.15.0 (8 Dec 2026): orthotropic solids (`k_W_per_mK: [kx, ky, kz]`, axes x, y, z):
  `transport constAnIso` with a global cartesian `coordinateSystem` (the solver builds
  `Anialpha` from it), and `kappaMethod directionalSolidThermo` (`alphaAni Anialpha`)
  on the orthotropic side of each coupled wall, so the contact uses n.K.n. No v2412
  tutorial has an anisotropic solid: the entries are from the v2412 sources
  (constAnIsoSolidTransport, temperatureCoupledBase) and checked by running
  orthotropic_wall_stl. `wallHeatFlux` rates a solid's walls with |k| (thermo.alpha()),
  so an orthotropic solid's `Q_` outputs on coupled walls are read from the neighbour's
  side (sign flipped), and it may not own a heat-carrying boundary (build-time check;
  for stl domain faces, which solid touches one is known after meshing, so the Allrun
  stops if it does) nor touch another orthotropic solid. Other cases change only in
  the version.
- 0.14.1 (8 Dec 2026): stopping once settled: the heat conducted through an open
  face (wallHeatFlux) settles on its half-window means, as `H_` and `Q_rad_` do. An
  enclosure run (0.13.3) went on to endTime with every temperature held to 0.002 K
  per window: under the plume that heat swung 0.07 W (limit 0.02 W) around a steady
  mean. Only `system/settle` of cases with open faces and `stop_when_settled` changes;
  results and verify read it as before. (foam-remote.sh `watch` now lists moving
  series first, so a short window can't hide them.)
- 0.14.0 (8 Dec 2026): sealed fluids in stl mode (`regions.<fluid>.sealed: true`):
  air enclosed by STL bodies, solved as a fluid beside the one outside fluid. Open
  domain faces skip sealed fluids (an adiabatic wall in their fields); snappyHexMesh
  seeds every fluid; Allrun checks after splitMeshRegions which fluid touches the
  open faces. Validation: more than one unsealed fluid, every fluid sealed while
  open boundaries or surfaces exist, `sealed` on a solid or in blocks mode. New
  problem `sealed_cavity` VERIFIED in WSL. Cases without a sealed fluid are
  identical to 0.13.3 apart from the version.
- 0.13.3 (7 Dec 2026): stopping once settled (`system/settle`, foam-remote.sh): stl
  domain faces are watched, marked `optional` (no file or no rows: settled, "absent");
  open-face flows (`H_`, `Q_rad_`) settle on their means (the two half-window means
  within the limit; a plume swings them 0.9 W per iteration on an enclosure); Q through
  an adiabatic wall of a radiating fluid is watched; T on a fixed-T `wall` and Q through
  a solid's piece of an open face aren't. An enclosure run (0.13.2) stopped on its
  temperatures while its mounting wall's heat still moved 0.16 W and its open-face
  radiation 0.15 W per window: replayed on its files, 0.13.3 keeps going. Also fixed:
  T on a boundary whose name starts with `m` was looked for in a volFieldValue file.
  buoyant_channel, radiating_channel and buoyant_annulus rerun with the new watcher
  (local v2412): VERIFIED, stopped at 2028, 2369 and 3828 iterations, the same digits
  as their recorded runs. Needs `.\foam.ps1 setup` (an older watcher misreads the
  flags). Other cases are identical to 0.13.2 apart from the version.

- 0.13.2 (7 Dec 2026): radiation: adiabatic fluid walls damp the lagged qr
  (`qrRelaxation 0.002`): beside coarse cells it swung and grew (an enclosure run:
  negative T at iteration 51). New problem reradiating_walls_coarse (crashes at
  iteration 11 without it). reradiating_walls and reradiating_walls_coarse rerun (local
  v2412): VERIFIED. Cases without radiating adiabatic walls are identical to 0.13.1
  apart from the version.

- 0.13.1 (7 Dec 2026): radiation: rays start at the black-body intensity of the
  initial temperature (`IDefault` σT₀⁴/π, was 0). With 0's dark start, 0.13.0's
  adiabatic walls conducted the start-up radiation deficit out of the air: an
  enclosure run reached negative T at iteration 5. Cases without radiation are
  identical to 0.13.0 apart from the version. reradiating_walls, radiating_channel and
  radiating_gap rerun (local v2412): VERIFIED, the same digits as 0.13.0.

- 0.13.0 (7 Dec 2026): radiation: adiabatic fluid walls give back the radiation they
  absorb (`externalWallHeatFluxTemperature` flux 0 with `qr`), and the ray solver's
  tolerance follows `run.convergence.residual` (at 1e-4 rays froze unconverged); new
  problem reradiating_walls. Results: open-face flows are means over the last write
  interval, and `Q_<open>` counts the carried heat relative to ambient air (`H_amb_`)
  and the mean radiation (`Q_rad_last_`); fixtures keep those files' last interval.
  Cases without radiation are identical to 0.12.2 apart from the version.

- 0.12.2 (7 Dec 2026): `Allclean` removes `0.[0-9]*`, not `0.*`: from 0.11.0 it
  also deleted `0.orig`, so `./Allclean && ./Allrun` ran without initial fields (on an
  enclosure run, `setExprFields` stopped it: "Field 'p' seems to be missing").

- 0.12.1 (7 Dec 2026): fluids with `open` faces start from hydrostatic ambient
  pressure (p = ρ_a g·x, `setExprFields` in the Allrun; see Open boundaries, Initial
  pressure). A uniform p = 0 blew up an enclosure run within 10 iterations. Cases
  without `open` faces are identical to 0.12.0 apart from the version.

- 0.12.0 (7 Dec 2026): radiation in fluid cases (`physics.radiation.model:
  fvDOM`; see Radiation): `regions.<solid>.emissivity` and `wall` `emissivity`
  required with it, open faces black, `Q_rad_<open>` outputs (the radiative part of `Q_cond_<open>`, reported only),
  `n_phi`/`n_theta`/`solver_freq` options. Verified on radiating_gap (local v2412) and
  radiating_channel (Mac v2512). Cases without radiation are identical to 0.11.0 apart from the version.

- 0.11.0 (7 Dec 2026, v2412 only): transient runs of solid-only cases
  (`run.transient`: chtMultiRegionFoam, window means, `dTdt_<region>` outputs, heat
  stored in the energy balance, `start_from` warm starts by mapFields), verified on
  transient_slab. `run.iterations` is now optional (exactly one of it and
  `run.transient`). Allclean also removes fractional time folders (`0.*`), so every
  case's Allclean changed; steady cases are otherwise identical. Transient runs with a
  fluid are rejected: see Transient runs.

- 0.10.1 (7 Dec 2026, v2412 only): stl mode with solids: checkMesh on the unsplit
  mesh first (must be `Mesh OK`); a region whose only failure is skewness ≤ 20 passes
  (interface faces rated from one side once split; see How a case is built, stl mode
  step 5). A 2.9 M-cell enclosure mesh failed one region on one interface face at
  4.023 while the unsplit mesh was at 0.97; remeshing only moved the face. Every
  region's fields get an adiabatic-wall entry for each STL solid's name: snappy names a
  patch after the solid for surface faces left with another region on both sides (40
  faces of a pedestal's thin edge inside an enclosure's air), and decomposePar stopped
  on the missing entry. composite_wall_fill and heated_cube rerun in WSL: VERIFIED,
  same numbers.

- 0.10.0 (7 Dec 2026, v2412 only, not yet on the Mac): solids without an STL in stl
  mode (`point_inside_m`: the space the other STLs and the domain enclose), verified
  on composite_wall_fill. `mesh.max_cells` (optional) sets snappyHexMesh's
  `maxGlobalCells`/`maxLocalCells` (default 2 000 000 as before). The inside point of
  an STL solid is the candidate where the body is thickest, and thin bodies (a 1 mm
  sheet) are found by axis lines; a finned heat sink's first point sat in a fin and
  ended in the air region. No verification case's generated files changed apart from
  the version.

- 0.9.0 (7 Dec 2026): `open` boundaries on fluids (see Open boundaries): per-face
  ambient pressure set by `setExprBoundaryFields` in the Allrun; outputs `m_`, `H_`,
  `Q_cond_` per open boundary, and `Q_<open>` in the energy balance. Verified on
  buoyant_channel. Generated files for cases without `open` unchanged apart from the
  version.
- 0.8.1 (7 Dec 2026): snappy refinement levels (`geometry.surfaces.<name>.level`,
  `regions.<name>.mesh.level`) are rejected at build time in 2D stl cases. snappyHexMesh
  splits cells in all three directions, so the one-cell slab stopped being 2D and the
  Allrun's checkMesh failed on the Mac. Generated files unchanged apart from the version.
  (A 2D wall-refinement route, snappy on the slab then `extrudeMesh` of the front patch,
  was prototyped on annulus_conduction_gci and not adopted; see that problem's README.)
- 0.8.0 (7 Dec 2026): fluid linear-solver tolerances (U, h, p_rgh) are two orders
  below `run.convergence.residual`, as solids' already were, instead of the
  tutorial's fixed 1e-7. With 1e-7 an equation whose initial residual fell below it
  got no iterations, so the fluid solution froze out of energy balance while every
  output stopped changing, which verify's drift test reads as settled. Found in the
  annulus mesh study (h frozen from about iteration 6200; Q off by up to 0.01 %).
  Changes every fluid case's system/<fluid>/fvSolution; solid-only cases differ
  only in the version. All fluid problems rerun (results below).
- 0.7.0 (7 Dec 2026): `mesh.refinement_offset` is built (0.6.0 rejected any value but
  0), with the new optional `mesh.refinement_ratio` (2 when not given; stored as null
  so recorded runs still verify). Offset k refines by ratio**k: blocks mode rounds
  every region's cell counts, stl mode divides the background cell size (snappy levels
  are relative, so unchanged); axes one cell thick stay one cell (judged from the
  given counts or given cell size). Coarsening below 2 cells on another axis is
  rejected. Every existing config builds byte-identical to 0.6.0 apart from the
  version in Allrun's header (checked on all 12 verification cases). Also: the
  `system/settle` file is now written with LF on Windows too (it had CRLF when
  generated on Windows; never on Linux, where the fingerprints were recorded).
  New problems `annulus_conduction_gci` (not accepted: p and extrapolation unreliable on snapped curved walls) and `heated_cavity_gci` (accepted), run locally on v2412.
- 0.6.0 (6 Dec 2026): `run.parallel.processes`. Meshing stays serial; Allrun then runs
  `decomposePar -allRegions -force`, `runParallel` and `reconstructPar -allRegions`, so
  outputs and verify see the same files as a serial run. Each region gets its own
  `system/<region>/decomposeParDict` (decomposePar -allRegions requires it; as
  tutorial cpuCabinet) besides the top one runParallel reads. Serial cases build
  byte-identical to 0.5.0. Checked locally (v2412, 4 processes) against serial:
  composite_wall exact, heated_cavity Nu 2.24824 (serial 2.24821),
  conjugate_cavity_stl Nu identical to 6 digits, heated_cube heat −0.0036 % in 69 s
  (serial 115 s), buoyant_annulus stopped by the settle watcher at 3976 and verified.
  Switched on (4 processes) in heated_cube and buoyant_annulus, both verified on the
  Mac: heated_cube solver 22 s against 61 s serial; buoyant_annulus stopped by the
  watcher at 4055, 24 s against 66 s. (The Mac needed firewall exceptions for Open
  MPI's launcher first: see CLAUDE.md.) Allclean now keeps
  `log.remote` (foam-remote.sh's job writes to it during `./Allclean && ./Allrun`), so
  every case's Allclean changed.

- 0.5.0 (6 Dec 2026): `run.convergence.stop_when_settled`. Cases with it get
  `system/settle` (watched outputs and limits), heat flow computed every iteration
  (`wallHeatFlux` `executeControl timeStep`, so its file has a row per iteration) and an
  Allrun line putting `stopAt` back to `endTime`. Other cases build byte-identical to
  0.4.0. Switched on in heated_cavity, air_gap and buoyant_annulus. Tried first inside
  OpenFOAM: runTimeControl's `average` condition re-stores every watched value's window
  each iteration (air_gap: 0.6 ms → 25 ms an iteration), its running-mean variant
  remembers the start-up transient so where it stops depends on when it started, and
  it ignores `executeInterval`. One window also wasn't enough there: near a turning
  point of a damped oscillation the window mean meets the current value (heated_cavity
  stopped with Nu 0.045 off). The watcher's test is a range over the window, which
  that can't fool.

- 0.4.0 (6 Dec 2026): everything stl mode gained after the first 0.3.0 commit. These
  changes went into four commits that all kept the label 0.3.0, which they shouldn't
  have: stl-mode output changed in each, so two cases both labelled 0.3.0 can differ.
  The fixtures recorded under "0.3.0" match the commit named here, which their
  `foamtools.json` git field also records:
  - `12f7ff9`: STL solid regions (closed-STL check, interior point by ray casting,
    cellZones via `locationsInMesh`, split, checkMesh per region; coupled entries and
    optional outputs for every region pair). heated_rod.
  - `65fc91b`: domain-face conditions apply to every region; per-region domain-face
    outputs and summed `Q_<boundary>`. conjugate_cavity_stl.
  - `09abe01`: 3D feature-edge extraction and explicit snapping, refinement levels,
    `V_<region>` meshed volumes from checkMesh. heated_cube.
  - this version: interior-point ray directions no longer run along a body diagonal
    (from a box's centre the old ~(1,1,1) ray hit a corner and called the centre
    outside; heated_cube's point moves, its mesh is identical cell for cell); the
    search is vectorised (a 98k-triangle L-shaped part: about 60 s down to 5 s).
    `recipe.py` split into modules; all 11 verification cases' generated files were
    checked byte-identical across the split.
  - this version: solids-only stl cases (no fluid region); no patch smoothing in 2D
    stl cases (`nSmoothPatch 0`): beside two coincident STL surfaces (touching
    solids) smoothing moved points out of the slab and lost 1-3 % of a region's
    volume, while 3D was exact either way. This changes the 2D stl cases' meshes:
    annulus_conduction (heat −0.038 % → −0.0014 %), heated_rod (interface
    +0.0023 K → +0.0005 K), conjugate_cavity_stl (identical), buoyant_annulus
    (K_eq 1.9793 → 1.9797). All re-run and verified on the Mac (v2512), matching
    local v2412; fixtures re-recorded. New: composite_wall_stl (contact resistance
    between STL solids), exact.
  Blocks-mode output unchanged since 0.2.0.
- 0.3.0 (`ab32bcb`): stl mode for one fluid region: background blockMesh,
  snappyHexMesh around `geometry.surfaces` (one patch per boundary), 2D slabs,
  corrected schemes on snapped meshes, optional outputs for domain patches
  snappyHexMesh removes, input STL hashes in provenance. annulus_conduction.

- 0.2.0: laminar fluid regions (blocks mode): ideal-gas air at a reference pressure
  (`incompressiblePerfectGas`, gauge `p`/`p_rgh`; a pre-release with `perfectGas`
  worked but was 80x slower, see verification/heated_cavity), gravity, `p_rgh`,
  no-slip walls, `wall` boundaries, fluid–solid coupled walls. Turbulence, radiation
  in fluid cases and `open` boundaries are rejected at build time. Solid-only cases
  produce the same files as 0.1.1.

- 0.1.1: single-region cases mesh directly into the region (`blockMesh -region`);
  before, `splitMeshRegions` left no region mesh and the solver stopped at start-up
  (found on `convective_slab`, 5 Dec 2026). Multi-region output unchanged.
- 0.1.0: first version: blocks mode, solid regions.
