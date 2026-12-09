# Verification: two-resistor stack

**Tests:** two-resistor components (cht-steady 0.21.0), Flow Simulation's compact model
of a small package (Flow Simulation Technical Reference, "Two-resistor Components",
installed help `TR_HTML/main/t/1x.html`): the region is the junction, a
high-conductivity body generating the power; its top face group reaches its neighbour
through theta_jc, its bottom face group through theta_jb, and every other face is
adiabatic. That the two resistances are spread over the groups' areas as resistance
layers on both sides of those faces, that the component's other faces carry no heat,
and that the junction temperature and the split of the heat come out as the exact
solution. **Recipe:** `cht-steady` (0.21.0). **Answer known from:** an exact solution
(`analytic.py`).

## The problem

A 2D case in stl mode (one 0.1 mm cell deep in z, `empty`), 10 mm across, 3 mm high:

```
y = 3 mm  +--------------------------------------+  310 K (fixed)
          |  lid      k 1e4                      |
y = 2 mm  +-- top ------+------------------------+
          |  chip k 1000|  filler   k 1          |
y = 1 mm  +-- bottom ---+------------------------+
          |  board    k 1e4                      |
y = 0     +--------------------------------------+  300 K (fixed)
          x = 0        4 mm                    10 mm
```

The chip generates 8 mW (20 kW/m² on its 4 mm x 0.1 mm footprint). Its STL holds named
solids `top`, `bottom` and `rest`; `two_resistor` gives theta_jc 400 K/W and theta_jb
1200 K/W, which over the groups' STL area (2.5e-6 m²: the STLs reach past the domain in
x and z, as an STL face on a domain face must) are 1e-3 and 3e-3 m²K/W. Its x- side lies
on the adiabatic domain face; its x+ side touches the filler and must carry nothing.

The plates conduct so well (k 1e4: 1e-7 m²K/W across) that they are isothermal across,
so the chip and filler columns are each 1D: in the chip T(s) = A + B s − g s²/2k with
heat leaving the bottom through R''_jb plus the board and the top through R''_jc plus
the lid. Tj (max) 322.5044 K, mean 322.5034 K; 5.0 mW leave through the top, 3.0 mW
through the bottom; the filler column carries (310 − 300)/1e-3 = 1e4 W/m² down (6 mW),
so its mean is 305 K.

## Tolerances (set in analytic.py before the first run)

- **0.01 K**: the profiles are linear but in the chip (a parabola, which the 1D finite
  volume solves exactly at cell centres; the maximum lies between centres by
  g dx²/8k = 2.5e-5 K), and the plates aren't exactly isothermal across (their own drop
  is ~1e-3 K): ten times that.
- **8e-6 W** (1e-3 of the chip's power) for the split, the side and the faces' heat.

## Control

The same geometry and resistances as plain contact resistances (`interfaces`: chip-lid
1e-3, chip-board 3e-3 m²K/W) with the chip's side bare to the filler, run in WSL: Tj
314.63 K, **7.87 K low (787 x the tolerance)**, and 4.2 mW (526 x) through the side. The
adiabatic side is what makes the model.

## Run

```
foamtools build verification/two_resistor_stack/case.yaml
foamtools push cases\two_resistor_stack
foamtools run cases\two_resistor_stack --watch
foamtools pull cases\two_resistor_stack
foamtools verify verification/two_resistor_stack --case cases/two_resistor_stack
```

3000 cells, 6000 iterations: about 7 s.

## Result

**10 Dec 2026, cht-steady 0.21.0, local v2412 (WSL): VERIFIED.**

| quantity | expected | measured | error | tolerance |
|---|---|---|---|---|
| Tj_max | 322.504406 K | 322.504316 K | −9.0e-5 K | 0.01 K |
| Tj_mean | 322.503416 K | 322.503341 K | −7.5e-5 K | 0.01 K |
| T_mean_filler | 305 K | 305.000045 K | +4.5e-5 K | 0.01 K |
| Q_top | 4.99970e-3 W | 4.99972e-3 W | +1.7e-8 W | 8e-6 W |
| Q_bottom | 3.00030e-3 W | 3.00028e-3 W | −1.7e-8 W | 8e-6 W |
| Q_side | 0 | 0 | 0 | 8e-6 W |
| Q_in_top | 9.9910e-4 W | 9.9915e-4 W | +4.9e-8 W | 8e-6 W |
| Q_out_bottom | 8.99910e-3 W | 8.99915e-3 W | +4.9e-8 W | 8e-6 W |

Energy balance 1.1e-10 (limit 1e-3). Fixture from that run in
`tests/data/two_resistor_stack_run`. Mac (v2512): not yet.
