# Verification: conjugate cavity

**Tests:** heat carried by moving air across a solid-air coupled wall: conduction
through a thick wall, the coupled interface with buoyant flow along it (non-uniform
interface temperature), and the balance across a solid and a fluid region.
**Recipe:** `cht-steady` (0.2.0).
**Answer known from:** a published numerical benchmark, not an exact solution.

## The problem

```
x = 0       0.2 H                    1.2 H
| wall k_w   |    air, H x H           | T_c (cold)
T_h          interface                    gravity -y
(top and bottom of wall and air adiabatic)
```

Kaminski & Prakash (1986), "Conjugate natural convection in a square enclosure:
effect of conduction in one of the vertical walls", *Int. J. Heat Mass Transfer* 29,
1979-1988. Their values are taken from the comparison table of *Mechanics &
Industry* 16, 409 (2015), Table 1, whose own code agrees with them to 0.2 %.

| Parameter | Value |
|---|---|
| Ra (overall ΔT, height H) | 7 × 10⁴ (their Gr = 10⁵, Pr = 0.7) |
| Kr = k_wall / k_air | 1 |
| Wall thickness | 0.2 H |
| H | 50 mm; mesh one cubic cell deep, `empty` front and back |
| Air | ideal gas at 1 bar, mu 1.8e-5 Pa·s, Pr 0.7, cp 1007 J/(kg·K): k_air = 0.025894 W/(m·K) |
| ΔT = T_h − T_c | 5.880 K about 300 K (computed in `analytic.py` to give Ra = 7e4) |
| Reference | **Nu = 2.08** on the hot and the cold side |

Nu = q H / (k_air ΔT) with the overall ΔT, outer wall face to cold wall, so
Nu = Q / (k_air ΔT D) with D the mesh depth; `measure.yaml` holds the factor. Kr = 1
was chosen because the wall then takes about 40 % of the temperature drop: the answer
depends strongly on the heat crossing the interface correctly while the air moves
along it.

### Reading the geometry

The secondary source doesn't say outright whether "square" means the air cavity or
the whole box including the wall. The low-Ra values settle it: with an infinitely
conducting wall at Ra = 700 the reference gives Nu = 1.06, and if the air were only
0.8 H wide, conduction alone would give 1.25. With Kr = 1, conduction alone gives
1/(1 + 0.2) = 0.83 against the tabulated 0.87. So the air cavity is H × H and the wall
sits outside it. A test keeps this reasoning checked against the table.

## Differences from the reference's model

- Boussinesq there; here ideal gas at a fixed reference pressure. ΔT/T is 2 %, so the
  non-Boussinesq effect is a few tenths of a percent at most.
- Their wall has unspecified heat capacity; it doesn't matter in steady state.

## Mesh

Air 80 × 80, wall 16 × 80 (same cell size). 8000 iterations, writing every 500 so the
approach to steady state is visible.

## Tolerances

Nu **± 0.062** (3 % of 2.08), set before running. The reference is given to three
figures (± 0.005, 0.25 %) from a 1986 solution on a coarse grid; a second code agrees
to 0.2 %; our own discretisation was 0.23 % off on the plain cavity. 3 % allows for
those together. It still catches the failures that matter: a wall treated as
perfectly conducting gives 4.08, a wall resistance counted twice gives about 1.6, and
a 10 % error in the conductivity used on either side of the interface shifts Nu by
several percent. Energy balance within 0.5 %.

## Status

- [x] Reference values, `expected.yaml`, `case.yaml`, `measure.yaml`
- [x] Run on the Mac: **VERIFIED**

### Result: cht-steady 0.2.0, OpenFOAM v2512, 5 Dec 2026

`foamtools verify verification/conjugate_cavity --case cases/conjugate_cavity`:
Nu 2.0873 (hot side) and 2.0877 (cold side), +0.35 % against Kaminski & Prakash
(2.08) and +0.16 % against the 2015 code (2.084). Energy-balance mismatch 1.5e-4.
Run time 27 s; the pressure solver needed at most 9 iterations per step.

Mean interface temperature 300.485 K, so the wall took 2.455 K of the 5.880 K
overall difference (42 %), as intended.

Nu (hot side) against iteration: 1.24 (500), 1.94 (1000), 2.02 (2000), 2.064 (3000),
2.080 (4000), 2.0851 (5000), 2.0867 (6000), 2.0872 (7000), 2.0874 (8000). It approached
from below and was still moving by about 1e-4 per 1000 iterations at the end, far
inside the tolerance. Slower to settle than the plain cavity (3500 iterations): the
wall's conduction adds a slow mode.

A trimmed copy of this run is in `tests/data/conjugate_cavity_run`, re-checked by
pytest.
