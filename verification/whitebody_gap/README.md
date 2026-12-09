# Verification: white-body gap

**Tests:** a solid face at emissivity 0 (a white body: Flow Simulation's "Whitebody
wall", offered by the SOLIDWORKS add-in as a pre-defined radiative surface) beside a
radiating fluid: that 0 reaches the case as 0 (written in `boundaryRadiationProperties`,
not dropped for a default and not rejected), and that fvDOM's grey diffuse wall at
emissivity 0 reflects everything it receives, so the net radiation across the gap is
zero. **Recipe:** `cht-steady` (0.15.0).
**Answer known from:** an exact solution (`analytic.py`).

## The problem

`radiating_gap` with wall B's gap face white:

```
x = 0        5 mm                    15 mm        20 mm
| wall A k 1  | eps 0.8  air  eps 0  |  wall B k 1  |
400 K (fixed)                                      300 K (fixed)
```

Between two infinite grey plates the net radiative flux is
σ(T1⁴ − T2⁴) ε_a ε_b / (ε_a + ε_b − ε_a ε_b), which is 0 when ε_b = 0: B reflects all A
emits back to A, which absorbs it. The heat crosses the gap by conduction alone, so the
answer is three conductors in series (k_air = μ c_p / Pr):

q = (T_hot − T_cold) / (t_a/k_a + L/k_air + t_b/k_b): T1 = 398.621 K, T2 = 301.379 K,
Q = 0.02758 W, radiation 0. A test checks this equals `radiating_gap`'s solution as
ε_b → 0 (1e-12), and that the case differs from `radiating_gap`'s only in B's emissivity.

**Controls** (`python analytic.py --control`): B as a black body (ε 1, what a dropped
0 would become if the default were black) puts the gap faces 3.47 K off and Q 0.069 W
high; `radiating_gap`'s 0.6 puts them 2.32 K and 0.046 W off: 46–69 times the
tolerances.

## Tolerances: radiating_gap's, 0.05 K and 1e-4 W

Set before running, unchanged from `radiating_gap` (its README gives the reasons): the
profiles are linear in every layer and the radiative part is exact for parallel plates
up to fvDOM's ray tolerance. Q_radiation is measured as in `radiating_gap` (heat into
the air at A's face minus what the air conducts), with an absolute tolerance since its
exact value is 0.

What this does **not** test: an adiabatic fluid wall (`wall` `emissivity: 0`), a white
body in 3D (view factors), open faces.

## Results

**VERIFIED, 8 Dec 2026, cht-steady 0.15.0, local v2412 (WSL), first run:**

| Quantity | Expected | Measured | Error | Tolerance |
|---|---|---|---|---|
| T_interface_A | 398.620812 K | 398.620812 K | −4e-7 K | 0.05 K |
| T_interface_B | 301.379188 K | 301.379187 K | −6e-7 K | 0.05 K |
| T_mean_air | 350 K | 349.999999 K | −1.0e-6 K | 0.05 K |
| Q_in | 0.0275837511 W | 0.0275837523 W | +1.2e-9 W | 1e-4 W |
| Q_out | 0.0275837511 W | 0.0275837499 W | −1.2e-9 W | 1e-4 W |
| Q_into_air | 0.0275837511 W | 0.0275837522 W | +1.1e-9 W | 1e-4 W |
| Q_radiation | 0 W | 1.1e-9 W | +1.1e-9 W | 1e-4 W |

Energy balance 8.7e-8; drift 0 over the last 500 iterations (4000 iterations, 3 s). qr
at both gap faces at the end: −2.3e-13 and 0 W/m². The ray towards A (`ILambda_1_0`)
solves in 0 iterations from an initial residual of exactly 0 (converged, not frozen: a
frozen solver shows a non-zero initial residual); the other stalls at a normalised
residual of 0.17 with 5 iterations, as `radiating_gap`'s rays do, and the answer is
exact all the same. Fixture: `tests/data/whitebody_gap_run`. **Mac (v2512), 9 Dec 2026, 0.15.0: VERIFIED, identical to the WSL run in every printed digit.**
