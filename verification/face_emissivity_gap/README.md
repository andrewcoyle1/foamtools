# Verification: face emissivity gap

**Tests:** face groups (cht-steady 0.16.0): emissivities set per group of faces of an
STL body (a named solid in its ASCII STL), not per body. That a group's faces get a
patch of their own after meshing (topoSet's faceZone, `splitMeshRegions
-useFaceZones`) carrying the group's emissivity; that the body's other faces keep the
body's emissivity; that a group's share of a solid–solid interface keeps the contact
resistance; that a group with no mesh faces does no harm; and that interface outputs
(`T_<a>_to_<b>`, `Q_<a>_to_<b>`) cover the groups' patches under their usual names.
**Recipe:** `cht-steady` (0.16.0). **Answer known from:** an exact solution
(`analytic.py`).

## The problem

`radiating_gap` (1D: wall A, a still transparent air gap with grey diffuse radiation
across it, wall B) built from STL bodies in stl mode, 0.25 mm square (one background
cell, `empty` sides), with wall A cut in two at 2.5 mm and a contact resistance
R'' = 1e-3 m² K/W between the halves:

```
x = 0      2.5 mm         5 mm                 15 mm          20 mm
| wall_a_out | R'' | wall_a  eps 0.8 | air | eps 0.6  wall_b |
400 K (fixed)                                             300 K (fixed)
```

Every emissivity that matters comes from a face group or is checked against one:

| body | its own emissivity | face groups (named solids in its STL) |
|---|---|---|
| wall_a_out | 0.9 (touches no air) | none |
| wall_a | 0.3: only its `sides`, outside the domain | `gap_face` 0.8 (its gap face), `back` 0.05 (its face on wall_a_out: solid to solid, no radiation) |
| wall_b | 0.6: its gap face, in the group `rest` (no settings) | `outer` 0.05 (its x+ face, beyond the domain: no mesh faces) |

So every face of wall_a's two interfaces lies on group patches (`wall_a_gap_face_*`,
`wall_a_back_*`): its plain `wall_a_to_gap` and `wall_a_to_wall_a_out` have no faces,
and the contact resistance and A's 0.8 come only through the groups. Wall B's gap face
must keep B's 0.6, not take the group's 0.05.

The answer is `radiating_gap`'s with wall A's resistance t_a/k_a + R'' (an equivalent
k_a), with the two contact faces at T_hot − q t_a/(2 k_a) and that minus q R'': A's gap
face 395.597 K, B's 303.669 K, Q = 4.586e-5 W (q 733.8 W/m²), radiation 2.956e-5 W. A
test checks that with R'' = 0 and radiating_gap's area it equals radiating_gap's
solution to 1e-12.

**Controls** (`python analytic.py --control`): A's gap face at A's own 0.3 (the group
lost) puts it 1.39 K off and the heat 232 times the tolerance; B's gap face at the
group's 0.05 (the group applied to the whole body) 2.48 K and 413 times; no contact
resistance (lost on the group patches) the contact faces 0.72 K apart from the answer.

## Tolerances: radiating_gap's, 0.05 K and 6.25e-8 W

Set before running: radiating_gap's (its README gives the reasons: linear profiles in
every layer, exact parallel-plate radiation up to fvDOM's ray tolerance), with the heat
tolerance scaled by the cross-section (1e-4 W on 1e-4 m² there, 6.25e-8 W on 6.25e-8
m² here). Q_radiation is measured as there: the heat into the air at A's face minus
what the air conducts, k_air A / L = 1.77288732394e-7 W/K (a test checks it).

## Run

```
foamtools build verification/face_emissivity_gap/case.yaml
foamtools push cases\face_emissivity_gap
foamtools run cases\face_emissivity_gap --watch
foamtools pull cases\face_emissivity_gap
foamtools verify verification/face_emissivity_gap --case cases/face_emissivity_gap
```

80 background cells, 4000 iterations: about 5 s.

## Result

**WSL (v2412), 9 Dec 2026, 0.16.0: VERIFIED.**

| quantity | exact | measured | error | tolerance |
|---|---|---|---|---|
| T_contact_out | 398.165599 K | 398.165593 K | −6.2e-6 K | 0.05 K |
| T_contact_in | 397.431839 K | 397.431830 K | −8.9e-6 K | 0.05 K |
| T_interface_A | 395.597438 K | 395.597422 K | −1.6e-5 K | 0.05 K |
| T_interface_B | 303.668802 K | 303.668815 K | +1.3e-5 K | 0.05 K |
| T_mean_air | 349.633120 K | 349.633118 K | −1.8e-6 K | 0.05 K |
| Q_in | 4.58600203e-5 W | 4.58601841e-5 W | +1.6e-10 W | 6.25e-8 W |
| Q_out | 4.58600203e-5 W | 4.58601824e-5 W | +1.6e-10 W | 6.25e-8 W |
| Q_radiation | 2.95621089e-5 W | 2.95622777e-5 W | +1.7e-10 W | 6.25e-8 W |
| Q_into_air | 4.58600203e-5 W | 4.58601839e-5 W | +1.6e-10 W | 6.25e-8 W |

Energy balance 3.7e-8; drift 0. After splitting, wall_a has `wall_a_gap_face_wall_a_to_gap`
and `wall_a_back_wall_a_to_wall_a_out` (1 face each) and no plain interface faces; the
air has `wall_a_gap_face_gap_to_wall_a` and `gap_to_wall_b`; `wall_b_outer` made an
empty zone. The solvers doing 0 iterations at the end start at residuals of 6e-11 to
1e-10, at or below their 1e-10 target (converged, not frozen). The same case with the
face groups removed, run: A's gap face 396.9915 K, the analytic control's 396.9915 K
(1.39 K off). Fixture: `tests/data/face_emissivity_gap_run`.

Found on the way: wall B's STL first ended exactly at the domain's x+ face, and
snappyHexMesh gave that boundary face to the STL's own (adiabatic) patch: the 300 K
boundary vanished and every temperature read 400 K (recipe README, Known issues). Its
box now runs 2 mm past the domain, as composite_wall_stl's do.

Mac (v2512): not yet run.
