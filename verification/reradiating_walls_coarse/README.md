# Verification: reradiating walls, coarse mesh

**Tests:** that adiabatic walls of a radiating fluid stay stable, and still pass no net
heat, when the cells beside them are coarse: reradiating_walls 10x larger, in 10 x 10
cells, with more emissive adiabatic walls. **Recipe:** `cht-steady` (0.13.2).
**Answer known from:** adiabaticity and symmetry (`analytic.py`), exact on any mesh.

## The problem

```
            top: adiabatic, eps 0.9
        +---------------------+
  400 K |                     | 300 K
eps 0.8 |  still air, 200 mm  | eps 0.8
        +---------------------+
            bottom: adiabatic, eps 0.9
```

| Parameter | Value |
|---|---|
| Cavity | 200 mm x 200 mm, 2D (1 mm deep, `empty` sides), 10 x 10 cells (20 mm) |
| Air | library air (k = 0.02837 W/(m K)), gravity off: it can't move |
| Walls | hot 400 K and cold 300 K, emissivity 0.8; top and bottom adiabatic, 0.9 |
| Radiation | fvDOM, transparent air, 12 rays (2D: 4 nPhi), solved every 10 iterations |

Known exactly, as in reradiating_walls: **Q_top = Q_bottom = 0** (an adiabatic wall
passes no net heat) and **T_top = T_bottom** (symmetry about mid-height, mesh and rays
symmetric too). For scale: conduction alone 2.84 mW, black-plate radiation alone
0.198 W; expect about 0.1 W through the hot wall, nearly all radiation.

**What it catches.** An adiabatic radiating wall conducts its net radiation qr into the
air (0.13.0). qr is lagged: fvDOM solves every 10 iterations, and in between the wall
holds a fixed flux. Here the radiative conductance of a wall, 4 eps sigma T^3 ~ 8
W/(m2 K), is far above what still air can carry (the half cell: k/d ~ 2.8 W/(m2 K);
across the cavity ~ 0.14), so a fixed flux overheats or overcools the air beside the
wall, the wall's emission at the next ray solve overshoots the other way, and the swing
grows. With 0.13.1 (no damping) both this cavity and a 100 mm version crash at
iteration 11 (negative T); an enclosure's adiabatic floor (12 mm cells) swung x -2.2
per ray solve and crashed at iteration 51. reradiating_walls (0.5 mm cells) is stable
either way.

## Tolerances (fixed before the first run): 1e-4 W and 0.01 K

- **Q_top, Q_bottom: 1e-4 W, 0.1 % of the heat through the hot wall** (about 0.1 W),
  the same relative size as reradiating_walls' 1e-5 W on 0.013 W. Once converged the
  wall's damped qr equals fvDOM's, and the boundary condition sets conduction = qr on
  each face, so the residue is the iteration's.
- **T_top − T_bottom: 0.01 K.** Symmetric problem, mesh and rays.
- Energy balance: 1e-3, as reradiating_walls.

## Results

**VERIFIED 7 Dec 2026** (cht-steady 0.13.2, local v2412, WSL): settled at iteration
7799 (5 s).

| Quantity | Measured | Tolerance |
|---|---|---|
| Q_top | −1.3e-17 W | 1e-4 W |
| Q_bottom | −1.1e-16 W | 1e-4 W |
| T_top − T_bottom | 0 K | 0.01 K |
| Energy balance | 1.2e-15 (in = out = 0.104294 W) | 1e-3 |

**Without damping** (0.13.1, the same cavity built as a scratch copy before this problem
existed): negative T at iteration 11. The air beside the adiabatic walls reached 766 K
in the first 10 iterations under the first ray solve's fixed qr. A 100 mm version
crashed at iteration 11 too.

**Choosing qrRelaxation** (scratch copies of this cavity and the 100 mm version, 30000
iterations or until settled):

| qrRelaxation | 100 mm | 200 mm (this problem) |
|---|---|---|
| 1 | negative T, iteration 11 | negative T, iteration 11 |
| 0.02 | stable; Q ~2e-5 W, still moving | crashed |
| 0.01 | stable; Q ~5e-5 W, still moving | stable; Q swings ~5e-4 W |
| 0.005 | exact, settled at 7805 | Q swings ~1.5e-4 W, period ~8000 iterations |
| 0.002 | exact, settled at 7630 | exact, settled at 7730 |

Mac (v2512): not yet run.
