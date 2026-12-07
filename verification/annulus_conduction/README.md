# Verification: annulus conduction (stl mode)

**Tests:** the stl-mode path: snappyHexMesh on curved STL surfaces, STL surfaces as
boundaries (`geometry.surfaces`), a 2D slab (domain one background cell deep, `empty`
front and back), heat flow through snapped patches, and domain patches that vanish
because they lie outside the fluid.
**Recipe:** `cht-steady` (0.3.0, first version with stl mode).
**Answer known from:** an exact solution (`analytic.py`).

## The problem

Still air between two long concentric cylinders, the inner one hot and the outer one
cold, with gravity off so the air only conducts. Per unit length
Q' = 2π k (T_h − T_c) / ln(r_o/r_i), exactly.

| Parameter | Value |
|---|---|
| r_i, r_o | 10 mm, 26 mm (ratio 2.6, Kuehn & Goldstein 1976, the buoyant benchmark next) |
| T_h, T_c | 310 K, 300 K |
| Air | library air, k = mu cp / Pr = 0.02837 W/(m·K) |
| Slab depth | 0.5 mm = background cell size; domain 60 mm × 60 mm |
| STLs | 180-sided polygons written by `analytic.py` (chord sag shifts Q by < 0.02 %) |
| Exact | Q = 0.932642 mW through the slab; mean air temperature 303.4967 K |

The domain's side faces lie entirely outside the outer cylinder, so snappyHexMesh
keeps no faces on them and removes the patch. Their outputs are optional: Q = 0, no
temperature. That is part of what this case tests.

## Mesh

Background 120 × 120 × 1, no refinement (level 0 on both surfaces), so the slab stays
one cell deep and the front and back faces stay planar; feature snapping is off for
2D cases for the same reason. 7228 cells, 116 faces on the inner cylinder and 292 on
the outer, maximum non-orthogonality 17.8°. 4000 iterations.

## Tolerances

Heat flow **1 %**, mean temperature **0.05 K**, set before running. The polygon
approximation costs under 0.02 %; the rest allows for discretisation on snapped,
non-orthogonal cells next to the curved walls, which this is the first case to have.

## Status

- [x] Exact solution, STLs, `expected.yaml`, `case.yaml`, `measure.yaml`
- [x] Run on the Mac: **VERIFIED**

### Result: cht-steady 0.3.0, OpenFOAM v2512, 6 Dec 2026

`foamtools verify verification/annulus_conduction --case cases/annulus_conduction`:
heat flow −0.038 % (hot cylinder) and −0.027 % (cold cylinder) from exact, mean air
temperature −0.002 K, energy-balance mismatch 1.1e-4, settled. 11 s. The same case on
Claude's local v2412 gave identical numbers.

### Result: cht-steady 0.4.0, OpenFOAM v2512, 6 Dec 2026

0.4.0 turned off patch smoothing in 2D, which changes this mesh slightly. Re-run:
heat in −0.0014 %, heat out +0.0095 %, mean air temperature −0.0015 K, energy-balance mismatch 1.1e-4, settled (0.3.0 had heat −0.038 %). Identical on Claude's local v2412.

A trimmed copy of the 0.4.0 run is in `tests/data/annulus_conduction_run`.

### The first attempt: uncorrected schemes

With the blocks-mode fluid schemes (`Gauss linear uncorrected`, from the
multiRegionHeaterRadiation tutorial) the heat flow was **+0.76 %**: uncorrected
gradients ignore the non-orthogonality of the snapped cells beside the walls. The
v2512 snappy tutorial (chtMultiRegionFoam/snappyMultiRegionHeater) uses `corrected`;
with it the error fell to −0.04 %. stl mode now uses `corrected`; blocks mode, whose
cells are orthogonal, is unchanged.

This attempt also found that `expected.yaml` rounded values to six decimal places,
which for 0.93 mW is a 0.04 % error before the run starts. Values are now written to
ten significant figures.
