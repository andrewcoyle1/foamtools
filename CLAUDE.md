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
  adapter "Ethernet 2"). Fallback over Wi-Fi: `andrewcoyle@Andrews-Mac-mini.local`.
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
  (`--clean`, `--command`, `--watch`), `status`, `watch` (`--log`), `settled`, `stop`, `pull`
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
docs/adding-a-recipe.md             # the contract every recipe follows
docs/config-format.md               # the config spec, with what's built
src/foamtools/
  cli.py                            # foamtools <command>
  repl.py                           # foamtools alone: the interactive prompt (prompt_toolkit)
  show.py                           # foamtools cat: case files, configs resolved, dry runs
  config/      schema.py (shared models) load.py (YAML, materials merge, STL paths)
  data/        materials.yaml (shared materials library)
  geometry/    stl.py (read/write, closed check, inside test, volume)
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
- Results come back as `postProcessing/`, logs and `foamtools.json` only (a
  results-only pull). Parsing happens on the PC. No Python dependency on the Mac.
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
foamtools results <case>       # a finished case's outputs + energy balance
foamtools verify verification/<problem> --case cases/<name>   # PASS/FAIL + drift
foamtools fixture <case> tests/data/<problem>_run              # trim a run for tests
foamtools study mesh <config.yaml> [--ratio 1.5] [--offsets 0,1,2]   # -> cases/<name>_mesh/
foamtools study results cases/<name>_mesh [--csv f.csv] [--problem verification/<p>]  # GCI
foamtools study sweep <sweep.yaml>             # -> cases/<sweep>/ (variants and/or a grid)
foamtools study results cases/<sweep> [--outputs 'T_*'] [--celsius] [--csv f.csv]
foamtools geometry import <export dir> --out <dir> [--only 'lid*'] [--name old=new] [--units mm]
foamtools geometry check <file.stl>... [--units mm]
python tests/build_fingerprints.py --write    # after bumping a recipe version
foamtools push|run|watch|status|pull|stop <case or study> [--host H]   # layer 0
foamtools setup [--host H]                     # after foam-remote.sh changes
foamtools cat <case|config.yaml|hosts|materials> [file] [--remote] [-n N] [--files]
foamtools geometry solidworks <empty dir> [--only 'lid*'] [--configuration NAME]   # SOLIDWORKS open, pywin32
foamtools                                      # interactive prompt: /help, Tab, history
```

Verification reference values are generated, never typed: in
`verification/<problem>/`, run `python analytic.py --write` to regenerate
`expected.yaml`; a test fails if the two disagree.

## Current state (7 Dec 2026)

### Status

- **cht-steady 0.14.0, 8 Dec 2026 (uncommitted, v2412 only):** sealed fluids in stl
  mode (`regions.<fluid>.sealed: true`): air enclosed by STL bodies (an enclosure's
  internal air) solved as a fluid beside the one outside fluid. Open domain faces skip
  sealed fluids (written as adiabatic no-slip walls there; pressure level from
  `pRefCell`), snappy seeds every fluid (the first try meshed only one), and Allrun
  checks after splitMeshRegions that sealed fluids have 0 faces on open patches and the
  outside fluid some. New problem `sealed_cavity` (20th: conjugate_cavity_stl sealed,
  open air above an insulating cap) VERIFIED in WSL (Nu 2.08750 / 2.08723, 2.08 ±
  0.062; balance 6.2e-5); fixture from that run. Mac confirmation to do. Other cases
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
- 20th: sealed_cavity (0.14.0), verified in WSL (fixture from that run); Mac not yet.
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
- foam-remote.sh `watch` puts a transient run's U/h residuals in a `-` row: the
  transient solver prints them before "Solving for fluid region"; fix when transient
  fluids come back.

### Next

- Project work (an electronics enclosure: config, runs, reports) is tracked in
  `CLAUDE.local.md`, git-ignored: no project names or results in this file.
- Mac run outstanding: sealed_cavity (0.14.0). Otherwise none: composite_wall_fill and heated_cube VERIFIED there at 0.13.3,
  a study queued there, and transient_slab's run read back VERIFIED (8 Dec 2026).
- Keep this section current when a milestone lands.
