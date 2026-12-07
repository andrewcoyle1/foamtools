# Verification: heated cavity, mesh study (GCI)

**Tests:** `mesh.refinement_offset`/`refinement_ratio` in blocks mode (a 2D cavity
whose thin axis stays one cell), `foamtools study mesh` and `foamtools study
results`, and the grid-convergence estimate of Celik et al. (2008) against a
fine-grid benchmark.
**Recipe:** `cht-steady` (0.7.0; results here are 0.8.0).
**Answer known from:** a published benchmark (`analytic.py`, reusing
`../heated_cavity/analytic.py`).

## The problem

`heated_cavity` (air, Ra = 1e4, Pr = 0.71, de Vahl Davis 1983) from a 40 × 40 base
mesh, refinement ratio 1.5, offsets 0 1 2: **40, 60, 90** cells per side. Same walls,
air and ΔT (0.8282 K) as the parent; the depth is one cell of the base mesh,
L/40 = 1.25 mm, on every mesh (refinement keeps the thin axis one cell). Nu = Q /
(k ΔT D) as the parent, with D = 1.25 mm.

**Reference:** Nu = **2.2448**, the fine-grid benchmark of Hortmann, Perić and
Scheuerer (1990), "Finite volume multigrid prediction of laminar natural convection:
bench-mark solutions", *Int. J. Numer. Meth. Fluids* 11(2), 189–207,
doi:10.1002/fld.1650110206. **Checked 7 Dec 2026 against two independent
secondary sources**: a results table in arXiv:1510.08224 quotes Hortmann et
al. (its ref. 43, "FVM") at Ra = 1e4 as average Nu = 2.2448 (and 4.5216, 8.8251 at
1e5, 1e6); arXiv:physics/0305049 quotes 2.245, 4.522, 8.825. The paper itself was
not reachable, so this rests on those two quotations, which agree. de Vahl Davis's 2.243 is not used: it is
extrapolated from coarse meshes and good to about 0.1 %, the size of the band here.

Differences from the benchmark's model are the parent's (ideal gas, about 0.1 % on
Nu; 2D by one `empty` cell). That 0.1 % is not discretisation error, so if the study
is very tight it can push the reference just outside the GCI band (criterion 4):
report it as such if it happens.

## Acceptance (fixed 7 Dec 2026, before any run)

For the hot-wall Nusselt number (`Nu_hot`), from
`foamtools study results <study> --problem verification/heated_cavity_gci`:

1. Every case finished (`End`), settled (verify's drift test) and in energy balance
   (0.5 %).
2. Monotonic convergence (s > 0).
3. Observed order 1 ≤ p ≤ 3.
4. The reference lies in the fine-grid band: |2.2448 − Nu1| ≤ GCI_fine |Nu1|.
5. Extrapolation helps: |Nu_ext − 2.2448| < |Nu1 − 2.2448|.

Per-mesh tolerance in `expected.yaml`: Nu **± 0.0225** (1 %), so the drift limit is
0.00225 in Nu over the last 1000 iterations. The parent's 80 × 80 was +0.15 % from
2.2448; 40 × 40 with second-order `linearUpwind` should stay within 1 %.

Run settings: 10000 iterations, writes every 1000, no `stop_when_settled` (its limits
are a tenth of the verify tolerance, looser than a GCI needs; the GCI flags any
mesh whose drift is not ten times below the mesh-to-mesh differences).

## Results (7 Dec 2026, local OpenFOAM v2412 in WSL, cht-steady 0.8.0)

| Mesh | Cells | Nu_hot | vs 2.2448 | Energy balance |
|---|---|---|---|---|
| m0 | 40 × 40 = 1600 | 2.257344 | +0.559 % | 4.2e-8 |
| m1 | 60 × 60 = 3600 | 2.250621 | +0.259 % | 1.1e-7 |
| m2 | 90 × 90 = 8100 | 2.247610 | +0.125 % | 1.8e-7 |
| Extrapolated | | 2.245168 | +0.016 % | |

Observed order p = 1.981, GCI_fine = 0.136 %. `verify` passes each mesh on its own.

| Criterion | Result |
|---|---|
| 1. finished, settled, in balance | **PASS** (all `End`; drift 0 over the last 1000 iterations; balances ≤ 1.8e-7) |
| 2. monotonic (s > 0) | **PASS** |
| 3. 1 ≤ p ≤ 3 | **PASS** (1.981; formal order 2) |
| 4. reference in fine band | **PASS** (|2.2448 − Nu1| = 0.002810 ≤ GCI_fine·Nu1 = 0.003053) |
| 5. extrapolation helps | **PASS** (|Nu_ext − 2.2448| = 0.000368 < 0.002810) |

**ACCEPTED** (local v2412). Criteria 4 and 5 rest on 2.2448, checked against two
secondary sources (see above). The second-order behaviour (p within 1 % of 2) is what
blocks mode on uniform orthogonal cells should give.

The first run (cht-steady 0.7.0, also on the Mac, identical) was ACCEPTED too:
p = 1.991, Nu_ext 2.245150, balances up to 1.8e-5. Its air energy solve stalled on
51–88 % of iterations (fixed tolerance 1e-7, see the cht-steady 0.8.0 changelog);
here the effect was below 0.002 % on Nu, far inside the 0.135 % band.

## Status

- [x] Reference, `expected.yaml`, `case.yaml`, `measure.yaml`
- [x] Run locally (OpenFOAM v2412, WSL) on all three meshes: ACCEPTED, above
- [x] Recorded study `tests/data/heated_cavity_gci_study`, re-checked by
  `tests/test_studies.py::test_every_recorded_study_still_gives_its_result`
- [x] Mac confirmation of the 0.7.0 run (v2512, 7 Dec 2026): identical to local
  v2412 in every printed digit; ACCEPTED
- [x] Mac confirmation of the 0.8.0 run (v2512, 7 Dec 2026): identical to local v2412
  in every printed digit; ACCEPTED
- [x] 2.2448 checked against two secondary sources quoting Hortmann et al.'s table

To run it:

```
foamtools study mesh verification/heated_cavity_gci/case.yaml --out cases
# each case: cd cases/heated_cavity_gci_mesh/heated_cavity_gci_m<k> && ./Allrun
foamtools study results cases/heated_cavity_gci_mesh --problem verification/heated_cavity_gci
```
