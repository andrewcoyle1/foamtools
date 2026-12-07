# Handoff: mesh studies and grid-convergence estimates (layers 4 and 5)

Written 6 Dec 2026 (late evening) for an unattended Claude Code session. The user is
asleep and can't run anything on the Mac. Read `CLAUDE.md` first: its rules apply
here, and this file adds to them. Starting point: commit `bb4427f` (cht-steady 0.6.0,
parallel runs), clean working tree, 214 tests passing.

## The goal in one paragraph

Make one config yield a mesh-refinement study, and turn a finished study into a
grid-convergence estimate a reader can quote: the observed order of accuracy, a value
extrapolated to zero cell size, and an uncertainty band (GCI) for each output. Prove
it works on problems with known answers, run on local OpenFOAM, with tests, docs and
a written report. Everything stays uncommitted for the user to review.

## Ground rules (from CLAUDE.md and the user, restated because they matter tonight)

- **No Mac.** Don't run `foam.ps1`, `ssh`, `scp` or anything that reaches
  192.168.100.1. All OpenFOAM runs are local (see Environment). Mac confirmation runs
  are listed in the report for the user to do later.
- **No commits.** Leave everything in the working tree. Put a ready commit message
  (with the attribution lines from your system instructions) in the report.
- **Tolerances and acceptance thresholds are fixed before running** (the ones in this
  file, or ones you write into `expected.yaml` before the first run). If a result
  misses, investigate and fix the cause or report it honestly. Never loosen a
  threshold after seeing a result.
- **Version discipline.** Any change to generated case files needs a recipe version
  bump (to 0.7.0) and `python tests/build_fingerprints.py --write`. Builds of existing
  configs (refinement_offset 0) must stay byte-identical to 0.6.0: the fingerprint
  test checks this.
- **Schema additions must not orphan recorded runs.** `verify` compares the config
  stored in each case's `foamtools.json` with the problem's, ignoring keys whose value
  is null. A new field with a non-null default (e.g. `refinement_ratio: 2.0`) appears
  in every new dump but not in the stored ones, so every recorded run in
  `tests/data/*_run` would fail `test_every_recorded_run_still_verifies`. New optional
  fields default to `None`.
- Don't delete files outside your own scratch folders. If something must go, move it
  to `cases/_old/`.
- Style: follow the existing code (ruff, line length 100, docstrings that say why).
  Run `ruff check src tests`, `ruff format --check src tests` and the full `pytest`.

## Environment

You need a Linux shell with OpenFOAM v2412 from conda-forge, which reproduced the
Mac's v2512 to every printed digit on every case tried so far.

1. Try `. ~/of-env.sh && which chtMultiRegionSimpleFoam`. If that works, use it.
2. If not, install it as CLAUDE.md describes (micromamba from mamba-org's GitHub
   releases, then `openfoam=2412` from conda-forge into `~/of`). The user approved this
   install on 5 Dec 2026 for this purpose. Then `ln -s mpich-3.3 ~/of/lib/sys-mpich`
   so parallel runs load the real MPI library (CLAUDE.md, Lessons).
3. Python: the repo's venv (`pip install -e .[dev]`); CLAUDE.md has the commands.
4. If you are on Windows with no Linux shell (no WSL), there is no OpenFOAM: do
   everything that doesn't need a run (code, unit tests, docs), then stop and say so
   in the report. Don't try to reach the Mac instead.

Local runs: build cases outside the repo's mounted folder if it's slow (e.g. `~/runs`),
or into `cases/` (git-ignored). Run `./Allrun` in the foreground; keep each run's
logs. Verify with `foamtools verify <problem> --case <case>` as usual.

## What exists that this builds on

- `mesh.refinement_offset: int = 0` in `src/foamtools/config/schema.py` (`Mesh`).
  cht-steady rejects any value but 0 (`recipe.py`, `_check_supported`), because it
  would be ignored.
- Blocks mode: each region has `cells: [nx, ny, nz]` (`schema.py`; blocks.py writes
  them into blockMeshDict). Shared faces must have matching counts (validated).
  2D blocks cases have 1 cell on the thin axis with `empty` faces.
- stl mode: `mesh.background_cell_size_m`; `stl_mesh.background_cells()` divides the
  domain by it. A 2D stl case is a domain exactly one background cell thick on an axis
  (`CaseConfig.thin_axis()` compares the domain extent with the cell size), with
  `empty` faces there. snappyHexMesh refinement levels are relative to the background.
- Outputs (`recipes/cht_steady/outputs.py`), result reading (`results/read.py`),
  comparison and drift (`results/compare.py`), verify and results commands (`cli.py`).
- Mesh sizes after a run: `constant/<region>/polyMesh/owner` has a header note with
  `nCells`; stl-mode cases also have `log.checkMesh.<region>` with `cells:` and the
  region volume (`V_<region>` outputs read it).

## The work, in order

### 1. Refinement in the recipe (cht-steady 0.7.0)

- Add `mesh.refinement_ratio: PositiveFloat | None = None` (None means 2 where it is
  used, but stays null in the dump). Validate ratio > 1 when given.
- `refinement_offset = k` refines by `ratio**k`:
  - blocks mode: every axis count `n` becomes `max(1, round(n * ratio**k))`, except
    axes that have 1 cell in every region (the thin axis of 2D cases) stay 1. Shared
    faces keep matching counts because equal `n` round equally; keep the existing
    validation as a check.
  - stl mode: background cell size becomes `size / ratio**k` on every axis except thin
    axes, which stay one cell. `thin_axis()` must keep judging from the unrefined size
    (the domain is one *base* cell thick); `background_cells()` must force 1 on thin
    axes. snappyHexMesh levels stay as given (they are relative, so they scale too).
  - Negative offsets (coarser) are allowed; reject a result with fewer than 2 cells on a
    non-thin axis.
- Remove the "not supported yet" rejection. Write the refinement used into the case's
  provenance (it already stores the config; add nothing that changes existing builds).
- Tests: cell counts for blocks and stl at offsets -1, 0, 1, 2 with ratio 1.5 and 2;
  thin axes stay one cell; offset 0 byte-identical (fingerprints).

### 2. `foamtools study mesh` (layer 4)

```
foamtools study mesh <case.yaml> --out <folder> [--ratio 1.5] [--offsets 0 1 2]
```

- Builds one case per offset into `<folder>/<name>_mesh/<name>_m<offset>` (or similar,
  your choice; document it), each a normal case with its own provenance.
- Writes `<folder>/<name>_mesh/study.json`: config path and hash, ratio, offsets, case
  folders, recipe and version, created time. Later steps read only this file and the
  cases.
- Default ratio 1.5 (Celik et al. recommend r > 1.3; 2 makes 3D cases 8x bigger per
  level). Default offsets `0 1 2` (the given config is the coarsest).
- Prints how to run each case (locally: `cd <case> && ./Allrun`; on the Mac: the
  `foam.ps1` push/run/pull lines).

### 3. Grid-convergence estimate (layer 5: `results/gci.py`)

Implement the procedure of Celik, Ghia, Roache, Freitas, Coleman and Raad (2008),
"Procedure for Estimation and Reporting of Uncertainty Due to Discretization in CFD
Applications", J. Fluids Eng. 130(7), 078001, doi:10.1115/1.2960953. Fetch it if you
can and check every formula against it; cite it in the module docstring. From memory
(verify against the paper):

- Representative cell size `h = (V / N) ** (1 / D)`, D = 3, or 2 for 2D cases (then V
  is the area: volume / thickness). N = total cells over all regions, V = total meshed
  volume. Meshes ordered fine (1), medium (2), coarse (3); `r21 = h2/h1`, `r32 = h3/h2`.
- `e21 = phi2 - phi1`, `e32 = phi3 - phi2`, `s = sign(e32 / e21)`.
- Observed order p: solve `p = |ln|e32/e21| + q(p)| / ln(r21)` with
  `q(p) = ln((r21**p - s) / (r32**p - s))` by fixed-point iteration (q = 0 when the
  ratios are equal).
- Extrapolated value `phi_ext = (r21**p * phi1 - phi2) / (r21**p - 1)`.
- Approximate relative error `e_a = |(phi1 - phi2) / phi1|`, extrapolated relative error
  `e_ext = |(phi_ext - phi1) / phi_ext|`, fine-grid index `GCI_fine = 1.25 * e_a /
  (r21**p - 1)`.
- Flags, not silent numbers: oscillatory convergence (s < 0), e21 or e32 at round-off
  or iteration-noise level (say below 1e-10 relative, or below the run's drift), p
  outside about 0.5..(formal order + 1), r below 1.3.
- Unit tests with synthetic data `phi(h) = phi0 + C * h**p0` (exact power law):
  recovers p0 and phi0 to 1e-9 for equal and unequal ratios; oscillatory and
  degenerate inputs are flagged. Don't hard-code numbers "from the paper" unless you
  fetched them.

### 4. `foamtools study results` (layer 5)

```
foamtools study results <folder>/<name>_mesh [--csv out.csv]
```

- Reads study.json, refuses unfinished cases (same rule as verify), reads every output
  of every case, the cell counts and volumes, then prints one table: per output the
  three values, p, phi_ext, GCI_fine and flags; plus N and h per mesh. `--csv` writes
  the same as a tidy CSV (one row per output per mesh plus the GCI columns, or two
  files; document which) that opens cleanly in Excel.
- Also usable for a study with a problem folder: `--problem verification/<p>` adds the
  expected value and checks the reference lies within `phi1 +/- GCI_fine * |phi1|`.

### 5. Prove it on known answers (layer 6)

Two new verification problems, each with `case.yaml` (the coarsest mesh), `analytic.py`
or a cited reference, `expected.yaml`, `measure.yaml`, `README.md`, written BEFORE any
run, plus a test in `tests/test_verification_problems.py` that the coarse config
matches its parent problem's physics.

- `annulus_conduction_gci`: annulus_conduction (exact heat flow 2πkΔT/ln(ro/ri)) at a
  coarser background, e.g. 1.0 mm, ratio 1.5, offsets 0 1 2 (1.0, 0.667, 0.444 mm).
  The base case's error is tiny (−0.0014 % at 0.5 mm), so start coarse enough that
  discretisation error is well above iteration noise; run iterations to tight
  convergence (check drift and the energy balance on every mesh).
- `heated_cavity_gci`: heated_cavity (de Vahl Davis 1983, Ra 1e4) from 40x40, ratio
  1.5 (40, 60, 90). Reference: the fine-grid benchmark value 2.2448 quoted in
  `verification/heated_cavity/README.md` (Hortmann et al. 1990); check the citation
  and value before relying on it, and use the README's Nu conversion.

Acceptance, per study, for the primary quantity (heat flow; Nu), fixed now:
1. Every case finished (`End`), settled (verify's drift test) and in energy balance.
2. Monotonic convergence (s > 0).
3. Observed order p between 1 and 3 (second-order schemes on smooth or snapped
   meshes).
4. The reference lies within the fine-grid band: |ref - phi1| <= GCI_fine * |phi1|.
5. Extrapolation helps: |phi_ext - ref| < |phi1 - ref|.

If a study misses one, find out why (iteration error, mesh ratio, too fine to resolve
the error, non-asymptotic coarse mesh) and fix the cause, e.g. a different base mesh
or tighter convergence decided and recorded in the README before re-running. If it
still misses, report it plainly as a finding; don't relax a criterion.

Record trimmed runs for tests (`foamtools fixture`) as `tests/data/<problem>_m<k>_run`
or similar, so a test re-checks the GCI numbers from recorded data without OpenFOAM.
Mark in each README that these are local v2412 runs and the Mac confirmation is pending.

### 6. Docs

- `docs/config-format.md`: `refinement_offset` and `refinement_ratio` now built; the
  study commands; update the "What cht-steady builds" table to 0.7.0.
- `src/foamtools/recipes/cht_steady/README.md`: status, scope table, changelog 0.7.0,
  verification table rows for the two new problems.
- `CLAUDE.md`: Current state (status, layout: `studies/`, `results/gci.py`), commands,
  any lessons, Next.
- `docs/adding-a-recipe.md`: a recipe must honour `refinement_offset` (or reject it).

### 7. Optional, only after 1–6 are done: `foamtools stl <files or folder>`

Runs the existing STL checks (`geometry/stl.py`) without building a case: closed or
not (open edges), triangle count, bounding box, volume, an interior point. For
checking a project's STLs when they arrive. (`foamtools check` already exists: it
validates a config.)

## The report (last step, required)

Write `docs/plans/2026-12-07-mesh-studies-gci-report.md`:

- What was built, file by file, and anything that deviates from this plan, with why.
- For each study: the table (N, h, values, p, phi_ext, GCI, flags), the reference, and
  each acceptance criterion PASS/FAIL with the numbers.
- Test count and the commands you ran to check (ruff, format, pytest).
- The Mac confirmation runs for the user, as PowerShell lines (push, run, pull per case;
  `foam.ps1 run <case> './Allclean && ./Allrun'` for cases already on the Mac).
- Open questions for the user.
- A ready commit message ending with the attribution lines from your system
  instructions.

## Done means

All of these are true (this is the /goal):

1. `mesh.refinement_offset`/`refinement_ratio` build refined cases in blocks and stl
   mode, thin axes stay one cell, cht-steady is 0.7.0 with fingerprints re-recorded,
   and existing configs build byte-identical to 0.6.0.
2. `foamtools study mesh` and `foamtools study results` exist and work as above.
3. `results/gci.py` implements Celik et al. 2008, with synthetic-data unit tests.
4. Both new verification problems were run locally on all three meshes, and the report
   states PASS/FAIL for each acceptance criterion with numbers (a FAIL is acceptable
   only with its cause investigated and explained).
5. Recorded study runs are in `tests/data`, and a test re-checks the GCI from them.
6. `ruff check src tests`, `ruff format --check src tests` and the full `pytest` pass,
   with no existing test removed or weakened.
7. Docs updated (section 6) and the report written (section "The report").
8. Nothing committed; no command reached the Mac.
