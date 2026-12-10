# Verification: forced channel

**Tests:** the `velocity_inlet` condition (Flow Simulation's Inlet Velocity) on a fluid:
`surfaceNormalFixedValue` U, `fixedValue` T, `fixedFluxPressure` p_rgh; air leaving
through an `open` face (Flow Simulation's Environment Pressure) with no gravity; the
inlet's mean pressure output `p_<inlet>`; the heat carried through both faces.
**Recipe:** `cht-steady` (0.23.0). **Answer known from:** plane Poiseuille flow, exact
in the fully developed limit, plus an entrance correction (`analytic.py`).
`forced_channel_mass` is the same problem with a mass-flow inlet.

## The problem

```
   walls 310 K, h = 5 mm apart, L = 1 m long
   ---------------------------------------------------------
   inlet  ->  air 300 K, U = 0.05 m/s        ->  outlet (open, p = 0)
   ---------------------------------------------------------
```

| Parameter | Value |
|---|---|
| Channel | h = 5 mm, L = 1 m (200 h), 2D (1 mm deep, `empty` sides) |
| Plates | both 310 K, no-slip |
| Inlet | 0.05 m/s uniform, 300 K |
| Outlet | `open`, ambient 300 K, 1e5 Pa; gravity 0 |
| Air | M 28.96, μ 1.8e-5 Pa·s, Pr 0.71, cp 1007 J/(kg·K), `incompressiblePerfectGas` |
| Re_Dh, Pe_Dh | 32, 23 (Dh = 2h) |

The air is fully developed, in velocity and temperature, within about 6 mm of the inlet
(Chen 1973: L_hy/Dh = 0.315/(0.0175 Re + 1) + 0.011 Re; thermal ≈ 0.008 Pe Dh), so over
99 % of the length it is plane Poiseuille flow of air at 310 K. Then

    m  = ρ(300 K) U h D                                  = 2.90257e-7 kg/s
    Q  = m cp (T_w − T_in)  (the air leaves at T_w)       = 2.92289e-3 W
    Δp = 12 μ m L / (ρ_w h³ D) + K ρ_in U² / 2            = 0.449039 Pa

with K = 0.64 + 38/Re_Dh = 1.82 for parallel plates (Chen 1973, as quoted by Shah &
London 1978): the extra drop of the developing profile and its momentum. Measured: m as
the outlet's `m_outlet`, Δp as the inlet's mean gauge pressure `p_inlet` (the outlet
holds 0), Q as −(H_inlet + H_outlet).

## Tolerances (fixed before the first run)

- **m: 0.1 %** (2.9e-10 kg/s). Set by the inlet alone: ρ at the face from its fixed T,
  times U and the face area; only convergence of continuity is left.
- **Q: 0.1 %** (2.92e-6 W). The air leaves at T_w to many digits (200 h of channel,
  developed in 2 mm); kinetic energy and pressure work in the energy equation are
  2.5e-3 and 0.4 J/kg against cp ΔT = 1e4 J/kg.
- **Δp: 1 %** (4.49e-3 Pa). The K term is 0.59 % of Δp and low-Re K values differ
  between authors: allow 50 % of it (0.3 %). Mesh across: 40 cells give the discrete
  Poiseuille flow 2/N² = 0.125 % high at a given drop (worked out for the half-cell wall
  gradient), so Δp 0.125 % low. Mesh along: 1.25 mm cells, the entrance over ~5 cells:
  in the K allowance. The thermal entrance (2 mm of cooler, slower air): −0.01 %.
  Together ≲ 0.5 %, so 1 %.

## Control

If the air weren't heated (the plates at 300 K), Δp would be 12 μ m L/(ρ_in h³ D) + K
term = 0.4346 Pa: 3.2 % (3.2 x the tolerance) lower. The pressure drop sees the
density the air flows at, so the test catches a temperature field that doesn't reach
the momentum equation.

## Run

```
foamtools build verification/forced_channel/case.yaml
foamtools push cases\forced_channel
foamtools run cases\forced_channel --watch
foamtools pull cases\forced_channel
foamtools verify verification/forced_channel --case cases/forced_channel
```

32 000 cells.

## Result

**10 Dec 2026, cht-steady 0.23.0, local v2412 (WSL, serial): VERIFIED.** Converged by
about iteration 1400 (the inlet pressure within 1e-5 of its end value); stopped by hand at
8678 (`stopAt writeNow`, as the settle watcher does: the watcher, started by hand, had
quit at once, see CLAUDE.md), 14 min. The first try wrote `refValue uniform uniform -0.05`
(foamlib adds `uniform` itself) and stopped at once reading it.

| quantity | expected | measured | error | tolerance |
|---|---|---|---|---|
| m_dot | 2.902573e-7 kg/s | 2.902570e-7 kg/s | −2.6e-13 kg/s | 2.9e-10 kg/s |
| dp | 0.449039 Pa | 0.447530 Pa | −1.51e-3 Pa (−0.34 %) | 4.49e-3 Pa |
| Q_carried | 2.922891e-3 W | 2.922888e-3 W | −2.8e-9 W | 2.92e-6 W |

Energy balance mismatch 5.1e-6 (limit 5e-3). The drop is 0.34 % low: the mesh across
(−0.125 %, predicted) and the rest within the entrance term's allowance (K from Chen's
correlation for a uniform inlet; the face here is uniform but the first cells develop
over ~4 cells). forced_channel_mass, at another Re, is low by the same 0.33 %. Fixture:
`tests/data/forced_channel_run`.

Mac (v2512): not yet run; the commands above.

## Keywords

From the v2412 tutorials (`~/of/tutorials` in WSL):

- `surfaceNormalFixedValue` with `refValue` (negative: into the domain):
  `incompressible/adjointOptimisationFoam/topologyOptimisation/monoFluidAero/laminar/3DBox/losses/0.orig/U`
  (`refValue uniform -10`) and `incompressible/simpleFoam/simpleCar/0.orig/U`.
- `flowRateInletVelocity` with `massFlowRate constant`:
  `compressible/rhoPorousSimpleFoam/angledDuct/common/0.orig/U` and
  `compressible/rhoSimpleFoam/gasMixing/injectorPipe/0.orig/U`.
- Inlet `T fixedValue` and `p_rgh fixedFluxPressure`: `heatTransfer/buoyantSimpleFoam/comfortHotRoom/0.orig`
  (its inlet: U fixedValue, T fixedValue 290, p_rgh fixedFluxPressure).
- `surfaceFieldValue` `areaAverage` of `p`: as the recipe's T outputs.

Not checked against v2512 (no Mac tonight).
