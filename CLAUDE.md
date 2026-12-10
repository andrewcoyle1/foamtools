# CLAUDE.md — working in foamtools

foamtools generates, runs and checks OpenFOAM cases from a YAML description. It is
project-agnostic: projects (e.g. an electronics enclosure) are config files and geometry
that live **outside** this repo. Read this file fully before changing anything.

## The two machines

| | Windows PC (`andrew-pc`) | Mac mini |
|---|---|---|
| Role | Write configs, generate cases, post-process, compare | Mesh and solve only |
| Python | foamtools runs here (Python >= 3.10) | Not used by foamtools |
| OpenFOAM | Not on Windows. Claude's Linux shell has ESI **v2412** (development only, see below) | ESI **v2512** (openfoam.com), native, darwin64Clang: the target |
| Shell | Windows PowerShell 5.1 | zsh login shell; OpenFOAM needs **bash** |

- Reach the Mac at `andrewcoyle@192.168.100.1` (direct Ethernet cable, PC side is
  adapter "Ethernet 2"). Fallback over the home network: `andrewcoyle@192.168.68.131` (the Mac's
  Wi-Fi; by address since 10 Dec 2026: ssh on Windows can't resolve `.local` names).
- SSH is **key-only**. Never write code or docs that prompt for or store a password.
- OpenFOAM lives on a disk image mounted at `/Volumes/OpenFOAM-v2512`. It is not
  mounted after a reboot; `foam-remote.sh` mounts it. Never assume it is mounted.
- Load OpenFOAM with `source ~/of-esi-env.sh` **inside Homebrew bash**
  (`/opt/homebrew/bin/bash`). macOS `/bin/bash` is 3.2 and zsh breaks `etc/bashrc`.
  SSH commands don't load `~/.zprofile`, so always use full paths to Homebrew tools.
- The Mac has 24 GB RAM. Budget roughly 1–1.5 GB per million cells for multi-region
  CHT; check `memory_pressure` rather than "unused" memory.

## Layer 0: running cases (`foamtools` CLI + `foam-remote.sh`)

- The CLI (`src/foamtools/remote.py`, foamtools 0.2.0) moves files and calls
  `foam-remote.sh`, which does the work on the run host (installed there as
  `~/foam-remote.sh` by `foamtools setup`). Commands: `hosts`, `setup`, `push`, `run`
  (`--clean`, `--command`, `--watch`), `status`, `watch` (`--log`, `--once`), `settled`, `stop`, `pull`
  (`--to`), `list`, `cat --remote`, `shell`, `mpitest`; all take `--host`. Hosts are in
  `~/.foamtools.yaml` (or `FOAMTOOLS_HOSTS`): `ssh: user@host` (+ `fallback`, tried
  when ssh can't connect: exit 255) or `local: true` (Linux/macOS/WSL: runs the repo's
  helper with bash), each with optional `cases` (default `~/cases`) and `env` (the
  script that loads OpenFOAM; default `~/of-esi-env.sh`). SSH runs with
  `BatchMode=yes`; archives go through ssh's stdin/stdout (`unpack`, `pack <case> -`),
  no scp. Values put into the remote command are restricted to `[A-Za-z0-9_./~:-]`
  and arguments are `shlex.quote`d and handed to ssh by Python's subprocess, never
  through PowerShell (a `'` in `--command` becomes `'"'"'`, which Python passes intact).
- `push` tars with Python (All* and executable files 755, others 644; no
  `processor*`, `*.previous`), so Windows' tar and CRLF don't matter; `foam-remote.sh
  run` still fixes All* scripts. `push` replaces the host's folder and `pull` the local
  one, each keeping the old one as `<name>.previous` (push used to unpack over the
  host's folder: an earlier run's logs made Allrun skip every step, first CLI run on the
  Mac, 8 Dec 2026). A pulled case holds its logs, so pushing it back brings them along:
  a plain `run` (no `--command`) of a case or study with a log other than log.remote is
  refused; `run --clean` runs `./Allclean && ./Allrun` (each case of a study).
- A study folder (with study.json) is pushed whole; `run <study>` calls `queue`, which
  runs its cases one after another in study.json's order (`queue.log`, `.queue.pid`);
  `watch`/`status`/`stop` take the study and follow its current case.
- `watch <case>`: a dashboard redrawn every 0.5 s (`WATCH_EVERY`): step,
  iteration/endTime, it/s, latest initial residual vs residualControl and T range per
  region, each settle series' variation vs its limit (`.settle.status`); the last 10
  lines of the log during non-solver steps. `--log` streams the raw log. Ctrl+C stops
  watching, not the job.
- `run` on a case with `system/settle` (built with `stop_when_settled`) also starts a
  watcher (`settle-watch`) that stops the run once its outputs settle; progress in
  `settle.log`. `FOAM_CASES` overrides `~/cases`. Locally (WSL), a `local: true` host
  does all of this; or by hand: `./Allrun > log.remote 2>&1 & echo $! > .remote.pid`,
  `LC_ALL=C TZ=UTC0 ps -p $(cat .remote.pid) -o lstart= | tr -s ' ' > .remote.pid.start`
  (without it the watcher takes the job for ended and quits at once: found 10 Dec 2026),
  then `FOAM_CASES=<parent> SETTLE_EVERY=5 bash foam-remote.sh settle-watch <case>`,
  all in one command (background jobs die with it).
- `foam-remote.sh` is portable: it mounts the OpenFOAM disk image and uses
  `caffeinate` only on macOS (when the .dmg / binary exist), `free` instead of `top -l`
  elsewhere. Jobs survive disconnect (nohup) and write `log.remote`.
- After editing `foam-remote.sh`, the user must run `foamtools setup` to reinstall it.
- `foam.ps1` (the PowerShell predecessor) was removed on 8 Dec 2026, once the CLI had
  run a case on the Mac end to end (radiating_gap: setup, push, `run --clean --watch`,
  pull, VERIFIED). PowerShell 5.1 mangles double quotes inside native-command
  arguments: still never put a `"` into an `ssh` argument.

## Architecture (layers 1–6)

```
1 geometry   CAD exporters -> one STL per body (metres, named) ; check (watertight,
             units, inside points computed automatically)
2 config     YAML -> pydantic models; shared materials library
3 recipes    one per case type; build(config) -> complete OpenFOAM case directory
4 studies    mesh studies / sweeps derived from one base config; provenance per case
5 results    function-object outputs -> tidy CSV; convergence; GCI; compare vs refs
6 verify     known-answer problems every recipe must pass
```

Layout (built so far; planned pieces marked):

```
CLAUDE.md  README.md  pyproject.toml
foam-remote.sh                      # layer 0: the helper on the run host (foamtools setup)
tools/fusion/FoamtoolsExport/       # Fusion script: one STL per body (metres) + manifest
tools/solidworks-addin/             # C# SOLIDWORKS add-in (net48): tab, pages, study tree, pane
docs/adding-a-recipe.md             # the contract every recipe follows
docs/config-format.md               # the config spec, with what's built
docs/choices-format.md              # the choices file (geometry import --choices; the add-in)
src/foamtools/
  cli.py                            # foamtools <command>
  repl.py                           # foamtools alone: the interactive prompt (prompt_toolkit)
  show.py                           # foamtools cat: case files, configs resolved, dry runs
  config/      schema.py (shared models) load.py (YAML, materials merge, STL paths)
  data/        materials.yaml (shared materials library)
  geometry/    stl.py (read/write, closed check, inside test, volume)
               choices.py (the choices file: what CAD bodies can't say)
               faces.py (chosen CAD faces found in the export; STLs with named groups)
               draft.py (geometry import --config: a draft config from the bodies)
               importer.py (geometry import/check: CAD export -> named STLs in metres)
               cadexport.py solidworks.py (geometry solidworks: SOLIDWORKS over COM)
  recipes/     base.py (Recipe, Output, registry, generate, provenance)
    cht_steady/  recipe.py (the class: checks, build) schema.py template.py
                 topology.py fields.py outputs.py scripts.py io.py
                 blocks.py stl_mesh.py radiation.py README.md
  results/     read.py compare.py fixture.py gci.py (Celik et al. 2008 grid convergence)
  studies/     mesh.py (study mesh: one config at several refinement offsets; study results)
               sweep.py (study sweep: variants and/or a grid of dotted-key values)
  remote.py    hosts file, push/pull archives, calling foam-remote.sh (layer 0)
  provenance.py  verification.py
  (planned: references/flowsim.py)
verification/<problem>/{analytic.py, expected.yaml, measure.yaml, case.yaml, README.md}
tests/  tests/data/<problem>_run/ (trimmed real runs)  tests/build_fingerprints.py
cases/                              # scratch output, git-ignored
```

## Decisions already made (don't change without asking)

- **foamlib** reads and writes all OpenFOAM files. No hand-rolled parser, no Jinja,
  no string templating of dictionaries.
- **pydantic v2** for config schemas; validation errors must name the YAML key.
- Generation is **pure Python on the PC**. Anything needing OpenFOAM utilities
  (blockMesh, snappyHexMesh, splitMeshRegions, surfaceCheck, foamDictionary) goes in
  the generated `Allrun`, which runs on the Mac.
- A pull brings the whole case back (all but `processor*`: mesh and the written times,
  5.9 GB for the 3.3 M-cell enclosure; "results-only" here was out of date, found 9 Dec
  2026). Parsing happens on the PC; the fields are looked at in ParaView (`foamtools
  paraview`; the user's choice 9 Dec 2026 over drawing plots in SOLIDWORKS' graphics
  area). No Python dependency on the Mac.
- SI units everywhere, temperatures in **kelvin** internally. Convert only at the
  edges (YAML may accept degC with an explicit unit; reports may print degC).
- Provisional, ask before relying on them: CLI library (`typer`), packaging
  (`pip install -e .[dev]` in a venv).
- **The repo is public** (github.com/andrewcoyle1/foamtools, `main`, since 7 Dec 2026):
  commits use the GitHub noreply email (repo git config); project notes go in the
  git-ignored `CLAUDE.local.md`. The pre-publication history is the local branch
  `private-history`: never push it.

## OpenFOAM version discipline

- Target **ESI v2512 only**. Foundation (openfoam.org) syntax differs and is a common
  source of silent errors. Do not write a keyword, BC type or function-object name
  from memory: copy it from a v2512 tutorial (`$FOAM_TUTORIALS` on the Mac) or check
  with `foamDictionary`/`-help` there. If you can't verify it, say so in the PR/reply.
- Every recipe records the tutorial it was derived from (path + v2512) in its README.
- CHT specifics worth remembering: coupled-wall BC is
  `compressible::turbulentTemperatureRadCoupledMixed` (with radiation) or
  `...TemperatureCoupledBaffleMixed`; contact resistance via `thicknessLayers` /
  `kappaLayers`; region list in `constant/regionProperties`; interface patches are
  named `<regionA>_to_<regionB>` by `splitMeshRegions`.

## Rules for working in this codebase

1. **Never hand-edit a generated case** to fix a problem. Fix the recipe or the
   config and regenerate. Generated cases are disposable.
2. **Determinism:** the same config + tool version must produce byte-identical case
   files. No timestamps or random ordering inside dictionaries; provenance goes only
   in `foamtools.json`.
3. **Provenance:** every generated case gets `foamtools.json` with the config (fully
   resolved), its hash, the foamtools git commit, the recipe name/version and the
   target OpenFOAM version.
4. **No project data in this repo.** No customer/project geometry, results or names.
   Projects reference foamtools; foamtools never references a project.
5. **A recipe is not usable on a project until its verification case passes** (see
   `docs/adding-a-recipe.md`). Report verification results with numbers and the
   tolerance, not "looks right".
6. **Tests:** `pytest` must pass on the PC with no OpenFOAM installed. Unit tests
   build cases into a temp dir and re-read them with foamlib; they never run a solver.
   Runs on the Mac are separate, manual "smoke" and "verify" steps.
7. Long or expensive runs (meshing, solving) are started only when the user asks.
   Say the expected cell count and memory before launching anything large.
8. Keep Windows in mind: paths with spaces (OneDrive), PowerShell 5.1, CRLF. Write
   files with LF line endings; scripts destined for the Mac must be LF.
9. When the user reports an error, reproduce it from the log they paste before
   proposing a fix; don't guess at OpenFOAM failures.

## Commands (fill in as they exist)

```
python -m venv .venv; .venv\Scripts\Activate.ps1; pip install -e .[dev]   # once
pytest                         # unit tests, no OpenFOAM needed
ruff check . ; ruff format .   # lint and format (line length 100)
foamtools version              # tool version + OpenFOAM target
foamtools recipes              # registered recipes
foamtools check <config.yaml>  # validate a config, print a summary
foamtools build <config.yaml>  # generate the case into cases/<name> (--overwrite)
foamtools results <case> [--json f.json]   # a finished case's outputs + energy balance
foamtools plot <case> [--out dir]          # cut plots (config plots.planes) as PNGs
foamtools history <case> [--outputs 'T_*'] [--json f] [--csv f]   # goal histories vs settle limits
foamtools report <case> [--choices f] [--out f.html]   # self-contained HTML: goals, balance, plots, setup
foamtools paraview <case> [--plain]        # the case in ParaView: regions, last time, T degC
foamtools paraview <case> --state f.pvsm   # a view saved in ParaView, on this case, last time
foamtools verify verification/<problem> --case cases/<name>   # PASS/FAIL + drift
foamtools fixture <case> tests/data/<problem>_run              # trim a run for tests
foamtools study mesh <config.yaml> [--ratio 1.5] [--offsets 0,1,2]   # -> cases/<name>_mesh/
foamtools study results cases/<name>_mesh [--csv f.csv] [--problem verification/<p>]  # GCI
foamtools study sweep <sweep.yaml>             # -> cases/<sweep>/ (variants and/or a grid)
foamtools study results cases/<sweep> [--outputs 'T_*'] [--celsius] [--csv f.csv]
foamtools geometry import <export dir> --out <dir> [--only 'lid*'] [--name old=new] [--units mm]
foamtools geometry import <export> --out <dir> --config <draft.yaml> [--gravity -y] [--ambient-degc 25]
foamtools geometry import <export> --out <dir> --config <case.yaml> --choices <name.choices.json>  # rendered
foamtools geometry check <file.stl>... [--units mm]
python tests/build_fingerprints.py --write    # after bumping a recipe version
foamtools push|run|watch|status|pull|stop <case or study> [--host H]   # layer 0
foamtools setup [--host H]                     # after foam-remote.sh changes
foamtools cat <case|config.yaml|hosts|materials> [file] [--remote] [-n N] [--files]
foamtools geometry solidworks <empty dir> [--only 'lid*'] [--configuration NAME]   # SOLIDWORKS open, pywin32
dotnet build tools\solidworks-addin -c Release   # the add-in (SOLIDWORKS closed); install: its README
tools\solidworks-addin\check\bin\Release\net48\Check.exe <foamtools.exe> <export> <new dir> [--choices f] [--case c]
foamtools                                      # interactive prompt: /help, Tab, history
```

Verification reference values are generated, never typed: in
`verification/<problem>/`, run `python analytic.py --write` to regenerate
`expected.yaml`; a test fails if the two disagree.

## Current state (7 Dec 2026)

### Status

- **Add-in 0.22.0, the tree and tab laid out as Flow Simulation's (branch `wip-2026-12-10`;
  the user's request 10 Dec 2026: "the hierarchy of the UI is all over the place"):** study
  tree = Studies, Input data (General settings, Computational domain, Boundary conditions
  {Domain faces, Outer walls}, Bodies left out, Solid materials, Heat sources {Volume
  sources, Surface sources}, Radiative surfaces, Contact resistances, Electronics
  {Two-resistor components, Heat pipes}, Mesh, Goals {Surface goals, the goals}),
  Parametric studies (What If, Goal Optimizations). Folders (`Item.What.Folder`, keyed by
  `Outline.*Key`) offer an Insert per group in them and Delete all over them; what's open
  is kept by item id, not text (a power change collapsed groups). The tab: five sections
  (`ICommandTab.AddSeparator`) and five flyouts (`CreateFlyoutGroup2`, read from interop
  34.4.1.1011 and the installed help's "Create Flyouts in the CommandManager" example):
  Boundary condition, Heat source, Electronics, Goals, Parametric study. The body heat
  source page is now "Volume source". No choices or config change. Checker 363 PASS; pytest
  812 passed. In SOLIDWORKS (the user, 10 Dec 2026): tree and sections right, but "An invalid
  argument was encountered" at every call of the flyouts' callback (idle and on any click;
  its performance log) and the flyouts labelled with their tooltips. The first flyouts had
  departed from the help's example (items added at start-up, an empty callback, the simple
  style, own icon strips); now made exactly as the example (empty, filled by their callback
  `CmdFlyout<k>`, the command group's icons, enable = HasEnabledButton, items always enabled,
  ActionFlyout, tooltip = title). Not yet tried in SOLIDWORKS. Lesson: with a SOLIDWORKS API
  nothing here can run, copy the help's example exactly; change only what's needed.
- **Add-in 0.21.0, Watch window (branch `wip-2026-12-10`; the user's request 10 Dec 2026):**
  Flow Simulation's Solver Monitor: `Watch.cs`, every 5 s `foamtools watch <target> --once`
  (new helper action `frame`: '@state/@case/@iteration/@settle/@queue' lines, a blank line,
  one dashboard frame, no escapes): state, progress bar, settle count, the dashboard; targets
  the study's case and every built sweep; opens when a followed run starts; tells the pane
  when the run ends (pulled at once); Load results, Stop the run…, "Install it (foamtools
  setup)" for an older helper. **The user must run `foamtools setup`** (the helper changed).
  Checker 351 PASS; pytest 810 passed. Confirmed in SOLIDWORKS against the Mac by the user
  10 Dec 2026 (the Tray paint What If: design point 1 of 1, iteration 400, settle 34 of 62).
- **Add-in 0.20.1-0.20.3 (branch `wip-2026-12-10`):** SOLIDWORKS crashed on OK of the
  Two-resistor component page (its performance log and crash dump: `get_Text` of a page
  text box read in `OnClose` ran the command's close and idle notifications and freed the
  control mid-read). Pages now keep every text, number, check and combo value as its change
  handler reports it (`Fields.cs`), `OnClose` reads only those and the selection boxes, and
  warnings wait for `AfterClose`. Compare hides an output not in one mesh and 0 in the others.
  Confirmed in SOLIDWORKS by the user: OK no longer crashes. 0.20.2: a page that refuses
  OK stays open with its picks (OnClose raises HRESULT 1, the help's VB.NET example), the
  reason shown after OnClose returns; a two-resistor component takes its body's heat source
  as its power (the render counts only the component's). 0.20.3: a What If's sweep is named
  12 characters of its name + a 6-hex hash (`tray_paint_3fa9c2`): the 0.20 name (study case
  name + What If's) in a OneDrive study folder (124 characters deep) made 256-character
  folders and `study sweep` failed (WinError 206); a build whose paths would pass 259
  characters is refused first (unless LongPathsEnabled). Checker 342 PASS. Not yet tried in
  SOLIDWORKS: 0.20.2-0.20.3, and whether a number typed and OK'd at once is kept.
- **Flow Simulation parity, overnight 10-11 Dec 2026 (branch `wip-2026-12-10`, committed,
  not pushed; WSL v2412 only, nothing on the Mac or in SOLIDWORKS):** cht-steady **0.25.0**,
  add-in **0.20.0**. Two-resistor components (0.21.0, two_resistor_stack), heat transfer
  coefficients on domain faces and face groups (0.22.0, convective_faces), goal plots
  (`foamtools history`, Goal plot tab), `foamtools report` (one HTML page), velocity and
  mass-flow inlets (0.23.0, forced_channel, forced_channel_mass), external inlet fans with
  a curve (0.24.0, fan_channel), perforated plates (0.25.0, perforated_column), Goal
  Optimization (secant with a bisection safeguard), heat pipes (choices `heat_pipes`: k
  50000 + R x heat-in contact area, heat_pipe_bar), Compare across configurations and
  other documents' studies. All seven problems VERIFIED in WSL with fixtures; checker
  336 PASS; pytest 807 passed. Parked on branches, the user's call: k-omega SST
  (`wip-2026-12-10-sst`: turbulent_channel dp -12.8 % vs 8 %) and porous zones
  (`wip-2026-12-10-porous`: porous_column dp -0.72 %, mesh-dependent). Numbers,
  decisions, what to try: `docs/plans/2026-12-11-overnight-parity.md`.
- **Compare and What If, 10 Dec 2026 overnight (uncommitted; add-in 0.10.0; checked
  outside SOLIDWORKS, not yet loaded):** Flow Simulation's Compare (studies and sweep cases
  side by side, Δ to a reference; `Compare.cs`, `CompareForm.cs`) and Parametric Study,
  What If mode (`WhatIf.cs`, `WhatIfForm.cs`: input variables from the choices or a
  dimension, variations, Combine, design points; built as a foamtools sweep in
  `cases\<case>_<name>`, run as one queue, results into Compare). Dimension parameters
  (`Dimensions.cs`) untried in SOLIDWORKS. foamtools: a sweep variant's own `base`
  (per-design-point geometry); status of a queued study read by its QUEUE line. Checker
  251 PASS; pytest 677 passed. Decisions, checks and how to try:
  `docs/plans/2026-12-10-overnight-addin.md`.
- **Surface heat sources, 9 Dec 2026 (uncommitted; the user's choice after the Domain
  page).** cht-steady **0.17.0** (v2412 only): a face group's `power_W`, generated in the
  solid's cells beside the group's faces (after the split, `topoSet -region <solid>`:
  patchToFace on `<zone>_<solid>_to_<nbr>`, faceToCell owner, setToCellZone; a
  `scalarSemiImplicitSource` on that cellZone, as cpuCabinet's v_CPU); a zone with no
  cells stops the Allrun; counted in total heat in. New problem `face_source_wall` (25th)
  VERIFIED in WSL: every error is the half-cell shift (`analytic.py --layer`, the run's
  digits): interface 9.8e-3 K low (0.05 K), heat split 2.04e-8 W. The split's first
  tolerance (7.5e-9 W) left that shift out and failed by it; widened to 1e-7 after the
  run, said so in its README. Choices `sources` (name: power_W, faces), shared by area,
  rendered as groups `source_<name>` or `<surface>_source_<name>`. Add-in **0.7.0**: a
  Surface source page (faces only) on the tab, a Surface sources group in the tree;
  checker section 16: 155 PASS. face_source_wall Mac-confirmed 9 Dec 2026 (v2512, the
  same digits). Tried in SOLIDWORKS by the user 9 Dec 2026 (a face picked, rendered,
  deleted, `check` passes). Then: a source named `source…` makes the group under its own
  name (was `source_source1`), two settings never share a group name (`_2`), the page's
  default name `heater1`. Next phase planned: `docs/plans/2026-12-09-phase-3-results.md`.
- **ParaView, 9 Dec 2026 (uncommitted; the user's choice over plots in the graphics
  area: a graphics-area renderer was started, its OpenGL drawing checked outside
  SOLIDWORKS, then dropped).** ParaView 6.2.1 installed on the PC by the user (the .msi,
  not MPI). cht-steady **0.20.0** writes an empty `<case>.foam`; `foamtools paraview
  <case>` (src/foamtools/paraview.py) makes one for older cases, finds ParaView and
  starts it with a script: the `/<region>/internalMesh` entries (a plain `internalMesh`
  is the unsplit mesh, no T), `Createcelltopointfiltereddata 1` (off by default in 6.2.1),
  the last time set explicitly (GoToLast left the first), a Calculator `T_degC`. Run with
  pvpython on two pulled cases: both regions, last time, point T 50.00-62.65 degC on
  composite_wall_stl (its exact end values). `--script` / `--data` read from ParaView's
  own help strings. Add-in 0.9.0: a 7 ParaView step in the task pane; checker 168 PASS.
  Opened by the user on the enclosure case 9 Dec 2026 (slices through SoC, board, SSD;
  the outside air unticked: 81 -> 61 % of the PC's RAM). `--state <f.pvsm>` (the user's
  request): a state saved in ParaView loaded on another case of the same geometry:
  `LoadState(filenames=[{name, id, FileName}])` (ParaView's Choose File Names; the
  reader's id and name read from the .pvsm), then the last time; ParaView renames the
  reader after its new file, so it's found by type. Tried in pvpython on a renamed copy
  of a case (its file, its last time, the state's slice with data); not yet in the GUI.
  `results` hides outputs of boundaries the mesh doesn't have (optional outputs with no
  file: bodies that don't touch; 151 rows of 0 W on the enclosure), marks them `absent`
  in results.json; the add-in keeps them out of the goal table, tree and equation page
  (equations still count them as 0; a goal naming only those says "not in the mesh").
  The General page's gravity list held the domain faces (`y-`), found no `-y` there and
  saved its first item `x-` on OK, which the import refuses (found 9 Dec 2026: a cloned
  study kept its old config, built by hand with the old mesh); now `-x`...`+z`, and a
  value it can't show is kept. Checker 174 PASS.
- **Cut plots, 9 Dec 2026 (uncommitted; phase 3 step 2, the user's choice: fixed planes,
  temperature).** cht-steady **0.19.0**: `plots.planes` (name, normal x/y/z, at_m), one
  `surfaces` function object per region (`plots_<region>`, cuttingPlane, `interpolate
  false`, legacy ASCII VTK, writeControl onEnd: written under a settle stop too).
  `results/plots.py` reads them; `foamtools plot <case>` draws PNGs (matplotlib, a new
  dependency: `pip install -e .[dev]` again); `results --json` draws and lists them.
  composite_wall_stl carries two planes (VERIFIED in WSL, same digits; fixture with the
  planes, `fixture` keeps `plots_*`): in-plane within 1.4e-3 K of exact. heated_cube on 4
  processes: planes cover the cross-section to 0.007 %. Choices `plots` (default true):
  three planes through the body with the most heat. Add-in **0.9.0**: a Cut plots tab in
  the results window; checker section 18: 167 PASS. Not yet: a v2512 tutorial check of
  the `surfaces` entries, a Mac run, tried in SOLIDWORKS.
- **Surface goals, 9 Dec 2026 (uncommitted; phase 3 step 1).** cht-steady **0.18.0**: a
  face group's `goal` (Flow Simulation's goals on faces): `T_mean_`/`T_max_<goal>`
  (surfaceFieldValue areaAverage/max) and `Q_<goal>` (wallHeatFlux, into the solid; on an
  orthotropic solid summed from the neighbours' sides, `Q_<goal>_from_<nbr>`) over the
  patches of the solid's groups with that goal; optional, not settle-watched. First built
  as outputs for every group; changed to a `goal` key (a goal can span groups and share a
  face with a source; no outputs nobody asked for). face_source_wall and
  face_emissivity_gap carry goals, VERIFIED in WSL (same digits; fixtures re-recorded).
  Choices `surface_goals` (name: faces of one body), groups `<goal>` or `..._<goal>`. Add-in
  **0.8.0**: Surface goal page and command (faces, as Flow Simulation's), Surface goals group,
  Insert surface goal on Goals; the outputs are goals. The 0.4.0 "Surface goals" page
  (a whole contact, `Q_<A>_to_<B>`) renamed Contact goals (the user's choice 9 Dec 2026). Checker 162 PASS. Not yet: Mac runs at 0.18.0, tried in SOLIDWORKS.
  Step 0 (the enclosure study run from the add-in, built at 0.17.0) done 9 Dec 2026:
  settled by the watcher, balance 3.3e-4 (numbers in CLAUDE.local.md).
- **Emissivity per face, 9 Dec 2026 (uncommitted; the user's report: radiative surfaces
  go on faces, not bodies).** cht-steady **0.16.0** (v2412 only): `regions.<solid>.faces`,
  named solids in a solid's ASCII STL, each with its own emissivity. After snappy:
  snappy's faceZones removed, a topoSet `searchableSurfaceToFaceZone` zone per group,
  `splitMeshRegions -useFaceZones` (patches `<solid>_<group>_<a>_to_<b>`); BCs, emissivities
  and outputs (summed over the pieces) follow. New problem `face_emissivity_gap` (24th)
  VERIFIED in WSL (faces 1.6e-5 K, heat 1.7e-10 W; without face groups 1.39 K off); fixture
  from that run. Other cases identical apart from the version. `geometry solidworks`
  records each body's faces (`faces: [{area_m2, triangles}]`, IFace2.GetArea; triangles
  read face by face); `geometry import --choices` finds the choices' `faces` (body, area,
  a point) among them (`geometry/faces.py`) and writes grouped STLs + `faces:`; not found:
  TODO. Add-in **0.5.0**: the Radiative surface page takes faces (swSelFACES), the tree lists
  them beside bodies, a click selects them; `check/` section 14 (faces made per triangle
  in a real export's manifest): 133 PASS. Also: the tree, pane and dialogs scaled by
  SOLIDWORKS' window DPI over WinForms' (tiny text on the user's 200 % display; checked at
  factor 2: 134 PASS), the tab bitmap at GetImageSize's small size. First try in
  SOLIDWORKS: icon right, text still small (measured at ConnectToSW, before the frame
  existed?); now measured per window, the result written in the task pane, and the tree
  and pane re-measured every 1.5 s (the user views the PC over Remote Desktop from a
  MacBook with Retina scaling: the scale can change on reconnect while WinForms keeps
  the sign-in DPI). Second try: still small. Read from Windows: SOLIDWORKS per-monitor
  aware, its window and its process's system DPI both 192, so WinForms draws at 192 and
  the factor was rightly 1; the culprit is WinForms' default font (DEFAULT_GUI_FONT, 11 px
  at any DPI: ~4 pt at 192) and 96-DPI pixel sizes. Now: default-derived fonts become
  Segoe UI 9 pt, sizes x window DPI / 96, point fonts x window DPI / DC DPI (`Dpi.cs`).
  Checker 136 PASS. Confirmed in SOLIDWORKS by the user 9 Dec 2026: text the right size.
  A part shown as changed as soon as it opens: the pane now says when the save flag was
  set (IModelDoc2.GetSaveFlag before/after the tree's tab, then 30 s); on the user's part
  it was already set before the add-in did anything (SOLIDWORKS' own, 9 Dec 2026).
  Face picking tried by the user 9 Dec 2026: a face surface made and rendered, but a click
  in the tree highlighted nothing. MultiSelect2 given an object[] selects nothing (bodies
  too: the tree's body highlight and the pages' prefilled boxes never worked); given
  DispatchWrapper[] it does (tried on the live part from a probe exe, 3 of 3 selected).
  The tree names items by their setting only (bodies, faces, areas in the tooltip; the
  user's direction 9 Dec 2026). Add-in **0.6.0** (9 Dec 2026): a Domain page (box + each
  face open / adiabatic wall / wall at a T / mounting face; moved off General), the box
  drawn as six see-through temporary bodies while it's open (IModeler.CreateBodyFromBox3,
  IBody2.Display3/Hide; tried on the live part: 6 shown, no feature added, save flag
  unchanged), tree items Computational domain + Boundary conditions. Choices
  `boundaries` (per face, rendered `wall_x_plus` etc.; one face must stay open). Checker
  147 PASS. Confirmed in SOLIDWORKS by the user 9 Dec 2026 (page, box drawn). Not yet: picking faces in SOLIDWORKS (by hand),
  a Mac run of face_emissivity_gap. Needs a fresh export (old ones have no faces).
- **cht-steady 0.15.0, 8 Dec 2026 (uncommitted, v2412 only):** orthotropic solids
  (`k_W_per_mK: [kx, ky, kz]`, global axes): `constAnIso` transport + cartesian
  `coordinateSystem`, `directionalSolidThermo` on their coupled walls; their `Q_` on
  coupled walls read from the neighbour (wallHeatFlux uses |k| on solids), so no
  heat-carrying boundary of their own and no two touching (stl domain faces: Allrun
  check). For a circuit board (55/55/2). New problem `orthotropic_wall_stl` (21st)
  VERIFIED in WSL (faces 6e-7 K, heat 4e-11 W; isotropic kappa at the contact: 121 K
  off); fixture from that run. Mac-confirmed 9 Dec 2026.
- **SOLIDWORKS add-in 0.4.0, 8 Dec 2026 (uncommitted; checked outside SOLIDWORKS, not
  yet loaded; Flow Simulation parity phase 2):** named radiative surfaces (choices
  `surfaces` + a body's `surface`, rendered as its emissivity with the name in a comment;
  Blackbody 1 / Whitebody 0 pre-defined; the user's in `%APPDATA%\foamtools\surfaces.json`);
  goals as Flow Simulation's: volume (T_max_/T_mean_), surface (`Q_<A>_to_<B>`,
  `T_<A>_to_<B>`), global, equation goals (choices `equation_goals`, worked out in the
  add-in by `Equation.cs`: + - * / ^, min, max, abs, sum over globs, `{name}`) first in
  the tree, goal table and CSV; goal ticks on the heat source page; the tree's Insert and
  Delete all per group (its menu always showed "Insert…" and a greyed Delete all: it read
  `Visible` while opening, which is false until shown; fixed); Goals and Equation goal on the
  tab. `check/` sections 9-13: 151 PASS on a real export + finished case (122 on the export
  alone); 13 drives the tree in a window (its menu per group, a double click by mouse
  messages, Delete all's question answered No then Yes). Whitebody (ε 0) verified by
  `whitebody_gap` (23rd problem).
- **SOLIDWORKS add-in 0.3.0, 8 Dec 2026 (uncommitted; checked outside SOLIDWORKS, not
  yet loaded):** several studies per configuration (Flow Simulation's projects:
  `<conf>\studies\<study>\` sharing `<conf>\export`, `active_study.txt`, choices
  `title`; clone, rename, activate, delete to the Recycle Bin in the tree's Studies
  group), a Run dialog (host from `foamtools hosts`, processes, check + build first;
  follows the job by `status` every minute, then pull + results), Run / Results / Clone
  study on the tab. `check/` sections 6-7 (studies, Run dialog parsing): 71 PASS.
- **SOLIDWORKS add-in 0.2.0, 8 Dec 2026 (uncommitted; built, not yet loaded in
  SOLIDWORKS; the user's direction: parity with Flow Simulation for the enclosure, set up
  by picking bodies in the GUI):** the setup is a choices file (`docs/choices-format.md`,
  `geometry/choices.py`) that `geometry import --choices` renders into the config
  (survey -> `facts.json` beside the STLs -> render; Flow Simulation's K/W contact
  resistances times the areas found; a mounting face at the bodies even in a chosen
  domain). In SOLIDWORKS: a foamtools CommandManager tab (General, Leave out, Material,
  Heat source, Radiative surface, Contact resistance, Mesh level) opening PropertyManager
  pages with solid-body selection boxes; a study tree in a FeatureManager tab per
  document (click selects the bodies, double click edits, Delete); the task pane runs
  the steps; `results --json` feeds a goal table (goals ticked, in the choices) and the
  tree. Every API name checked by reflection on interop 34.4.1.1011 and in the installed
  help. `check/` passes (49 checks) on a real 12-body export with a full choices file: 0 TODO,
  `foamtools check` passes, the same config twice; the rendered case equals the
  hand-made Flow Simulation 14 config apart from the orthotropic PCB and Flow
  Simulation's own domain. Selecting bodies in assemblies (component bodies) is
  untried. First load in SOLIDWORKS (8 Dec 2026): tab, pane and choices work; the study
  tree's tab never showed (made with `swFeatMgrPaneTop`, the hidden upper pane of a
  split FeatureManager; the help's tab example needs `swFeatMgrPaneBottom`): fixed, to
  try.
- **SOLIDWORKS add-in shell 0.1.0, 8 Dec 2026 (superseded by 0.2.0):** `tools/solidworks-addin/`, C# .NET Framework 4.8 (the interop
  assemblies are runtime v4.0.30319), a task pane per the API help's add-in and .NET
  controls examples (contract and signatures checked in the installed help and interop
  34.4.1.1011). Buttons run the CLI (geometry solidworks + import/draft, check, build,
  push + run --clean, status, pull, results) in a study folder beside the document,
  `<doc>.foamtools/<configuration>/`; the config is never replaced. Installing needs
  RegAsm as administrator (the user's step). `check/` (a small exe) passes without
  SOLIDWORKS: quoting, paths, import + draft + check through the runner, the pane drawn
  at 300 px.
- **Draft configs from CAD, 8 Dec 2026 (uncommitted; the first step towards a
  SOLIDWORKS add-in, the user's direction: a companion before the add-in):** `geometry
  solidworks` records each body's material (its own, else the part's) and its k, rho, cp
  from SOLIDWORKS' .sldmat databases (installed lang/<language>/sldmaterials and the
  Material Databases folders); `geometry import --config` writes a draft config: CAD
  materials, a level per body (wall thickness = area-weighted median inward ray depth, 1.25
  cells across; fin channels 8 cells across the gap; max 5; first rule, 2 cells across
  2V/A, gave a real enclosure 4.96 M cells and failed unsplit checkMesh on 2 skew faces), a domain (one model
  length around, two above), outside air above the bodies, enclosed spaces (voxel grid,
  surface voxels block, run-based labelling) as sealed fluids, flat contacts with areas
  (coplanar opposed faces rasterised) as commented interfaces, overlaps reported. On
  a real enclosure part (8 Dec 2026, read-only): all five resistance contact areas equal to
  the hand-measured ones (e.g. 431.7, 2640, 190.5, 142.7 mm2), the internal air found
  (500 cm3), lid level 4, PCB/SoC 5; the filled-in draft builds. Not yet meshed.
- **cht-steady 0.14.1, 8 Dec 2026 (uncommitted):** the heat conducted through an open
  face settles on its half-window means (`system/settle` flag `mean`), like `H_`/`Q_rad_`:
  an enclosure run went on to endTime held only by that series (0.07 W swing per window
  under the plume, limit 0.02 W) while every T held to 0.002 K. `watch` lists moving
  series first and folds absent ones into one line (it was cut to the terminal and hid
  the culprit): **the user must run `foamtools setup`**. Only settle files change.
- **cht-steady 0.14.0, 8 Dec 2026, committed 857e039 (v2412 only):** sealed fluids in stl
  mode (`regions.<fluid>.sealed: true`): air enclosed by STL bodies (an enclosure's
  internal air) solved as a fluid beside the one outside fluid. Open domain faces skip
  sealed fluids (written as adiabatic no-slip walls there; pressure level from
  `pRefCell`), snappy seeds every fluid (the first try meshed only one), and Allrun
  checks after splitMeshRegions that sealed fluids have 0 faces on open patches and the
  outside fluid some. New problem `sealed_cavity` (20th: conjugate_cavity_stl sealed,
  open air above an insulating cap) VERIFIED in WSL (Nu 2.08750 / 2.08723, 2.08 ±
  0.062; balance 6.2e-5); fixture from that run. Mac-confirmed 9 Dec 2026 (0.15.0). Other cases
  identical to 0.13.3 apart from the version.
- **foamtools 0.2.0 hardening, 8 Dec 2026 (uncommitted; recipe output unchanged, cht-steady
  0.13.3):** a bug hunt over the CLI, studies, geometry, config, results and the helper;
  every command was fed damaged inputs (bad YAML/JSON, UTF-16 files from PowerShell `>`,
  nan/inf, missing files, folders that aren't cases) and now fails with a message, not a
  traceback. Notable fixes: `--overwrite` won't delete a folder without foamtools.json;
  rebuilding a study drops cases the new one lacks (push sent them); a mesh study validates
  every offset before writing; a half-written last row (pull during a run) is dropped.
  New: `foamtools cat` (cases, the run host's copy, configs resolved, recipe dry runs,
  hosts, materials), the interactive prompt (`foamtools` alone), `--version`, plain
  `--flag` options. `foam-remote.sh` gained `cat`, installed on the Mac by `foamtools setup` 8 Dec
  2026. `cat --remote` run end to end in WSL (local host and a stand-in ssh, after a
  real run) and on the Mac (radiating_gap: 146-file listing, `log.remote -n 20`). On the
  Mac 8 Dec 2026 at 0.13.3: composite_wall_fill and heated_cube VERIFIED (Q_out within
  3.7e-9 W, tolerance 1e-3 W), and a 2-case composite_wall sweep queued by `run <study>`
  ran one case after the other, both matching the exact solution; a host
  without the helper (bash exit 127) now says to run `foamtools setup --host <h>`.
  Then two independent reviews (helper; CAD export/import), every finding fixed with a
  test. Helper: `stop` marks a queue stopped before killing it (a case ending as its
  solver died let the queue start the next, untracked); pid start times compared in
  `LC_ALL=C TZ=UTC0` (a Terminal on the Mac formats `lstart` differently from ssh, so
  `stop` there forgot a live job); `pack` of a running case accepts tar's exit 1; a
  study's case can't be run by hand while its queue runs; settle watchers are killed by
  `stop`; jobs re-run the helper by absolute path. Installed on the Mac and run there 8
  Dec 2026 (queue_check `run --clean --watch`: both cases in order, exact answers). CAD:
  `stl.orient` (shared by the SOLIDWORKS export and `geometry import`) turns single
  inside-out triangles and faces a void's shell inward (both passed the old checks);
  SOLIDWORKS COM errors name the body; the Fusion script wants an empty folder.
  prompt_toolkit is a new dependency (`pip install -e .[dev]` again).
- **SOLIDWORKS configurations, 8 Dec 2026 (uncommitted):** `geometry solidworks
  --configuration NAME` shows that configuration for the export, then the one that was
  active again (IModelDoc2 GetConfigurationNames / ShowConfiguration2 /
  GetActiveConfiguration, checked in the installed type library); the manifest records
  it. Body names lose SOLIDWORKS' `<folder>-<body>` wrapper and `[n]` count (the
  manifest keeps the original as `body`). `_call` no longer calls a COM object that a
  no-argument method returned (GetActiveConfiguration: "Member not found"). Run on a
  real part in a SOLIDWORKS with a window: 13 bodies of a 6-configuration part, all
  closed, configuration put back.
- **SOLIDWORKS export run in SOLIDWORKS 2026 SP4.1, 8 Dec 2026:** `geometry solidworks`
  on an enclosure assembly (125 solid bodies) through the CLI and a running SOLIDWORKS:
  closed STLs, each body's volume within 0.13 % of SOLIDWORKS' mass properties, and
  where the model hadn't changed, boxes equal to the Fusion export's to 0.001 mm after
  one rigid move (SOLIDWORKS model is Y-up, Fusion's Z-up). The first run found
  three faults, fixed: `GetTessellation(None)` throws (needs an empty VARIANT), facets
  read at 8 ms a triangle in a SOLIDWORKS with a window (`CommandInProgress` while
  reading: 1.2 ms, same triangles), second instances named `part_37_part` (now
  `part_37`). An imported reference body with two overlapping faces (an edge shared by
  four facets) stopped a whole-assembly export: a body whose own mesh is open or
  non-manifold is now left out with the reason (CLI and manifest `skipped`); a centre of
  mass off the body's still stops everything. A SOLIDWORKS started by COM has no window and `GetActiveObject` can't find
  it; the CLI only attaches to one the user opened.
- **foamtools 0.2.0 on the Mac, 8 Dec 2026:** `foamtools setup`, push, `run --clean
  --watch`, pull over real ssh (192.168.100.1, key-only): radiating_gap VERIFIED, same
  digits as at 0.13.3. The first try found two faults, both fixed: push unpacked over
  the host's folder, and a pulled case pushed back carried its logs, so Allrun skipped
  every step and the old results came back (now push replaces the folder, and a plain
  `run` refuses a case holding a run: `--clean`). `foam.ps1` removed.
- **Fusion export run in Fusion, 8 Dec 2026:** FoamtoolsExport on an enclosure assembly
  wrote 1404 bodies (522 open surface bodies of a vendor STEP skipped), all `as
  meshed`; five parts matched hand-exported STLs to 0.01 mm in position and Fusion's
  volumes to 0.06 %. `geometry import --only` (names or globs) picks the regions out of
  a whole assembly.
- **foamtools 0.2.0, 7 Dec 2026 (uncommitted; recipe output unchanged, cht-steady
  0.13.3):** the CLI absorbs layer 0 (`foamtools setup/push/run/watch/status/pull/...`,
  hosts in `~/.foamtools.yaml`, sweeps queued on the host); parameter sweeps
  (`foamtools study sweep`, side-by-side `study results`); the Fusion export script
  (`tools/fusion/FoamtoolsExport`) and `foamtools geometry import/check`. Tried end to
  end in WSL through a `local: true` host and a stand-in ssh: a 4-case composite_wall
  sweep, and a 3-case radiating_gap emissivity sweep with the settle watcher (Q within
  5.5e-8 to 3.9e-7 W of the exact solution at eps_b 0.1, 0.6, 1.0; tolerance 1e-4 W).
  (The Fusion script is tested against a stand-in for its API; run in Fusion 8 Dec.)
- **Radiation problems on the Mac, 7 Dec 2026 (0.13.3, v2512):** radiating_gap,
  radiating_channel, reradiating_walls, reradiating_walls_coarse all VERIFIED (gap
  identical to local in every digit; channel ratio 1.00000602, balance 3.81e-3). Cases
  this small finish within the watcher's 10 s check, so where they stop varies.
- **cht-steady 0.13.3, 7 Dec 2026, committed 96da08f (radiation problems Mac-confirmed):** the settle watcher
  watches stl domain faces (`optional`: missing = "absent", settled), open-face flows by
  their half-window means (`mean`), and Q on adiabatic walls of radiating fluids;
  `foam-remote.sh` changed: **the user must run `.\foam.ps1 setup`**. Replayed on an
  enclosure run's files it would not have stopped where it did. buoyant_channel,
  radiating_channel, buoyant_annulus rerun in WSL: VERIFIED, same digits.
- **cht-steady 0.13.2, 7 Dec 2026 (uncommitted, v2412 only):** adiabatic radiating
  walls damp the lagged qr (`qrRelaxation 0.002`); an enclosure run on the Mac (0.13.1)
  swung x −2.2 per ray solve at its 12 mm floor and hit negative T at iteration 51. New
  problem `reradiating_walls_coarse` (19th) VERIFIED in WSL (Q 1e-16 W, crashes at
  iteration 11 undamped); reradiating_walls reverified (settles at 7736 iterations, was
  3949). The enclosure run at 0.13.2 ran clean on the Mac.
- **cht-steady 0.13.1, 7 Dec 2026 (uncommitted, v2412 only):** rays start at the
  black-body intensity of the initial temperature (`IDefault` σT₀⁴/π, was the tutorials'
  0). An enclosure run on the Mac (0.13.0) reached negative T at iteration 5
  (see Lessons). reradiating_walls, radiating_channel, radiating_gap rerun in WSL: all
  VERIFIED, same digits as 0.13.0; fixtures re-recorded.
- **cht-steady 0.13.0, 7 Dec 2026 (uncommitted, v2412 only):** radiation fixes: adiabatic
  fluid walls give back what they absorb (`externalWallHeatFluxTemperature` flux 0 +
  `qr`), ray solver tolerance = residual x 1e-2 (rays froze at the tutorial's 1e-4).
  New problem `reradiating_walls` VERIFIED in WSL (Q ~1e-20 W, balance 9.8e-7; 0.12.2's
  walls fail it 47x). Results: open-face flows are means over the last write interval
  and `Q_<open>` is relative to ambient (`H_amb_`) with mean radiation; fixtures keep
  those files' last interval. buoyant_channel, radiating_channel, radiating_gap rerun
  (WSL) and re-recorded; all VERIFIED, same digits.
- **cht-steady 0.12.2, 7 Dec 2026 (uncommitted):** `Allclean` no longer deletes
  `0.orig` (0.11.0's `0.*` matched it; an enclosure rerun stopped at setExprFields
  with no fields). 0.12.1's two open-face problems reverified in WSL.
- **cht-steady 0.12.1, 7 Dec 2026 (uncommitted, v2412 only):** fluids with `open`
  faces start from hydrostatic ambient pressure (initial p = ρ_a g·x by `setExprFields`
  in the Allrun). The first enclosure radiation run crashed at iteration 10 (negative T)
  from the uniform initial p = 0 (see Lessons). Only cases with `open` faces change.
- **cht-steady 0.12.0, 7 Dec 2026 (uncommitted, v2412 only):** radiation in fluid
  cases (`physics.radiation.model: fvDOM`: transparent air, grey diffuse surfaces from
  `regions.<solid>.emissivity` and `wall` `emissivity`, open faces black, `Q_rad_<open>`
  outputs, not added into `Q_<open>`). New problems `radiating_gap` VERIFIED in WSL
  (1.4e-5 K, 2.8e-7 W; 2 processes the same) and `radiating_channel` (radiation out of
  open faces) VERIFIED on the Mac (ratio 1.000006, balance 3.8e-3). radiating_gap
  Mac-confirmed at 0.13.3. Cases without radiation unchanged apart from the version.
- **cht-steady 0.11.0, 7 Dec 2026 (uncommitted, v2412 only):** transient runs of
  solid-only cases (`run.transient`: chtMultiRegionFoam, outputs as time-step-weighted
  means over a window, `dTdt_<region>`, heat stored in the energy balance, `start_from`
  warm start by mapFields). New problem `transient_slab` VERIFIED in WSL (7e-4 K, 1e-6
  W). Transient runs with a fluid are rejected: parked by the user's decision 7 Dec
  2026 after buoyant_channel failed every way tried (recipe README, Transient runs).
  The Mac ran transient_slab (result not read back yet).
- **cht-steady 0.10.1, 7 Dec 2026 (uncommitted, v2412 only):** stl mode with solids:
  Allrun checks the unsplit mesh (must be Mesh OK), then lets a region pass whose only
  failure is skewness ≤ 20 (interface faces are rated from one side once split; user's
  decision 7 Dec 2026). composite_wall_fill and heated_cube rerun in WSL: VERIFIED.
- **cht-steady 0.10.0, 7 Dec 2026, committed c3a7005 (v2412 only: Mac confirmation to do):**
  stl-mode solids without an STL (`point_inside_m`: the space the other STLs and the
  domain enclose, e.g. sealed internal air as a conducting solid). New problem
  `composite_wall_fill` VERIFIED in WSL (faces within 2e-6 K, heat and volumes exact).
  `mesh.max_cells` sets snappy's maxGlobalCells (default 2 M as before). STL inside
  points: the thickest candidate (a fin seed ended in the air region), and axis lines
  for sheets thinner than the grid (a 1 mm tray had no point). No verification case's
  files changed apart from the version.
- **cht-steady 0.9.0, 7 Dec 2026, committed e81c035:** `open` boundaries on fluids:
  `prghTotalPressure` with p0 = ρ_a g·x set face by face after meshing
  (`setExprBoundaryFields`), `pressureInletOutletVelocity`, `inletOutlet` T; outputs
  `m_`/`H_`/`Q_cond_` per open boundary, `Q_<open>` in the energy balance. New problem
  `buoyant_channel` (exact fully developed chimney flow) VERIFIED locally (m and Q
  +0.29 %, tolerance 1 %), Mac-confirmed (v2512, same to ~4 digits). `foamtools fixture` keeps the row
  verify measures drift against when a settled run stops between writes. Cases
  without `open` unchanged apart from the version.
- **cht-steady 0.8.1, 7 Dec 2026, committed c2e562e:** snappy `level`s rejected at build
  time in 2D stl cases (they split the one-cell slab); output otherwise as 0.8.0.
- **cht-steady 0.8.0, 7 Dec 2026, committed a33eef1, Mac-confirmed:** fluid linear-solver tolerances follow
  `run.convergence.residual` (x 1e-2) instead of a fixed 1e-7, which froze fluid
  solutions out of balance (see Lessons). All eight fluid verification problems rerun
  locally and VERIFIED; both GCI studies rerun and re-recorded. The Mac (v2512)
  confirmed all of it (identical digits, except two cases noted in the recipe README).
- **Mesh studies (layers 4-5), 7 Dec 2026, committed e5a6be3 (0.7.0):** cht-steady
  0.7.0 builds `mesh.refinement_offset`/`refinement_ratio` (blocks and stl; one-cell
  axes stay one cell; existing configs byte-identical to 0.6.0 apart from the
  version string). `foamtools study mesh` / `study results` and `results/gci.py`
  (Celik et al. 2008, checked against the paper and its Table 1). Two problems,
  `annulus_conduction_gci` and `heated_cavity_gci`, acceptance criteria fixed
  before running. On 0.8.0 (local v2412): heated_cavity_gci ACCEPTED (p 1.98,
  Nu_ext +0.016 %); annulus_conduction_gci NOT ACCEPTED on criterion 5 only (p 2.93;
  extrapolation overshoots: two wall errors of opposite sign, see its README). The
  0.7.0 runs were confirmed on the Mac to every printed digit. Recorded
  studies are in `tests/data/<problem>_study/` (study.json + one trimmed case per
  mesh; not `*_run`, which `test_every_recorded_run_still_verifies` would pick up),
  pinned by `test_every_recorded_study_still_gives_its_result`. See
  `docs/plans/2026-12-07-mesh-studies-gci-report.md`.
- **cht-steady 0.6.0** (`recipes/cht_steady/`; README has scope, every deviation from
  the v2512 tutorials, verification and changelog). Blocks mode: solids, laminar
  buoyant air, coupling. stl mode: at most one fluid region (solids-only allowed), STL
  solids (cellZones, split), contact resistance between touching STL solids,
  STL surfaces as boundaries, 2D slabs, 3D feature-edge snapping, meshed volumes.
  Runs stop themselves once outputs settle (`stop_when_settled`, via foam-remote.sh)
  and solve in parallel (`run.parallel`; meshing stays serial).
  Not yet: radiation in fluid cases, turbulence, orthotropic k, parallel meshing,
  several fluid regions in stl mode. (`open` from 0.9.0.)
- **12 verification problems, all verified on the Mac** (tolerances set before
  running; numbers in each README): composite_wall, convective_slab, radiating_slab,
  heated_cavity (de Vahl Davis), air_gap, conjugate_cavity (Kaminski & Prakash),
  annulus_conduction, heated_rod, conjugate_cavity_stl, heated_cube, buoyant_annulus
  (Kuehn & Goldstein), composite_wall_stl. Each has trimmed run data from a 0.4.0
  or earlier Mac run in `tests/data/<problem>_run`. A 13th, buoyant_channel (`open`,
  0.9.0), verified locally and on the Mac; its fixture is from the local v2412 run. A
  14th, composite_wall_fill (0.10.0), verified in WSL (fixture from that run) and on the
  Mac (0.13.3, 8 Dec 2026: faces within 1.8e-6 K, heater mean 1.4e-3 K, tolerance 0.01 K).
- 15th problem: transient_slab (0.11.0), verified in WSL (fixture from that run) and on
  the Mac (read back 8 Dec 2026: 6.6e-4 K vs 0.01 K, 1.0e-6 W vs 2e-4 W).
- 18th: reradiating_walls (0.13.0), verified in WSL (fixture from that run) and on the Mac (0.13.3).
- 19th: reradiating_walls_coarse (0.13.2), verified in WSL (fixture from that run) and on the Mac (0.13.3).
- 20th: sealed_cavity (0.14.0), verified in WSL (fixture from that run) and on the Mac (0.15.0).
- 21st: orthotropic_wall_stl (0.15.0), verified in WSL (fixture from that run) and on the Mac.
- 22nd: orthotropic_radiating_gap (0.15.0: orthotropic solids beside radiating air),
  verified in WSL 8 Dec 2026 (radiating_gap's digits: 1.4e-5 K, 2.8e-7 W; |k|: 1.7 K
  off); fixture from that run; Mac VERIFIED 9 Dec 2026, same digits.
- 25th: face_source_wall (0.17.0: a surface heat source on a face group between two
  walls, k 1 and 10), verified in WSL 9 Dec 2026 (interface 9.8e-3 K, split 2.04e-8 W:
  the half-cell shift; tolerances 0.05 K, 1e-7 W, generated heat 7.5e-9 W); fixture from
  that run; Mac VERIFIED 9 Dec 2026, same digits.
- 24th: face_emissivity_gap (0.16.0: face groups; radiating_gap with two faces of
  wall_a at their own emissivity and a contact resistance inside), verified in WSL 9 Dec
  2026 (faces 1.6e-5 K, heat 1.7e-10 W; tolerances 0.05 K / 6.25e-8 W); fixture from that
  run. Mac not yet.
- 23rd: whitebody_gap (0.15.0, no recipe change: radiating_gap with B's gap face at
  emissivity 0, a white body; exact: conduction alone), verified in WSL 8 Dec 2026 (faces
  6e-7 K, heat 1.2e-9 W, radiation 1.1e-9 W; B black: 3.5 K off); fixture from that run;
  Mac VERIFIED 9 Dec 2026, same digits.
- 16th and 17th: radiating_gap (0.12.0, verified in WSL; fixture from that run) and
  radiating_channel (0.12.0, verified on the Mac); both Mac-confirmed again at 0.13.3.
- **Version discipline is enforced:** `tests/test_build_fingerprints.py` rebuilds all
  verification cases and fails if generated files change without a recipe version
  bump; after a deliberate change, bump and run `python tests/build_fingerprints.py --write`. (0.4.0
  exists because four commits changed stl output while all labelled 0.3.0.)
- Config format: `docs/config-format.md` is the spec; its table says what's built.
- Tooling: `verify` refuses unfinished runs (no `End` in the solver log) and fails
  quantities still MOVING (> 0.1 x tolerance over the last write interval); results
  are listed once per case and cached; `foamtools fixture` trims runs for tests.

### Workflow (decided 5 Dec 2026; CLI from 7 Dec 2026)

- The user runs `foamtools push/run/watch/pull` in PowerShell (venv activated:
  `.venv\Scripts\Activate.ps1`, or `foamtools` isn't found); Claude
  builds, tests, runs small cases locally, reads results and verifies. Don't pursue
  giving Claude direct access to the Mac (network, shares, watchers) unless the user
  raises it.
- Give cases as paths: `foamtools pull cases\<name>` puts it back where it was
  (`--to` elsewhere).
- To rerun a case from scratch: `foamtools run cases\<case> --clean` (with or without
  pushing it again; a plain `run` refuses a case that holds an earlier run).
- A run pulled while still going shows "job still running"; verify refuses it.

### Claude's Linux shell on the PC

- The repo is at `~/mnt/foam`. Python: `python3 -m venv ~/ftv && . ~/ftv/bin/activate
  && pip install -e ~/mnt/foam[dev]`. Reaches PyPI, conda-forge and GitHub; NOT the Mac.
- Can't delete files by default: `foamtools build --overwrite` fails on an existing
  case; build into a new folder (or `cases/_old/` by `mv`) or ask the user.
- **Local OpenFOAM v2412** (conda-forge, installed with micromamba into `~/of`, user
  approved 5 Dec 2026). Reproduces the Mac's v2512 to every printed digit on every
  case tried. Use it to build and iterate; final verification stays on the Mac.
  - Load: `. ~/of-env.sh`. If missing after a shell reset, reinstall (ask the user
    first: it downloads and runs micromamba from mamba-org's GitHub releases):
    `curl -sL -o ~/bin/micromamba https://github.com/mamba-org/micromamba-releases/releases/latest/download/micromamba-linux-64`,
    `chmod +x`, `MAMBA_ROOT_PREFIX=~/mamba ~/bin/micromamba create -y -p ~/of -c conda-forge openfoam=2412`
    (248 MB, ~2.5 min), then write `~/of-env.sh`:
    `eval "$(~/bin/micromamba shell hook -s bash)"; export MAMBA_ROOT_PREFIX=~/mamba; micromamba activate ~/of`.
  - Limits: 4 cores, 3 GB RAM; each command runs at most ~3 min and background jobs
    die with it, so local runs must finish in one command (heated_cube, 37k cells,
    took 115 s). Build local runs into `~/runs` (the mounted repo drive is slow). Set
    `FOAM_TUTORIALS=~/of/tutorials` for tutorials.

### WSL on the PC (installed by the user 7 Dec 2026)

- When there's no Linux shell, the desktop app's Claude reaches Ubuntu in WSL
  (user `andrew`) from PowerShell: `wsl -d Ubuntu -- bash <script>`. PowerShell
  mangles quotes in `bash -c '...'`, so write a script to the scratchpad and run it
  by its `/mnt/c/...` path.
- Same install as above (micromamba, `~/of`, `. ~/of-env.sh`, the `sys-mpich`
  symlink). Python: conda-forge Python 3.12 in `~/py` (Ubuntu's `python3-venv` needs
  sudo), venv `~/ftv`. The repo is *copied* to `~/src/foam` (no `.venv`, `cases`,
  `.git`) and installed editable from there: re-copy after editing on Windows. Runs
  in `~/runs`. Write fixtures straight to `/mnt/c/Users/andrew/Documents/foam/tests/data`.
- 16 cores, 7 GB RAM, no 3-minute limit.
- WSL puts its `bash.exe` launcher first on the Windows PATH, and it fails under a bare
  environment: Windows tests that need bash must find a working one (Git Bash; see
  `tests/test_settle.py`).

### Lessons (each cost a failed run; don't relearn them)

- Parallel: `decomposePar -allRegions` needs `system/<region>/decomposeParDict` for
  every region; parallel solver logs end with "Finalising parallel run" after `End`.
  The Mac: 12 cores (8 performance), Open MPI 5.0.8 in the OpenFOAM env. Its app keeps
  the MPI Pstream in `lib/openmpi`, but `WM_MPLIB=SYSTEMOPENMPI` (~/of-esi-env.sh)
  points FOAM_LD_LIBRARY_PATH at the missing `lib/sys-openmpi`, so the dummy Pstream
  loads; `foam-remote.sh` (`mpi_path`, run by `loadfoam` and every job) puts
  `lib/openmpi` first. RunFunctions rebuilds DYLD_LIBRARY_PATH from
  FOAM_LD_LIBRARY_PATH because macOS clears it for /bin/sh.
- Parallel runs on the Mac hung in MPI start-up (all processes at 0 % CPU) because the
  macOS firewall (on) blocked connections to Open MPI's launcher; loopback-only Open
  MPI/PMIx settings didn't help (PMIx on lo0 won't start its listener). Fixed 6 Dec
  2026 by the user adding firewall exceptions ("Allow incoming connections") for
  /Volumes/OpenFOAM-v2512/env/bin/prterun (-> prte) and prted with socketfilterfw.
  If parallel hangs again (e.g. a new OpenFOAM app version), check those first:
  `foamtools mpitest <decomposed case>` tries settings with a 20 s limit each and
  prints the firewall state.
- On the Mac, never start Homebrew bash with the OpenFOAM environment already loaded:
  its DYLD_LIBRARY_PATH includes the app's env/lib, whose libiconv kills bash at
  startup ("Symbol not found: _iconv"). foam-remote.sh starts bash, then sources the
  env inside it (`job`, `shell`). OpenFOAM binaries and /bin/sh are unaffected.
- Local v2412 (conda) loaded the dummy Pstream ("cannot be used in parallel mode"):
  its binaries look in `lib/sys-mpich`, the package ships `lib/mpich-3.3`. Fixed with
  `ln -s mpich-3.3 ~/of/lib/sys-mpich` (redo after a reinstall). 4 processes locally.
- A pull unpacked into a OneDrive folder (the add-in's study folder) let OneDrive start
  uploading the new files; Windows then refused the rename into place (WinError 5) and
  the clean-up deleted the 5.9 GB download (9 Dec 2026). `pull` now unpacks in the temp
  folder when it is on the same volume, retries refused renames for 30 s, and keeps a
  download it can't move (the error says where). `build --overwrite` (and a
  pull's `.previous`, a rebuilt study's dropped cases) hit the same lock deleting a case
  built a minute earlier in the add-in's study folder: `remove_tree` retries for 30 s.
  The lasting refusal was an emptied folder OneDrive had marked read-only (Windows won't
  delete a read-only folder; plain `shutil.rmtree` fails on one): it clears the mark.
- The Mac slept mid-run (10 Dec 2026): its Energy setting puts it to sleep after 1 min,
  and a push/run over ssh only dark-wakes it; `caffeinate -i` holds idle sleep off but not
  a dark wake's return to sleep, so the job ran in ~45 s maintenance wakes (87 sleeps,
  ~25 % of wall time lost, the cable link down at each: ssh "banner exchange: Connection
  aborted", then the Wi-Fi fallback). Jobs now run under `caffeinate -i -s` after a
  `caffeinate -u` (full wake). The dashboard's rate was by ExecutionTime (CPU time, stops
  in sleep): now by ClockTime. Better still: the Mac set never to sleep on power.
- A blank add-in window that won't close may not exist (10 Dec 2026, at the PC itself, not
  over Remote Desktop): Windows' compositor kept drawing a closed Watch window's frame,
  with whatever was behind it showing through, even after SOLIDWORKS exited; only signing
  out and in cleared it. (SOLIDWORKS' performance log names the display "CDD": that is
  Windows' Canonical Display Driver on every PC, not a sign of Remote Desktop.)
  Before debugging a "stuck" window, list the top-level windows by title (EnumWindows).
- log.remote is written by the job and the settle watcher: open it for appending
  (`>>`), or one overwrites the other.

- Stopping on settled outputs inside OpenFOAM (runTimeControl `average`) costs every
  iteration (it re-stores each value's window: air_gap 0.6 → 25 ms), ignores
  `executeInterval`, and in multi-region cases needs a `region` entry or it silently
  does nothing (`errors warn`). `wallHeatFlux` with `executeControl writeTime` only
  publishes values at write times. Hence the watcher in foam-remote.sh.
- A changed controlDict is re-read about 5 s after the change (`fileModificationSkew`),
  so a watcher can't stop runs shorter than that; fine, it's for long runs.
- `pull` used to unpack over the local case, so time folders from an older run stayed
  (a run stopped at 4628 came back beside the previous run's 5000/). It now replaces
  the folder and keeps the old one as `<case>.previous`.
- verify compares the stored config with the problem's, ignoring unset (null) keys, so
  adding an optional setting to the schema doesn't orphan every recorded run. New
  optional fields therefore default to None (e.g. `refinement_ratio`, meaning 2), never
  to a value.
- On Windows: `Path.write_text` writes CRLF unless given `newline="\n"` (system/settle
  had CRLF there), and sorting `WindowsPath`s ignores case (the build fingerprints
  hashed files in another order than on Linux). Write case and data files with
  `newline="\n"`, sort paths by `as_posix()`. PowerShell 5.1's `Set-Content -Encoding
  utf8` adds a BOM.

- Air uses `incompressiblePerfectGas` with gauge pressure: `perfectGas` with absolute
  pressure gave the same Nu 80x slower (p_rgh round-off at ~1e-3 Pa on 1e5 Pa).
- Drift 0 isn't convergence either: up to 0.7.0 the fluid linear solvers had a fixed
  tolerance 1e-7, so once an equation's initial residual dipped below it the solver
  did 0 iterations and the solution froze out of balance (annulus_conduction_gci
  from iteration ~6200, balance 1.4e-4). Look for "No Iterations 0" with a non-zero
  initial residual. Fixed in 0.8.0 (tolerance = residual x 1e-2).
- Small residuals aren't convergence: conduction-only air (air_gap) sat at residuals
  ~1e-5 while 0.6 % out of balance, because the fluid h relaxation (0.7) acts as a
  pseudo-time-step. Judge on the energy balance and drift. `residualControl` does NOT
  stop runs (they go to `run.iterations`).
- Snapped meshes need `corrected` laplacian/snGrad (uncorrected put annulus heat flow
  0.76 % high). Blocks mode keeps `uncorrected` (orthogonal cells).
- Without feature-edge snapping a sharp-edged STL loses volume (0.53 % on a cube).
- GCI on snapped curved walls: snappy's flat wall facets (about one cell long) cost
  ~h²/(8r) of radius, more on small radii, and fight a slower positive error, so the
  converged error is not one power law (annulus_conduction_gci: −0.097 % → +0.016 %
  → +0.015 % over offsets 0–4). Don't trust φ_ext there. Wall refinement (prototype:
  snappy on the slab + extrudeMesh, level 2) didn't fix it: it converged towards
  about −0.02 % and the band missed. Expect ~0.05 % on curved snapped walls. Blocks
  mode gives clean second order (heated_cavity_gci p 1.98).
- No snappy `level` in 2D stl cases: refinement splits the one-cell slab ("not 1D or
  2D" in checkMesh); rejected at build time from 0.8.1. 2D wall refinement needs
  snappy then `extrudeMesh` of the front patch (wingMotion tutorial).
- snappyHexMesh drops patches with no faces (domain faces outside the fluid), and
  createPatch can't restore empty ones: such outputs are optional (Q = 0).
- No patch smoothing (`nSmoothPatch 0`) in 2D stl cases: beside two coincident STL
  surfaces it moved points out of the one-cell slab (3.2 % of a solid lost, checkMesh
  failed). 3D was exact either way.
- Copying a case that still has logs: `runApplication` skips every step whose log
  exists. Run `./Allclean` first.
- STL inside test: ray directions must not run along a body diagonal (from a box's
  centre they hit a corner).
- `expected.yaml` values need significant figures, not decimals (W values ~1e-4).
- Benchmarks: read the definition and geometry before trusting a table (the cylinder-
  in-square table had no Nu definition; Kaminski & Prakash's "square" needed working
  out from the low-Ra values).
- Output files: `postProcessing/<region>/<FO>/0/`; `wallHeatFlux` works on solids and
  fluids, positive into the region.
- Open boundaries with a uniform p0 (as the tutorials) are wrong wherever air warmer
  than ambient crosses a face: prghTotalPressure/totalPressure give p = ρ_local g·x,
  so warm air at buoyant_channel's inlet edges was drawn out (heat carried 2.8x too
  high, mass flow still right). Fixed with p0 = ρ_a g·x per face. Check heat, not just
  mass flow.
- chtMultiRegionSimpleFoam and prghTotalPressure both use ghRef = g·(|g_i|/|g|)·hRef,
  not −|g| hRef: for gravity +y an `hRef` is a y coordinate, not a height. foamtools
  writes no `hRef` (gh = g·x).
- `setExprBoundaryFields -region R` reads `system/R/setExprBoundaryFieldsDict`; its
  `-dict` path is taken relative to `system/R/` too.
- The energy balance doesn't count the work done against gravity (ρ U·g in the
  solver's energy equation, ṁ g Δz): 0.41 % on buoyant_channel's tiny heat flow,
  negligible on real enclosures.
- Split region meshes fail checkMesh on skewness (> 4) at snapped interface faces
  that are fine in the unsplit mesh: a boundary face is rated from one cell only.
  Remeshing moves the bad face around (180 -> 2 -> 1 faces on the enclosure); hence
  0.10.1's rule (unsplit Mesh OK, regions skew-only <= 20).
- STL inside points: the first grid hit can sit in a thin fin that castellation hands
  to the neighbouring region (snappy: "already marked as being in zone air"), and a
  1 mm sheet can have no grid point at all. Fixed in 0.10.0 (thickest candidate; axis
  lines for sheets).
- snappy can leave a patch named after an STL solid inside another region (a sliver
  of the solid lost to castellation: 40 pedestal faces in the enclosure's inner air);
  decomposePar then stops ("Cannot find patchField entry for pedestal"). From 0.10.1
  every region has an adiabatic entry for each STL solid's name.
- A steady buoyant run whose plume leaves through an open face can settle in every
  temperature yet not close the energy balance: open-face heat oscillates with the
  plume. Read open-face heat averaged over a window and relative to ambient
  (Σφ(h − h_amb); with net mass ≠ 0 the raw Σφh depends on the h datum 298.15 K).
- snappy per-surface `gapLevel (3 3 5)` + `gapMode inside` on a 1 mm tray did nothing
  in v2412 (no gap refinement stage in the log); not pursued.
- foamlib auto-prefixes `uniform` on `value`/`inletValue` in field files but not on
  other keys (`p0`): give those `("uniform", x)`. A nonuniform `p0` array is written
  without `nonuniform` too: set such fields with setExprBoundaryFields instead.
- Transient fluids (chtMultiRegionFoam, our ρ(T) air) failed on buoyant_channel: a
  cold start diverges (whole wall layer expands at once: p_rgh unsolvable), and a warm
  start from the steady solution degrades within ~0.3 s (p_rgh residual 0.01 -> 0.5,
  mass flow 2-3 % off by 1 s), with perfectGas, 3 outer correctors or looser p_rgh
  tolerances alike; v2512 the same. Cause not found; parked.
- p_rghFinal (relTol 0) stalls at a normalised residual ~7e-7 on that channel: an
  absolute tolerance below the round-off floor costs 1000 iterations every step.
- chtMultiRegionFoam's solid diffusion number isn't alpha dt/dx^2: transient_slab ran
  at dt 0.1 s with Di reported 0.12 (maxDi 10 not binding).
- A time-window fixture must not thin rows (every 5th row of a rising series put a
  mean 0.014 K high): `foamtools fixture` writes block means instead.
- `wallHeatFlux` subtracts qr on every patch it reports, open faces included
  (radiating_gap: air side of a coupled wall = heat through the solid to 1e-10 W;
  radiating_channel: Q_cond_inlet held the inlet's radiation). `Q_rad_<open>` is
  reported, never added into `Q_<open>`: adding it put the balance 9 % out.
- The solver starts p_rgh from p (createFluidFields.H: p_rgh = p − ρ gh). With open
  faces holding p0 = ρ_a g·x, a uniform initial p = 0 gave a ρ_a g H step (±4.5 Pa)
  at the open faces that still-air SIMPLE (tiny momentum diagonal) turned into
  1500 m/s, p_rgh −146 kPa and, via ½|U|² in the energy equation, a negative T at
  iteration 10 on an enclosure run (radiation only tipped it over; the convection-only
  run had the same jolt). Not the schemes, mesh or radiation: tested each. Fixed in
  0.12.1 (hydrostatic initial p). Initial fields must be consistent with the BCs.
- Shell globs in Allclean: `0.*` matches `0.orig`. Use `0.[0-9]*` for fractional
  time folders (0.11.0-0.12.1 deleted the initial fields on `./Allclean`).
- fvDOM rays froze like 0.7.0's fluid solvers: the tutorial's Ii tolerance 1e-4 is
  absolute, so once a ray's normalised residual dipped below it ("No Iterations 0" at
  9.4e-5) it stopped unconverged and the walls' radiation summed to 2.6e-3 of the heat.
  Fixed in 0.13.0 (residual x 1e-2). Check the ILambda lines' iteration counts.
- An adiabatic (zeroGradient) wall in a radiating fluid absorbs qr and keeps it: the
  energy balance still closes (wallHeatFlux counts it as heat out), so only a check of
  that wall's own Q catches it. Fixed in 0.13.0.
- Open-face flows under a plume swing every iteration: read them as means over the
  settle window (0.13.0 does), and relative to ambient enthalpy.
- fvDOM rays start as copies of `IDefault`; at 0 the enclosure starts dark and one fvDOM
  call (10 sweeps) doesn't build up low-emissivity reflections, so for ~40 iterations
  every wall emits more than it receives (an enclosure's floor: 151 W net at iteration 1
  on a 25 W load). An adiabatic wall that conducts its qr (0.13.0) pulled that out of
  still air: negative T at iteration 5. 0.13.1 starts at IDefault σT₀⁴/π. A wall BC
  that acts on qr makes the radiation field's start-up state matter.
- An adiabatic wall conducting a lagged qr (fvDOM every 10 iterations) is a fixed flux
  the air beside a coarse cell can't carry; the wall's emission overshoots at the next
  ray solve and the swing grows (gain ~ 4εσT³ x the air's thermal resistance, which
  over 10 iterations is more than the half cell's). `qrRelaxation` 0.01 still swung on
  a 200 mm still-air cavity of 20 mm cells, 0.002 converged exactly (0.13.2).
- fvDOM allocates 4 nPhi nTheta rays in 3D, 4 nPhi in 2D, 2 in 1D ("Allocated N rays" in the log);
  each is a cell field, so count them in the memory budget.
- An STL face lying exactly on a domain face takes that boundary's faces into the STL's
  stray (adiabatic) patch: the fixed-T boundary silently vanished and everything sat at
  400 K (face_emissivity_gap's first run). STL bodies must reach past the domain.
- snappy writes a faceZone per region pair; with `splitMeshRegions -useFaceZones` they
  rename every interface `<a>_to_<b>_<a>_to_<b>`: remove them before adding face groups.
- foam-remote.sh `watch` puts a transient run's U/h residuals in a `-` row: the
  transient solver prints them before "Solving for fluid region"; fix when transient
  fluids come back.

### Next

- Project work (an electronics enclosure: config, runs, reports) is tracked in
  `CLAUDE.local.md`, git-ignored: no project names or results in this file.
- Mac runs outstanding: face_emissivity_gap (0.16.0; commands in its README), and the
  night of 10-11 Dec's seven: two_resistor_stack, convective_faces, forced_channel,
  forced_channel_mass, fan_channel, perforated_column, heat_pipe_bar (commands in
  `docs/plans/2026-12-11-overnight-parity.md`).
  face_source_wall VERIFIED there at 0.17.0 (9 Dec 2026), the WSL run's digits.
  sealed_cavity, orthotropic_wall_stl, orthotropic_radiating_gap and whitebody_gap
  VERIFIED there at 0.15.0 (9 Dec 2026), the WSL runs' digits.
- Keep this section current when a milestone lands.
