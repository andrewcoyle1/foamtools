# Verification: composite wall with a solid that has no STL

**Tests:** a solid region given by `point_inside_m` instead of an STL: the space the
other regions' STLs and the domain enclose around that point, seeded in
snappyHexMesh's `locationsInMesh` as a fluid is, then split like any solid; coupled
walls between it and two STL solids; its meshed volume.
**Recipe:** `cht-steady` (0.10.0).
**Answer known from:** an exact 1D solution (`analytic.py`).

Why: an enclosure's sealed internal air has no CAD body of its own; it is what the
tray, lid and gasket enclose. Modelling it as a conducting solid needs a region with
no STL.

## The problem

```
x = 0 ......... 10 mm ... 12 mm ................ 30 mm
| heater (STL)   | gap (no STL) | spreader (STL)    |
adiabatic                                         323.15 K
```

| Region | Length | k (W/(m·K)) | Notes |
|---|---|---|---|
| heater | 10 mm | 150 | STL box, q''' = 5e6 W/m³ (0.0125 W) |
| gap | 2 mm | 5 | no STL: `point_inside_m` (11.25, 0.25, 0.25) mm |
| spreader | 18 mm | 167 | STL box |

1D (one 0.5 mm cell across in y and z, `empty` sides), perfect contact. The STL
boxes run 2 mm past the domain everywhere except at the gap, so the gap is bounded by
the two boxes' faces (on cell faces) and the domain's sides. The gap's k is low so
that most of the temperature drop (20 K of 27 K) is across the region under test.

## Tolerances (fixed before running)

Temperatures **0.01 K**, heat flow **1 %**, as composite_wall_stl. Face values are
exact on this mesh; the heater's cell-centred mean is off by about 1.4 mK (midpoint
rule).

## Results

**0.10.0 (built as 0.9.0 plus the change), local v2412 (WSL), 7 Dec 2026: VERIFIED.**
Every face temperature within 2e-6 K of exact, the heater mean +1.39 mK (the
midpoint-rule error predicted), heat flows exact (−1e-10 W), balance 8e-9. Meshed
volumes exact: heater 2.5e-9 m³ (20 cells), gap 5.0e-10 m³ (4 cells), spreader
4.5e-9 m³ (36 cells).

Mac (v2512): not run yet. A trimmed copy of the local run is in
`tests/data/composite_wall_fill_run`.
