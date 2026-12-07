# Verification: conjugate cavity in stl mode

**Tests:** an STL solid touching domain faces (conditions on domain faces apply to
every region; heat flow summed over regions), buoyant flow in stl mode, and a
snapped solid-fluid interface, on a problem with a published answer.
**Recipe:** `cht-steady` (0.3.0).
**Answer known from:** Kaminski & Prakash (1986), as `verification/conjugate_cavity`,
and a cross-check against that blocks-mode result.

## The problem

Exactly `conjugate_cavity` (see its README: Ra = 7e4, Kr = 1, wall 0.2 H, reference
Nu = 2.08 ± 0.062), with the same parameters, read from that problem's analytic.py.
The difference is how the case is built: the wall is an STL box, and the mesh comes
from snappyHexMesh on a 0.625 mm background grid (H/80, the blocks case's cell size).

The box runs 2 mm past the domain on every side except its inner face, so inside the
domain the STL is just the interface plane. Domain faces: `hot` (x−) touches only the
wall, `cold` (x+) only the air, `ends` (y±) both.

## Status

- [x] `expected.yaml` and `measure.yaml` from conjugate_cavity; `case.yaml`; wall STL
- [x] Run on the Mac: **VERIFIED**

### Result: cht-steady 0.3.0, OpenFOAM v2512, 6 Dec 2026

`foamtools verify verification/conjugate_cavity_stl --case cases/conjugate_cavity_stl`:
Nu 2.08734705 (hot) and 2.08766841 (cold), +0.35 % against Kaminski & Prakash, and
**identical to every printed digit to the blocks-mode result** (2.087347). snappyHexMesh
reproduced the block mesh exactly: 1280 wall cells and 6400 air cells, zero
non-orthogonality, because the interface plane falls on background grid lines. The
`hot` patch has faces only in the wall and `cold` only in the air; `ends` has 32 in
the wall and 160 in the air. Energy balance 1.5e-4. 32 s. Identical on local v2412.

### Result: cht-steady 0.4.0, OpenFOAM v2512, 6 Dec 2026

0.4.0 turned off patch smoothing in 2D, which changes this mesh slightly. Re-run:
Nu 2.08734705 (hot) and 2.08766841 (cold), the same as 0.3.0, energy-balance mismatch 1.5e-4, settled. Identical on Claude's local v2412.

A trimmed copy of the 0.4.0 run is in `tests/data/conjugate_cavity_stl_run`.

What this does not test: snapping to an interface that cuts through background cells
at an angle or a sharp corner inside the domain. `heated_rod` covers a curved one.
