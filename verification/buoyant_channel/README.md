# Verification: buoyant channel

**Tests:** `open` boundaries on a fluid: `prghTotalPressure` on `p_rgh` with the
ambient hydrostatic pressure set face by face (`setExprBoundaryFields`),
`pressureInletOutletVelocity`, `inletOutlet` temperature; flow driven only by
buoyancy through two open faces; the heat carried out through open faces
(`H_<patch>`) and the energy balance that includes it. **Recipe:** `cht-steady` (0.9.0).
**Answer known from:** an exact solution in the fully developed limit (`analytic.py`).

## The problem

```
        outlet (open)          y = 5 m
      |               |
 T_w  |  air, rising  |  T_w   walls 310 K, b = 5 mm apart
      |               |
        inlet (open)           y = 0, still ambient air below at 300 K
```

| Parameter | Value |
|---|---|
| Channel | b = 5 mm wide, L = 5 m tall, 2D (1 mm deep, `empty` sides) |
| Walls | both 310 K, no-slip |
| Ambient | 300 K, 1e5 Pa, gravity −y |
| Air | M 28.96, μ 1.8e-5 Pa·s, Pr 0.71, cp 1007 J/(kg·K), `incompressiblePerfectGas` |
| Ra_b, El, Pe_b | 113, 0.113, 9.4 (`expected.yaml`) |

Warm air in the channel is lighter than the ambient air beside it; the difference in
weight of the two columns drives the flow, friction in the channel resists it. The
channel is long (El = Ra_b·b/L = 0.11) so the air reaches the wall temperature a few
widths above the inlet, and over the rest of the channel the flow is plane Poiseuille
flow of air at T_w. Then (derivation in `analytic.py`)

    m = ρ_w (ρ_a − ρ_w) g b³ D / (12 μ) = 2.389e-7 kg/s,   Q = m cp (T_w − T_a) = 2.406e-3 W

exactly, without the Boussinesq approximation (ρ = pM/(RT) at the reference
pressure, as the solver's `incompressiblePerfectGas`). This is the El → 0 limit of
Bodoia & Osterle (1962), Nu → El/24.

Why this tests `open` well: the only thing driving the flow is the hydrostatic
pressure difference the open faces impose, ρ_a g L between bottom and top. A
boundary pressure computed with the density of the air crossing the face instead of
the ambient one goes wrong here: at the inlet it draws warm air out (see Results), and
at the top, unless gh is zero there, it cancels the drive.

## Tolerance (fixed before the first run): 1 % on both quantities

Estimated departures from the exact limit, all of which lower m:

- Inlet acceleration and entrance-region friction: about (1 + K)/2 · ρu² against the
  driving pressure (ρ_a − ρ_w) g L. With K ≈ 0.6 that ratio is El/(180 Pr) ≈ 0.09 %.
- Air below the wall temperature near the inlet (lighter column is shorter): heating
  takes O(b) to O(0.05 Pe_b b), about 1–2 widths here, so ≈ 2b/L = 0.2 %.
- Mesh: 20 cells across a parabolic profile, second order: ≲ 0.5 % on the flow rate.

Together ≲ 0.8 %, so 1 % (2.39e-9 kg/s, 2.41e-5 W). Q_carried is m times the
temperature rise; the air leaves at T_w to many digits, so it carries the same
uncertainty.

What this does **not** test: air entering or leaving through faces parallel to
gravity (an enclosure case's domain sides), plumes leaving at a temperature above ambient
through a side face, radiation.

## Mesh

Blocks mode, 20 × 2000 × 1 cells (0.25 mm across, 2.5 mm along: aspect 10; the
flow is parallel over all but the first few widths).

## Results

**0.9.0, local v2412 (WSL, serial), 7 Dec 2026: VERIFIED.** Stopped itself once
settled at iteration 1990 of 20000 (92 s).

| Quantity | Expected | Measured | Error | Tolerance |
|---|---|---|---|---|
| m_dot (kg/s) | 2.38896e-7 | 2.39589e-7 | +0.29 % | 1 % |
| Q_carried (W) | 2.40569e-3 | 2.41265e-3 | +0.29 % | 1 % |
| energy balance | | 4.08e-3 | | 5e-3 |

Both a little high, though the estimated departures all point low: something else,
probably the mesh, errs high by more (not checked by a mesh study). Q_carried / (m cp ΔT) = 1.0000: the air leaves at the
wall temperature (T_outlet 309.99995 K).

The balance: heat in 2.8707e-3 W (walls 2.764e-3, plus 1.07e-4 net at the inlet:
ambient air carried in, 4.46e-4, less 3.39e-4 conducted back out through the inlet
face), out 2.8590e-3 W. The 1.17e-5 W difference is ṁ g L = 2.396e-7 × 9.81 × 5, the
work the rising air does against gravity, a term of the solver's energy equation that
the balance doesn't count (recipe README, Open boundaries). It doesn't shrink with
more iterations.

At the end only p_rgh's linear solver did 0 iterations (initial residual ~9e-9 under
its 1e-8 tolerance, the mass flows in and out equal to 8 digits); U and h still
iterated each step.

**First attempt, uniform p0** (`totalPressure`, p0 0, with an `hRef` file putting
gh = 0 at the top of the channel): m +0.16 %, but Q_carried 6.78e-3 W, 2.8x too
high. Air warmed by conduction at the
inlet's edges left through the inlet (inletOutlet gives it zero gradient, so it
stays warm), and with a uniform p0 the boundary pressure there was ρ_local g·x, up to
(ρ_a − ρ_w) g L = 1.8 Pa below the ambient: it was drawn out, and cold air in at the
middle made up for it. Hence the per-face p0.

**Mac (v2512), 7 Dec 2026: VERIFIED.** Settled at iteration 2223 (the Mac's watcher
checks less often); m 2.39597e-7 kg/s (+0.29 %), Q_carried 2.41273e-3 W (+0.29 %),
balance 4.09e-3. Agrees with the local run to about 4 significant figures (stopped
233 iterations later).
