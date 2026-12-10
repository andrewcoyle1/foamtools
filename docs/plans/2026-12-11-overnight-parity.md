# Overnight 10-11 Dec 2026: Flow Simulation parity

Branch `wip-2026-12-10` (local only, not pushed). Each item was built as a vertical slice:
schema, recipe, docs, a verification problem where it is physics, the add-in page and
checker section, then one commit. Nothing ran on the Mac or in SOLIDWORKS: every run was
in WSL (OpenFOAM v2412), and every add-in check was the checker exe outside SOLIDWORKS.

Final state at bad003c: pytest 807 passed, 7 skipped. ruff clean. The add-in and checker
build with 0 errors and 0 warnings. The checker passes 336 of 336 on a real export,
its choices and its case. cht-steady is at **0.25.0** and the add-in at **0.20.0**.

## 1 Per item

| # | Item | Outcome |
|---|---|---|
| 1 | Two-resistor components | landed **1995667** (cht-steady 0.21.0, add-in 0.11.0) |
| 2 | Heat transfer coefficient boundaries | landed **9f9c64c** (0.22.0, add-in 0.12.0 Outer wall) |
| 3 | Goal plots | landed **dedc16a** (`foamtools history`, add-in 0.13.0 Goal plot tab; no recipe change) |
| 4 | Report | landed **6d59d5e** (`foamtools report`, add-in 0.14.0; no recipe change) |
| 5a | Velocity and mass-flow inlets (environment pressure: the existing `open`) | landed **0392507** (0.23.0, add-in 0.15.0) |
| 5b | External fans with a fan curve | landed **6880b76** (0.24.0, add-in 0.16.0) |
| 5c | k-omega SST | **moved to branch `wip-2026-12-10-sst`** (7bc05ec): turbulent_channel NOT VERIFIED on pressure drop (below) |
| 6a | Perforated plates | landed **b899172** (0.25.0, add-in 0.17.0) |
| 6b | Porous media | **moved to branch `wip-2026-12-10-porous`** (f3b4a86): porous_column NOT VERIFIED (below) |
| 7 | Parametric Study, Goal Optimization | landed **6188e6c** (add-in 0.18.0; no recipe change) |
| 8 | Heat pipes | landed **6e6392e** (add-in 0.19.0; rendered from the choices, no recipe change) |
| 9 | Compare across configurations and documents | landed **bad003c** (add-in 0.20.0) |

Every recipe bump rebuilt every verification case at both versions. In each case only the
version line differed, apart from 0.25.0: `foamtools.json` gains `perforated_plate: null`
on open faces, so the config hash changes.

### The two parked branches: decisions for you

- **SST (`wip-2026-12-10-sst`).** Heat is within tolerance (-3.9 % at Re_Dh 1e5, tolerance
  7.8 %), m is exact and the balance closes. The pressure drop is 12.8 % below Dean plus
  an entrance term, against a tolerance of 8 % set before running.
  - The fully developed Cf is 7.8 % below Dean's correlation and doesn't change with the
    mesh (three meshes).
  - The entrance K comes out at about 0, not 0.1.
  - This looks like SST with wall functions against a smooth-pipe correlation, not a bug.
    Either accept a wider drop tolerance with that reason written down, or find a
    published SST channel result to verify against.
  - The recipe version is not bumped on the branch: bump it when merging.
  - Smoke runs (30 iterations) on conjugate_cavity_stl and sealed_cavity show no errors.
- **Porous zones (`wip-2026-12-10-porous`).** The pressure drop is -0.72 % at 200 cells,
  against a tolerance of 1e-4 meant as "exact". It falls with the mesh: -0.30 % at 400
  cells and -0.11 % at 800.
  - The cause is the cell velocities swinging at the zone's edges (Rhie-Chow across the
    resistance jump).
  - Accept a mesh-dependent tolerance, or keep porous zones out.

## 2 Verification table (WSL, v2412; tolerances written before each run)

| Problem | Quantity | Error | Tolerance | Result |
|---|---|---|---|---|
| two_resistor_stack | Tj | 9e-5 K | 0.01 K | VERIFIED |
| two_resistor_stack | heat split | 1.7e-8 W | 8e-6 W | VERIFIED |
| convective_faces | temperatures | ≤ 1.7e-4 K | 0.01 K | VERIFIED |
| convective_faces | heat flows | 1e-13 W | 1e-6 W | VERIFIED |
| forced_channel | m | -2.6e-13 kg/s | 2.9e-10 kg/s | VERIFIED |
| forced_channel | dp | -0.34 % | 1 % | VERIFIED |
| forced_channel | Q | -2.8e-9 W | 2.92e-6 W | VERIFIED |
| forced_channel_mass | m | exact | 2e-10 kg/s | VERIFIED |
| forced_channel_mass | dp | -0.33 % | 1 % | VERIFIED |
| forced_channel_mass | Q | -1.3e-10 W | 4.03e-6 W | VERIFIED |
| fan_channel | m | +0.20 % | 1 % | VERIFIED |
| fan_channel | dp | -0.26 % | 1 % | VERIFIED |
| fan_channel | Q | +0.20 % | 1 % | VERIFIED |
| perforated_column | dp | -5.0e-6 Pa | 5.6e-4 Pa | VERIFIED |
| perforated_column | m | -2.0e-12 kg/s | 2.25e-10 kg/s | VERIFIED |
| heat_pipe_bar | every T, pipe drop, contact jump | 0 at the printed digits | 0.01 K | VERIFIED |
| heat_pipe_bar | Q out of the cold face | -1e-9 W | 5e-3 W | VERIFIED |
| turbulent_channel (branch) | dp | -12.8 % | 8 % | NOT VERIFIED |
| turbulent_channel (branch) | Q | -3.9 % | 7.8 % | within |
| porous_column (branch) | dp | -0.72 % | 1e-4 | NOT VERIFIED |

Controls that show each problem tests what it claims:
- two_resistor_stack with plain contact resistances: Tj 7.87 K off.
- convective_faces without its h group: the cap 6.39 K high.
- perforated_column's plate built as one cell of explicit porosity (the first try): -22 %.

Each verified problem has a fixture in `tests/data/<problem>_run`.

### Keywords not checked against v2512

All were copied from the v2412 tutorials and source in WSL; none has been run on v2512.
Each recipe README lists the tutorial path for its keywords:
- `externalWallHeatFluxTemperature` (`mode coefficient`)
- `surfaceNormalFixedValue`, `flowRateInletVelocity` (`massFlowRate`), `fixedFluxPressure`
- `fanPressure` (inline table, `direction in`)
- `createBaffles` + `porousBafflePressure`
- `thicknessLayers` / `kappaLayers` on the two-resistor faces
- on the branches: `kOmegaSST` with its wall functions, and `explicitPorositySource`

## 3 Decisions you may want to undo

- **Two-resistor:**
  - The junction is a solid of k 1000 W/(m K). Flow Simulation says "high conductivity
    body" and gives no value.
  - Both the top and the bottom faces are picked. Flow Simulation takes the opposite face
    itself.
  - Refused with it: blocks mode, a contact resistance on the component, and an
    orthotropic junction.
- **Heat transfer coefficients:**
  - Refused: convective domain faces with radiation in the air, h groups on orthotropic
    solids, and h groups on a component's top or bottom.
  - A face group with h is adiabatic on its other side.
- **Goal plots:** drawn with GDI+ (no chart library). Long series are thinned to about
  2000 points, with the last settle window kept whole.
- **Report:** the goals are the choices' goals, else every `T_max_`. The page is fully
  self-contained: inline SVG plots, PNG data, no network.
- **Item 5 split into 5a, 5b and 5c.** The "environment pressure outlet" is the existing
  `open` face (prghTotalPressure at ambient).
  - Inlets and fans are refused with radiation in the air, and without an open face
    somewhere.
  - Fans draw still ambient air only (p0 0).
  - On the SST branch, the turbulence length defaults to 1 % of the model's size.
- **Perforated plates:**
  - A plate is a porous baffle one cell inside the face.
  - Only the loss coefficient (Flow Simulation's Complex holes) is built. Free-area ratios
    (Round, Rectangular or Polygon holes) are not, because the help gives no relation.
  - An open face with a plate is named `open_<face>`.
- **Goal Optimization:**
  - Dimensions can't be the input variable.
  - Every case is kept and starts from scratch: Flow Simulation's options to save cases
    or start from previous results aren't offered.
  - A bisection step is added when the secant's bracket hasn't halved over two
    calculations. On a steep test curve this took 17 calculations down to 5. This departs
    from a pure secant.
- **Heat pipes:**
  - The conductivity is isotropic k 50000 W/(m K), as Flow Simulation's help says. That is
    not the orthotropic axis the goal mentioned.
  - The heat-in side is picked as the bodies touching the pipe, not as faces, since the
    resistance goes on those contacts as R'' = R × their contact area.
  - Refused: a pipe body with a chosen material, a two-resistor component, or an existing
    contact resistance on a heat-in pair.
- **Compare elsewhere:**
  - Studies of other configurations and documents are added unticked.
  - Another document's studies (beyond Flow Simulation, which compares configurations of
    one model) are found from its folders alone. The document needn't be open or present.

## 4 What to try

### In SOLIDWORKS (add-in 0.20.0)

Build it with SOLIDWORKS closed, then install it as its README says (RegAsm as
administrator):

```
dotnet build tools\solidworks-addin -c Release
```

Then, on a study of your own (or a copy of one):

1. **Two-resistor component** (tab): pick a package body's top and bottom faces and
   enter θJC, θJB and the power. Check its tree item, and that `check` passes.
2. **Outer wall**: pick faces, enter h and T. Then on the **Domain** page, set a face to
   a wall with h.
3. After a run's results: the results window's **Goal plot** tab (select outputs, see the
   criterion band). Then **Report** on the tab, which opens report.html.
4. **Domain** page kinds: Inlet Velocity, Inlet Mass Flow, External Inlet Fan (curve box),
   and a perforated plate on an open face or a fan.
5. **Goal Optimization**: pick an input variable, a range, a target goal and a value.
   Run it, and it builds, runs and reads one step after another on the Mac.
6. **Heat pipe**: pick the pipe body and the bodies at its heat-in end, and enter R in K/W.
   The page shows the contact area.
7. **Compare**: use *Add other configurations* (with a second configuration's study) and
   *Add studies from a folder…* (another part's `.foamtools` folder).

### On the Mac (v2512), in PowerShell with the venv on

Each of the seven new problems runs the same way. Replace `<p>` with two_resistor_stack,
convective_faces, forced_channel, forced_channel_mass, fan_channel, perforated_column, or
heat_pipe_bar:

```
foamtools build verification/<p>/case.yaml
```

```
foamtools push cases/<p>
```

```
foamtools run cases/<p> --watch
```

```
foamtools pull cases/<p>
```

```
foamtools verify verification/<p> --case cases/<p>
```

The earlier outstanding Mac run is still waiting: face_emissivity_gap (CLAUDE.md, Next).
`foam-remote.sh` didn't change tonight, so no `foamtools setup` is needed.
