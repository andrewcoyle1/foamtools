# Results on the model: cut plots, surface plots, coloured bodies (design note)

9 Dec 2026. Status: proposal, nothing built. The SOLIDWORKS add-in reaches Flow
Simulation's setup and goals (0.4.0); what it lacks most is Flow Simulation's results in
the graphics area: cut plots, surface plots, and parts coloured by temperature. Today a
run comes back as `postProcessing/`, logs and `foamtools.json` (a results-only pull): goal
values, no fields. This note compares three ways to show fields and recommends one.
Nothing here is decided; the questions at the end are the user's.

## What it must do (from the Flow Simulation screens)

- A cut plot: temperature (and velocity in the air) on a plane through the model, with a
  colour bar, at a position the user picks.
- A surface plot: temperature on the bodies' faces (where are the hot spots on a lid).
- Numbers you can trust: the plotted values must be the solver's, checked against a
  known answer, as every other output (rule 5 in CLAUDE.md).
- Work from the PC after a pull (no OpenFOAM on Windows), within the 24 GB Mac and a
  pull of a few hundred MB at most.

## A. Bodies coloured by their temperature (no fields)

The add-in colours each body by a goal it already has (`T_max_` or `T_mean_` from
results.json) with a colour bar in the pane, as a temporary display (not saved in the
document).

- Cost: small, about a day. No recipe change, no new data.
- Verified by: check/ computes each body's colour from results.json (the mapping is
  testable); how SOLIDWORKS shows it, by the user. The SOLIDWORKS calls (a body's
  appearance or colour, and taking it back off) are not yet looked up: to be checked in
  the installed API help before writing them.
- Limits: one colour per body, no gradients, nothing in the air. A quick overview, not a
  cut plot.

## B. Sampled surfaces in the case, drawn on the PC (recommended)

The recipe asks the solver to sample temperature (and U in fluids) on chosen planes and
on the bodies' outer faces at the end of a run, written as small surface files in
`postProcessing/`, so a results-only pull brings them. `foamtools plot <case>` draws them
on the PC (matplotlib: filled triangles with a colour bar, PNG), and the add-in shows the
PNGs in the pane, next to the goal table. Planes would be a choices key (e.g. `plots: [{
normal: z, at_m: 0.012 }]`), picked on a page with a plane or a face.

- Cost: medium, about 3-4 days: a recipe change (a version bump, fingerprints, a
  verification case), a reader and a renderer in Python, a page and a pane view in the
  add-in.
- OpenFOAM side, unverified: OpenFOAM can sample fields on cutting planes and patches
  with a function object written at the last time; the exact v2512 function object, its
  keywords, the surface format and how it behaves per region in a multi-region case must
  be copied from a v2512 tutorial on the Mac before use (CLAUDE.md, version discipline).
  The alternative, `foamToVTK` of the last time in the Allrun, writes whole meshes (a
  3 M cell case: GBs), too big for a results-only pull.
- Verified by: a verification problem with a known field, e.g. composite_wall_stl (T
  linear across each slab): the sampled values on a plane across the slabs must match the
  exact solution to the tolerance the problem already uses, and the mean over a patch must
  match the face temperatures `verify` reads. The images themselves by eye.
- Works from the command line too (CLI parity, as every add-in step).

## C. Plots drawn in the SOLIDWORKS graphics area

The add-in reads B's surfaces and draws them in the model view as coloured triangles,
as Flow Simulation does (rotate, zoom with the model).

- Cost: large, a week or more: SOLIDWORKS' ways of drawing an add-in's own graphics
  (temporary bodies, or the view's OpenGL hook) need finding in the API help and trying;
  colouring per vertex may not be offered by the simpler ones.
- Verified by: B's data (the same numbers); the drawing only by eye in SOLIDWORKS.
- Builds on B: the same files, only drawn elsewhere.

## Recommendation

B first: it is the only one whose numbers can be checked against a known answer without
SOLIDWORKS, it works from the command line, and it fits the results-only pull. A is
cheap enough to add beside it for an overview. C later, on B's files, once B's plots are
trusted.

## Questions for the user

1. B needs a recipe change and a verification run (WSL, then the Mac): go ahead?
2. Planes chosen in the add-in (a page with a plane or face picked) or fixed ones (three
   planes through the heat sources' centre) to start with?
3. Drawing on the PC with matplotlib only (already light), or a 3D library (pyvista,
   heavier) for views of the surfaces at an angle?
4. Velocity in the air (vectors on the cut) as well as temperature in the first version?
