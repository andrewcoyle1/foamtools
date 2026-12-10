# foamtools add-in for SOLIDWORKS (0.22.0)

Sets up, runs and reads foamtools cases from inside SOLIDWORKS, the way Flow Simulation
does: a **foamtools** CommandManager tab whose commands open PropertyManager pages where
bodies are picked in the model, a **study tree** in the FeatureManager, and a task pane
for the run. It does no CFD itself: the setup is a choices file
(`docs/choices-format.md`) that `foamtools geometry import --choices` renders into the
config, and every step is a `foamtools` command whose output shows in the pane, so all of
it can be repeated from PowerShell.

## The study

Each document and configuration gets a study folder beside the document, and can hold
more studies (Flow Simulation's projects: Clone study), which share its export:

```
<folder>\<document>.foamtools\<configuration>\
    <document>_<configuration>.choices.json   what you chose (the tab and the tree edit it)
    <document>_<configuration>.yaml           the config, rendered from the choices: don't edit
    export\              geometry solidworks: one STL per visible solid body + cad_export.json
    export.previous\     the export before
    geometry\            the checked STLs (metres) and facts.json (contacts, areas, spaces, levels)
    cases\<name>\        the built case, then the pulled run
    results.json         foamtools results --json: what the goal table and the tree show
    results_history.json  written with it (0.13.0): each output's history, for the goal plot
    report.html          8 Report (0.14.0): the study on one self-contained page
    active_study.txt     the study the tab, tree and pane work on (empty: the first)
    studies\<study>\     a cloned study: its own choices, yaml, geometry\, cases\, results.json
        <document>_<configuration>_<study>.choices.json / .yaml   (export: ..\..\export)
    whatif\<name>.whatif.json   a What If analysis (0.10.0): input variables, design points
    whatif\<name>.sweep.yaml    the foamtools sweep it writes when built: don't edit
    whatif\<name>\dp<k>\        a design point's geometry (dimension parameters): export\, geometry\, its config
    cases\<case>_<name>\        the What If's sweep: study.json and a case per design point (<sweep>_dp1 ...)
    whatif\<name>.goalopt.json  a Goal Optimization (0.18.0): its definition and the calculations so far
    whatif\<name>_s<k>.sweep.yaml, cases\<case>_<name>_s<k>\   its step k, built and run as a sweep
```

A study's name in the tree is the choices' `title` (it isn't rendered into the config);
its case is `<document>_<configuration>[_<study>]`. The first study can't be deleted; a
deleted one goes to the Recycle Bin.

## The foamtools tab (parts and assemblies) and menu

The tab is in sections, as Flow Simulation's (0.22.0): Study (Study, Study tree, Clone
study), Input data (General, Domain, Boundary condition ▾, Leave out, Material, Heat
source ▾, Radiative surface, Contact resistance, Electronics ▾, Mesh level), Goals ▾, Run
(Run, Watch) and Results (Results, Report, Compare, Parametric study ▾). A ▾ button opens a
list: Boundary condition (Domain faces, Outer wall), Heat source (Volume source, Surface
source), Electronics (Two-resistor component, Heat pipe), Goals (Volume goals, Contact
goals, Surface goal, Global goals, Equation goal), Parametric study (What If, Goal
Optimization). The foamtools menu lists every command once.

| Command | Page |
|---|---|
| Study | shows the task pane |
| Clone study | a copy of the active study's choices under a new name, made active |
| General | gravity, ambient, radiation (and a default emissivity), the air inside (fluid, conducting solid, or left out), background cell, cell limit, iterations, processes, description |
| Domain | the computational domain (automatic, or a box in mm) and each of its six faces: open (still ambient air; the default), a still wall where the domain is (adiabatic or at a temperature), an outer wall with a heat transfer coefficient to an external fluid (0.12.0, not with radiation yet; drawn teal), the mounting face (an adiabatic wall moved to the bodies, which stand on it), or an inlet (0.15.0; Flow Simulation's Flow Openings, Inlet Velocity in m/s normal to the face or Inlet Mass Flow in g/s through the whole face, at a temperature: its help "Create an Opening Condition", `UG_HTML/main/t/a7.html`; open faces are its Environment Pressure; not with radiation yet; drawn green; outputs `m_`, `H_`, `p_inlet_<face>`, the mean gauge pressure), or an External Inlet Fan (0.16.0; its help "Create a Fan", `t/98.html`, and "Define a Fan", `t/16.html`: a fan curve typed as `m³/s Pa; m³/s Pa; ...`, volume flow against total pressure rise from no flow; ambient air drawn in; drawn violet; rendered as `fan_<face>`); an open face or a fan may have a Perforated Plate (0.17.0; its help "Perforated Plates", `t/6g.html`, and "Perforated Plate's Properties", `t/2s.html`: Complex holes, a loss coefficient on the incoming flow, Δp = K ρU²/2; 0: none; the hole shapes worked out from a free area ratio aren't offered, their relation isn't in the help; an open face with a plate is rendered on its own, `open_<face>`; shown and deleted in the face's tree item); an emissivity for walls (0: the default). One face at least stays open, one at most is the mounting face. While the page is open the box is drawn in the model, each face a thin see-through slab: open blue, adiabatic wall grey, wall at a temperature orange, mounting face dark grey (temporary bodies: nothing is added to the part) |
| Leave out | bodies not to model, picked in the model or the Solid Bodies folder |
| Material | for the picked bodies: the CAD's, the library's, or a new one (k one value, or kx, ky, kz for a board) |
| Heat source ▸ Volume source | power per body (W; Flow Simulation's volume source); ticks make the bodies' maximum and mean temperatures goals |
| Heat source ▸ Surface source | power on faces (Flow Simulation's surface source): a name, the faces picked (faces only) and the W in all, shared among them by area at the import. The case puts it into the solid's cells beside the faces (cht-steady 0.17.0). In the tree under Surface sources, named with its W; the faces in the tooltip, highlighted on a click |
| Boundary condition ▸ Outer wall | Flow Simulation's Outer Wall with a Heat Transfer Coefficient and the External Fluid Temperature (0.12.0; its help "Specify Wall Parameters", `UG_HTML/main/t/3z.html`, and "Create a Wall Condition", `a3.html`): the faces picked (faces only) lose Q = h (T_f − T_w) A to a fluid outside the model (a cold plate, a liquid loop, a chassis) and touch nothing in it: what they touch sees an adiabatic face (cht-steady 0.22.0). A name, h (W/m²/K), T_f (°C). Their heat is the output `Q_<region>_<group>` (the group ends in the name in lower case), counted in the energy balance. In the tree under Outer walls. A domain face can be an outer wall too (the Domain page; not with radiation yet) |
| Electronics ▸ Heat pipe | a heat pipe as Flow Simulation's (0.19.0; its help "Heat Pipes", `t/5x.html`, and "Create a Heat Pipe", `t/9c.html`): the Component to Apply Heat Pipe (one body), the Effective Thermal Resistance in K/W "applied to the Heat in Faces only", the conductivity (50000 W/(m K), Flow Simulation's) and a name. Flow Simulation picks the heat-in faces; here the bodies touching the pipe at them are picked, since the resistance goes on those contacts (R'' = R x their contact area in all, shown on the page). Its other contacts (the heat-out faces) are perfect, as in Flow Simulation. A body with a chosen material, a two-resistor component, or a contact resistance on a heat-in pair is refused. In the tree under Heat pipes |
| Electronics ▸ Two-resistor component | a chip as Flow Simulation's two-resistor component (0.11.0; its Tutorial "Specifying Two-Resistor Components", `T_HTML/main/t/7o.html`, and Technical Reference "Two-resistor Components", `TR_HTML/main/t/1x.html`): the package's top face(s) (θJC, junction to case), its bottom face(s) on the board (θJB, junction to board), both K/W from its data sheet, the heat generation rate (W) and a name. Flow Simulation asks for the top face only and takes the opposite one; here both are picked (faces only, of one body). The body becomes the junction, a high-conductivity body (k 1000 W/(m K)) whose other faces are adiabatic (cht-steady 0.21.0). Its junction temperature is the volume goal `T_max_<region>`. A body with a contact resistance is refused (θ takes its place). The component's power replaces the body's own heat source (0.20.2): a new component takes it as its power once its faces are picked (until the power is typed), OK moves it into the component, and a different power is refused, the page left open. In the tree under Two-resistor components |
| Radiative surface | On bodies (all their faces) or single faces, picked in the graphics area. Flow Simulation's list: Blackbody wall (ε 1), Whitebody wall (ε 0), your named surfaces, the default, or a value of your own (saved under a name if given) |
| Contact resistance | two touching bodies, R in K/W across the contact (the page shows the area found) or m²K/W |
| Mesh level | snappyHexMesh surface level for the picked bodies (or automatic, from the wall thickness) |
| Goals ▸ Volume goals | the picked bodies' maximum and mean temperatures (Contact goals and Global goals: below, Goals) |
| Goals ▸ Surface goal | a goal on faces of one body (Flow Simulation's surface goal): a name and the faces picked (faces only). The case reports their mean and maximum temperature and the heat into the body, `T_mean_`, `T_max_` and `Q_<name in lower case>` (cht-steady 0.18.0), shown in the Goals group and the goal table. In the tree under Surface goals; also Insert surface goal on Goals. Not the same as contact goals (below: everything across a contact) |
| Goals ▸ Equation goal | a goal worked out from outputs (below) |
| Study tree | shows the study tree |
| Run | the Run dialog (below) |
| Results | reads the case's results into the goal table (asks to pull first if they aren't here) |
| Report | Flow Simulation's Report (its help, Report, `UG_HTML/main/t/6y.html`: "analysis report in ... HTML file formats"; 0.14.0): `foamtools report` of the active study's case with its choices into `report.html` in the study's folder, then opened in the browser. One self-contained page (no files beside it, no network): the goals (equation goals worked out as in the goal table) with delta, criterion and progress, the energy balance, a goal plot per goal (hover for values), the cut plots, the setup as solved (the config's materials, regions, boundaries, contacts; body notes from the choices) and every output. Also step 8 in the task pane |
| Parametric study ▸ What If | the active study's What If analysis (the last one; a new one if it has none; more in the study tree): below |
| Parametric study ▸ Goal Optimization | the active study's Goal Optimization (the last one; a new one if it has none; more in the study tree): below |
| Compare | the goals of the configuration's studies and What If design points side by side, and (0.20.0) other configurations' and other documents' studies: below |

Bodies selected before a command go into its page. OK saves the choices and renders the
config again (a few seconds, in the pane's log); goals aren't in the config, so their
pages only save the choices. Cancel changes nothing.

### Radiative surfaces

Named surfaces are kept two ways: the study's choices hold the ones its bodies use
(`surfaces`, and a body's `surface`), so the study renders the same anywhere; your
library, `%APPDATA%\foamtools\surfaces.json`, holds every one you have named, for other
studies (Flow Simulation's Engineering Database). The page lists the pre-defined walls,
the study's and the library's surfaces, the default, and a value of your own. The config
gets the emissivity, with the surface's name in a comment. Whitebody (ε 0) is verified by
the `whitebody_gap` problem: 0 reaches the case as 0 and the face reflects everything.

Scaling (0.5.0): on a display above 100 % the tree, the pane and the dialogs had
half-size text and cramped rows (seen at 200 %): SOLIDWORKS is per-monitor DPI aware, and
WinForms' default font is 11 pixels at any DPI, its pixel sizes written for 96 DPI. Fonts
are now Segoe UI in points and sizes scaled by SOLIDWORKS' window DPI over 96 (`Dpi.cs`),
and the tree's tab bitmap is
SOLIDWORKS' small image size for the display (`ISldWorks.GetImageSize`). Over Remote
Desktop the scale can change when the session reconnects (a Retina client at about 200 %,
another screen at 100 %); the tree and the pane measure again every 1.5 s and rescale.
The task pane shows what was measured (`display: SOLIDWORKS at … DPI`).

Faces (0.5.0): the page's box takes faces as well as bodies, as Flow Simulation's
radiative surfaces do; a face's setting wins over its body's. The choices keep each face
as its body, area and a point inside it (`faces`, see `docs/choices-format.md`); the
import finds it again among the faces the export recorded and writes the body's STL with
that face as a named solid, which the config gives its own emissivity (cht-steady 0.16.0
face groups, verified by `face_emissivity_gap`). **Export the geometry again** (1 Geometry)
after updating: exports made before 9 Dec 2026 hold no faces, and a face picked against
one is TODO in the config. Opened on an item, the page selects its faces again by area
and point; a face it can't find (the model changed) is dropped on OK, after a warning.

### Goals

Goals are outputs listed first in the goal table and the tree (`goals` in the choices);
they don't change the run. As Flow Simulation's:

| Kind | Page | Outputs |
|---|---|---|
| Volume goals | picked bodies; maximum, mean temperature | `T_max_<region>`, `T_mean_<region>` |
| Contact goals (called surface goals before 0.8.0) | body A, and body B touching it or the air (outside, inside); heat into A, A's face temperature | `Q_<A>_to_<B>` (W, positive into A), `T_<A>_to_<B>` |
| Global goals | every region's max / mean temperature, open faces' heat, radiation and mass flow, the mounting wall's heat | `T_max_*`, `T_mean_*`, `Q_open_faces`, `Q_rad_open_faces`, `m_open_faces`, `Q_mounting` |
| Equation goal | a name, an expression, a unit (K: shown in °C; W; none); the outputs listed, Insert puts one in; its value shown while typing once there are results | `equation_goals` in the choices |

An equation goal's expression takes outputs in SI (K, W), numbers, `+ - * / ^`,
parentheses, `min(...)`, `max(...)`, `abs(x)` and `sum(...)`, whose arguments may be globs
(`sum(Q_lid_to_*)` adds every output it matches); an earlier equation goal is used by its
name, in braces if it has spaces (`{Lid Q total}`). Equation goals come first in the goal
table, the tree and Copy/CSV; one that can't be worked out (an output this case lacks, a
division by 0) shows why instead of a value. Unticking one in the goal table does
nothing: edit or delete it in the tree.

Outputs of boundaries the mesh doesn't have (two bodies that don't touch: no patch
between them, so the case writes nothing and foamtools stands in 0 W; `absent` in
results.json) are left out of the goal table, the tree and the equation page's list.
Equations still count them (as 0), so `sum(Q_lid_to_*)` is unchanged; a goal that names
only such outputs shows "not in the mesh (bodies that don't touch)".

## What If analyses (0.10.0)

Flow Simulation's Parametric Study in What If mode, in its words. A What If belongs to a
study and varies some of its settings; each combination is a **design point**, built as a
case of a foamtools sweep (`foamtools study sweep`) whose base is the study's rendered
config, and run on the host one after another. The window has three tabs:

- **Input Variables.** *Add Simulation Parameter* lists what the study's choices hold,
  grouped as Flow Simulation's list: General Settings (ambient temperature), Global Mesh
  (background cell, mm), Heat Sources (each body's power, W), Radiative Surfaces (each
  body's emissivity, with radiation on), Solid Materials (k of each of the study's own
  materials; kx, ky and kz of an orthotropic one; a library or CAD material varies once you
  make it one of the study's on the Material page), Contact Resistances (K/W, or m²K/W as
  chosen) and Local Mesh (each body's level). *Add Dimension Parameter* takes the dimension
  selected in the graphics area (**untried in SOLIDWORKS**: see below). *Edit Variation*:
  Discrete Values, Range with Number, Range with Step or Step Around, the values shown as
  you type. *Combine* puts input variables with as many Discrete Values each in one group:
  they change together (one design point per value) instead of in every combination;
  *Separate* undoes it. *Remove Parameter*.
- **Output Parameters.** The goals reported per design point (the study's goals at first;
  tick others, or add a name or pattern such as `T_max_*`).
- **Scenario.** The design points as columns (Design point 1, 2 ...): a row per input
  variable (type a value to change one; the column is then marked `*`), a row per output
  parameter once there are results, and Status (not built, built, pulled, results).
  *Refresh* makes the design points again from the variations (the first input variable
  changes slowest), *Add Design Point* (the study's values), *Delete Design Points*, *Move
  Left/Right*, *Copy* (for a spreadsheet).

*Save* writes `whatif\<name>.whatif.json`. *Build* writes `whatif\<name>.sweep.yaml` (a
variant `dp<k>` per design point, each input variable as the config's dotted key:
`physics.ambient.T_degC`, `mesh.background_cell_size_m`, `regions.<region>.heat_sources`,
`regions.<region>.emissivity`, `regions.<region>.mesh.level`,
`materials.<material>.k_W_per_mK[.<i>]`, `interfaces.<i>.contact.R_m2K_per_W` with a K/W
times the contact area the import found) and runs `study sweep whatif\<name>.sweep.yaml
--out cases --overwrite` (asking first if its cases hold runs). *Run…* is the Run dialog
for all of them: build (if ticked), `push cases\<sweep>`, `run cases\<sweep> --clean` (the
host queues the design points), then `status` every minute until the queue ends, `pull
cases\<sweep>` and `results` for each design point (one failing doesn't stop the rest),
and the Compare window opens with the study as the reference and the design points beside
it. *Compare results* opens it any time. Problems (a value out of range, a contact the
config has no interface for, a body the study doesn't model, case paths past Windows'
260 characters) are listed under the tabs and keep Build and Run greyed out.

The sweep's name (its folder in `cases`, its cases `<sweep>_dp1` ...; 0.20.3) is the What
If's name cut to 12 characters and 6 hex digits of a hash of the study's case name and
the What If's, `tray_paint_3fa9c2` say: unique on the run host, and short, since it is in
every case's path twice and a study's folder can be deep (a OneDrive project folder put
the 0.20 name, the study's case name and the What If's, at 256-character folders and the
sweep failed). A sweep built under the 0.20 name keeps it. Unless Windows long paths are
on (`LongPathsEnabled`), a build whose case files would pass 259 characters (the design
points' folders plus the longest path in the study's own case, else 64) is refused
before anything is written.

**Dimension parameters (untried in SOLIDWORKS).** A What If with dimensions builds each
design point's geometry first: the dimensions set in the active configuration and the
model rebuilt, `geometry solidworks whatif\<name>\dp<k>\export`, then `geometry import`
of that export with the study's choices into `whatif\<name>\dp<k>\`; that design point's
variant starts from its own config (the sweep's per-variant `base`). Every dimension is
put back to its value from before and the model rebuilt when the steps end, whether they
succeeded or not; the document isn't saved (its save flag is set, as by any edit). The
study's document must be the active one. Contact resistance in K/W uses the study's
contact areas, not the design point's.

## Goal Optimization (0.18.0)

Flow Simulation's Parametric Study in Goal Optimization mode (its help "Goal
Optimization", `t/5s.html`; "Make a Goal Optimization Study", `t/bg.html`; "Criteria",
`t/55.html`; "Study Options", `t/41.html`): one input variable varied within a Range
(Minimum, Maximum) until the target goal equals the Target Value within the Maximum
Deviation. The window holds the Input variable (the settings What If's *Add Simulation
Parameter* offers; not dimensions yet), the Range, the Target goal (the study's goals, or
any output's name), the Target Value and Maximum Deviation (in the goal table's units:
temperatures in °C, a deviation in K), the Initial Values (the goal at the variable's
minimum and maximum if known: those calculations are skipped), the Maximum number of
calculations (2-50), and the calculations so far with what comes next.

As the help says, the first two calculations are at the range's ends, then "the secant
method is used for choosing the new value". Here the secant runs through the two values
nearest the target and stays inside the bracket (the neighbouring values either side of
it); when the bracket hasn't halved over two calculations the next value is its middle (a
steep test curve took 17 calculations without it, 5 with it). It stops when a goal is
within the deviation, at the maximum number of calculations, when the goal is on the same
side of the target at both ends ("no solution can be found in the specified variable
parameter range"), or when a calculation has no result.

*Run…* is the Run dialog, then step after step without asking: the step's values built as
a sweep of their own (`whatif\<name>_s<k>.sweep.yaml`, `study sweep ... --out cases`),
`push`, `run --clean`, `status` every minute until it ends, `pull`, `results` for each
calculation, the goal read from its `results.json` into the Goal Optimization's file, then
the next step. A step that doesn't start (push failing) is taken out again; Stop (stop
following) leaves the running step, and *Run…* later follows it again. Changing the
definition clears the calculations (built cases stay); *Clear Calculations* does it by
hand. *Compare* opens Compare with the study and every calculation, the target goal first.
Flow Simulation's options to save full results or only the final design point's, and to
start from the previous results, aren't offered: every case is kept and starts from scratch.

## Compare (0.10.0)

Flow Simulation's Compare (Goal Plot, table, Delta mode). *Projects to compare* lists the
configuration's studies, then the cases of every sweep in each study's `cases` folder (a
What If's named by design point, with what it changes in the tooltip); *Add sweep folder…*
adds another. One ticked column is the reference ("delta to this"): the others show
their value and the difference from it. Rows: equation goals, then goals (a What If's
output parameters; else the studies' goals, all of them), then every other output, then
the energy balance mismatch; outputs the mesh lacks in a column say `not in the mesh`,
and (0.20.1) one that no column has a value other than 0 for isn't listed: a boundary none
of the cases has (results read before 9 Dec 2026 list such outputs as 0, not absent).
Temperatures in °C, differences in K, heat in W. *Highlight min/max* marks each row's
lowest (blue) and highest (red) value. A column without results says why in the header;
*Update results* pulls what isn't here (a sweep once for all its cases) and reads it
(`foamtools results <case> --json <case>\results.json`; a study's own `results.json`).
*Copy table* and *Save CSV…* as the goal table.

Across configurations and documents (0.20.0). Flow Simulation compares "the results of
various projects coming from configurations within the same model" (its help,
`UG_HTML/main/t/8z.html`). *Add other configurations* lists the studies of the document's
other configurations (with their What If design points and sweeps), unticked, grouped as
`Studies of <document>, <configuration>`. *Add studies from a folder…* goes further than
Flow Simulation: another document's foamtools folder (`<document>.foamtools`), a
configuration's folder in it, or one study's folder; the document needn't be open or
present, since a study's folders follow from its name. Each study's own choices give its
equation goals. A folder that isn't foamtools' is refused; none is listed twice.

## The study tree (a FeatureManager tab)

Laid out as Flow Simulation's analysis tree (0.22.0):

```
Studies of <configuration>
Input data
  General settings, Computational domain
  Boundary conditions: Domain faces, Outer walls
  Bodies left out, Solid materials
  Heat sources: Volume sources, Surface sources
  Radiative surfaces, Contact resistances
  Electronics: Two-resistor components, Heat pipes
  Mesh
  Goals: Surface goals, then the goals
Parametric studies: What If analyses, Goal Optimizations
```

At first the top and the folders are open; after that the tree keeps what you opened
and closed, also when a count or a power in a name changes. A folder's warning (`⚠`) says
something inside needs you.

First the configuration's studies (▶ the active one, and whether it has a config or
results): double click makes one active; right click to clone or rename, or *Compare
studies…*; Delete sends one to the Recycle Bin. Under Parametric studies, the study's What If analyses: each
with its input variables and design points (`*` edited, and their state); double click
opens it (on the group: a new one, its name asked), right click *Compare design points…*,
Delete sends its files to the Recycle Bin (a built sweep in `cases` stays). Then its Goal
Optimizations (0.18.0): each with its definition and calculations (value → goal); double
click opens it (on the group: a new one), Delete sends its file and its steps' sweep files
to the Recycle Bin. Under Input data, the active study's
choices as Flow Simulation's analysis tree lists its input: general settings, the
computational domain, boundary conditions (one per domain face, e.g. `x max: wall at 30 °C`),
bodies left out, materials (grouped, with k), heat sources (with the total), radiative surfaces,
contact resistances (touching pairs without one listed as perfect contact), mesh levels, and goals with their values once there are results (equation
goals first, with their expressions before a run). Items are named by their setting alone
(`ε 0.12`, `al_6061 (k 170)`, `level 4`, a contact pair up to its K/W, `General settings`);
what it applies to (bodies, faces such as `lid face 431.7 mm²`, a contact's area and note)
is in the tooltip. A click selects an item's bodies and faces in the
model; a double click opens its page (on a group: a new item; on an equation goal: its
page); Delete takes the setting out. Right click a group, as in Flow Simulation: Insert
(a new item from the bodies selected; the Goals folder offers volume, contact, surface,
global and equation goals; a folder such as Heat sources offers one per group in it) and
Delete all (asks first; on a folder, every group in it; on Goals, the surface goals too). Items in red need something (`⚠`): a body without
material or emissivity, a contact that doesn't touch, a run that didn't finish or whose
energy balance isn't closed. The header says how many TODO the config still has.

## The task pane

| Button | Command (in the study folder) |
|---|---|
| 1 Geometry | `geometry solidworks export --configuration <active>`, then `geometry import export --out geometry --config <name>.yaml --choices <name>.choices.json` |
| Apply choices | the import again (each OK on a page does this) |
| View config | opens the rendered config |
| 2 Check | `check <name>.yaml` |
| 3 Build | `build <name>.yaml --out cases --overwrite` (asks first if the case holds a run) |
| 4 Run… | the Run dialog: then (check, build,) `push cases\<name>`, `run cases\<name> --clean --host <h>` |
| Status | `status cases\<name>` |
| Watch | the Watch window (below) |
| 5 Pull | `pull cases\<name>` |
| 6 Results | `results cases\<name> --json results.json`, then the goal table |
| 7 ParaView | `paraview cases\<name>`: the pulled case in ParaView (every region at the last time, coloured by T in °C) for slices, contours, flow lines and surface temperatures (0.9.0; ParaView installed separately, from paraview.org). To reuse a view of your own: save it in ParaView (File > Save State) and open another case of the same geometry with `foamtools paraview cases\<name> --state <file.pvsm>` |
| Stop | stops the command running here (a job on the run host carries on: `foamtools stop`) |

The Run dialog (Flow Simulation's Run): the run host (from `foamtools hosts`, kept for
the next run), processes (saved into the choices), "Check and build the case first", and
"Load the results when it finishes": the pane then asks `status` every minute and, once
the job has ended, pulls and reads the results into the goal table (Stop stops
following, not the job).

### The Watch window (0.21.0)

Flow Simulation's Solver Monitor for a run on the host: Watch on the tab or in the pane,
and it opens by itself when a run (the study's, a What If's, a Goal Optimization step's)
starts with "Load the results when it finishes". Every 5 s it asks `foamtools watch
<target> --once` (the helper's `frame`: '@key value' lines, then one frame of the
dashboard `foamtools watch` draws in a terminal) and shows:

- the state: running, a What If's design point k of n and its case, finished, between
  cases of a queue, not started;
- a progress bar and the line "Iteration 1234 / 10000, 12.3 %, 3.2 it/s, to endTime
  0:45:39" (a moving bar and the step's log while meshing);
- the settle check: how many of the watched outputs are still moving (the run stops
  itself once none are);
- the dashboard: the step, latest initial residuals and T range per region, the settle
  rows (moving first), the end of log.remote once it has ended.

"Run of" picks what to watch: the study's case and every sweep built in its `cases`
folder, newest first. ssh's notes (the direct cable not answering, the fallback address
used) show under the state, not in the frame; a host out of reach is tried again every
10 s. Once the run has ended it stops asking (Refresh asks again), tells the pane (a run
being followed is pulled at once, not at its next minute) and offers Load results (a What
If's design points into Compare; the study's case into the goal table). Stop the run…
is `foamtools stop` (asked first). A host whose `foam-remote.sh` predates `frame` gets
"Install it (foamtools setup)". Closing the window doesn't stop the run.

The goal table: every output, goals ticked and first, temperatures in °C, the change over
the last write interval, the energy balance and whether the run finished. Ticking an
output makes it a goal; Copy table puts it on the clipboard for a spreadsheet; Save CSV.
Its Cut plots tab (0.9.0) shows the temperature on three planes through the body with the
most heat (choices `plots`, default on; cases from cht-steady 0.19.0), one at a time,
drawn by `results --json` into the case's `plots` folder, one colour scale for all three.

Its Goal plot tab (0.13.0) is Flow Simulation's goal plot ("observe how parameters, which you
specified as goals, are changed during the calculation": its help, Goal Plot,
`UG_HTML/main/t/5t.html`, and Goal Plot Pane, `1w.html`). The table lists every output with
a history, goals first: Current Value, and the Averaged, Minimum and Maximum Value over the
last settle window (Flow Simulation's analysis interval), Delta (the range over that window,
or for flows judged on means the change between its halves' means: what the settle watcher
compares), Criterion (the settle limit, from the case's `system/settle`) and Progress
(criterion / delta, at most 100 %); goals not yet settled in red. Below, the selected outputs
against the iteration on one axis: outputs in another unit than the first selected aren't
drawn (the note says so), at most eight. The last settle window is shaded; with one output
shown, the band it must stay within (the criterion, centred on its averaged value) too.
Right-click: Copy, Save as Image… (Flow Simulation's). The histories come from
`results --json`, which writes `<stem>_history.json` beside its JSON (`foamtools history
<case>` prints them; `--json`, `--csv`). Heat flows have a row every iteration only in runs
that stop themselves (`stop_when_settled`); otherwise one per write. Long series are
thinned to about 2000 points, the last window kept whole.

The path of `foamtools.exe` is kept in `%APPDATA%\foamtools\solidworks-addin.txt` (the
venv's: `<repo>\.venv\Scripts\foamtools.exe`; SOLIDWORKS doesn't see an activated venv).
Run hosts are those in `~/.foamtools.yaml`, as from the command line; the pane uses the
one last picked in the Run dialog (else the default). A study made
with 0.1 (gravity, ambient and Leave out in the pane) gets them as its first choices; a
config written before the choices is replaced from then on (asked once, kept as
`.yaml.previous`).

The export runs `geometry solidworks`, which attaches to this SOLIDWORKS from outside
(the session must be one you started, with a window) and needs pywin32 in the venv
(`pip install -e .[solidworks]`).

## Build

Needs the .NET SDK and the .NET Framework 4.8 targeting pack (both come with Visual
Studio Build Tools), and SOLIDWORKS (for its interop assemblies, referenced from
`C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\api\redist`; another location:
`-p:SolidWorksApi=<folder>`). With SOLIDWORKS closed (it holds the DLL):

```powershell
dotnet build tools\solidworks-addin -c Release
```

## Install (once, as administrator)

SOLIDWORKS finds add-ins through the registry: RegAsm registers the COM class and calls
the add-in's own registration, which adds `HKLM\SOFTWARE\SOLIDWORKS\Addins\{b564b244-45cf-425d-a6c6-ddc9512e1aaf}`
(listed in Tools > Add-Ins) and `HKCU\Software\SOLIDWORKS\AddInsStartup\{...}` = 1 (loaded
at start-up). In a PowerShell run as administrator, with SOLIDWORKS closed:

```powershell
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\RegAsm.exe" /codebase "<repo>\tools\solidworks-addin\bin\Release\net48\FoamtoolsAddin.dll"
```

RegAsm warns that the assembly is unsigned (`/codebase`): expected for a local add-in.
The `HKCU` key is written for the account running RegAsm: if the administrator is
another account, tick the add-in's Start Up box in Tools > Add-Ins once. A rebuild at the
same path needs no new registration.

## Remove

```powershell
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\RegAsm.exe" /unregister "<repo>\tools\solidworks-addin\bin\Release\net48\FoamtoolsAddin.dll"
```

## Checking without SOLIDWORKS

Section 19b (0.20.3): What If sweep names: 12 characters of the name and a hash (another document's study with the same What If gets another), a sweep built under the 0.20 name keeps it, a study 261 characters deep refused before building, this one passes; Goal Optimization steps get names of their own.

Section 1b (0.20.1): the pages' sources: every page holds its text, number, check and combo boxes as fields that keep their values (`Fields.cs`), overrides `CheckChanged` etc. rather than SOLIDWORKS' handlers, and warns through the page (no bare control, no `Session.Warn`, read from the files by the checker). Section 20 also: an output not in one mesh and 0 in the other isn't listed; at 1.5 W it is.

Section 29 (0.20.0): Compare across configurations and documents: a second configuration's study and another document's (made beside the export, each with choices and a results.json moved by +1.5 K and -2.0 K), found from the document's foamtools folder, a configuration's folder and another document's; this configuration's own left out; a folder that isn't foamtools' refused; the window's Add other configurations and Add studies from a folder (2 added unticked, none twice), ticked, the differences read across (+1.50 K, -2.00 K).

Section 28 (0.19.0): heat pipes: a body touching another made a heat pipe (its chosen material and that contact's resistance taken out first), 0.25 K/W: the choices read back (k 50000 left as the default), one taking heat from itself dropped, the config's material `heat_pipe_hp1` at k 50000 on the body's region and R'' = 0.25 K/W x the contact area, `foamtools check`, the tree's Heat pipes group (its double click opens the Heat pipe page) and Delete.

Section 27 (0.18.0): Goal Optimization: the secant method on made-up goals (a straight line solved at its first secant value; 30 + 50/(1 + x) to ±0.001 in 10 calculations, all inside the range; a steep curve in 5; Initial Values used instead of calculating the ends; no solution in the range; the maximum number of calculations; a calculation without a result; waiting for results), the file saved, loaded and saved the same, step 1 built as a sweep by `foamtools study sweep`, its results read (K shown in °C) and the next value, the window drawn with the calculations, the tree's group, Delete.

Section 26 (0.17.0): perforated plates on an open domain face and on a fan (radiation off, the choices put back after): the loss coefficients read back, one below 0 dropped, none written for a wall, the config's `open_<face>` and `fan_<face>` with `perforated_plate`, `foamtools check`, the tree's items, and deleting the plate leaving the face plainly open.

Section 25 (0.16.0): an external inlet fan on an open domain face (radiation off, the
choices put back after): fan curves parsed and each bad one named (one point, not from no
flow, flows falling, the pressure rising, not a number), the curve read back from the
choices, a one-point curve dropped, the config's `fan_<face>` boundary with its curve,
`foamtools check`, the tree's text, the Domain page's kind drawn violet.

Section 24 (0.15.0): inlets on two open domain faces of the study (radiation turned off, the
choices put back after): an inlet velocity and an inlet mass flow read back, one without a
flow dropped, the config's `inlet_<face>` boundaries (velocity_inlet at 20 °C, mass_flow_inlet
at the ambient) out of `open_faces`, `foamtools check`, the tree's item and Delete, the
Domain page's kinds drawn green, and the import refusing inlets with radiation.

Section 23 (0.14.0): the report of the real case with the study's choices: written into the
study's folder, self-contained (no `src`/`href` but data), with its goals, balance, goal plots
and setup, the equation goals named; the tab's Report command and the pane's step.

Section 22 (0.13.0): goal plots, on the real case: the histories written beside
results.json and read, a temperature's values over the window and its progress, settled
exactly where delta < criterion; a made-up history (judged on means, progress 25 %), no
file; the axis ticks; the Goal plot tab drawn with the goals at first, one axis only (a
heat flow beside a temperature left out, said in the note), Save as Image.

Section 21 (0.12.0): an outer wall on the largest face of an isotropic body (its manifest
faces made one per triangle, put back after): choices read back, one without h dropped, the
config's group with h and T, `foamtools check`, the tree's item, page and Delete, the tab's
command; a domain face's h read back (and dropped without the fluid's temperature), the
Domain page's Outer wall kind drawn teal.

Section 20 (0.11.0): a two-resistor component on a body with no contact resistance (its
manifest faces made one per triangle, put back after): choices read back, one without
θJB dropped, the config (junction material, groups `cpu_top`/`cpu_bottom`,
`two_resistor`, the power), `foamtools check`, the tree's item, page and Delete, the tab's
command.

`check\` builds a program that checks what doesn't need SOLIDWORKS: quoting and study
paths; the choices file (0.1 settings carried over, a JSON round trip, unknown keys
kept); the geometry step through the pane's runner on an existing export (config and
facts.json, rendered twice to the same bytes, `foamtools check`); the tree's outline and
a delete; with `--case`, a finished case's results read back, goals and the goal table;
equation goals (the expression language on made-up values, then worked out from the case:
values, a goal using another, errors, the table and the tree); named radiative surfaces
(the library file, the choices, the tree's grouping, the config's emissivities and
comments, `check`); the domain's faces (walls read back, rendered as `wall_<face>`, `check`,
the tree's items and deletes, every face a wall refused, the drawn slabs' geometry); radiative surfaces on faces (faces made one per triangle of two bodies
in the export's manifest, put back after: choices read back, the config's `faces:` and
named solids in the STLs, a face of another area TODO, `check`, the tree's items and a
delete from a fresh load); surface sources (faces made as before: the choices read
back, a 0 W source dropped, the power shared by area in the config, a face with both an
emissivity and a source in one group, `check`, the tree's item, Delete and Delete all);
surface goals (read back, their outputs among the goals, one over two bodies dropped, a
group with a source's power and the goal, `check`, the tree's item, Delete);
every goal page's output names found in the case; Delete all on each
group; the tree driven in a window (the context menu on each group, a double click on an equation goal sent as mouse messages, Delete all's question read and answered No, then Yes);
studies (clone, numbering, the active one, a clone rendered from the shared export and
checked, rename, delete); the Run dialog's reading of `foamtools hosts` and `status`;
the pane, the tree, the Run dialog and the goal table drawn in plain windows
(`pane.png`, `tree.png`, `run.png`, `results.png`); a queued study's `status` (the queue
decides); What If analyses (section 19: the variations, design points in every
combination and combined, every setting the study offers with its dotted key and a
contact's R against the rendered config, a value out of range refused, the file read back,
the sweep written and built by `foamtools study sweep`, its study.json read back; a
dimension parameter's design points from copies of the export rendered by `geometry
import`, each case from its own base; the window driven: a value typed, one refused, a
design point and a goal added, saved; drawn as `whatif_inputs.png`, `whatif_scenario.png`,
`variation.png`; the tree's What If group and its menu); Compare (section 20: the
columns offered, values and differences on the study's real results and copies moved by
known amounts, an output absent in one column, a column without results, the row order,
the table and CSV; the window: reference moved, a column unticked, Update results asked
for the one without; drawn as `compare.png`). With a choices file that fills everything in, the config must have no
TODO and pass `check`:

```powershell
dotnet build tools\solidworks-addin\check -c Release
tools\solidworks-addin\check\bin\Release\net48\Check.exe <foamtools.exe> <an export folder> <a new work folder> [--choices <file>] [--case <a finished case>]
```

The parts inside SOLIDWORKS (the tab, the pages and their selection boxes, the tree's
FeatureManager tab, selecting bodies by name, reading a picked face and finding it again)
are checked by hand.

## Where it comes from

The add-in contract is SOLIDWORKS' (API help installed with SOLIDWORKS 2026,
`api\sldworksapiprogguide.chm`, "Using SwAddin to Create a SOLIDWORKS Add-In"); the
registration and the task pane follow `api\sldworksapi.chm`, "Add .NET Controls to
SOLIDWORKS Using an Add-in Example (C#)"; the tab, "Create CommandManager Tab and Tab
Boxes Example (C#)" (`SetAddinCallbackInfo2`, `CreateCommandGroup2`, `AddCommandItem2`
with an enable method returning 0 or 1, `AddCommandTab`); the pages, "Create
PropertyManager Page" and "Select Multiple Objects for Selection Boxes"
(`CreatePropertyManagerPage` with an `IPropertyManagerPage2Handler9`, selection boxes
filtered to `swSelSOLIDBODIES` (and `swSelFACES` on the radiative surface page) with a
mark each). OK reads no control (0.20.1): SOLIDWORKS crashed on 10 Dec 2026 in
`IPropertyManagerPageTextbox.get_Text` called from `OnClose` (the two-resistor page; its
performance log and crash dump: the read ran the command's close and idle notifications and
freed the control under it). The help's `OnClose` remark says an add-in can do no real work
there. So each text, number, check and combo box keeps its value as
`OnTextboxChanged`, `OnNumberboxChanged` (and `OnNumberBoxTrackingCompleted`),
`OnCheckboxCheck` and `OnComboboxSelectionChanged` report it (a combo's `Item`, since the
help says `CurrentSelection` may not hold it yet), `OnClose` reads those and the selection
boxes only, and warnings wait for `AfterClose`. OK on values a page refuses keeps it open
with its picks (0.20.2): `OnClose` raises a `COMException` with HRESULT 1 (S_FALSE), as the help's
"Trap Error When Closing PropertyManager Page" example (VB.NET) does and its `OnClose` remarks
describe for an unpinned page; the reason shows in the page's message box and as a warning once
`OnClose` has returned (a one-shot WinForms timer). A picked face's area, display triangles and closest point by `IFace2.GetArea`,
`GetTessTriangles`, `GetClosestPointOn`, a component's point moved into the assembly as
"Transform Point from Component Space to Assembly Space Example (C#)"
(`GetMathUtility`, `CreatePoint`, `MultiplyTransform(IComponent2.Transform2)`); the tree, `IModelViewManager.
CreateFeatureMgrWindowFromHandlex64`; documents through the `SldWorks` events
`ActiveDocChangeNotify` and `FileCloseNotify`. Every signature and enum value was
checked against the installed interop assemblies (SolidWorks.Interop.sldworks
34.4.1.1011) by reflection.

What If and Compare (0.10.0) take their words and layout from the installed Flow
Simulation help (`C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS Flow Simulation\lang\english\Docs\UG_HTML\main\t\`):
`ba.html` "Input Variables" (Add Simulation Parameter, Add Dimension Parameter, Remove
Parameter, Edit Variation with Discrete Values, Range with Number, Range with Step and
Step Around, Combine, Separate), `bp.html` "Output Parameters" (Add Goal), `74.html`
"Scenario" (design points as columns, Refresh, Move Left/Right, Delete Design Points,
Copy), `bh.html` "Make a What If Analysis Study", `7x.html` "What If Analysis", `4v.html`
"Calculation (Parametric Study)"; `8z.html` "Compare Results of Various Projects"
(Projects to Compare) and `0m.html` "Compare Goal Plots" (the table, Highlight Min/Max,
Delta to a reference, Copy).

Dimension parameters (0.10.0, `Dimensions.cs`, untried in SOLIDWORKS) follow the help's
"Get Dimension Tolerance Example (C#)" for the pick (`ISelectionMgr.
GetSelectedObjectCount2`, `GetSelectedObjectType3` = `swSelectType_e.swSelDIMENSIONS`
(14), `GetSelectedObject6` as `IDisplayDimension`, `GetDimension2(0)`) and "Change
Dimension Example (C#)" for the change (`IDimension.SetSystemValue3(value,
swSetValueInConfiguration_e.swSetValue_InThisConfiguration, null)`, returning
`swSetValueReturnStatus_e`, then `IModelDoc2.EditRebuild3`, which rebuilds the active
document only). The dimension is found again by `IModelDoc2.Parameter("D1@Sketch1")` (the
help: dimension@feature), checked against `IDimension.FullName`
(`<dimension>@<feature>@<model>`); its kind by `IDimension.GetType()`
(`swDimensionParamType_e`: DoubleLinear 0, DoubleAngular 1), driven ones refused by
`ReadOnly`, values read by `GetSystemValue3(swInConfigurationOpts_e.swThisConfiguration,
null)` (metres or radians). Names and values from the same reflection and the installed
`api\sldworksapi.chm`. Dimensions of a component in an assembly may need the full name;
both are tried.

## Next

- The export inside SOLIDWORKS (C#: no out-of-process COM, 1–8 ms a triangle today).
- The live dashboard (`watch`) in the pane.
- Results on the model: bodies coloured by temperature, cut plots (approaches compared in
  `docs/plans/2026-12-09-results-on-the-model.md`).
