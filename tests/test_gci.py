"""results/gci.py: Celik et al. (2008) grid-convergence estimate on synthetic data."""

from __future__ import annotations

import math

import pytest

from foamtools.results.gci import cell_size, grid_convergence, observed_order


def power_law(phi0: float, c: float, p0: float, hs: list[float]) -> list[tuple[float, float]]:
    """Exact phi(h) = phi0 + C h^p0 on the given meshes."""
    return [(h, phi0 + c * h**p0) for h in hs]


@pytest.mark.parametrize("p0", [1.0, 1.7, 2.0, 2.6])
@pytest.mark.parametrize(
    "hs",
    [
        [1.0, 1.5, 2.25],  # equal ratios, 1.5
        [1.0, 2.0, 4.0],  # equal ratios, 2
        [1.0, 1.5, 3.0],  # unequal: r21 1.5, r32 2
        [0.4, 0.8, 1.2],  # unequal: r21 2, r32 1.5
    ],
)
@pytest.mark.parametrize(("phi0", "c"), [(10.0, 0.3), (2.2448, -0.05), (-3.0, 1.0)])
def test_exact_power_law_recovers_order_and_limit(p0, hs, phi0, c):
    g = grid_convergence(power_law(phi0, c, p0, hs))
    assert g.p == pytest.approx(p0, abs=1e-9)
    assert g.phi_ext == pytest.approx(phi0, abs=1e-9 * max(1.0, abs(phi0)))
    assert g.s == 1.0
    assert not [f for f in g.flags if "oscillatory" in f or "order" in f]
    # the fine value's error is what e_ext reports
    assert g.e_ext == pytest.approx(abs((phi0 - g.phi[0]) / phi0), rel=1e-6)


def test_meshes_may_come_in_any_order():
    data = power_law(1.0, 0.1, 2.0, [1.0, 1.5, 2.25])
    a = grid_convergence(data)
    b = grid_convergence(list(reversed(data)))
    assert a == b
    assert a.h == (1.0, 1.5, 2.25)


def test_gci_formula():
    g = grid_convergence(power_law(5.0, 0.2, 2.0, [1.0, 2.0, 4.0]))
    # e_a = |(phi1 - phi2)/phi1| = 0.6/5.2, GCI = 1.25 e_a / (2^2 - 1)
    assert g.e_a == pytest.approx(0.6 / 5.2)
    assert g.gci_fine == pytest.approx(1.25 * (0.6 / 5.2) / 3.0)
    assert g.contains(5.0)
    assert g.band == pytest.approx((5.2 - g.gci_fine * 5.2, 5.2 + g.gci_fine * 5.2))


def test_oscillatory_convergence_is_flagged():
    g = grid_convergence([(1.0, 1.00), (1.5, 1.10), (2.25, 0.95)])
    assert g.s == -1.0
    assert any("oscillatory" in f for f in g.flags)


@pytest.mark.parametrize(
    "phis",
    [(1.0, 1.0, 1.2), (1.0, 1.0 + 1e-13, 1.2), (1.2, 1.0, 1.0)],
)
def test_round_off_differences_give_no_order(phis):
    g = grid_convergence([(1.0, phis[0]), (1.5, phis[1]), (2.25, phis[2])])
    assert math.isnan(g.p) and math.isnan(g.gci_fine) and math.isnan(g.phi_ext)
    assert any("round-off" in f for f in g.flags)


def test_iteration_noise_comparable_to_mesh_differences_is_flagged():
    data = power_law(1.0, 0.001, 2.0, [1.0, 1.5, 2.25])  # e21 = 0.00125
    assert not grid_convergence(data, noise=1e-5).flags
    g = grid_convergence(data, noise=2e-4)
    assert any("iteration noise" in f for f in g.flags)


def test_small_ratio_and_odd_order_are_flagged():
    g = grid_convergence(power_law(1.0, 0.1, 2.0, [1.0, 1.2, 1.44]))
    assert any("ratio below 1.3" in f for f in g.flags)
    g = grid_convergence(power_law(1.0, 0.1, 4.5, [1.0, 1.5, 2.25]))
    assert any("outside 0.5..3" in f for f in g.flags)
    g = grid_convergence(power_law(1.0, 0.1, 4.5, [1.0, 1.5, 2.25]), formal_order=4)
    assert not g.flags


def test_three_distinct_meshes_are_required():
    with pytest.raises(ValueError, match="three"):
        grid_convergence([(1.0, 1.0), (2.0, 1.1)])
    with pytest.raises(ValueError, match="different cell sizes"):
        grid_convergence([(1.0, 1.0), (1.0, 1.1), (2.0, 1.2)])


def test_cell_size():
    assert cell_size(1000, 1.0, 3) == pytest.approx(0.1)
    assert cell_size(100, 1.0, 2) == pytest.approx(0.1)
    assert cell_size(10, 1.0, 1) == pytest.approx(0.1)


def test_fixed_point_matches_a_direct_root():
    # unequal ratios, an exact power law: q(p) matters; the iteration lands on p0
    p, s, converged = observed_order(1.5, 2.0, 1.5**1.3 - 1, 1.5**1.3 * (2.0**1.3 - 1))
    assert converged and s == 1.0 and p == pytest.approx(1.3, abs=1e-12)


# Celik et al. (2008) Table 1, read from the ASME-hosted copy of the paper on
# 7 Dec 2026. 2D grids (backward-facing step), so h = (A / N)^(1/2); the area cancels
# in the ratios. Printed results are rounded; compared at the printed precision.
# One exception: the second column prints e_ext21 = 0.9 %, but Eq. 6 with the
# column's own phi1 = 10.7880 and phi_ext21 = 10.8801 gives 0.85 % (0.8 % rounded),
# so that entry is checked against Eq. 6 applied to the printed values.
TABLE_1 = [
    # N1, N2, N3, phi1, phi2, phi3, p, phi_ext21, e_a21, e_ext21, GCI_fine21, s
    (18000, 8000, 4500, 6.063, 5.972, 5.863, 1.53, 6.1685, 0.015, 0.017, 0.022, 1),
    (18000, 4500, 980, 10.7880, 10.7250, 10.6050, 0.75, 10.8801, 0.006,
     abs((10.8801 - 10.7880) / 10.8801), 0.011, 1),
    (18000, 4500, 980, 6.0042, 5.9624, 6.0909, 1.51, 6.0269, 0.007, 0.004, 0.005, -1),
]  # fmt: skip


@pytest.mark.parametrize("row", TABLE_1)
def test_celik_table_1(row):
    n1, n2, n3, f1, f2, f3, p, ext, e_a, e_ext, gci, s = row
    g = grid_convergence([(cell_size(n, 1.0, 2), f) for n, f in ((n1, f1), (n2, f2), (n3, f3))])
    assert g.s == s
    assert g.p == pytest.approx(p, abs=0.005)
    assert g.phi_ext == pytest.approx(ext, abs=0.00005)
    assert g.e_a == pytest.approx(e_a, abs=0.0005)
    assert g.e_ext == pytest.approx(e_ext, abs=0.0005)
    assert g.gci_fine == pytest.approx(gci, abs=0.0005)
