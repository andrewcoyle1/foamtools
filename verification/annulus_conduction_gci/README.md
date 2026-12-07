# Verification: annulus conduction, mesh study (GCI)

**Tests:** `mesh.refinement_offset`/`refinement_ratio` in stl mode (a 2D slab that
stays one cell deep), `foamtools study mesh` and `foamtools study results`, and the
grid-convergence estimate of Celik et al. (2008) against an exact answer.
**Recipe:** `cht-steady` (0.7.0 builds refined meshes; results here are 0.8.0).
**Answer known from:** an exact solution (`analytic.py`, reusing
`../annulus_conduction/analytic.py`).

## The problem

`annulus_conduction` (still air between concentric cylinders r_i = 10 mm,
r_o = 26 mm, 310 K / 300 K, gravity off) on a coarser base mesh, so that the
discretisation error is well above iteration noise. The parent's error at 0.5 mm was
only −0.0014 %.

| | |
|---|---|
| Base background cell | 1.0 mm; slab depth 1.0 mm (one base cell, `empty` front and back) |
| Study | ratio 1.5, offsets 0 1 2: background 60², 90², 135² cells (1.0, 0.667, 0.444 mm) |
| STLs | 720-sided polygons (parent 180): the fixed polygon offset, which refinement can't remove, is below 0.0013 % |
| Exact | Q = 1.865285 mW through the 1 mm slab |
| Run | 8000 iterations, writes every 1000, solver tolerance 1e-10 (parent 4000, 1e-8) |

`point_inside_m` is (18.2, 0.3, 0.5) mm, off the background cell faces on all three
meshes.

## Acceptance (fixed 7 Dec 2026, before any run)

For the heat flow through the inner cylinder (`Q_in`), from
`foamtools study results <study> --problem verification/annulus_conduction_gci`:

1. Every case finished (`End`), settled (verify's drift test: change over the last
   1000 iterations at most 0.1 × tolerance) and in energy balance (0.2 %).
2. Monotonic convergence (s > 0).
3. Observed order 1 ≤ p ≤ 3.
4. The exact value lies in the fine-grid band: |Q_exact − Q1| ≤ GCI_fine |Q1|.
5. Extrapolation helps: |Q_ext − Q_exact| < |Q1 − Q_exact|.

Per-mesh tolerance in `expected.yaml`: **0.25 %** of Q (so `verify` passes each
mesh on its own and the drift limit is 0.025 % of Q, about 4.7e-7 W). The parent
landed within 0.04 % on snapped cells at 0.5 mm; at 1.0 mm the error should grow but
stay well inside 0.25 %.

## Results (7 Dec 2026, local OpenFOAM v2412 in WSL, cht-steady 0.8.0)

| Mesh | Background | Air cells | h | Q_in (W) | vs exact | Balance |
|---|---|---|---|---|---|---|
| m0 | 60² | 1812 | 0.999 mm | 1.8634679e-3 | −0.0974 % | 0 |
| m1 | 90² | 4076 | 0.666 mm | 1.8649621e-3 | −0.0173 % | 5.4e-9 |
| m2 | 135² | 9144 | 0.445 mm | 1.8654168e-3 | +0.0071 % | 5.4e-9 |
| Extrapolated | | | | 1.8656174e-3 | +0.0178 % | |

h = (air area / cells)^(1/2) from `checkMesh`. Observed order p = 2.931,
GCI_fine = 0.0134 %. `verify` passes each mesh on its own; drift over the last 1000
iterations is 0 on all three, and now that means converged (balance ≤ 5.4e-9).

| Criterion | Result |
|---|---|
| 1. finished, settled, in balance | **PASS** (all `End`; drift 0; balances ≤ 5.4e-9 against 0.2 %) |
| 2. monotonic (s > 0) | **PASS** (Q rises m0 → m1 → m2) |
| 3. 1 ≤ p ≤ 3 | **PASS** (p = 2.931) |
| 4. exact in fine band | **PASS** (|Q_exact − Q1| = 1.32e-7 W ≤ GCI_fine·Q1 = 2.51e-7 W) |
| 5. extrapolation helps | **FAIL** (|Q_ext − Q_exact| = 3.33e-7 W, not < 1.32e-7 W) |

**NOT ACCEPTED** (criterion 5). The GCI band is honest (the exact answer is inside
it), but extrapolating overshoots: quote the fine-mesh value with its GCI, not Q_ext.

### The 0.7.0 run, and the solver stall it hid

The first run (cht-steady 0.7.0, also on the Mac, identical) failed criteria 3 and 5
(p = 3.177, Q_ext +0.0102 %, Q1 +0.0019 %) with energy balances of 3.4e-5 to 1.4e-4.
Its drift of 0 was not convergence: 0.7.0 gave the air's linear solvers a fixed
tolerance of 1e-7, ignoring `residual: 1e-10`, and once the h equation's initial
residual fell below 1e-7 (from about iteration 6200 on m0) the solver did no
iterations and the solution froze, still out of balance. The first version of this
section wrongly ruled iteration error out on that drift. cht-steady 0.8.0 sets fluid
tolerances from `residual` (as for solids); the results above are 0.8.0.

### Why criterion 5 fails (investigated 7 Dec 2026)

To see where the converged error is heading, the same config was also solved at
offsets 3 and 4 (diagnostic only, not the recorded study, criteria unchanged; h
tolerance 1e-12, offset 4 run to 30000 iterations until its walls agreed to 1e-11 W):

| Offset | Air cells | h (mm) | Q vs exact | Facet estimate | Remainder |
|---|---|---|---|---|---|
| 0 | 1812 | 0.999 | −0.0974 % | −0.111 % | +0.014 % |
| 1 | 4076 | 0.666 | −0.0173 % | −0.050 % | +0.032 % |
| 2 | 9144 | 0.445 | +0.0071 % | −0.022 % | +0.029 % |
| 3 | 20496 | 0.297 | +0.0163 % | −0.010 % | +0.026 % |
| 4 | 46460 | 0.197 | +0.0152 % | −0.004 % | +0.020 % |

The error rises through zero, peaks near offset 3 and turns back: two error sources
of opposite sign, not one power law, which is what the three-mesh procedure assumes.

- **Wall facets (negative, about h²).** snappyHexMesh snaps the wall to flat faces
  about one cell long. A chord of length h sags h²/(8r) inside the circle, relatively
  more on the small inner cylinder (r = 10 mm) than the outer (26 mm), so the gap
  conducts less: ΔQ/Q ≈ −(h²/8)(1/r_i² − 1/r_o²)/ln(r_o/r_i), the "facet estimate"
  above. It cancels in the air area (the inner hole and the outer boundary shrink by
  the same area to first order), which is why `V_air` is accurate to 1e-5 and can't
  show it.
- **The rest (positive, decaying slowly).** What is left after the facet estimate
  falls only from +0.032 % to +0.020 % while h falls 3.4 times (offsets 1 to 4),
  much slower than first order. Its source is not identified; the facet estimate
  assumes facets exactly one cell long, so part of it may be the estimate's error.

On the study meshes these two are of similar size and opposite sign, so they cancel
near m2: the fine value is very close to exact (+0.007 %), the observed p (2.93)
mixes the two rates, and Richardson extrapolation follows the faster-decaying facet
term and overshoots.

### Wall refinement tried (prototype, 7 Dec 2026)

Would shorter wall facets leave a single power law? Diagnostic only, outside the
recipe and the recorded study, same five criteria (not changed). cht-steady can't
refine a 2D stl case (snappy splits the one-cell slab; rejected at build time from
0.8.1), so the prototype used the route of the v2412/v2512 `wingMotion` tutorial:
snappyHexMesh on the slab with both surfaces at level 2 (front and back faces as
separate patches), then `extrudeMesh` (`constructFrom patch`, `linearNormal`,
`nLayers 1`, thickness = slab depth) of the front patch, then `createPatch` to merge
front and back into `sides` (`empty`). All three meshes passed checkMesh with one
cell through the slab, and about four times as many wall faces as before (facets
about h/4, so the facet term about 1/16 as large).

| Offset | Air cells | h (mm) | Q vs exact |
|---|---|---|---|
| 0 | 4680 | 0.622 | −0.0952 % |
| 1 | 8384 | 0.465 | −0.0615 % |
| 2 | 15644 | 0.340 | −0.0429 % |
| Extrapolated | | | −0.0238 % |

(h = (area / cells)^(1/2) counts the refined wall cells, so the effective ratio is
1.34 and 1.37 rather than 1.5.) Converged (balance ≤ 5.4e-9); p = 2.19, monotonic,
and extrapolation helps (criteria 1, 2, 3 and 5 would pass), but it converges towards
about −0.02 %, not 0: the exact value is outside the band (|Q_exact − Q1| = 0.043 %
against GCI_fine = 0.024 %), so criterion 4 would fail. Refining at the wall swaps
the facet term for a new negative error from the refinement-level transitions beside
the walls (split hexes, non-orthogonal faces); it doesn't leave a single power law
heading to the exact answer. Not adopted as a recipe feature: it adds an extrude
step, a front/back patch split and a limit on STL solids (cellZones through the
extrude, untested), for a few hundredths of a percent.

**Conclusion for snapped curved walls:** expect errors of a few hundredths of a
percent that don't follow one power law at these cell counts, with or without wall
refinement. A three-mesh GCI there is only a rough guide: its band held on the plain
meshes but missed the exact value by 0.02 % with wall refinement, and extrapolation
helped in one case and not the other. Quote the fine-mesh value, and treat about
0.05 % as the floor of what these meshes can claim on curved snapped walls.

## Status

- [x] Exact solution, STLs, `expected.yaml`, `case.yaml`, `measure.yaml`
- [x] Run locally (OpenFOAM v2412, WSL) on all three meshes: 0.7.0 NOT ACCEPTED
  (criteria 3 and 5, partly a solver stall); 0.8.0 NOT ACCEPTED (criterion 5),
  cause above
- [x] Recorded study `tests/data/annulus_conduction_gci_study`, re-checked by
  `tests/test_studies.py::test_every_recorded_study_still_gives_its_result`
  (which pins this result, the FAIL included)
- [x] Mac confirmation of the 0.7.0 run (v2512, 7 Dec 2026): identical to local
  v2412 in every printed digit
- [x] Mac confirmation of the 0.8.0 run (v2512, 7 Dec 2026): identical to local v2412
  in every printed digit; NOT ACCEPTED (criterion 5), as locally

To run it:

```
foamtools study mesh verification/annulus_conduction_gci/case.yaml --out cases
# each case: cd cases/annulus_conduction_gci_mesh/annulus_conduction_gci_m<k> && ./Allrun
foamtools study results cases/annulus_conduction_gci_mesh --problem verification/annulus_conduction_gci
```
