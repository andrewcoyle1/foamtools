# Config format

Status: agreed Dec 2026. Implemented in `src/foamtools/config/` (shared models,
loading) and `src/foamtools/recipes/cht_steady/schema.py` (`cht-steady` physics).
`tests/test_config.py` checks one rule per test, and checks that both examples below
stay valid. If you change the format, change this document in the same commit.

**What `cht-steady` 0.16.0 builds.** The format describes more than the recipe builds
yet. Everything below is accepted by the schema; the recipe rejects at build time,
with a message, what it can't build yet:

| Built | Not yet (rejected at build time) |
|---|---|
| blocks mode; stl mode with one outside fluid region, STL solids, STL surfaces, 2D slabs | more than one fluid in stl mode that isn't `sealed` |
| solids, laminar buoyant air (`flow: laminar`) | `flow: k_omega_sst` |
| radiation from solid walls to ambient (`convective` with `emissivity`); radiation through fluids (`physics.radiation.model: fvDOM`; 0.12.0) | `viewFactor`; `environment_T` other than ambient |
| `adiabatic`, `fixed_temperature`, `heat_flux`, `convective`, `wall`, `empty`, `open` (fluids; 0.9.0), `velocity_inlet` and `mass_flow_inlet` (fluids; 0.23.0), `fan_inlet` (fluids; 0.24.0); `perforated_plate` on `open` and `fan_inlet` (0.25.0) | `open` and inlets on STL surfaces; inlets and fans with radiation in the air; outlet and internal fans; `k_omega_sst` |
| isotropic conductivity; orthotropic `k_W_per_mK: [kx, ky, kz]` along x, y, z (0.15.0; the solid may not own a heat-carrying boundary, and two may not touch) | `axes` other than `global` |
| serial and parallel solving (`run.parallel`) | parallel meshing |
| contact resistance between solids, blocks and stl mode | |
| stl cases with solids only (no air) | |
| `run.convergence.stop_when_settled` (needs runs started with `foamtools run`) | |
| `run.transient` for solid-only cases (0.11.0) | `run.transient` with a fluid region |
| `mesh.refinement_offset`, `mesh.refinement_ratio`; mesh studies (`foamtools study mesh`, `study results`) | |
| parameter sweeps (`foamtools study sweep`; foamtools 0.2.0) | |
| stl mode: solids without an STL (`point_inside_m`; 0.10.0), `mesh.max_cells` (0.10.0) | refinement levels on a solid without an STL |
| stl mode: sealed fluids (`sealed: true`, air enclosed by STL bodies; 0.14.0) | |
| stl mode: face groups with their own `emissivity` (`regions.<solid>.faces`; 0.16.0), surface heat sources (`power_W`; 0.17.0) and surface goals (`goal`; 0.18.0) | face groups from a binary STL |
| stl mode: heat transfer coefficients on domain faces (`convective`, fluids and solids) and on face groups (`h_W_per_m2K`, `T_ambient_K`; 0.22.0) | `convective` domain faces with radiation in the air; a face group's h on an orthotropic solid or on a two-resistor component's top/bottom |
| stl mode: two-resistor components (`regions.<solid>.two_resistor`; 0.21.0) | in blocks mode; with a contact resistance on the component; an orthotropic junction |
| cut plots: `plots.planes` (temperature on fixed planes, written at the end of the run; 0.19.0) | other fields; planes not along an axis |

A config describes one case: what the regions are, what they're made of, how they
touch, what the boundaries do and how fine the mesh is. The recipe turns it into an
OpenFOAM case. Configs are YAML.

## Conventions

- **Units are in the key name, values are plain numbers in SI.** `power_W: 25`,
  `R_m2K_per_W: 1.0e-4`, `cell_size_m: 0.0005`. Temperatures may be given as `T_K` or
  `T_degC`, never both; everything is converted to kelvin internally. No unit strings
  to parse, and a reader always knows the unit without looking it up.
- **Names are identifiers** (`[a-z][a-z0-9_]*`). Region names become OpenFOAM region
  names and appear in patch names (`heater_to_spreader`), so keep them short.
- **Regions and boundaries are keyed by name** (YAML maps, not lists), so a typo gives
  a duplicate-key or unknown-name error instead of a silent extra entry.
- **Paths** (STL files, material libraries) are relative to the config file.
- **Defaults** exist only where a default is genuinely safe (see each section). Where
  a wrong guess would quietly change the answer, the key is required.

## Top level

```yaml
foamtools: 1               # config format version (required)
recipe: cht-steady          # which recipe builds the case (required)
name: composite_wall        # case directory name (required)
description: >              # free text, copied into foamtools.json
  ...
materials: { ... }          # optional: local materials, extending the library
geometry: { ... }           # how the regions' shapes are defined (required)
regions: { ... }            # required
interfaces: [ ... ]         # optional: only interfaces that need non-default treatment
boundaries: { ... }         # required: every external surface gets a condition
physics: { ... }            # recipe-specific (gravity, radiation, flow model, ambient)
mesh: { ... }               # global mesh controls
run: { ... }                # iterations, convergence, parallel
```

## Materials

A shared library, `src/foamtools/data/materials.yaml`, holds common
materials. A config can add or override materials under `materials:`; a config entry
with the same name as a library entry replaces it for that case (and the resolved
values are what `foamtools.json` records).

```yaml
materials:
  silicon:      { phase: solid, k_W_per_mK: 150, rho_kg_per_m3: 2330, cp_J_per_kgK: 700 }
  al_6061_t6:   { phase: solid, k_W_per_mK: 167, rho_kg_per_m3: 2700, cp_J_per_kgK: 896 }
  module_pcb:                       # orthotropic: k along the given axes
    phase: solid
    k_W_per_mK: [55, 55, 2]
    axes: global                    # or a coordinate system (e1, e2) if not aligned
    rho_kg_per_m3: 1900
    cp_J_per_kgK: 1100
  air:
    phase: gas
    model: ideal_gas                # density from p and T (needed for buoyancy)
    molar_mass_kg_per_kmol: 28.96
    mu_Pa_s: 2.0e-5                 # constant transport at the film temperature
    Pr: 0.71
    cp_J_per_kgK: 1007
```

Version 1 supports constant properties only. Temperature-dependent properties can
come later as an alternative form of the same keys. Orthotropic k is built from
cht-steady 0.15.0 (`constAnIso` solid transport, verified on orthotropic_wall_stl);
`axes` takes only `global` so far.

## Geometry

Two modes. A config uses one.

### `mode: blocks` — axis-aligned boxes, blockMesh only

For verification problems and simple layered parts. Each region is one box; boxes
that share a face become an interface automatically.

```yaml
geometry:
  mode: blocks
```
Each region then gives `box` and `cells` (see Regions).

### `mode: stl` — one watertight STL per solid body, snappyHexMesh

```yaml
geometry:
  mode: stl
  scale: 1.0                         # multiply STL coordinates by this to get metres
  domain:                            # the outer box; fluid fills whatever solids don't
    min_m: [-0.20, -0.40, -0.014]
    max_m: [ 0.29,  0.43,  0.35]
```
A solid's STL must be closed (watertight) and must overlap the domain; `foamtools
build` checks both, and finds a point inside each solid automatically. An STL that
misses the domain is an error, which also catches a wrong `scale` (millimetres read as
metres). A solid may run past the domain: the part outside is cut off, which is how a
wall on the domain boundary is modelled (see `verification/conjugate_cavity_stl`).
Fluid regions need an explicit point (see below), because which pocket of fluid is
which can't be inferred safely. (`foamtools check` checks only that the STL files
exist; the geometry checks run at build.)

**Surfaces** are STL files that bound the fluid without being regions: the mesh stops
at them and each becomes a wall with a condition (a hot cylinder, an obstacle, a part
held at a known temperature). Nothing is meshed on their far side.

```yaml
geometry:
  mode: stl
  domain: { min_m: [-0.03, -0.03, 0.0], max_m: [0.03, 0.03, 0.0005] }
  surfaces:
    inner: { stl: geometry/inner.stl }            # level: [min, max], default [0, 0]
    outer: { stl: geometry/outer.stl, level: [1, 2] }
```
Select them in a boundary with `where: { surface: inner }` (or a list); every surface
needs exactly one condition. Surfaces take the same conditions as domain faces.

**2D cases:** make the domain exactly one background cell thick along one axis and
put `empty` on both of that axis's domain faces. `empty` on a domain face is an error
otherwise. Surface and region `level`s must stay at [0, 0] in 2D: snappyHexMesh would
split the one-cell slab, so cht-steady rejects them at build time (0.8.1; before, the
Allrun's checkMesh failed). Refine a 2D case with `background_cell_size_m` or
`mesh.refinement_offset` instead.

A domain face that ends up entirely outside the fluid still needs a condition (the
config can't know); after meshing it has no faces, and its outputs report Q = 0 and
no temperature.

## Regions

```yaml
regions:
  <name>:
    type: solid | fluid
    material: <material name>          # required
    # geometry (blocks mode):
    box_m: [[x0, y0, z0], [x1, y1, z1]]
    cells: [nx, ny, nz]
    # geometry (stl mode, solids): one of
    stl: geometry/heatsink_lid.stl     # a body
    point_inside_m: [x, y, z]          # the space the other STLs and the domain enclose
    # geometry (stl mode, fluids):
    point_inside_m: [x, y, z]          # required for each fluid region
    sealed: true                       # enclosed by STL bodies: touches no open face
    # optional, both modes:
    heat_sources:
      - { power_W: 25 }                # total power, spread uniformly over the region
    emissivity: 0.85                   # solids: their faces seen by the air (radiation on)
    faces:                             # stl mode, solids: per face group (0.16.0)
      top: { emissivity: 0.12 }        # `solid top` in the STL; other faces: emissivity
      pad: { power_W: 3, goal: pad }   # a surface heat source on `solid pad` (0.17.0),
                                       # and a goal on its faces (0.18.0)
      base: { h_W_per_m2K: 500, T_ambient_K: 300 }   # cooled from outside (0.22.0)
    two_resistor:                      # stl mode, solids: Flow Simulation's two-resistor
      theta_jc_K_per_W: 0.5            # component (0.21.0): junction to case, via `top`
      theta_jb_K_per_W: 4.0            # junction to board, via `bottom`
      top: top                         # face groups listed under faces (`top: {}` will do)
      bottom: bottom
    mesh: { level: [4, 5] }            # stl mode, 3D: surface refinement min/max level
```

- **Heat sources are total power in watts,** the same way Flow Simulation and hand
  calculations state them. The recipe doesn't convert to W/m³ itself; it uses
  OpenFOAM's absolute volume mode so the solver applies exactly the stated power to
  whatever volume the meshed region has. The total is in the energy balance check.
- A source on a fluid region is an error in `cht-steady`.
- **A solid without an STL** (stl mode, 0.10.0) is the space around its
  `point_inside_m` that the other regions' STLs and the domain enclose: an
  enclosure's sealed internal air, modelled as a conducting solid, has no CAD body of
  its own. Give `stl` or `point_inside_m`, not both; the point must be inside the
  domain (checked) and outside every STL (not checked: snappyHexMesh would find two
  seeds in one region); `mesh` levels are rejected (its cells take the
  levels of the surfaces around it). If the space isn't sealed it merges with
  whatever it leaks into, and snappyHexMesh reports both seeds in one region.

- **Sealed fluids** (stl mode, 0.14.0): a fluid with `sealed: true` is air that STL
  bodies enclose, such as an enclosure's internal air, solved as a fluid (buoyant
  flow, radiation when it's on) beside the air outside. A case has at most one fluid
  that isn't sealed (the outside air); `open` boundaries and `geometry.surfaces`
  belong to it. Every other domain-face condition applies to sealed fluids too
  (fixed temperature, `wall`, `empty`). A sealed fluid has no pressure level from
  outside: the solver fixes it at one cell (`pRefCell`), as in any closed cavity.
  After meshing, Allrun checks that each sealed fluid has no faces on an `open`
  boundary and that the outside fluid has some, and stops with the region's name
  if not (the seal leaks, or the seed points are swapped). `sealed` is for fluids
  in stl mode only.

- **`emissivity`** (solids, grey diffuse) is needed when `physics.radiation` is on in
  a case with air: for each solid next to a fluid in blocks mode, every solid in stl
  mode (which regions touch is known only after meshing). It sets every face the
  solid shows the air, interfaces included.

- **Face groups** (`faces`, stl mode, solids with an STL; 0.16.0): an ASCII STL may hold
  several named solids (`solid top` ... `endsolid top`), together the closed body.
  `faces.<name>` gives that group settings of its own: `emissivity` (the solid's
  `emissivity` applies to its other faces) and `power_W` (0.17.0), a surface heat
  source: W generated at those faces, put into the solid's cells beside them (so the
  face runs about q dx / 2k cooler than a source exactly on it; recipe README), and
  counted in the total heat in. A group whose faces end up with no mesh faces stops
  the Allrun. `goal` (0.18.0) names a surface goal: the case reports `T_mean_<goal>`,
  `T_max_<goal>` and `Q_<goal>` (into the solid) over every group of that solid with
  that goal (Flow Simulation's goals on faces). A goal is on one solid, and its name
  can't be a region's, a boundary's or contain `_to_`. A name the STL lacks is an error naming the
  ones it has (a binary STL has none). Group names are lower-case identifiers; a
  group's patches are named `<solid>_<group>_<a>_to_<b>`, so two `<solid>_<group>`
  that read alike are rejected. Outputs keep their names (`T_<a>_to_<b>`,
  `Q_<a>_to_<b>` include the groups' faces). `foamtools geometry import --choices`
  writes such STLs from CAD faces.
- **Heat transfer coefficients on face groups** (`h_W_per_m2K` with `T_ambient_K` or
  `T_ambient_degC`, stl mode; 0.22.0): Flow Simulation's outer wall with a heat transfer
  coefficient. The group's faces lose q = h (T − T_ambient) to an outside fluid (a cold
  plate, a liquid loop, a chassis) and touch nothing in the model: the region on their
  other side sees an adiabatic face. The heat lost is reported as `Q_<solid>_<group>`
  (into the solid: negative) and counted in the energy balance as a boundary's; the
  faces' mean temperature as `T_<solid>_<group>`. Not on an orthotropic solid, nor on a
  two-resistor component's top or bottom.
- **Two-resistor components** (`two_resistor`, stl mode, solids with face groups;
  0.21.0): Flow Simulation's compact model of a small package (Technical Reference,
  "Two-resistor Components"). The region is the junction: a high-conductivity body
  (give it a high k, e.g. 1000 W/(m K); `geometry import --choices` does), heated by
  its `heat_sources`. Its `top` face group reaches its neighbours through `theta_jc`,
  its `bottom` group through `theta_jb` (K/W for the package, spread over the group's
  STL area: R'' = theta x A, as a resistance layer on both sides of those faces); every
  other face of it is adiabatic. Its junction temperature is `T_max_<region>` (and
  `T_mean_<region>`). A contact resistance (`interfaces`) on the component is rejected
  (it would add to theta); so is an orthotropic junction. A group that reaches past the
  domain (a 2D case) spreads theta over its whole STL area, not the meshed part.

## Interfaces

Every pair of regions that touch is coupled automatically:
- **solid–solid:** perfect thermal contact,
- **solid–fluid:** conjugate heat transfer, plus radiation when it's on.

List an interface only to change that:

```yaml
interfaces:
  - between: [soc, pedestal]
    contact:
      R_m2K_per_W: 1.0e-5               # or: thickness_m + k_W_per_mK of the layer
  - between: [pedestal, lid]
    contact:
      thickness_m: 8.0e-4
      k_W_per_mK: 8
```

In blocks mode, naming a pair that doesn't touch is an error at `check` time, because a
contact resistance that silently applies to nothing is exactly the kind of mistake
that survives into a result. In stl mode which regions touch is only known after
meshing, so this isn't checked yet.

## Boundaries

Every external surface must get a condition. A surface left without one is an error.

```yaml
boundaries:
  <name>:
    where: <selector>
    condition: <condition>
```

Selectors:
- blocks mode: `{ region: heater, face: x- }` (faces `x-`, `x+`, `y-`, `y+`, `z-`, `z+`)
- stl mode, domain faces: `{ domain: [x-, x+, y-, y+, z+] }` or `{ domain: z- }`
- stl mode, surfaces: `{ surface: inner }` or `{ surface: [chip_a, chip_b] }`

Conditions (`cht-steady`; see the table at the top for what's built):

| Condition | Applies to | Keys |
|---|---|---|
| `adiabatic` | solid or fluid wall | none |
| `fixed_temperature` | solid or fluid wall | `T_K` or `T_degC` |
| `heat_flux` | solid wall (blocks mode) | `q_W_per_m2` |
| `convective` | solid wall (blocks mode); stl domain face (0.22.0: every region touching it, fluids included) | `h_W_per_m2K`, `T_ambient_K`/`_degC`, optional `emissivity` (radiation to the ambient temperature) |
| `open` | fluid face (blocks region face, stl domain face) | still ambient air at `physics.ambient`: lets air in at its temperature and out, at the ambient hydrostatic pressure; the air inside starts at that pressure (0.12.1). On a solid's piece of an stl domain face: adiabatic. Reports `m_<name>` (kg/s out), `H_<name>` (heat carried in) |
| `velocity_inlet` | fluid face (blocks region face, stl domain face); 0.23.0 | air blown in normal to the face: `speed_m_per_s`, `T_K`/`T_degC` (Flow Simulation's Inlet Velocity). Needs an `open` boundary for the air to leave by (Flow Simulation's Environment Pressure); not with radiation yet. On a solid's piece of an stl domain face: adiabatic. Reports `m_<name>`, `H_<name>` as `open` does, and `p_<name>` (Pa), the face's mean gauge pressure |
| `mass_flow_inlet` | as `velocity_inlet`; 0.23.0 | `mass_flow_kg_per_s` through the whole face (in a 2D case, through the slab's depth), `T_K`/`T_degC` (Flow Simulation's Inlet Mass Flow) |
| `fan_inlet` | as `velocity_inlet`; 0.24.0 | an external inlet fan drawing still ambient air in (Flow Simulation's External Inlet Fan): `curve_m3_per_s_Pa`, `[[Q, dp], ...]` volume flow (m³/s; in a 2D case through the slab's depth) against total pressure rise over the environment (Pa), from Q 0 with dp > 0, flows rising, dp not rising, linear between. Reports as `velocity_inlet` |
| `perforated_plate` | a key of `open` and `fan_inlet`; 0.25.0 | `{ loss_coefficient: K }`: a perforated plate on the face (Flow Simulation's Perforated Plate, Complex holes), Δp = K ρU²/2 for the velocity through it, face by face, either way; built as a porous baffle one cell inside the face. A free area ratio (Flow Simulation's Round, Rectangular, Polygon holes) isn't taken: its relation isn't published |
| `wall` | fluid domain face | no-slip; adiabatic unless a temperature is given (`T_K`/`T_degC`); `emissivity` (required with radiation; an adiabatic wall then gives back by conduction what it absorbs, 0.13.0) |
| `empty` | blocks faces; stl domain faces of a one-cell-thick axis | makes the case 1D/2D |

In stl mode a domain-face condition applies to every region that touches the face;
`heat_flux` can't go on domain faces, and neither `heat_flux` nor `convective` on
surfaces, yet. A `convective` domain face isn't supported with radiation in the air yet.

## Physics (`cht-steady`)

```yaml
physics:
  gravity_m_per_s2: [0, 9.81, 0]       # required when any region is fluid
  ambient: { T_degC: 50, p_Pa: 101325 }
  flow: laminar                        # laminar | k_omega_sst (not yet built)
  radiation:
    model: fvDOM                       # off | fvDOM | viewFactor (not yet built)
    environment_T_degC: 50             # optional; must equal ambient (open faces radiate at their own temperature)
    n_phi: 3                           # optional fvDOM settings; defaults from tutorial
    n_theta: 5                         #   hotRadiationRoomFvDOM: 3, 5 and solving every
    solver_freq: 10                    #   10 iterations
```

With radiation on (0.12.0) each fluid region radiates through transparent air between
grey diffuse surfaces: solids at their `emissivity`, `wall` boundaries at theirs,
`open` faces black at their face temperature. Heat flows through walls include
radiation, and so does the conducted part of an open boundary's heat; each open
boundary also reports that radiative part as `Q_rad_<name>` (radiation in through it). A case with no fluid ignores `physics.radiation`.

## Plots (`cht-steady` 0.19.0)

```yaml
plots:
  planes:
    - { name: soc_z, normal: z, at_m: 0.0035 }   # the plane z = 3.5 mm, every region it cuts
```

Each plane is written once, at the end of the run, as
`postProcessing/plots_<region>/<time>/<name>.vtk`: the cut cells' T (each the cell's
own value, not interpolated to the plane). `at_m` must lie strictly inside the domain
(stl) or the regions' extent (blocks); names must differ. `foamtools plot <case>` draws
them as PNGs in `<case>/plots` (°C, one colour scale across the planes, the hottest
face marked); `foamtools results --json` draws them too and lists them. Optional: with
no `plots`, nothing is sampled.

## Mesh and run

```yaml
mesh:
  background_cell_size_m: 0.02          # stl mode
  refinement_offset: 0                  # k: ratio**k times finer everywhere (k < 0: coarser)
  refinement_ratio: 1.5                 # optional; 2 when not given
  max_cells: 3000000                    # optional, stl mode; 2 000 000 when not given
run:
  iterations: 3000
  write_interval: 500
  convergence:
    residual: 1.0e-6
    energy_balance_rel: 0.005           # case flagged unconverged if worse than 0.5 %
    stop_when_settled: { T_K: 0.01, Q_W: 0.001 }   # optional, see below
  parallel: { processes: 8 }            # omit for serial; the Mac has 8 performance cores
```

`iterations` is the most a run does. With `stop_when_settled`, the run stops earlier
once every temperature output has varied by less than `T_K` and every heat-flow output
by less than `Q_W` (max − min) over the last `write_interval` iterations. That is the
same window `verify` uses for its drift check: for a verification problem, set each to
a tenth of the tolerance. It needs `write_interval` at most half of `iterations`.
Flows through `open` faces (heat carried, radiation out) swing with a buoyant plume
from one iteration to the next: they're judged on their means instead (the means of
the window's two halves differ by less than `Q_W`; 0.13.3).

The case gets `system/settle`, the list of watched output files and limits. The check
runs outside OpenFOAM: `foamtools run` starts a watcher beside the job on the host that
checks every 10 s and, once everything has settled, sets `stopAt writeNow` in
`controlDict`; OpenFOAM picks that up about 5 s later, writes and ends normally. A bare
`./Allrun` runs to `iterations`. Outputs on stl interfaces aren't watched (each
region's T max and mean are), nor are values a condition fixes (T on a fixed-temperature
boundary, Q through an adiabatic one; an adiabatic wall of a radiating fluid is
watched, its heat settles to zero slowly). Outputs on stl domain faces are watched if
their patch exists after meshing (0.13.3; before, not at all). `foamtools settled
<case>` reports progress; after updating foamtools run `foamtools setup`, as an older
watcher doesn't understand 0.13.3's `system/settle`.

Instead of `iterations`, a solid-only case can run as a transient (0.11.0):

```yaml
run:
  transient:
    end_time_s: 200
    write_interval_s: 50
    average_from_s: 20          # outputs are means over 20-200 s
    max_di: 10                  # optional: diffusion-number limit on the time step
    max_co: 0.6                 # optional: Courant limit (fluids: not supported yet)
    initial_time_step_s: 1.0e-3 # optional
    start_from: steady_case     # optional: map ../steady_case's latest fields at t = 0
  convergence: { residual: 1.0e-8, energy_balance_rel: 0.001 }
```

Give exactly one of `iterations` and `transient`; `write_interval` and
`stop_when_settled` are for steady runs. Results are means over the window; the energy
balance includes the heat the regions stored. See the recipe README, Transient runs.

With `parallel`, meshing stays serial; Allrun splits every region across the
processes (scotch), solves, and puts the regions back together, so the outputs are
the same files as in a serial run.

Settled bounds the drift, not the error: a case creeping slowly towards its answer can
pass. The energy balance (`energy_balance_rel`) still catches that.

`refinement_offset: k` refines the whole mesh by `refinement_ratio ** k` (ratio 2 when
not given; it must be above 1). Blocks mode multiplies every region's `cells` by it and
rounds (equal counts on a shared face stay equal); stl mode divides
`background_cell_size_m` by it, and snappyHexMesh levels, being relative to the
background, refine with it. Axes one cell thick stay one cell: in blocks mode an axis
with 1 cell in every region, in stl mode an axis the domain is exactly one *given*
background cell thick on (2D and 1D cases). A coarsening that leaves fewer than 2 cells
on any other axis is rejected. Offset 0 builds exactly the given mesh.
`refinement_ratio` is stored as null when not given, so cases recorded before it
existed still verify.

`max_cells` (stl mode, 0.10.0) is snappyHexMesh's `maxGlobalCells` (and
`maxLocalCells`, meshing being serial). Refinement stops part-way once the mesh
reaches it, so set it at the budget you mean, not far above: about 1.4 GB per million
cells for serial snappyHexMesh on a multi-region case. You rarely set `refinement_offset` yourself: `foamtools study
mesh` sets it per case.

### Mesh studies

```
foamtools study mesh <case.yaml> [--out cases] [--ratio 1.5] [--offsets 0,1,2] [--overwrite]
foamtools study results <out>/<name>_mesh [--csv gci.csv] [--problem verification/<p>]
```

`study mesh` builds `<out>/<name>_mesh/<name>_m<k>` for each offset k (`_mn<k>` for a
negative one), each a normal case with its own `foamtools.json`, plus
`<out>/<name>_mesh/study.json` (config path and hash, ratio, offsets, case folders,
recipe and version, time). By default the given config is the coarsest mesh (offsets
0 1 2) and the ratio is 1.5 (Celik et al. ask for more than 1.3; 2 makes a 3D case 8
times bigger per level). `--offsets` takes `0,1,2` or `"0 1 2"`. It prints how to run
each case locally and on the Mac.

`study results` reads study.json and the finished cases (it refuses unfinished ones,
as `verify` does): every output, and each mesh's cells N and size, from the config in
blocks mode and from `log.checkMesh.<region>` (cells, meshed volume) in stl mode. It
prints N and h per mesh, then per output the three values (mesh 1 is the finest), the
observed order p, the extrapolated value and GCI_fine, with flags for oscillatory
convergence, differences at round-off or iteration-noise level, p outside 0.5..3 and
ratios below 1.3. h = (measure / N)^(1/D), with D the number of axes that aren't one
cell thick and the measure the volume (3D), area (2D: volume / thickness) or length
(1D). The method is Celik et al. (2008), in `src/foamtools/results/gci.py`; with more
than three meshes the finest three are used.

`--csv` writes one tidy CSV (UTF-8 with BOM, so Excel reads it): a row per quantity
per mesh (quantity, unit, mesh, offset, case, cells, h_m, value, drift) with that
quantity's p, phi_ext, e_a, e_ext, gci_fine and flags repeated on each of its rows.
`--problem` adds the problem's expected quantities (measured as its measure.yaml
says), checks every case was built from the problem's config at its offset, and
prints five acceptance criteria per quantity (finished, settled and in balance;
monotonic; 1 <= p <= 3; reference within the fine-grid band; extrapolated value
closer than the fine one); it exits 1 if any fails.

### Sweeps

A sweep builds one base config several ways: named **variants** (sets of changes,
e.g. configuration A vs B), a **grid** of parameter values (every combination), or
both (every variant at every grid point). A sweep file:

```yaml
# tray_emissivity.yaml, beside enclosure.yaml
foamtools: 1
sweep: tray_emissivity          # the study folder; case names start with it
base: enclosure.yaml            # the config every case starts from, relative to this file
variants:                       # optional: name -> {dotted.key: value}
  a: {}                                         # the base as it is
  b: { physics.gravity_m_per_s2: [0, 0, -9.81] }  # mounted the other way up
parameters:                     # optional: dotted.key -> list of values
  regions.tray.emissivity: [0.1, 0.5, 0.9]
```

```
foamtools study sweep <sweep.yaml> [--out cases] [--overwrite]
foamtools study results <out>/<sweep> [--outputs "T_max_*,Q_*"] [--celsius] [--csv s.csv]
```

- A **dotted key** names one setting of the config: `regions.tray.emissivity`,
  `run.convergence.stop_when_settled`, `boundaries.top.condition.h_W_per_m2K`. List
  items are numbered from 0 (`interfaces.0.contact.R_m2K_per_W`,
  `regions.heater.heat_sources.0.power_W`). The value replaces what is there, so a
  mapping value replaces the whole mapping. Every part of the key but the last must
  exist in the base config: a misspelt region is an error, not a new region. `name`,
  `recipe` and `foamtools` can't be changed. STL paths in a change are relative to the
  base config's folder.
- A **variant's own base**: `b: { base: geometry_b/case.yaml, regions.tray.emissivity: 0.5 }`
  starts that variant from another config (relative to the sweep file, same recipe):
  another geometry rendered from the same choices, as the SOLIDWORKS add-in's What If
  dimension parameters make. Its changes apply to that config and its STL paths are
  relative to that config's folder; study.json records the case's `base`.
- **Case names**: `<sweep>_<variant>` (variants only), `<sweep>_<k>` (a grid only, k
  numbered from 0, zero-padded so they sort), `<sweep>_<variant>_<k>` (both). Sweep
  and variant names are lower case, digits and `_` (`a`, `b`, `conv`, `rad`), since
  case names follow the config's name rule. Each case's config has `name` set to its
  case name.
- `study sweep` validates every case before it writes any, and writes
  `<out>/<sweep>/study.json` (kind `sweep`: the sweep file, base config path and hash,
  the swept keys, and each case's name, variant and settings) beside the cases.
- `foamtools push <out>/<sweep>` sends the whole folder; `foamtools run <out>/<sweep>`
  runs its cases one after another on the host (each as `run` would, settle watcher
  included); `watch`, `status` and `stop` take the folder too.
- `study results` prints the cases (what each changes, finished or not, energy
  balance) and every output side by side, with a difference column when there are two
  cases. Cases not finished show `-` and the command exits 1 after printing.
  `--outputs` takes comma-separated globs; `--celsius` prints temperatures in °C.
  `--csv` writes a tidy table: a row per case per output, with a column per swept key.
- `study fixture` trims a finished sweep for tests as it does a mesh study.

---

## Example 1: composite wall (blocks mode)

```yaml
foamtools: 1
recipe: cht-steady
name: composite_wall
description: 1D conduction, volumetric source, contact resistance. See README.md.

materials:
  heater_si:   { phase: solid, k_W_per_mK: 150, rho_kg_per_m3: 2330, cp_J_per_kgK: 700 }
  spreader_al: { phase: solid, k_W_per_mK: 167, rho_kg_per_m3: 2700, cp_J_per_kgK: 896 }

geometry: { mode: blocks }

regions:
  heater:
    type: solid
    material: heater_si
    box_m: [[0.00, 0, 0], [0.01, 0.01, 0.01]]
    cells: [20, 1, 1]
    heat_sources: [{ power_W: 5.0 }]
  spreader:
    type: solid
    material: spreader_al
    box_m: [[0.01, 0, 0], [0.03, 0.01, 0.01]]
    cells: [40, 1, 1]

interfaces:
  - between: [heater, spreader]
    contact: { R_m2K_per_W: 1.0e-4 }

boundaries:
  hot_end:  { where: { region: heater, face: x- },   condition: { type: adiabatic } }
  cold_end: { where: { region: spreader, face: x+ }, condition: { type: fixed_temperature, T_K: 323.15 } }
  sides_heater:   { where: { region: heater,   face: [y-, y+, z-, z+] }, condition: { type: empty } }
  sides_spreader: { where: { region: spreader, face: [y-, y+, z-, z+] }, condition: { type: empty } }

run:
  iterations: 2000
  convergence: { residual: 1.0e-8, energy_balance_rel: 0.001 }
```

## Example 2: a sealed electronics box (stl mode)

This is the shape a project config takes; it lives in the project's folder, not in
this repo. Values are illustrative. The internal air is a sealed fluid (`cht-steady`
0.14.0).

```yaml
foamtools: 1
recipe: cht-steady
name: enclosure_baseline
description: Sealed enclosure, SoC 25 W, 50 degC ambient, fins vertical.

geometry:
  mode: stl
  scale: 1.0
  domain: { min_m: [-0.20, -0.40, -0.014], max_m: [0.29, 0.43, 0.35] }

regions:
  outside_air:  { type: fluid, material: air, point_inside_m: [0.044, 0.018, 0.200] }
  inside_air:   { type: fluid, material: air, point_inside_m: [-0.020, 0.000, 0.000],
                  sealed: true }
  lid:          { type: solid, material: al_6060, stl: geometry/heatsink_lid.stl,
                  emissivity: 0.85, mesh: { level: [4, 5] } }
  pedestal:     { type: solid, material: al_6061_t6, stl: geometry/pedestal_with_gap_filler.stl,
                  emissivity: 0.1 }
  soc:          { type: solid, material: silicon, stl: geometry/soc_heat_source.stl,
                  heat_sources: [{ power_W: 25 }], emissivity: 0.9 }
  tray:         { type: solid, material: al_5052_h32, stl: geometry/tray_sealed.stl, emissivity: 0.85 }

interfaces:
  - between: [soc, pedestal]
    contact: { R_m2K_per_W: 1.0e-5 }
  - between: [pedestal, lid]
    contact: { thickness_m: 8.0e-4, k_W_per_mK: 8 }

boundaries:
  mounting_wall: { where: { domain: z- }, condition: { type: wall, emissivity: 0.9 } }
  open_faces:    { where: { domain: [x-, x+, y-, y+, z+] }, condition: { type: open } }

physics:
  gravity_m_per_s2: [0, 9.81, 0]
  ambient: { T_degC: 50, p_Pa: 101325 }
  flow: laminar
  radiation: { model: fvDOM }

mesh: { background_cell_size_m: 0.02, refinement_offset: 0 }
run:
  iterations: 3000
  convergence: { residual: 1.0e-5, energy_balance_rel: 0.005 }
  parallel: { processes: 8 }
```

