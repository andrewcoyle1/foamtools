# Overnight, 9-10 Dec 2026: Compare and What If in the SOLIDWORKS add-in (0.10.0)

Built while nobody could answer questions: the decisions taken are listed below, to
undo or change in the morning. Nothing committed; SOLIDWORKS, the run host and the
project folder weren't touched (the checks copied a study's export into the scratchpad).

## What was built

1. **Compare** (Flow Simulation's Compare, Delta mode): `Compare.cs` (model),
   `CompareForm.cs` (window). On the foamtools tab (*Compare*), the study tree (right
   click: *Compare studies…*, *Compare design points…*) and opened by a What If when its
   run ends. Columns: the configuration's studies and the cases of every sweep folder in a
   study's `cases` (a What If's titled by design point); a reference column; value and
   difference per column; goals first (equation goals, then goals), then every output, the
   energy balance last; `absent` outputs noted as "not in the mesh"; Highlight min/max;
   Copy table, Save CSV; *Update results* pulls what isn't here and runs `foamtools
   results` per column.
2. **What If analysis** (Flow Simulation's Parametric Study, What If mode): `WhatIf.cs`
   (model), `WhatIfForm.cs` (window: Input Variables, Output Parameters, Scenario tabs;
   Edit Variation dialog), `Dimensions.cs` (dimension parameters in SOLIDWORKS). On the
   tab (*What If*) and in the study tree (a What If group: input variables, design points
   and their state; double click opens; Delete to the Recycle Bin). Build writes a
   foamtools sweep and builds it; Run builds, pushes, queues the design points, follows the
   queue, pulls, reads each design point's results and opens Compare.
3. **foamtools (Python): a sweep variant may start from its own config**
   (`variants.<v>.base: <path>`, relative to the sweep file; same recipe as the sweep's
   base; recorded in study.json). Needed for dimension parameters, where each design
   point has its own geometry. `studies/sweep.py`, `docs/config-format.md`, three tests in
   `tests/test_sweep.py`. Recipe output unchanged (no version bump).
4. The pane: steps can be optional (a design point's `results` failing doesn't stop the
   others) and a sequence has a finish hook (dimensions are put back however it ends);
   `status` of a queued study is read by its QUEUE line (between two cases the current case
   is NOT RUNNING while the queue goes on: the pane would have pulled too early).

## Sources

- Flow Simulation's words and layout, from its installed help
  (`C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS Flow Simulation\lang\english\Docs\UG_HTML\main\t\`):
  `ba.html` "Input Variables" (Add Simulation/Dimension Parameter, Remove Parameter, Edit
  Variation: Discrete Values, Range with Number, Range with Step, Step Around; Combine,
  Separate), `bp.html` "Output Parameters" (Add Goal), `74.html` "Scenario" (design points,
  Refresh, Move Left/Right, Delete Design Points, Copy), `bh.html` "Make a What If Analysis
  Study", `7x.html` "What If Analysis", `4v.html` "Calculation (Parametric Study)",
  `8z.html` "Compare Results of Various Projects" (Projects to Compare), `0m.html` "Compare
  Goal Plots" (table, Highlight Min/Max, Delta, Copy).
- SOLIDWORKS API names (dimensions): the installed interop by reflection and
  `api\sldworksapi.chm` (listed in the add-in README, "Where it comes from").

## Decisions taken (change them if they're wrong)

- **Where a What If lives:** `<study>\whatif\<name>.whatif.json`, not in the choices: the
  Python choices reader refuses keys it doesn't know, and a What If is a set of runs of a
  study, not a setting of it. Its sweep is `whatif\<name>.sweep.yaml` (base
  `../<case>.yaml`), built into `cases\<case>_<name>\` so two studies' What Ifs never share a
  folder on the run host. Variants (design points) are `dp1`, `dp2` ...
- **Units in the window:** ambient °C, background cell mm, power W, k W/(m·K), contact
  K/W (times the import's contact area into m²K/W, as the import renders it) or m²K/W
  when the study's contact is given that way, level a whole number, dimensions mm or °.
- **What can vary:** what the study's choices hold (ambient, background cell, heat source
  powers, emissivities with radiation on, the study's own materials' k (kx, ky, kz
  separately), contact resistances, mesh levels). Library and CAD materials aren't offered
  (their k isn't in the config under a key the study owns): make it one of the study's on
  the Material page first. Gravity, domain, boundaries, surface sources: not offered yet.
  Power 0 becomes `heat_sources: []`.
- **Design points** are stored explicitly (so edits survive); Refresh makes them again.
  Combinations: the first input variable changes slowest; a Combine group counts as one.
  Over 1000 combinations makes none; over 200 design points is a problem (a queue that
  long is a mistake more often than not).
- **Run** reuses the Run dialog (host, processes, build first, load results); "processes"
  re-renders the study's config as for a study's run.
- **Compare's reference** for a What If is the study itself (its own case); goals listed
  first are the What If's output parameters.
- **Dimension parameters** are set in the active configuration only
  (`swSetValue_InThisConfiguration`) and put back afterwards; the document isn't saved.
  The study's document must be the active one, or the build stops before changing
  anything.

## Verification

- Add-in: `dotnet build` into the scratchpad, 0 errors, 0 warnings (also the checker).
- Checker: **251 PASS, 0 FAIL** (203 before tonight; 250 before the QA fix). Sections 19 (What If) and 20
  (Compare) are new, plus a queued study's `status` reading. Run on a copy of a real
  study's export and choices with its finished case (the brief's command); it built two
  sweeps with `foamtools study sweep` (4 design points of settings; 2 of a stand-in
  dimension, each from its own rendered config). The first run found three faults in the
  checks themselves (a column index, a button clicked in a window not shown, and the next
  point): fixed, run again.
- A contact resistance as an input variable is written at full precision; the import
  writes 6 significant figures, so a design point at the study's own R differs from the
  study's config in the 7th figure (2.4e-6 relative). Harmless; the check allows it.
- The windows drawn by the checker were looked at (Scenario tab, Compare with min/max).
  Compare's left list was too narrow at first (the splitter distance was clamped before the
  window had its size); fixed.
- QA by the parent session found two defects, both fixed: (1) an exception other than an
  I/O or invalid-operation one in a step's set-up (a COMException from SOLIDWORKS setting a
  dimension) escaped the pane's step runner: the dimensions weren't put back and the pane
  stayed busy. The runner now catches any exception there, and `Dimensions.Restore` puts
  each dimension back on its own (a COM error on one doesn't stop the rest; the message
  lists what to set by hand, in mm or degrees). Checker section 19b: a stand-in whose Set
  throws that COMException; Restore called, the pane not busy, the error logged.
  (2) the Flow Simulation help pages the wording comes from are now cited (Sources).
- Python: **677 passed, 6 skipped** (`pytest`, 3 new sweep tests); `ruff check .` and
  `ruff format --check .` clean.

## Not tried (needs SOLIDWORKS, the run host or a person)

- Nothing here was loaded in SOLIDWORKS: the tab's two new buttons, the tree's What If
  group in a FeatureManager tab, the windows over SOLIDWORKS.
- **Dimension parameters**: picking a dimension, setting it, the export per design point
  and putting it back. Written from the installed help and interop only. Try it on a copy
  of a part first.
- A What If run on the host (push of a sweep, the queue, following it, pull, results):
  each command is one the CLI already runs for sweeps (`run <study>` queues), but this
  sequence from the pane hasn't run.
- Compare's *Update results* against a real host.

## Rebuild and try

With SOLIDWORKS closed (it holds the DLL):

```powershell
dotnet build "C:\Users\andrew\Documents\foam\tools\solidworks-addin" -c Release
```

No new registration is needed (same path, same class). Then in SOLIDWORKS:

1. **Compare:** foamtools tab > *Compare*: the configuration's studies ticked, the first
   with results the reference. Tick another study; *Delta to this* by the Reference list;
   *Highlight min/max*; *Copy table*.
2. **What If:** foamtools tab > *What If* (or the study tree's What If group > double
   click, a name): *Add Simulation Parameter…*, pick e.g. a body's emissivity, *Edit
   Variation* (Range with Number 0.1 to 0.9, 3 values); add Ambient, Discrete Values
   `40, 50`; the Scenario tab shows 6 design points. *Build* (the pane's log shows `study
   sweep`), then *Run…* (pick the host; the design points run one after another). When
   the queue ends the pane pulls them and Compare opens.
3. **Dimension (untried):** in the graphics area double click a feature, click a dimension,
   then *Add Dimension Parameter*; two values; *Build*: watch the model change per design
   point and come back to its value at the end (pane log: "Dimensions put back").

The checker, as tonight:

```powershell
dotnet build tools\solidworks-addin\check -c Release
tools\solidworks-addin\check\bin\Release\net48\Check.exe <foamtools.exe> <export> <new folder> --choices <choices.json> --case <finished case>
```

## Open questions

- Should a What If's design points share the study's mesh where only settings change
  (one mesh, several solves)? Today each design point meshes from scratch.
- Gravity, boundary conditions and surface source power as input variables (Flow
  Simulation offers them): add them?
- A design point's dimension changes contact areas: a contact resistance given in K/W is
  converted with the study's area for a K/W input variable (the design point's own config
  has its own areas for the rest). Fine for now?
- Compare's columns for studies of other configurations (Flow Simulation compares any
  projects): only this configuration's today.
