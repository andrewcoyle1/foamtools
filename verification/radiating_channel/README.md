# Verification: radiating channel

**Tests:** radiation through `open` boundaries (0.12.0): open faces black at their
face temperature, the `Q_rad_<open>` outputs (sign and size), 2D fvDOM in a long
channel, and the energy balance with heat leaving by convection and radiation.
**Recipe:** `cht-steady` (0.12.0). **Answer known from:** buoyant_channel's exact
fully developed solution plus an exact radiation result (`analytic.py`).

## The problem

buoyant_channel (5 mm x 5 m, walls 310 K, ambient 300 K, open at both ends; see its
README) with `physics.radiation: fvDOM` and black walls (`emissivity: 1.0`).

- The air is transparent and the walls are held at 310 K, so radiation changes
  neither the flow nor the heat it carries: m and Q_carried are buoyant_channel's.
- The inlet face is ambient air entering at 300 K, black. Every ray that reaches it
  comes from a wall (black, 310 K) or through the outlet, which is black at the
  leaving air's temperature, 310 K to many digits. So the net radiation out through
  the inlet is exactly sigma (T_w^4 - T_a^4) b D = 3.2185e-4 W (13 % of the heat the
  air carries), whatever the view factors or the number of rays; through the outlet,
  zero. Both are checked as ratios to that value.

## Tolerances (fixed before the first run)

- m and Q_carried: 1 %, as buoyant_channel (its estimate holds unchanged).
- Radiation ratios: 0.01. The exact result needs only that every intensity arriving
  at the inlet is the 310 K blackbody one: fvDOM's upwind transport of a uniform
  intensity is exact, the ray weights integrate the flux exactly (radiating_gap), and
  the outlet air is at T_w to within ~1e-6 K. What could miss: the fvDOM iteration
  (tolerance 1e-3, solved every 10 iterations) and air near the outlet below T_w
  (none expected). 1 % would catch a sign error, a missing area or an open face that
  isn't black.

What this does **not** test: open faces seeing surfaces at other temperatures than
their own (a face's emission at its own temperature is assumed, not checked against
an independent environment), grey walls (radiating_gap), 3D.

## Results

**VERIFIED, 7 Dec 2026, cht-steady 0.12.0, Mac v2512 (serial), first run:**

| Quantity | Expected | Measured | Error | Tolerance |
|---|---|---|---|---|
| m_dot | 2.38896271e-7 kg/s | 2.3960039e-7 kg/s | +0.29 % | 1 % |
| Q_carried | 0.00240568545 W | 0.00241276246 W | +0.29 % | 1 % |
| rad_inlet_ratio | 1 | 1.00000602 | +6.0e-6 | 0.01 |
| rad_outlet_ratio | 0 | 4.84e-6 | +4.8e-6 | 0.01 |

m and Q_carried equal buoyant_channel's to every printed digit, as they should with
transparent air. The settle watcher stopped the run at iteration 2681 (80 s); fvDOM used
12 rays (2D: 4 nPhi).

**Energy balance 3.8e-3 (limit 5e-3)**, after a fix found by this run. The first
`verify` failed the balance at 9.1 %: `wallHeatFlux` subtracts qr on every patch it
reports, open faces included, so `Q_cond_inlet` already held the radiation
(−0.661 mW, against −0.339 mW in buoyant_channel; the difference, −0.322 mW, is
`Q_rad_inlet`), and adding `Q_rad_inlet` into `Q_inlet` counted it twice. `Q_rad_<b>`
is now reported but not added. This changed post-processing only (no generated file), so the run stands. The remaining 0.38 % is the work against
gravity the balance leaves out, as in buoyant_channel (0.41 %). The fixture
`tests/data/radiating_channel_run` reproduces every printed digit.
