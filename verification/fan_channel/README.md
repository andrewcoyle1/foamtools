# Verification: fan channel

**Tests:** the `fan_inlet` condition (Flow Simulation's External Inlet Fan, a fan curve of
volume flow against pressure rise): `fanPressure` on p_rgh, `direction in`, the curve as an
inline `table`; `pressureInletOutletVelocity` U and `inletOutlet` T (ambient air drawn in).
The flow is set by where the fan curve meets the channel's resistance. **Recipe:**
`cht-steady` (0.24.0). **Answer known from:** forced_channel's exact drop, solved against
the fan curve (`analytic.py`).

## The problem

forced_channel (5 mm × 1 m 2D channel, 40 × 800 cells, plates at 310 K, open outlet,
no gravity), its inlet a fan drawing still ambient air (300 K) in:

| Q (m³/s, through the 1 mm slab) | 0 | 2e-7 | 5e-7 |
|---|---|---|---|
| rise (Pa) | 0.9 | 0.6 | 0 |

`fanPressure` (v2412 source, `fanPressureFvPatchScalarField.C`) sets the face's total
pressure to p0 + rise(Q), Q = Σφ/ρ over the face; `totalPressure` then gives the static
p_rgh = p0 + rise − ½ρ|U|² on inflow faces. With p0 0 and no gravity the static pressure
at the inlet is rise(Q) − ½ρU², which the channel spends: 12 μ L ρ_in Q/(ρ_w h³ D) +
K ½ρ_in U². Solved (bisection; K = 0.64 + 38/Re_Dh, Chen 1973):

    Q = 2.6299e-7 m³/s (on the curve's second segment), U 0.0526 m/s, Re_Dh 34
    m = 3.05337e-7 kg/s,  dp (static, inlet) = 0.472418 Pa,  Q_carried = 3.07474e-3 W

## Tolerances (fixed before the first run): 1 % on m, dp and Q_carried

The fan curve falls 2e6 Pa per m³/s, 0.53 Pa per Q; the channel's need rises about
0.47 Pa per Q. An error δ in the channel's drop moves Q by δ/(0.53 + 0.47 Pa), half its
share of the drop. forced_channel's budget for the drop is ≲ 0.5 % (K's spread, the
mesh); here the inlet profile is free (a total-pressure face, not a uniform velocity), so
the face's ½ρ|U|² and the entrance drop differ from the uniform-inflow K by up to about
half the K term again (0.3 %). Together ≲ 0.8 % on the drop, ≲ 0.4 % on Q and m. The
static drop at the inlet moves with Q along the fan curve (rise − ½ρU²): ≲ 0.6 %.
Q_carried is m cp ΔT. 1 % on each.

## Run

```
foamtools build verification/fan_channel/case.yaml
foamtools push cases\fan_channel
foamtools run cases\fan_channel --watch
foamtools pull cases\fan_channel
foamtools verify verification/fan_channel --case cases/fan_channel
```

## Result

**10 Dec 2026, cht-steady 0.24.0, local v2412 (WSL, serial): VERIFIED.** Stopped by the
settle watcher at iteration 3229 (all 9 watched outputs settled), 3.5 min.

| quantity | expected | measured | error | tolerance |
|---|---|---|---|---|
| m_dot | 3.053367e-7 kg/s | 3.059397e-7 kg/s | +6.0e-10 kg/s (+0.20 %) | 3.05e-9 kg/s |
| dp | 0.472418 Pa | 0.471185 Pa | −1.23e-3 Pa (−0.26 %) | 4.72e-3 Pa |
| Q_carried | 3.074741e-3 W | 3.080813e-3 W | +6.1e-6 W (+0.20 %) | 3.07e-5 W |

Energy balance mismatch 8.2e-5 (limit 5e-3). The signs are forced_channel's: its drop
there is 0.34 % low at a fixed flow; here a channel that needs 0.3 % less lets the fan push
about half that more (+0.20 %), and the static pressure at the inlet, read lower down the
fan curve, is 0.26 % low. Fixture: `tests/data/fan_channel_run`.

Mac (v2512): not yet run; the commands above.

## Keywords

From the v2412 tutorials (`~/of/tutorials` in WSL):

- `fanPressure`, `direction in`, `fanCurve { type table; ... }`, `p0`:
  `incompressible/pimpleFoam/RAS/TJunctionFan/0.orig/p` (its inlet). The curve inline
  (`values`) as `combustion/rhoReactingFoam/groundAbsorption/0.orig/T` (`type table;
  values ((0 0) ...)`). Behaviour read from v2412's `fanPressureFvPatchScalarField.C`
  (volume flow Σφ/ρ for a mass flux, p0 − dir·rise with dir −1 for `in`) and
  `totalPressureFvPatchScalarField.C` (p0 − ½ρ neg(φ)|U|² for a pressure in Pa).
- `pressureInletOutletVelocity` on the fan's U: the same tutorial's `0.orig/U`.

Not checked against v2512 (no Mac tonight).
