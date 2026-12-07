# Report: mesh studies and grid-convergence estimates (layers 4 and 5)

Session of 7 Dec 2026, working from `docs/plans/2026-12-07-mesh-studies-gci.md`.
Starting point `bb4427f`. Nothing committed. Nothing ran on or reached the Mac.

## Summary

Steps 1 to 6 of the plan are done. The session started on Windows with no Linux
shell; part way through, the user installed WSL (Ubuntu), and both studies were then
run there on local OpenFOAM v2412 (see "Local runs in WSL").

- **heated_cavity_gci: ACCEPTED**, all five criteria PASS. p = 1.991, Nu_ext within
  0.016 % of 2.2448.
- **annulus_conduction_gci: NOT ACCEPTED.** Criteria 1, 2 and 4 PASS; 3 (p = 3.177)
  and 5 (extrapolation moves away from the exact answer) FAIL. Investigated with two
  extra meshes: the error on snapped curved walls is not a power of h, so the
  meshes never enter the asymptotic range. Nothing was loosened. Details below and
  in the problem's README.

| Done means | State |
|---|---|
| 1 refinement in blocks and stl mode, thin axes one cell, 0.7.0, fingerprints, byte-identical | **done** |
| 2 `study mesh`, `study results` | **done** (synthetic tests, and both real studies) |
| 3 `results/gci.py`, synthetic tests | **done**, and checked against the paper's Table 1 |
| 4 both problems run on three meshes, PASS/FAIL per criterion | **done** (local v2412; cavity ACCEPTED, annulus NOT ACCEPTED with the cause explained) |
| 5 recorded study runs, test re-checks GCI | **done**: `tests/data/<problem>_study`, `test_every_recorded_study_still_gives_its_result` |
| 6 ruff, format, full pytest, nothing removed or weakened | **done** (one test changed on purpose, see Deviations) |
| 7 docs and this report | **done** |
| 8 nothing committed, no Mac | **done** |

## What was built, file by file

### Refinement (cht-steady 0.7.0)

- `src/foamtools/config/schema.py`
  - `Mesh.refinement_ratio: PositiveFloat | None = None`. None means 2
    (`DEFAULT_REFINEMENT_RATIO`) and stays null in dumps, so recorded runs still
    verify. It must be above 1.
  - `Mesh.refinement_factor` is `ratio ** offset`, exactly 1.0 at offset 0.
  - `CaseConfig.thin_axes()`: in blocks mode, an axis with 1 cell in every region; in
    stl mode, `thin_axis()`, which still judges from the *given* cell size.
  - `CaseConfig.refined_cells()` (blocks) and `CaseConfig.background_cell_size()`
    (stl).
- `recipes/cht_steady/blocks.py`: the blockMeshDict uses `refined_cells()`.
- `recipes/cht_steady/stl_mesh.py`
  - `background_cells()` uses the refined size and forces 1 on thin axes.
  - `interior_point` nudges solid seed points by the refined size, which is the same
    as before at offset 0.
- `recipes/cht_steady/recipe.py`
  - Version 0.7.0, and the "not supported yet" rejection is removed.
  - `_check_refinement` rejects a non-zero offset that leaves fewer than 2 cells on a
    non-thin axis.
  - `system/settle` is now written with LF on every OS.
- **Byte-identical check:** I rebuilt all 12 verification cases with the 0.7.0 code
  and replaced `cht-steady 0.7.0` with `cht-steady 0.6.0` in their bytes. All 12
  fingerprints then matched the recorded 0.6.0 ones, so the only difference is the
  version in Allrun's header. After that I ran
  `python tests/build_fingerprints.py --write`, which now also covers the two new
  problems.
- Provenance: the stored config now carries `refinement_offset` and
  `refinement_ratio`, and nothing else was added to `foamtools.json`.

### Studies (layer 4): `src/foamtools/studies/mesh.py`, `cli.py`

- `foamtools study mesh <case.yaml> [--out cases] [--ratio 1.5] [--offsets 0,1,2]
  [--overwrite]` builds the following:
  - `<out>/<name>_mesh/<name>_m<k>`, one case per offset. A negative offset k gives
    `_mn<|k|>`.
  - `study.json`, holding the config path (POSIX) and hash, recipe and version,
    ratio, offsets, case folders, foamtools version and creation time.

  It then prints the local and Mac run lines.
- `foamtools study results <folder> [--csv f.csv] [--problem verification/<p>]`:
  - It refuses unfinished or missing cases, using the same rule as verify.
  - It reads every output. N and the measure come from the config in blocks mode, and
    from `log.checkMesh.<region>` (cells, total volume) in stl mode.
  - D is the number of axes that aren't thin, and h = (measure/N)^(1/D).
  - The table shows N and h per mesh (mesh 1 is the finest), then per output φ1, φ2,
    φ3, p, φ_ext, GCI_fine and flags.
  - `--csv` writes one tidy file, UTF-8 with BOM: one row per quantity per mesh, with
    the GCI columns repeated.
  - `--problem` does three more things. It checks each case was built from the
    problem's config at its offset. It adds the measured expected quantities. It
    prints the five acceptance criteria and exits 1 if any fails.
- `foamtools study fixture <folder> tests/data/<problem>_study` (not in the plan, see
  Deviations) writes study.json and each case trimmed as `foamtools fixture` does.

### Grid convergence (layer 5): `src/foamtools/results/gci.py`

- This is Celik, Ghia, Roache, Freitas, Coleman and Raad (2008). **I checked every
  formula against the paper itself.** The ASME DOI page refused me (403). An
  ASME-hosted PDF
  (`qa12.asme.org/.../JFENumAccuracy.pdf`, the JFE numerical-accuracy policy with
  the 2008 procedure) downloaded, and I extracted its text locally. The module
  docstring lists Eq. 1–7 as the paper gives them.
- They match the plan's recollection: e21 = φ2 − φ1, s = sign(e32/e21), the
  fixed-point iteration for p, and the 1.25 safety factor.
- Flags: a ratio below 1.3 (the paper's recommendation); oscillatory convergence;
  e21 or e32 at round-off level (1e-10 relative); iteration noise not ten times below
  the mesh differences (the paper's Appendix A); p outside 0.5..(formal + 1); and
  iteration not converged.
- One addition: when the first term of Eq. 3a is 0 (e32 = e21) with unequal ratios,
  q(0) is 0/0, so the iteration starts from p = 1.
- `tests/test_gci.py` (62 tests):
  - An exact power law recovers p0 and φ0 to 1e-9, for 4 orders × 4 mesh sets
    (equal and unequal ratios) × 3 (φ0, C).
  - Oscillatory, round-off, noisy, small-ratio and bad-order inputs are flagged.
  - The GCI formula is checked directly.
  - **All three columns of the paper's Table 1** are reproduced at its printed
    precision. One exception: the second column prints e_ext = 0.9 %, but Eq. 6
    applied to that column's own φ1 and φ_ext gives 0.85 %. The test checks Eq. 6
    and says why in a comment.

### Verification problems (layer 6)

Both were written before any run, with acceptance criteria fixed in their READMEs:

- `verification/annulus_conduction_gci/`:
  - Annulus conduction with a 1.0 mm background and a 1.0 mm slab (one base cell),
    ratio 1.5, offsets 0 1 2. That gives backgrounds of 60², 90² and 135²
    (1.0, 0.667, 0.444 mm).
  - The STLs are 720-sided, so the polygon offset is below 0.0013 %.
  - 8000 iterations, solver tolerance 1e-10.
  - `expected.yaml` tolerance is 0.25 % of Q. Exact Q = 1.865285 mW.
  - `analytic.py` reuses the parent's `solve` and `cylinder`.
- `verification/heated_cavity_gci/`:
  - The heated cavity from 40², ratio 1.5: 40, 60 and 90 cells per side.
  - Depth is L/40 on every mesh. 10000 iterations, no `stop_when_settled`.
  - Reference Nu 2.2448 (Hortmann et al. 1990), tolerance 0.0225 (1 %).
  - `analytic.py` reuses the parent's ΔT and Nu factor.
  - **The citation is confirmed** (IJNMF 11(2) 189–207, doi:10.1002/fld.1650110206).
    **The value 2.2448 is not**: I found no reachable copy or table. The README says
    so.
- `tests/test_verification_problems.py`, three new tests:
  - Each coarse config equals its parent's boundaries, physics and materials.
  - Geometry, depth, ratio and the scaled exact answer or Nu factor match.
  - The planned meshes are built (40/60/90 and 60/90/135).

### Tests (new): `tests/test_refinement.py`, `tests/test_gci.py`, `tests/test_studies.py`

- `test_refinement.py` builds and checks cell counts:
  - In blocks mode (two regions sharing a face; a 1D three-region case;
    single-region) and stl mode (2D, 3D, 1D), at offsets −1, 0, 1, 2 with ratios 1.5
    and 2, plus the default ratio.
  - Thin axes stay 1, snappy levels are unchanged, too-coarse meshes and ratio ≤ 1
    are rejected, provenance is right, and an unset ratio stays null.
- `test_studies.py`:
  - Builds real studies, then gives the cases **synthetic** results: outputs on an
    exact power law, and a log ending in `End`.
  - Checks layout and study.json, the options, overwrite and offset validation.
  - Checks mesh size, exact in blocks mode and from a real stl run's checkMesh log.
    The annulus area matches π(r_o² − r_i²) within 0.2 %.
  - Checks acceptance, CSV contents, failure modes (order, oscillation, moving,
    unfinished, missing, wrong config) and the fixture round-trip.
- `test_studies.py` also has `test_every_recorded_study_still_gives_its_result`,
  parametrised over `tests/data/*_study`. For each recorded study it recomputes the
  GCI from the trimmed cases and checks p, the extrapolated value and GCI_fine
  against the recorded numbers, each criterion's PASS/FAIL, and the CLI exit code
  (0 for the cavity, 1 for the annulus). It pins the result, FAIL included, so a
  change that silently "fixes" or breaks either study shows up.
  `test_studies_recorded_for_all_gci_problems` requires a recorded study (and a
  pinned result) for every `*_gci` problem.

### Docs

- `docs/config-format.md`: table at 0.7.0, both fields, a new "Mesh studies"
  section, and the CSV format (one tidy file).
- `recipes/cht_steady/README.md`: status, a scope row, the 0.7.0 changelog, and
  verification rows with the study results.
- Both problem READMEs: results tables, PASS/FAIL per criterion with numbers, and
  for the annulus the investigation of the FAIL.
- `CLAUDE.md`: status, layout (`studies/`, `results/gci.py`), commands, the WSL
  Linux shell, lessons (the None-default rule, Windows CRLF and path sort, the
  PowerShell BOM, GCI on snapped walls), Next.
- `docs/adding-a-recipe.md`: a recipe must honour `refinement_offset` or reject it.

## Deviations from the plan, and why

1. **Runs in WSL, not the earlier Linux shell.** The session began with no Linux
   shell; the user installed WSL (Ubuntu). Setup there, all inside the WSL home, using
   the approved micromamba/conda-forge route:
   - OpenFOAM v2412 in `~/of` (`. ~/of-env.sh`), with the `lib/sys-mpich` symlink.
   - Python 3.12 from conda-forge in `~/py` (Ubuntu's `python3-venv` needs sudo),
     venv `~/ftv`.
   - The repo copied to `~/src/foam` (without `.venv`, `cases`, `.git`) and installed
     editable there; runs in `~/runs`, the diagnostic in `~/diag`.
   - 16 cores, 7 GB RAM and no 3-minute command limit, so every case ran to its
     full iteration count in one go.

   Study fixtures were written straight into `tests/data/` on the Windows side.
2. **Two Windows bugs fixed before starting.** On a clean `bb4427f`,
   `test_build_fingerprints` failed on Windows for two reasons:
   - (a) `tests/build_fingerprints.py` sorted `WindowsPath`s, which ignores case, so
     the hash order differed from Linux. It now sorts by `as_posix()`.
   - (b) `system/settle` was written with `write_text`, which gives CRLF on Windows.
     It is now LF on every OS (a real bug: bash on the Mac would have read `\r` in
     the limits).

   I fixed `fixture.py` and the `--write` path the same way. Neither fix changes any
   Linux output, so the 0.6.0 fingerprints stayed valid.
3. **One existing test changed on purpose.**
   - The old test was `test_refinement_offset_is_rejected_not_ignored`, which asserted
     the 0.6.0 rejection that the plan removes. It is now
     `test_refinement_offset_is_honoured_not_ignored`.
   - It asserts the offset changes the mesh (120² → 240²) and that coarsening below 2
     cells is still rejected. The "never ignored" intent is kept.
   - No other test was removed or weakened. `test_settle.py` now finds a working bash on Windows
     and writes its fake files with LF (see Checks run): six tests that used to skip
     on Windows now run; no assertion changed.
4. **No point-inside check.** I first rejected a fluid `point_inside_m` lying on a
   background cell face. But annulus_conduction's x = 0.018 lies on one at 0.5 mm, and
   it ran fine, so I dropped the check. The new problem's point is off the faces on
   all three meshes.
5. **Recorded studies go in `tests/data/<problem>_study`, not
   `<problem>_m<k>_run`.** Any `*_run` folder is picked up by
   `test_every_recorded_run_still_verifies`, which would look for a problem named
   `<problem>_m<k>`. A study folder holds study.json and trimmed cases, so
   `study results --problem` runs on it directly. `foamtools study fixture` writes it.
6. **`--offsets` takes one value** (`0,1,2` or `"0 1 2"`). Typer can't read
   `--offsets 0 1 2` as one option.
7. **The acceptance quantity is the inner-cylinder heat flow `Q_in`** for the
   annulus, and `Nu_hot` for the cavity. The other outputs get estimates in the table
   too.
8. **Optional step 7 (`foamtools stl`) not done.** The plan made it optional after
   1–6; the time went into investigating the annulus FAIL instead.
9. **Two diagnostic meshes beyond the plan** (annulus offsets 3 and 4, in `~/diag`
   in WSL, not recorded). They only explain the FAIL; the recorded study and its
   criteria are the planned three meshes.

## Studies: results (local OpenFOAM v2412 in WSL, cht-steady 0.7.0)

All six cases finished (`End`), each `verify` passes on its own, and drift over the
last 1000 iterations is 0 on every case. Solver times 14–63 s each.

### heated_cavity_gci (Nu_hot): ACCEPTED

| Mesh | Cells | Nu_hot | vs 2.2448 |
|---|---|---|---|
| m0 | 40² = 1600 | 2.257322 | +0.558 % |
| m1 | 60² = 3600 | 2.250580 | +0.258 % |
| m2 | 90² = 8100 | 2.247573 | +0.124 % |
| ext | | 2.245150 | +0.016 % |

p = 1.991, GCI_fine = 0.135 %.

### annulus_conduction_gci (Q_in): NOT ACCEPTED

| Mesh | Air cells | h | Q_in (W) | vs exact |
|---|---|---|---|---|
| m0 | 1812 | 0.999 mm | 1.8634433e-3 | −0.0987 % |
| m1 | 4076 | 0.666 mm | 1.8649144e-3 | −0.0199 % |
| m2 | 9144 | 0.445 mm | 1.8653196e-3 | +0.0019 % |
| ext | | | 1.8654749e-3 | +0.0102 % |

p = 3.177, GCI_fine = 0.0104 %.

### Per criterion

| Criterion | annulus_conduction_gci (Q_in) | heated_cavity_gci (Nu_hot) |
|---|---|---|
| 1 finished, settled, in balance | **PASS** (balances ≤ 1.4e-4, limit 2e-3) | **PASS** (balances ≤ 1.8e-5, limit 5e-3) |
| 2 monotonic (s > 0) | **PASS** | **PASS** |
| 3 1 ≤ p ≤ 3 | **FAIL** (3.177) | **PASS** (1.991) |
| 4 reference within GCI_fine band | **PASS** (3.5e-8 ≤ 1.94e-7 W) | **PASS** (0.002773 ≤ 0.003028) |
| 5 extrapolation helps | **FAIL** (1.90e-7 not < 3.5e-8 W) | **PASS** (0.000350 < 0.002773) |

The cavity's criteria 4 and 5 rest on Hortmann et al.'s 2.2448. (Later, 7 Dec 2026:
confirmed from two secondary sources quoting their table; see the problem README.)

### Why the annulus fails

Not iteration error (drift 0; mesh-to-mesh changes 4e-7 and 1.5e-6 W). To test
whether the meshes were just too coarse, the same config was also run at offsets 3
and 4 (20496 and 46460 air cells; diagnostic only):

| Offset | 0 | 1 | 2 | 3 | 4 |
|---|---|---|---|---|---|
| Q_hot vs exact | −0.0987 % | −0.0199 % | +0.0019 % | +0.0054 % | −0.0236 % |
| Q_cold (out) vs exact | −0.0953 % | −0.0132 % | +0.0154 % | +0.0337 % | +0.0771 % |

(Offset 4 was still drifting at 8000 iterations, 9.8e-7 W against a 4.7e-7 W limit.)

The error is not a power of h: Q_hot changes sign twice, triple 1–3 gives p = 4.5,
triple 2–4 is oscillatory, and the cold-wall heat flow moves away from the exact
value as the mesh refines. Even the air volume captured (`V_air`, pure geometry)
gives p = 3.53. Below about 0.1 % the answer is set by how snappyHexMesh cuts and
snaps cells onto the curved walls, which differs from one background size to the
next: the refinement is not geometrically similar near the walls, which Celik et
al.'s method assumes. So on snapped curved walls the GCI band held (criterion 4),
but p and the extrapolated value are not trustworthy: quote the fine value with its
GCI, not φ_ext. Boundary layers or wall refinement that scales with the background
were not tried (new work, not a change to this problem).

## Checks run

```
.venv\Scripts\ruff.exe check src tests          # All checks passed!
.venv\Scripts\ruff.exe format --check src tests # 45 files already formatted
.venv\Scripts\python.exe -m pytest -q           # 330 passed, 1 skipped
```

The baseline was 207 passed and 7 skipped: the plan's 214, once the Windows
fingerprint failure was fixed. Six of those seven skips were `tests/test_settle.py`'s
`foam-remote.sh settled` tests, which needed a `bash` on PATH; they now **run on
Windows too**. The one skip left is `test_allrun_puts_stop_back` (needs perl). On
Linux (WSL) `tests/test_settle.py` runs all 11 and passes.

**Why test_settle.py changed (harness only, no assertion touched):** installing WSL
put its `bash.exe` launcher on the Windows PATH, so those tests stopped skipping and
failed (the launcher can't start under the bare `PATH=/usr/bin:/bin` they give it).
The tests now pick a bash that actually works with that environment: the one on
PATH, else Git for Windows' `bin/bash.exe`. Under Git Bash one more failed because
the test's fake case wrote `system/settle` with CRLF on Windows; it now writes LF,
as the recipe does. Every assertion is unchanged.
## For the user: running the studies

Locally (what was done here, in WSL with OpenFOAM v2412):

```
foamtools study mesh verification/annulus_conduction_gci/case.yaml --out ~/runs
foamtools study mesh verification/heated_cavity_gci/case.yaml --out ~/runs
# in each ~/runs/<name>_mesh/<name>_m<k>:  ./Allrun
foamtools study results ~/runs/annulus_conduction_gci_mesh --problem verification/annulus_conduction_gci --csv annulus_gci.csv
foamtools study results ~/runs/heated_cavity_gci_mesh --problem verification/heated_cavity_gci --csv cavity_gci.csv
foamtools study fixture ~/runs/annulus_conduction_gci_mesh tests/data/annulus_conduction_gci_study
foamtools study fixture ~/runs/heated_cavity_gci_mesh tests/data/heated_cavity_gci_study
```

### Mac confirmation runs (PowerShell, from the repo folder)

Build first (on the PC):

```powershell
foamtools study mesh verification\annulus_conduction_gci\case.yaml --out cases
```

```powershell
foamtools study mesh verification\heated_cavity_gci\case.yaml --out cases
```

Then push, run and pull each case:

```powershell
.\foam.ps1 push cases\annulus_conduction_gci_mesh\annulus_conduction_gci_m0; .\foam.ps1 run annulus_conduction_gci_m0
```

```powershell
.\foam.ps1 push cases\annulus_conduction_gci_mesh\annulus_conduction_gci_m1; .\foam.ps1 run annulus_conduction_gci_m1
```

```powershell
.\foam.ps1 push cases\annulus_conduction_gci_mesh\annulus_conduction_gci_m2; .\foam.ps1 run annulus_conduction_gci_m2
```

```powershell
.\foam.ps1 push cases\heated_cavity_gci_mesh\heated_cavity_gci_m0; .\foam.ps1 run heated_cavity_gci_m0
```

```powershell
.\foam.ps1 push cases\heated_cavity_gci_mesh\heated_cavity_gci_m1; .\foam.ps1 run heated_cavity_gci_m1
```

```powershell
.\foam.ps1 push cases\heated_cavity_gci_mesh\heated_cavity_gci_m2; .\foam.ps1 run heated_cavity_gci_m2
```

When each finishes (`.\foam.ps1 status <case>`), pull it into the study folder. Run
`foam.ps1 pull` from where it puts cases, then move each case into
`cases\<name>_mesh\` beside study.json if it doesn't land there. Then run:

```powershell
foamtools study results cases\annulus_conduction_gci_mesh --problem verification\annulus_conduction_gci
```

```powershell
foamtools study results cases\heated_cavity_gci_mesh --problem verification\heated_cavity_gci
```

For a case already on the Mac: `.\foam.ps1 run <case> './Allclean && ./Allrun'`.

## Open questions for the user

1. **The annulus FAIL.** Accept it as the documented result (recorded and pinned
   by the test), or follow it up as new work: wall refinement that scales with the
   background, or boundary layers, then a fresh problem with its own criteria?
2. **Hortmann et al.'s Nu at Ra = 1e4.** 2.2448 comes from `heated_cavity/README.md`.
   Could you check it against Table 3 (or equivalent) of the paper? Criteria 4 and 5
   depend on it at the 0.1 % level.
3. `foam.ps1 pull` puts a case in `cases\<name>`. Should studies live under
   `cases\` flat, i.e. should `study mesh` default to `--out cases` with no
   `_mesh` subfolder? I kept the plan's `<name>_mesh/` layout. `study results` only
   needs study.json beside the case folders.
4. The 720-sided annulus STLs are 0.7 MB each (1.4 MB together). Is that fine in the
   repo, or should `analytic.py --write` generate them at build time instead?
5. Defaults kept from the plan: ratio 1.5, with the given config as the coarsest
   mesh.

## Follow-up, same day: cht-steady 0.8.0

Checking the annulus FAIL further (and Hortmann et al.'s value) changed two
conclusions above:

- **Hortmann et al.'s Nu = 2.2448 is confirmed** from two independent secondary
  sources quoting their table (arXiv:1510.08224, ref. 43, 2.2448; arXiv:physics/0305049,
  2.245). The paper itself was not reached.
- **The 0.7.0 annulus runs had not converged.** Their drift of 0 came from a solver
  stall: the recipe gave fluid linear solvers a fixed tolerance of 1e-7, ignoring
  `run.convergence.residual`, so from about iteration 6200 the air's h equation got no
  iterations and the solution froze with a balance error up to 1.4e-4. The cavity
  stalled too, harmlessly (≤ 0.002 % on Nu). "Iteration error is not the cause",
  written above, was wrong.
- **cht-steady 0.8.0** sets fluid U, h and p_rgh tolerances to residual × 1e-2, as for
  solids. Fingerprints re-recorded. All eight fluid verification problems were rerun
  locally and VERIFIED (numbers in the recipe README); solid-only cases are unaffected.
- **Studies on 0.8.0:** heated_cavity_gci ACCEPTED (p 1.981, Nu_ext 2.245168);
  annulus_conduction_gci NOT ACCEPTED on criterion 5 only (p 2.931 now passes;
  Q_ext +0.018 % overshoots the fine +0.007 %). Fixtures re-recorded (0.7.0 ones moved to
  `cases/_old/`), and the pinned values in `tests/test_studies.py` updated.
- **Why the annulus still fails:** with converged solutions on offsets 0–4 (offset 4
  run to 30000 iterations) the error goes −0.097, −0.017, +0.007, +0.016, +0.015 %:
  a negative wall-facet error (snappy's flat facets, about h²/(8r), larger on the
  small inner cylinder) against a slower positive one. Two terms of opposite sign
  are not one power law. Details in the problem's README.

Mac confirmation of 0.8.0 (same day): both studies identical to local in every printed
digit, and all eight fluid problems VERIFIED on v2512 (details in the recipe README).
## Commit message

```
cht-steady 0.7.0: mesh refinement, mesh studies and GCI

- mesh.refinement_offset is built, with optional mesh.refinement_ratio (null means
  2, so recorded runs still verify). Blocks mode scales cell counts, stl mode the
  background cell; axes one cell thick stay one cell; coarsening below 2 cells is
  rejected. Existing configs build byte-identical to 0.6.0 apart from the version.
- foamtools study mesh / study results / study fixture (studies/mesh.py): one
  config at several offsets with study.json; table and tidy CSV of observed order,
  extrapolated value and GCI per output; acceptance against a problem's reference.
- results/gci.py: Celik et al. (2008), checked against the paper and its Table 1.
- New problems annulus_conduction_gci and heated_cavity_gci, acceptance criteria
  fixed before running; run locally on OpenFOAM v2412 (WSL). heated_cavity_gci is
  accepted (p 1.99, Nu_ext within 0.016 % of the benchmark). annulus_conduction_gci
  is not (p 3.18; extrapolation moves away from the exact answer): on snapped
  curved walls the error is not a power of h, shown with two extra meshes. Both
  studies recorded in tests/data/<problem>_study and re-checked by a test.
- test_settle: run on Windows with Git Bash when bash on PATH is the WSL launcher;
  fake case files written with LF.
- Windows fixes: system/settle and fixture files written with LF; fingerprints
  hash files in POSIX path order.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
```
