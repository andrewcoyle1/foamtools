"""Checks every verification problem must pass before it's run on the Mac.

For each verification/<problem>/: expected.yaml is what analytic.py generates;
measure.yaml measures exactly the expected quantities, using only outputs the
recipe declares; case.yaml validates and builds. Problem-specific checks that the
case matches the analytic parameters follow.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from foamtools.config.load import load_config, read_yaml
from foamtools.recipes import get_recipe
from foamtools.results.compare import evaluate

ROOT = Path(__file__).resolve().parents[1]
PROBLEMS = sorted(p.parent for p in (ROOT / "verification").glob("*/analytic.py"))
GIT = {"commit": "0" * 40, "dirty": False}


def load_analytic(problem: Path):
    name = f"analytic_{problem.name}"
    spec = importlib.util.spec_from_file_location(name, problem / "analytic.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(name, None)
    return module


def test_problems_found():
    assert {p.name for p in PROBLEMS} >= {
        "composite_wall",
        "convective_slab",
        "radiating_slab",
        "heated_cavity",
        "air_gap",
        "conjugate_cavity",
        "annulus_conduction",
        "heated_rod",
        "conjugate_cavity_stl",
        "heated_cube",
        "buoyant_annulus",
        "composite_wall_stl",
        "sealed_cavity",
        "orthotropic_wall_stl",
        "orthotropic_radiating_gap",
        "whitebody_gap",
        "face_emissivity_gap",
    }


@pytest.mark.parametrize("problem", PROBLEMS, ids=lambda p: p.name)
def test_expected_yaml_is_generated(problem):
    m = load_analytic(problem)
    on_disk = (problem / "expected.yaml").read_text(encoding="utf-8")
    assert on_disk == m.expected_yaml(), "rerun analytic.py --write"
    if hasattr(m, "measure_yaml"):  # measure.yaml generated too
        assert (problem / "measure.yaml").read_text(encoding="utf-8") == m.measure_yaml()


@pytest.mark.parametrize("problem", PROBLEMS, ids=lambda p: p.name)
def test_measure_covers_expected_with_declared_outputs(problem):
    expected = read_yaml(problem / "expected.yaml")["quantities"]
    measure = read_yaml(problem / "measure.yaml")
    assert set(measure) == set(expected)
    raw, _ = load_config(problem / "case.yaml")
    recipe = get_recipe(raw["recipe"])
    outputs = recipe.outputs(recipe.validate(raw))
    dummy = {o.name: 1.0 for o in outputs}
    for expr in measure.values():
        evaluate(expr, dummy)  # raises on any name the recipe doesn't output


@pytest.mark.parametrize("problem", PROBLEMS, ids=lambda p: p.name)
def test_case_builds(problem, tmp_path):
    raw, base = load_config(problem / "case.yaml")
    recipe = get_recipe(raw["recipe"])
    case = recipe.generate(raw, tmp_path / problem.name, git=GIT, base_dir=base)
    assert (case / "Allrun").exists()


@pytest.mark.parametrize("name", ["convective_slab", "radiating_slab"])
def test_slab_case_matches_analytic(name):
    problem = ROOT / "verification" / name
    p = load_analytic(problem).Params()
    raw, _ = load_config(problem / "case.yaml")
    cfg = get_recipe("cht-steady").validate(raw)
    (lo, hi) = cfg.regions["slab"].box_m
    assert hi[0] - lo[0] == pytest.approx(p.L)
    assert (hi[1] - lo[1]) * (hi[2] - lo[2]) == pytest.approx(p.area)
    assert cfg.materials["slab_al"].k_W_per_mK == p.k
    assert cfg.boundaries["heated"].condition.q_W_per_m2 == p.q_in
    cooled = cfg.boundaries["cooled"].condition
    assert cooled.h_W_per_m2K == p.h
    assert cooled.T_ambient_K == p.T_inf
    assert cooled.emissivity == getattr(p, "emissivity", None)


def test_radiating_slab_root_is_exact():
    m = load_analytic(ROOT / "verification" / "radiating_slab")
    p = m.Params()
    T = m.cooled_face_temperature(p)
    balance = p.h * (T - p.T_inf) + p.emissivity * m.SIGMA * (T**4 - p.T_inf**4)
    assert balance == pytest.approx(p.q_in, rel=1e-12)
    assert 0.1 < m.radiative_fraction(p) < 0.3  # radiation matters, so it's tested


def test_heated_cavity_case_matches_parameters():
    problem = ROOT / "verification" / "heated_cavity"
    m = load_analytic(problem)
    p = m.Params()
    raw, _ = load_config(problem / "case.yaml")
    cfg = get_recipe("cht-steady").validate(raw)
    (lo, hi) = cfg.regions["cavity"].box_m
    assert (hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) == pytest.approx((p.L, p.L, p.depth))
    assert cfg.regions["cavity"].cells == (p.cells, p.cells, 1)
    air = cfg.materials["air_benchmark"]
    assert (air.mu_Pa_s, air.Pr, air.cp_J_per_kgK, air.molar_mass_kg_per_kmol) == (
        p.mu,
        p.Pr,
        p.cp,
        p.M,
    )
    hot = cfg.boundaries["hot"].condition.T_K
    cold = cfg.boundaries["cold"].condition.T_K
    assert hot - cold == pytest.approx(m.delta_T(p), rel=1e-12)
    assert (hot + cold) / 2 == pytest.approx(p.T_mean)
    assert cfg.physics.gravity_m_per_s2 == (0, -p.g, 0)
    assert cfg.physics.ambient.p_Pa == p.p


def test_heated_cavity_rayleigh_number():
    m = load_analytic(ROOT / "verification" / "heated_cavity")
    p = m.Params()
    nu = p.mu / p.rho
    alpha = nu / p.Pr
    ra = p.g * (1 / p.T_mean) * m.delta_T(p) * p.L**3 / (nu * alpha)
    assert ra == pytest.approx(1e4, rel=1e-12)


def test_air_gap_case_matches_parameters():
    problem = ROOT / "verification" / "air_gap"
    p = load_analytic(problem).Params()
    raw, _ = load_config(problem / "case.yaml")
    cfg = get_recipe("cht-steady").validate(raw)

    def width(region):
        lo, hi = cfg.regions[region].box_m
        return hi[0] - lo[0], (hi[1] - lo[1]) * (hi[2] - lo[2])

    assert width("wall_a") == pytest.approx((p.t_a, p.area))
    assert width("gap") == pytest.approx((p.L, p.area))
    assert width("wall_b") == pytest.approx((p.t_b, p.area))
    assert cfg.materials["wall_a_mat"].k_W_per_mK == p.k_a
    assert cfg.materials["wall_b_mat"].k_W_per_mK == p.k_b
    air = cfg.materials[cfg.regions["gap"].material]
    assert (air.mu_Pa_s, air.cp_J_per_kgK, air.Pr) == (p.mu, p.cp, p.Pr)
    assert cfg.boundaries["hot"].condition.T_K == p.T_hot
    cooled = cfg.boundaries["cooled"].condition
    assert (cooled.h_W_per_m2K, cooled.T_ambient_K) == (p.h, p.T_inf)
    assert cfg.physics.gravity_m_per_s2 == (0, 0, 0)  # no flow: pure conduction


def test_conjugate_cavity_case_matches_parameters():
    problem = ROOT / "verification" / "conjugate_cavity"
    m = load_analytic(problem)
    p = m.Params()
    raw, _ = load_config(problem / "case.yaml")
    cfg = get_recipe("cht-steady").validate(raw)
    (wlo, whi), (clo, chi) = cfg.regions["wall"].box_m, cfg.regions["cavity"].box_m
    assert whi[0] - wlo[0] == pytest.approx(p.D * p.H)
    assert (chi[0] - clo[0], chi[1] - clo[1]) == pytest.approx((p.H, p.H))  # air is square
    assert whi[2] - wlo[2] == pytest.approx(p.depth) and chi[2] - clo[2] == pytest.approx(p.depth)
    assert cfg.regions["cavity"].cells == (p.cells, p.cells, 1)
    assert cfg.regions["wall"].cells == (p.wall_cells, p.cells, 1)
    air = cfg.materials["air_kp"]
    assert (air.mu_Pa_s, air.Pr, air.cp_J_per_kgK, air.molar_mass_kg_per_kmol) == (
        p.mu,
        p.Pr,
        p.cp,
        p.M,
    )
    k_wall = cfg.materials["wall_kp"].k_W_per_mK
    assert k_wall / (air.mu_Pa_s * air.cp_J_per_kgK / air.Pr) == pytest.approx(p.Kr, rel=1e-12)
    hot = cfg.boundaries["hot"].condition.T_K
    cold = cfg.boundaries["cold"].condition.T_K
    assert hot - cold == pytest.approx(m.delta_T(p), rel=1e-12)
    assert (hot + cold) / 2 == pytest.approx(p.T_mean)
    assert cfg.physics.gravity_m_per_s2 == (0, -p.g, 0)


def test_conjugate_cavity_geometry_reading():
    # The reference's low-Ra values only make sense for a square AIR cavity with the
    # wall outside it: pure conduction already bounds Nu from below.
    m = load_analytic(ROOT / "verification" / "conjugate_cavity")
    D = m.Params().D
    assert m.NU_REFERENCE[(7e2, 1.0)] > 1 / (1 + D / 1.0)  # series conduction, air H wide
    assert m.NU_REFERENCE[(7e2, 1.0)] < 1 / (0.8 + D / 1.0)  # would need air 0.8 H wide


def test_annulus_case_matches_parameters():
    from foamtools.geometry.stl import bounds, read_stl

    problem = ROOT / "verification" / "annulus_conduction"
    m = load_analytic(problem)
    p = m.Params()
    raw, _ = load_config(problem / "case.yaml")
    cfg = get_recipe("cht-steady").validate(raw)
    d = cfg.geometry.domain
    assert d.max_m[2] - d.min_m[2] == pytest.approx(p.depth)
    assert cfg.mesh.background_cell_size_m == p.depth
    for name, r in (("inner", p.r_i), ("outer", p.r_o)):
        lo, hi = bounds(read_stl(problem / cfg.geometry.surfaces[name].stl))
        assert (hi[0] - lo[0]) / 2 == pytest.approx(r, rel=1e-9)
        assert lo[2] < d.min_m[2] and hi[2] > d.max_m[2]  # runs past the slab
    assert cfg.boundaries["hot"].condition.T_K == p.T_h
    assert cfg.boundaries["cold"].condition.T_K == p.T_c
    air = cfg.materials["air"]
    assert (air.mu_Pa_s, air.cp_J_per_kgK, air.Pr) == (p.mu, p.cp, p.Pr)
    assert cfg.physics.gravity_m_per_s2 == (0, 0, 0)
    x, y, _ = cfg.regions["air"].point_inside_m
    r = (x * x + y * y) ** 0.5
    assert p.r_i < r < p.r_o  # the kept mesh is the annulus


def test_stl_geometry_is_generated():
    problem = ROOT / "verification" / "annulus_conduction"
    m = load_analytic(problem)
    import tempfile
    from pathlib import Path as P

    from foamtools.geometry.stl import write_stl

    with tempfile.TemporaryDirectory() as t:
        write_stl(P(t) / "inner.stl", "inner", m.cylinder(m.Params().r_i, -0.01, 0.01))
        assert (P(t) / "inner.stl").read_bytes() == (problem / "geometry/inner.stl").read_bytes()


def test_heated_rod_case_matches_parameters():
    from foamtools.geometry.stl import bounds, read_stl

    problem = ROOT / "verification" / "heated_rod"
    m = load_analytic(problem)
    p = m.Params()
    raw, _ = load_config(problem / "case.yaml")
    cfg = get_recipe("cht-steady").validate(raw)
    d = cfg.geometry.domain
    assert d.max_m[2] - d.min_m[2] == pytest.approx(p.depth) == cfg.mesh.background_cell_size_m
    lo, hi = bounds(read_stl(problem / cfg.regions["rod"].stl))
    assert (hi[0] - lo[0]) / 2 == pytest.approx(p.R, rel=1e-9)
    lo, hi = bounds(read_stl(problem / cfg.geometry.surfaces["outer"].stl))
    assert (hi[0] - lo[0]) / 2 == pytest.approx(p.r_o, rel=1e-9)
    assert cfg.materials["rod_mat"].k_W_per_mK == p.k_rod
    assert cfg.regions["rod"].power_W == pytest.approx(p.power)
    assert cfg.boundaries["cold"].condition.T_K == p.T_c
    air = cfg.materials["air"]
    assert (air.mu_Pa_s, air.cp_J_per_kgK, air.Pr) == (p.mu, p.cp, p.Pr)
    assert cfg.physics.gravity_m_per_s2 == (0, 0, 0)


def test_conjugate_cavity_stl_matches_blocks_version():
    blocks = get_recipe("cht-steady").validate(
        load_config(ROOT / "verification/conjugate_cavity/case.yaml")[0]
    )
    stl = get_recipe("cht-steady").validate(
        load_config(ROOT / "verification/conjugate_cavity_stl/case.yaml")[0]
    )
    assert stl.materials["air_kp"] == blocks.materials["air_kp"]
    assert stl.materials["wall_kp"] == blocks.materials["wall_kp"]
    for b in ("hot", "cold"):
        assert stl.boundaries[b].condition == blocks.boundaries[b].condition
    assert stl.physics == blocks.physics
    (_, _, _), (x1, y1, z1) = blocks.regions["cavity"].box_m
    assert tuple(stl.geometry.domain.max_m) == pytest.approx((x1, y1, z1))
    assert stl.mesh.background_cell_size_m == pytest.approx(z1)  # same cells: H/80
    p = ROOT / "verification"
    assert (p / "conjugate_cavity_stl/measure.yaml").read_text() == (
        p / "conjugate_cavity/measure.yaml"
    ).read_text()


def test_sealed_cavity_matches_conjugate_cavity_stl():
    from foamtools.geometry.stl import bounds, read_stl

    recipe = get_recipe("cht-steady")
    stl = recipe.validate(load_config(ROOT / "verification/conjugate_cavity_stl/case.yaml")[0])
    problem = ROOT / "verification" / "sealed_cavity"
    sealed = recipe.validate(load_config(problem / "case.yaml")[0])
    m = load_analytic(problem)
    for name in ("air_kp", "wall_kp"):
        assert sealed.materials[name] == stl.materials[name]
    assert sealed.materials["insulation"].k_W_per_mK == m.CAP_K
    for b in ("hot", "cold"):
        assert sealed.boundaries[b].condition == stl.boundaries[b].condition
    assert sealed.physics == stl.physics
    assert sealed.mesh == stl.mesh and sealed.run == stl.run
    cavity = sealed.regions["cavity"]
    assert cavity.sealed and cavity.point_inside_m == stl.regions["cavity"].point_inside_m
    assert not sealed.regions["outside"].sealed
    lo, hi = stl.geometry.domain.min_m, stl.geometry.domain.max_m
    assert sealed.geometry.domain.min_m == lo
    assert tuple(sealed.geometry.domain.max_m) == (hi[0], m.TOP, hi[2])
    # the wall ends where the cap starts, at the cavity's top (conjugate_cavity_stl's)
    wall_lo, wall_hi = bounds(read_stl(problem / sealed.regions["wall"].stl))
    cap_lo, cap_hi = bounds(read_stl(problem / sealed.regions["cap"].stl))
    assert wall_hi[1] == pytest.approx(hi[1]) and cap_lo[1] == pytest.approx(hi[1])
    assert cap_hi[1] - cap_lo[1] == pytest.approx(m.CAP_THICKNESS)
    assert cap_hi[1] < m.TOP  # outside air above the cap
    # the seeds: one in the cavity, one above the cap
    assert (
        cavity.point_inside_m[1] < hi[1] < cap_hi[1] < sealed.regions["outside"].point_inside_m[1]
    )


def test_heated_cube_case_matches_parameters():
    from foamtools.geometry.stl import bounds, read_stl, volume

    problem = ROOT / "verification" / "heated_cube"
    p = load_analytic(problem).Params()
    cfg = get_recipe("cht-steady").validate(load_config(problem / "case.yaml")[0])
    tris = read_stl(problem / cfg.regions["cube"].stl)
    assert volume(tris) == pytest.approx(p.side**3, rel=1e-12)
    lo, _ = bounds(tris)
    assert lo == pytest.approx(p.lo)
    d = cfg.geometry.domain
    sides = [hi - lo_ for lo_, hi in zip(d.min_m, d.max_m, strict=True)]
    assert sides == pytest.approx([p.box] * 3)
    assert cfg.regions["cube"].power_W == pytest.approx(p.power)
    size = cfg.mesh.background_cell_size_m
    for c in p.lo:  # no cube face on a background grid line: every face cuts cells
        offset = (c - d.min_m[0]) / size
        assert abs(offset - round(offset)) > 0.05


def test_buoyant_annulus_case_matches_parameters():
    from foamtools.geometry.stl import bounds, read_stl

    problem = ROOT / "verification" / "buoyant_annulus"
    m = load_analytic(problem)
    p = m.Params()
    cfg = get_recipe("cht-steady").validate(load_config(problem / "case.yaml")[0])
    assert p.L / (2 * p.r_i) == pytest.approx(0.8)  # Kuehn & Goldstein's geometry
    for name, r in (("inner", p.r_i), ("outer", p.r_o)):
        lo, hi = bounds(read_stl(problem / cfg.geometry.surfaces[name].stl))
        assert (hi[0] - lo[0]) / 2 == pytest.approx(r, rel=1e-9)
    hot = cfg.boundaries["hot"].condition.T_K
    cold = cfg.boundaries["cold"].condition.T_K
    assert hot - cold == pytest.approx(m.delta_T(p), rel=1e-12)
    nu = p.mu / p.rho
    ra = p.g / p.T_mean * (hot - cold) * p.L**3 / (nu * nu / p.Pr)
    assert ra == pytest.approx(1e4, rel=1e-9)
    air = cfg.materials["air_kg"]
    assert (air.mu_Pa_s, air.Pr, air.cp_J_per_kgK) == (p.mu, p.Pr, p.cp)
    assert cfg.mesh.background_cell_size_m == p.cell
    x, y, _ = cfg.regions["air"].point_inside_m
    assert p.r_i < (x * x + y * y) ** 0.5 < p.r_o
    lo_ref = min(v for pair in m.K_EQ.values() for v in pair)
    hi_ref = max(v for pair in m.K_EQ.values() for v in pair)
    tol = m.TOLERANCE["1"]
    assert m.reference() - tol < lo_ref and hi_ref < m.reference() + tol  # covers both codes


def test_composite_wall_stl_matches_blocks_version():
    from foamtools.geometry.stl import bounds, read_stl

    problem = ROOT / "verification" / "composite_wall_stl"
    m = load_analytic(problem)
    p = m.params()
    blocks = get_recipe("cht-steady").validate(
        load_config(ROOT / "verification/composite_wall/case.yaml")[0]
    )
    stl = get_recipe("cht-steady").validate(load_config(problem / "case.yaml")[0])
    for name in ("heater_si", "spreader_al"):
        assert stl.materials[name] == blocks.materials[name]
    assert stl.interfaces == blocks.interfaces
    assert stl.boundaries["cold_end"].condition == blocks.boundaries["cold_end"].condition
    assert stl.regions["heater"].power_W == pytest.approx(m.power(p))
    d = stl.geometry.domain
    assert d.max_m[0] - d.min_m[0] == pytest.approx(p.L_A + p.L_B)
    assert (d.max_m[1] - d.min_m[1]) * (d.max_m[2] - d.min_m[2]) == pytest.approx(p.area)
    _, hi = bounds(read_stl(problem / stl.regions["heater"].stl))
    lo, _ = bounds(read_stl(problem / stl.regions["spreader"].stl))
    assert hi[0] == lo[0] == pytest.approx(p.L_A)  # the two STLs share the interface plane


def test_orthotropic_wall_stl_is_composite_wall_stl_along_z():
    from foamtools.geometry.stl import bounds, read_stl

    problem = ROOT / "verification" / "orthotropic_wall_stl"
    m = load_analytic(problem)
    p = m.params()
    base = get_recipe("cht-steady").validate(
        load_config(ROOT / "verification/composite_wall_stl/case.yaml")[0]
    )
    cfg = get_recipe("cht-steady").validate(load_config(problem / "case.yaml")[0])
    heater = cfg.materials[cfg.regions["heater"].material]
    assert list(heater.k_W_per_mK) == list(m.K_HEATER)
    assert p.k_A == m.K_HEATER[2]  # heat flows along z
    assert cfg.materials["spreader_al"] == base.materials["spreader_al"]
    assert cfg.interfaces == base.interfaces
    assert cfg.boundaries["cold_end"].condition == base.boundaries["cold_end"].condition
    assert cfg.regions["heater"].power_W == pytest.approx(m.power(p))
    d = cfg.geometry.domain
    assert d.max_m[2] - d.min_m[2] == pytest.approx(p.L_A + p.L_B)
    assert (d.max_m[0] - d.min_m[0]) * (d.max_m[1] - d.min_m[1]) == pytest.approx(p.area)
    _, hi = bounds(read_stl(problem / cfg.regions["heater"].stl))
    lo, _ = bounds(read_stl(problem / cfg.regions["spreader"].stl))
    assert hi[2] == lo[2] == pytest.approx(p.L_A)  # the two STLs share the interface plane


def test_orthotropic_radiating_gap_is_radiating_gap_with_walls_cut():
    """Each wall cut in two, the inner half orthotropic with k along x = the wall's k:
    the physics (and so the exact answer) is radiating_gap's."""
    problem = ROOT / "verification" / "orthotropic_radiating_gap"
    m = load_analytic(problem)
    p = m.Params()
    recipe = get_recipe("cht-steady")
    base = recipe.validate(load_config(ROOT / "verification/radiating_gap/case.yaml")[0])
    cfg = recipe.validate(load_config(problem / "case.yaml")[0])
    assert m.solve() == load_analytic(ROOT / "verification" / "radiating_gap").solve()
    for wall, k_inner, outer in (
        ("wall_a", m.K_A_INNER, "wall_a_out"),
        ("wall_b", m.K_B_INNER, "wall_b_out"),
    ):
        assert list(cfg.materials[cfg.regions[wall].material].k_W_per_mK) == list(k_inner)
        assert k_inner[0] == base.materials[base.regions[wall].material].k_W_per_mK
        assert cfg.materials[cfg.regions[outer].material].k_W_per_mK == k_inner[0]
        assert cfg.regions[wall].emissivity == base.regions[wall].emissivity
        (lo, hi), (olo, ohi) = cfg.regions[wall].box_m, cfg.regions[outer].box_m
        (blo, bhi) = base.regions[wall].box_m
        assert (min(lo[0], olo[0]), max(hi[0], ohi[0])) == pytest.approx((blo[0], bhi[0]))
        assert hi[0] == olo[0] or ohi[0] == lo[0]  # the halves touch
    assert cfg.regions["gap"] == base.regions["gap"]
    assert cfg.physics == base.physics and cfg.run == base.run
    for b in ("hot", "cold"):
        assert cfg.boundaries[b].condition == base.boundaries[b].condition
    assert p.t_a == p.t_b == 0.005


def test_whitebody_gap_is_radiating_gap_with_b_white():
    """Only B's gap-face emissivity differs from radiating_gap (0.6 -> 0), and the exact
    answer is conduction alone: radiating_gap's solution as eps_b -> 0."""
    problem = ROOT / "verification" / "whitebody_gap"
    m = load_analytic(problem)
    recipe = get_recipe("cht-steady")
    base = recipe.validate(load_config(ROOT / "verification/radiating_gap/case.yaml")[0])
    cfg = recipe.validate(load_config(problem / "case.yaml")[0])
    assert cfg.regions["wall_b"].emissivity == 0.0 == m.params().eps_b
    assert cfg.regions["wall_a"].emissivity == base.regions["wall_a"].emissivity == m.params().eps_a
    assert cfg.regions["wall_b"].model_copy(update={"emissivity": 0.6}) == base.regions["wall_b"]
    assert cfg.regions["wall_a"] == base.regions["wall_a"]
    assert cfg.regions["gap"] == base.regions["gap"]
    assert cfg.materials == base.materials and cfg.boundaries == base.boundaries
    assert cfg.physics == base.physics and cfg.run == base.run
    rg = load_analytic(ROOT / "verification" / "radiating_gap")
    from dataclasses import replace

    nearly = rg.solve(replace(m.params(), eps_b=1e-12))
    for k, v in m.solve().items():
        assert nearly[k] == pytest.approx(v, rel=1e-9, abs=1e-12), k


def test_whitebody_gap_writes_emissivity_zero(tmp_path):
    """0 is written as 0 (not dropped for a default): B's gap face reflects everything."""
    from foamlib import FoamFile

    problem = ROOT / "verification" / "whitebody_gap"
    raw, base_dir = load_config(problem / "case.yaml")
    recipe = get_recipe("cht-steady")
    case = recipe.generate(raw, tmp_path / "whitebody_gap", git=GIT, base_dir=base_dir)
    props = FoamFile(case / "constant" / "gap" / "boundaryRadiationProperties")
    assert props["gap_to_wall_b"]["emissivity"] == 0.0
    assert props["gap_to_wall_b"]["absorptivity"] == 0.0
    assert props["gap_to_wall_a"]["emissivity"] == 0.8


# -- mesh-study problems: the coarse config is the parent problem's physics -------------


def _cfg(name: str):
    raw, _ = load_config(ROOT / "verification" / name / "case.yaml")
    return get_recipe("cht-steady").validate(raw)


def test_annulus_gci_is_annulus_conduction_on_a_coarser_mesh():
    from foamtools.geometry.stl import bounds, read_stl

    problem = ROOT / "verification" / "annulus_conduction_gci"
    m = load_analytic(problem)
    p = m.Params()
    gci, parent = _cfg("annulus_conduction_gci"), _cfg("annulus_conduction")
    assert gci.boundaries == parent.boundaries
    assert gci.physics == parent.physics
    assert gci.materials == parent.materials
    d, dp = gci.geometry.domain, parent.geometry.domain
    assert d.min_m[:2] == dp.min_m[:2] and d.max_m[:2] == dp.max_m[:2]
    # one base cell deep, so 2D on every mesh of the study
    assert d.max_m[2] - d.min_m[2] == pytest.approx(p.depth) == gci.mesh.background_cell_size_m
    assert gci.thin_axis("z") and gci.mesh.refinement_ratio == m.RATIO
    for name, r in (("inner", p.r_i), ("outer", p.r_o)):
        lo, hi = bounds(read_stl(problem / gci.geometry.surfaces[name].stl))
        assert (hi[0] - lo[0]) / 2 == pytest.approx(r, rel=1e-9)
        assert lo[2] < d.min_m[2] and hi[2] > d.max_m[2]
    pp = load_analytic(ROOT / "verification" / "annulus_conduction").Params()
    assert (p.r_i, p.r_o, p.T_h, p.T_c, p.mu, p.cp, p.Pr) == (
        pp.r_i, pp.r_o, pp.T_h, pp.T_c, pp.mu, pp.cp, pp.Pr
    )  # fmt: skip
    # the exact answer scales with depth only
    assert m.solve()["Q_in"] == pytest.approx(
        load_analytic(ROOT / "verification" / "annulus_conduction").solve()["Q_in"]
        * p.depth / pp.depth, rel=1e-12
    )  # fmt: skip
    x, y, z = gci.regions["air"].point_inside_m
    assert p.r_i < (x * x + y * y) ** 0.5 < p.r_o and d.min_m[2] < z < d.max_m[2]


def test_heated_cavity_gci_is_heated_cavity_from_40_cells():
    problem = ROOT / "verification" / "heated_cavity_gci"
    m = load_analytic(problem)
    gci, parent = _cfg("heated_cavity_gci"), _cfg("heated_cavity")
    assert gci.boundaries == parent.boundaries  # same wall temperatures: Ra = 1e4
    assert gci.physics == parent.physics
    assert gci.materials == parent.materials
    p = m.base_params()
    lo, hi = gci.regions["cavity"].box_m
    assert (hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) == pytest.approx((p.L, p.L, p.depth))
    assert gci.regions["cavity"].cells == (40, 40, 1)
    assert gci.mesh.refinement_ratio == m.RATIO
    # the parent's Ra and Nu conversion, at this depth
    parent_m = load_analytic(ROOT / "verification" / "heated_cavity")
    assert m.delta_T() == parent_m.delta_T(parent_m.Params())
    assert m.nusselt_factor() == pytest.approx(
        parent_m.nusselt_factor(parent_m.Params()) * parent_m.Params().depth / p.depth
    )
    assert m.NU_REFERENCE == pytest.approx(2.2448)


def test_gci_study_meshes_are_the_planned_ones(tmp_path):
    from foamlib import FoamFile

    from foamtools.studies.mesh import build_study

    for name, expected in (
        ("heated_cavity_gci", [(40, 40, 1), (60, 60, 1), (90, 90, 1)]),
        ("annulus_conduction_gci", [(60, 60, 1), (90, 90, 1), (135, 135, 1)]),
    ):
        problem = ROOT / "verification" / name
        m = load_analytic(problem)
        raw, base = load_config(problem / "case.yaml")
        folder = build_study(raw, problem / "case.yaml", base, tmp_path, ratio=m.RATIO,
                             offsets=m.OFFSETS, git=GIT)  # fmt: skip
        found = []
        for k in m.OFFSETS:
            case = folder / f"{name}_m{k}"
            mesh_dict = next(case.glob("system/**/blockMeshDict"))
            # blocks: hex (vertices) [zone] (cells) simpleGrading (...): the cell counts
            # are the first 3-number list after the 8 vertex ids
            blocks = FoamFile(mesh_dict)["blocks"]
            counts = [b for b in blocks[2:] if not isinstance(b, str) and len(b) == 3]
            found.append(tuple(counts[0]))
        assert found == expected, name


@pytest.mark.parametrize("name", ["forced_channel", "forced_channel_mass"])
def test_forced_channel_case_matches_parameters(name):
    problem = ROOT / "verification" / name
    m = load_analytic(problem)
    p = getattr(m, "PARAMS", None) or m.Params()
    raw, _ = load_config(problem / "case.yaml")
    cfg = get_recipe("cht-steady").validate(raw)
    (lo, hi) = cfg.regions["channel"].box_m
    assert (hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) == pytest.approx((p.h, p.L, p.depth))
    assert tuple(cfg.regions["channel"].cells) == (p.cells_across, p.cells_along, 1)
    inlet = cfg.boundaries["inlet"].condition
    assert inlet.T_K == p.T_in
    if p.m_in:
        assert inlet.type == "mass_flow_inlet" and inlet.mass_flow_kg_per_s == p.m_in
    else:
        assert inlet.type == "velocity_inlet" and inlet.speed_m_per_s == p.U_in
    assert cfg.boundaries["walls"].condition.T_K == p.T_w
    assert cfg.physics.ambient.p_Pa == p.p
    air = cfg.materials["air_benchmark"]
    assert (air.mu_Pa_s, air.Pr, air.cp_J_per_kgK) == (p.mu, p.Pr, p.cp)
    assert air.molar_mass_kg_per_kmol == p.M
