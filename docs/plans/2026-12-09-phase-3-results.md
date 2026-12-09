# Phase 3: results you can see, and a first run through the add-in (plan)

9 Dec 2026. Status: proposal. Phases 1-2 brought the SOLIDWORKS add-in to Flow
Simulation's setup: bodies, materials, volume and surface heat sources, radiative
surfaces on bodies and faces, contact resistances, the domain and its faces, goals and
equation goals, studies, a Run dialog. Every setting has been tried in SOLIDWORKS except
a whole run started from the add-in. What Flow Simulation still has and foamtools lacks
for a sealed, naturally cooled enclosure is mostly on the results side: temperatures you
can see on the model, and goals on faces. This plan orders that work. The design note
`2026-12-09-results-on-the-model.md` compares the ways to show fields (A, B, C); this plan
takes its recommendation (B, then A) and adds two smaller steps around it.

## Step 0. A whole study run from the add-in (the user's run; no code unless it breaks)

Set up in SOLIDWORKS, Run dialog (check, build, push, run, follow, pull), goal table. The
add-in's Run dialog and pull have been checked only outside SOLIDWORKS. The study is the
user's enclosure (about 3.2-3.5 M cells, 4-5 GB on the Mac, one to two hours); its result
should match the same setup built by hand (project notes), which makes it a check of the
whole chain: export, faces, render, case, run, results.json, goal table.

- Done when: the goal table shows the run's goals and they match the hand-built run's to
  the digits its settings allow (same geometry and setup: identical).
- Cost: the Mac's time; Claude only reads logs and fixes what breaks.

## Step 1. Goals on faces (small: about a day)

Flow Simulation's surface goals are on faces (the mean and maximum temperature of the
faces picked, the heat through them). foamtools' surface goals are on whole interfaces
(`T_<a>_to_<b>`, `Q_<a>_to_<b>`). A surface source's faces are the obvious first use: the
temperature of the faces a heater film or a part's footprint sits on.

- Recipe (0.18.0): outputs per face group, `T_mean_<zone>`, `T_max_<zone>`, `Q_<zone>`
  (area mean, maximum, sum of wallHeatFlux over the group's patches on the solid's side),
  with surfaceFieldValue as the interface outputs already use it. A group may carry no
  setting at all (`faces: { lid_top: {} }`), only to be a goal.
- Choices: `face_goals` (name: faces), rendered as groups; the add-in's Goals page takes
  faces; the goal table and tree show them.
- Verified by: face_source_wall and face_emissivity_gap (each group is one face of a 1D
  problem whose face temperature and heat are known): new outputs equal the exact face
  values within the existing tolerances.

## Step 2. Sampled planes and faces in the case (design note's B: 3-4 days)

- Recipe (0.18.x): a `surfaces` function object per region, `writeControl onEnd`, as
  tutorial chtMultiRegionFoam/windshieldCondensation (`type surfaces; libs (sampling);
  region <r>;`, checked in v2412 9 Dec 2026), with cutting planes the choices name (`plots:
  [{normal: z, at_m: 0.012}]`) and each solid's outer faces. The surface type for a plane
  (cuttingPlane, as tutorial simpleFoam/motorBike) and the file format (`raw` or `vtk`,
  both in tutorials) to be read from the v2412 sources before writing; then confirmed on
  v2512. A plane through 3 M cells is about 20 k faces: a few MB, fine for a results-only
  pull.
- Verified by: a plane across composite_wall_stl (T linear in each slab: the sampled
  values must match the exact solution within the problem's 0.01 K) and a face plot whose
  area mean equals the face temperature `verify` reads.
- `foamtools plot <case>`: PNGs (matplotlib, triangles coloured by T, a colour bar in °C,
  the same scale across plots), and `results --json` lists them.
- Add-in: a Plots page (a plane picked in SOLIDWORKS, or a face: its normal and position),
  a Plots group in the tree, the PNGs in the pane beside the goal table.

## Step 3. Bodies coloured by temperature (design note's A: about a day)

**Superseded 9 Dec 2026 (the user's choice): all plotting, this step's included, is done
in ParaView (`foamtools paraview <case>`, the add-in's 7 ParaView step), not in
SOLIDWORKS. The text below is kept as it was planned.**

Each body coloured by its maximum or mean temperature (results.json), a colour bar in the
pane, as a temporary display taken off again (nothing saved in the part). The SOLIDWORKS
calls to be found in the installed API help and tried on the live part from a probe exe
first, as the domain's temporary bodies were.

## Later

- Plots drawn in the graphics area (the design note's C), on Step 2's files.
- From Flow Simulation, if a project needs them: forced flow (fans, set velocities),
  turbulence, transient runs with air (parked 7 Dec 2026), porous plates, two-resistor
  components, a goal plot while running (the pane follows `status` once a minute today).

## Order and why

0 first: it tests everything built so far on a real model before more is added on top,
and it runs on the Mac while 1 is built. 1 before 2: small, and the face goals give 2's
plots numbers to be checked against. 3 last: cheap, but the least informative.

## Questions for the user

1. Step 0: run the enclosure study from the add-in now (about 3.3 M cells, 4-5 GB, one to
   two hours on the Mac)?
2. Steps 1-3 in this order, or plots first?
3. Plots: planes picked in the add-in, or three fixed planes through the heat sources to
   start? Velocity in the air as well as temperature?
