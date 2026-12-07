# Verification: heated rod (stl mode, STL solid)

**Tests:** STL solid regions: a closed STL becomes a solid region (interior point
found automatically, cellZone from snappyHexMesh `locationsInMesh`, split by
splitMeshRegions), a volumetric heat source in a snapped solid, and the curved
solid-air coupled interface, together with an STL surface boundary and a 2D slab.
**Recipe:** `cht-steady` (0.3.0).
**Answer known from:** an exact solution (`analytic.py`).

## The problem

A long solid rod (radius 10 mm, k 0.1 W/(m·K)) generating 2 W/m, inside still air,
inside a cold cylinder (radius 26 mm, 300 K). Gravity off, so the air only conducts.

| Exact | Value |
|---|---|
| Rod centre | 312.3138 K |
| Rod-air interface | 310.7222 K (air takes 10.72 K) |
| Rod mean | 311.5180 K (rod rise 1.59 K centre to surface) |
| Air mean | 303.7492 K |
| Heat out through the cold cylinder | 1.000 mW (2 W/m × 0.5 mm) |

The rod conducts poorly on purpose, so its own temperature rise is large enough to
check; a metal rod would be isothermal and test nothing.

## Mesh

As `annulus_conduction`: background 120 × 120 × 1, level 0, 2D. snappyHexMesh makes
cellZones `rod` and `air`; splitMeshRegions gives 1264 rod cells and 7228 air cells,
joined by `rod_to_air` / `air_to_rod`. 8000 iterations.

## Tolerances

Temperatures **0.05 K**, heat flow **1 %**, set before running. The polygon and the
snapped interface cost a few mK; the cell nearest the axis sits about 0.35 mm off it,
which lowers the measured maximum by about 2 mK.

## Status

- [x] Exact solution, STLs, `expected.yaml`, `case.yaml`, `measure.yaml`
- [x] Run on the Mac: **VERIFIED**

### Result: cht-steady 0.3.0, OpenFOAM v2512, 6 Dec 2026

`foamtools verify verification/heated_rod --case cases/heated_rod`: every temperature
within 0.0041 K of exact (centre +0.0013 K, interface +0.0023 K), heat flow −0.010 %,
energy-balance mismatch 1.0e-4, settled. 24 s. Identical on Claude's local v2412,
where it passed first time.

### Result: cht-steady 0.4.0, OpenFOAM v2512, 6 Dec 2026

0.4.0 turned off patch smoothing in 2D, which changes this mesh slightly. Re-run:
every temperature within 0.0045 K of exact (centre +0.0018 K, interface +0.0005 K, was +0.0023 K), heat flow −0.011 %, energy-balance mismatch 1.1e-4, settled. Identical on Claude's local v2412.

A trimmed copy of the 0.4.0 run is in `tests/data/heated_rod_run`.
