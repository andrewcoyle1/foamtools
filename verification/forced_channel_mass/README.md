# Verification: forced channel, mass-flow inlet

**Tests:** the `mass_flow_inlet` condition (Flow Simulation's Inlet Mass Flow):
`flowRateInletVelocity` with `massFlowRate`, beside an `open` outlet. **Recipe:**
`cht-steady` (0.23.0). **Answer known from:** `forced_channel`'s exact solution
(`analytic.py` imports it), with a different flow and warmer plates.

## The problem

forced_channel (5 mm × 1 m 2D channel, 40 × 800 cells, open outlet, no gravity) with:

| Parameter | Value |
|---|---|
| Inlet | 2.0e-7 kg/s through the 1 mm deep slab (U 0.0345 m/s at 300 K) |
| Plates | 320 K |
| Re_Dh, Pe_Dh | 22, 16 |

    m  = 2.0e-7 kg/s (as given)
    Q  = m cp (T_w − T_in)                               = 4.028e-3 W
    Δp = 12 μ m L / (ρ_w h³ D) + K ρ_in U² / 2            = 0.319131 Pa   (K = 2.35)

## Tolerances (fixed before the first run)

As forced_channel: m and Q 0.1 % (2e-10 kg/s, 4.03e-6 W), Δp 1 % (3.19e-3 Pa; the K
term is 0.51 % of Δp here). flowRateInletVelocity spreads the mass flow over the face
with the face density, so m is exact up to continuity's convergence.

## Run

```
foamtools build verification/forced_channel_mass/case.yaml
foamtools push cases\forced_channel_mass
foamtools run cases\forced_channel_mass --watch
foamtools pull cases\forced_channel_mass
foamtools verify verification/forced_channel_mass --case cases/forced_channel_mass
```

## Result

**10 Dec 2026, cht-steady 0.23.0, local v2412 (WSL, serial): VERIFIED.** Ran the full
20000 iterations (the settle watcher, started by hand, quit at once: see CLAUDE.md);
converged by about 1500 (the inlet pressure within 1e-5 of its end value), 19 min.

| quantity | expected | measured | error | tolerance |
|---|---|---|---|---|
| m_dot | 2e-7 kg/s | 2e-7 kg/s | 0 | 2e-10 kg/s |
| dp | 0.319131 Pa | 0.318080 Pa | −1.05e-3 Pa (−0.33 %) | 3.19e-3 Pa |
| Q_carried | 4.028e-3 W | 4.02800e-3 W | −1.3e-10 W | 4.03e-6 W |

Energy balance mismatch 4.9e-6 (limit 5e-3). The drop is 0.33 % low, as forced_channel's
(the mesh across, −0.125 %, and the entrance term). Final residuals ~1e-9 (U, h, p_rgh
below their solver tolerances: 0 iterations, with continuity at 5e-10 and the balance
closed, so converged rather than frozen). Fixture: `tests/data/forced_channel_mass_run`.

Mac (v2512): not yet run; the commands above.

## Keywords

See forced_channel. Not checked against v2512 (no Mac tonight).
