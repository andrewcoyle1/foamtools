"""Config loading and validation: the rules in docs/config-format.md."""

from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path
from textwrap import dedent

import pytest
import yaml

from foamtools.config.load import load_config, material_library, read_yaml
from foamtools.recipes.base import RecipeError, validate_model
from foamtools.recipes.cht_steady.schema import ChtSteadyConfig

ROOT = Path(__file__).resolve().parents[1]
WALL = ROOT / "verification" / "composite_wall"


def validate(raw):
    return validate_model(ChtSteadyConfig, raw, "test")


def errors_of(raw) -> str:
    with pytest.raises(RecipeError) as exc:
        validate(raw)
    return str(exc.value)


@pytest.fixture
def wall_raw():
    raw, _ = load_config(WALL / "case.yaml")
    return raw


@pytest.fixture
def box_raw(tmp_path):
    """The stl-mode example from docs/config-format.md, with placeholder STLs."""
    geo = tmp_path / "geometry"
    geo.mkdir()
    for f in ("lid.stl", "soc.stl"):
        (geo / f).write_text("solid x\nendsolid x\n")
    text = dedent(
        """
        foamtools: 1
        recipe: cht-steady
        name: box
        geometry:
          mode: stl
          domain: { min_m: [-0.2, -0.4, -0.014], max_m: [0.29, 0.43, 0.35] }
        regions:
          outside_air: { type: fluid, material: air, point_inside_m: [0.04, 0.02, 0.2] }
          lid: { type: solid, material: al_6060, stl: geometry/lid.stl, emissivity: 0.85,
                 mesh: { level: [4, 5] } }
          soc: { type: solid, material: silicon, stl: geometry/soc.stl,
                 heat_sources: [{ power_W: 25 }] }
        interfaces:
          - between: [soc, lid]
            contact: { thickness_m: 8.0e-4, k_W_per_mK: 8 }
        boundaries:
          mounting: { where: { domain: z- }, condition: { type: wall } }
          open: { where: { domain: [x-, x+, y-, y+, z+] }, condition: { type: open } }
        physics:
          gravity_m_per_s2: [0, 9.81, 0]
          ambient: { T_degC: 50 }
          flow: laminar
          radiation: { model: fvDOM }
        mesh: { background_cell_size_m: 0.02 }
        run: { iterations: 3000 }
        """
    )
    path = tmp_path / "case.yaml"
    path.write_text(text)
    raw, _ = load_config(path)
    return raw


# -- valid configs ----------------------------------------------------------------------


def test_composite_wall_config_is_valid(wall_raw):
    cfg = validate(wall_raw)
    assert cfg.total_power_W == 5.0
    assert cfg.interfaces[0].contact.R == 1.0e-4
    assert cfg.block_neighbours() == {("heater", "x+"): "spreader", ("spreader", "x-"): "heater"}


def test_composite_wall_matches_analytic_params(wall_raw):
    """case.yaml and analytic.py must describe the same problem."""
    spec = importlib.util.spec_from_file_location("cw_analytic", WALL / "analytic.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["cw_analytic"] = mod
    try:
        spec.loader.exec_module(mod)
        p = mod.Params()
    finally:
        sys.modules.pop("cw_analytic", None)
    cfg = validate(wall_raw)
    heater, spreader = cfg.regions["heater"], cfg.regions["spreader"]
    (hlo, hhi), (slo, shi) = heater.box_m, spreader.box_m
    assert hhi[0] - hlo[0] == pytest.approx(p.L_A)
    assert shi[0] - slo[0] == pytest.approx(p.L_B)
    assert (hhi[1] - hlo[1]) * (hhi[2] - hlo[2]) == pytest.approx(p.area)
    assert cfg.materials["heater_si"].k_W_per_mK == p.k_A
    assert cfg.materials["spreader_al"].k_W_per_mK == p.k_B
    assert heater.power_W == pytest.approx(p.q_vol * p.L_A * p.area)
    assert cfg.interfaces[0].contact.R == p.R_contact
    assert cfg.boundaries["cold_end"].condition.T_K == p.T0


def test_stl_example_is_valid_and_converts_celsius(box_raw):
    cfg = validate(box_raw)
    assert cfg.physics.ambient.T_K == pytest.approx(323.15)
    assert cfg.environment_T_K == pytest.approx(323.15)
    assert cfg.interfaces[0].contact.R == pytest.approx(1.0e-4)
    assert cfg.fluids() == ["outside_air"]


def test_library_materials_are_merged_and_filtered(box_raw):
    assert set(box_raw["materials"]) == {"air", "al_6060", "silicon"}
    assert box_raw["materials"]["al_6060"] == material_library()["al_6060"]


def test_local_material_overrides_library(box_raw):
    raw = copy.deepcopy(box_raw)
    raw["materials"]["silicon"] = {**raw["materials"]["silicon"], "k_W_per_mK": 120}
    assert validate(raw).materials["silicon"].k_W_per_mK == 120


def test_orthotropic_conductivity_is_accepted(wall_raw):
    raw = copy.deepcopy(wall_raw)
    raw["materials"]["heater_si"]["k_W_per_mK"] = [55, 55, 2]
    assert validate(raw).materials["heater_si"].orthotropic


# -- loading ----------------------------------------------------------------------------


def test_duplicate_yaml_key_is_rejected(tmp_path):
    path = tmp_path / "dup.yaml"
    path.write_text("regions:\n  a: 1\n  a: 2\n")
    with pytest.raises(RecipeError, match="duplicate key 'a' at line 3"):
        read_yaml(path)


def test_missing_stl_is_reported(tmp_path):
    path = tmp_path / "case.yaml"
    path.write_text("regions:\n  lid: { stl: geometry/nope.stl }\n")
    with pytest.raises(RecipeError, match=r"regions\.lid\.stl"):
        load_config(path)


def test_library_is_valid():
    from pydantic import TypeAdapter

    from foamtools.config.schema import Material

    adapter = TypeAdapter(Material)
    for name, mat in material_library().items():
        assert adapter.validate_python(mat).phase in ("solid", "gas"), name


# -- errors, one rule each --------------------------------------------------------------


def test_unknown_key_is_rejected(wall_raw):
    raw = copy.deepcopy(wall_raw)
    raw["regions"]["heater"]["heatsources"] = []
    assert "regions.heater.heatsources" in errors_of(raw)


def test_temperature_in_both_units_is_rejected(wall_raw):
    raw = copy.deepcopy(wall_raw)
    raw["boundaries"]["cold_end"]["condition"]["T_degC"] = 50
    assert "not both" in errors_of(raw)


def test_undefined_material(wall_raw):
    raw = copy.deepcopy(wall_raw)
    raw["regions"]["heater"]["material"] = "unobtainium"
    assert "regions.heater.material: no material 'unobtainium'" in errors_of(raw)


def test_solid_region_with_gas_material(box_raw):
    raw = copy.deepcopy(box_raw)
    raw["regions"]["lid"]["material"] = "air"
    assert "regions.lid.material: 'air' is a gas, region is solid" in errors_of(raw)


def test_heat_source_on_fluid(box_raw):
    raw = copy.deepcopy(box_raw)
    raw["regions"]["outside_air"]["heat_sources"] = [{"power_W": 1}]
    assert "regions.outside_air.heat_sources" in errors_of(raw)


def test_interface_between_regions_that_dont_touch(wall_raw):
    raw = copy.deepcopy(wall_raw)
    raw["regions"]["spreader"]["box_m"] = [[0.02, 0, 0], [0.04, 0.01, 0.01]]
    msg = errors_of(raw)
    assert "interfaces.0.between: ['heater', 'spreader'] don't share a face" in msg


def test_interface_listed_twice(wall_raw):
    raw = copy.deepcopy(wall_raw)
    raw["interfaces"].append({"between": ["spreader", "heater"], "contact": {"R_m2K_per_W": 1}})
    assert "listed twice" in errors_of(raw)


def test_contact_needs_exactly_one_form(wall_raw):
    raw = copy.deepcopy(wall_raw)
    raw["interfaces"][0]["contact"] = {"R_m2K_per_W": 1e-4, "thickness_m": 1e-3}
    assert "not both" in errors_of(raw)
    raw["interfaces"][0]["contact"] = {"thickness_m": 1e-3}
    assert "both thickness_m and k_W_per_mK" in errors_of(raw)


def test_contact_resistance_on_fluid_is_rejected(box_raw):
    raw = copy.deepcopy(box_raw)
    raw["interfaces"][0]["between"] = ["outside_air", "lid"]
    assert "between two solids only" in errors_of(raw)


def test_face_without_condition(wall_raw):
    raw = copy.deepcopy(wall_raw)
    del raw["boundaries"]["hot_end"]
    assert "boundaries: heater x- has no condition" in errors_of(raw)


def test_condition_on_interface_face(wall_raw):
    raw = copy.deepcopy(wall_raw)
    raw["boundaries"]["oops"] = {
        "where": {"region": "heater", "face": "x+"},
        "condition": {"type": "adiabatic"},
    }
    assert "it's an interface, not a boundary" in errors_of(raw)


def test_face_given_two_conditions(wall_raw):
    raw = copy.deepcopy(wall_raw)
    raw["boundaries"]["again"] = {
        "where": {"region": "heater", "face": "x-"},
        "condition": {"type": "adiabatic"},
    }
    assert "also set by hot_end" in errors_of(raw)


def test_domain_face_without_condition(box_raw):
    raw = copy.deepcopy(box_raw)
    raw["boundaries"]["open"]["where"]["domain"] = ["x-", "x+", "y-", "y+"]
    assert "boundaries: domain z+ has no condition" in errors_of(raw)


def test_empty_on_domain_face(box_raw):
    raw = copy.deepcopy(box_raw)
    raw["boundaries"]["mounting"]["condition"] = {"type": "empty"}
    assert "empty needs the domain to be exactly one background cell thick" in errors_of(raw)


def test_selector_must_match_mode(box_raw):
    raw = copy.deepcopy(box_raw)
    raw["boundaries"]["mounting"]["where"] = {"region": "lid", "face": "z-"}
    assert "region faces are for blocks mode" in errors_of(raw)


def test_partially_shared_face_is_rejected(wall_raw):
    raw = copy.deepcopy(wall_raw)
    raw["regions"]["spreader"]["box_m"] = [[0.01, 0, 0], [0.03, 0.02, 0.01]]
    assert "share only part of a face" in errors_of(raw)


def test_overlapping_boxes_are_rejected(wall_raw):
    raw = copy.deepcopy(wall_raw)
    raw["regions"]["spreader"]["box_m"] = [[0.005, 0, 0], [0.03, 0.01, 0.01]]
    assert "boxes overlap" in errors_of(raw)


def test_fluid_needs_point_inside(box_raw):
    raw = copy.deepcopy(box_raw)
    del raw["regions"]["outside_air"]["point_inside_m"]
    assert "regions.outside_air.point_inside_m: required" in errors_of(raw)


def test_fluid_point_outside_domain(box_raw):
    raw = copy.deepcopy(box_raw)
    raw["regions"]["outside_air"]["point_inside_m"] = [5, 5, 5]
    assert "outside geometry.domain" in errors_of(raw)


def test_fluid_case_must_state_physics(box_raw):
    raw = copy.deepcopy(box_raw)
    del raw["physics"]["flow"]
    del raw["physics"]["radiation"]
    msg = errors_of(raw)
    assert "physics.flow: required" in msg
    assert "physics.radiation: required" in msg


def test_open_boundary_needs_ambient(box_raw):
    raw = copy.deepcopy(box_raw)
    del raw["physics"]["ambient"]
    raw["physics"]["radiation"] = {"model": "off"}
    assert "physics.ambient: required" in errors_of(raw)


def test_stl_mode_needs_background_cell_size(box_raw):
    raw = copy.deepcopy(box_raw)
    raw["mesh"] = {}
    assert "background_cell_size_m is required" in errors_of(raw)


def test_mesh_level_order(box_raw):
    raw = copy.deepcopy(box_raw)
    raw["regions"]["lid"]["mesh"]["level"] = [5, 4]
    assert "min must not exceed max" in errors_of(raw)


def test_bad_identifier(wall_raw):
    raw = copy.deepcopy(wall_raw)
    raw["name"] = "Composite Wall"
    assert "name" in errors_of(raw)


def test_example_yaml_in_docs_is_valid(tmp_path):
    """The stl example in docs/config-format.md must stay valid against the schema."""
    import re

    text = (ROOT / "docs" / "config-format.md").read_text(encoding="utf-8")
    examples = [
        b for b in re.findall(r"```yaml\n(.*?)```", text, re.S) if b.startswith("foamtools: 1\n")
    ]
    assert len(examples) == 2
    for block in examples:
        raw = yaml.safe_load(block)
        for region in raw["regions"].values():
            if "stl" in region:
                stl = tmp_path / region["stl"]
                stl.parent.mkdir(parents=True, exist_ok=True)
                stl.write_text("solid x\nendsolid x\n")
        path = tmp_path / "example.yaml"
        path.write_text(block)
        validate(load_config(path)[0])


# -- stl surfaces and 2D domains --------------------------------------------------------

ANNULUS_CASE = Path(__file__).resolve().parents[1] / "verification/annulus_conduction/case.yaml"


@pytest.fixture
def annulus_raw():
    return load_config(ANNULUS_CASE)[0]


def test_annulus_config_is_valid(annulus_raw):
    cfg = validate(annulus_raw)
    assert cfg.thin_axis("z") and not cfg.thin_axis("x")


def test_every_surface_needs_a_condition(annulus_raw):
    raw = copy.deepcopy(annulus_raw)
    del raw["boundaries"]["cold"]
    assert "surface outer has no condition" in errors_of(raw)


def test_unknown_surface(annulus_raw):
    raw = copy.deepcopy(annulus_raw)
    raw["boundaries"]["cold"]["where"] = {"surface": "middle"}
    assert "no surface middle" in errors_of(raw)


def test_empty_needs_a_one_cell_domain(annulus_raw):
    raw = copy.deepcopy(annulus_raw)
    raw["mesh"]["background_cell_size_m"] = 0.00025  # now two cells deep
    assert "exactly one background cell thick in z" in errors_of(raw)


def test_empty_on_both_sides_or_neither(annulus_raw):
    raw = copy.deepcopy(annulus_raw)
    raw["boundaries"]["sides"]["where"] = {"domain": "z-"}
    raw["boundaries"]["top"] = {"where": {"domain": "z+"}, "condition": {"type": "adiabatic"}}
    assert "z- and z+ must both be empty, or neither" in errors_of(raw)


def test_duplicate_key_error_names_the_file(tmp_path):
    path = tmp_path / "dup.yaml"
    path.write_text("a: 1\na: 2\n")
    with pytest.raises(RecipeError, match=r"dup\.yaml.*duplicate key 'a' at line 2"):
        read_yaml(path)


def test_yaml_saved_by_powershell_reads(tmp_path):
    """PowerShell 5.1: `>` writes UTF-16 with a BOM, Set-Content -Encoding utf8 a UTF-8 BOM."""
    for encoding in ("utf-16", "utf-8-sig"):
        path = tmp_path / f"{encoding}.yaml"
        path.write_bytes("name: café\nn: 2\n".encode(encoding))
        assert read_yaml(path) == {"name": "café", "n": 2}
    path = tmp_path / "latin1.yaml"
    path.write_bytes("name: café\n".encode("latin-1"))
    with pytest.raises(RecipeError, match="not UTF-8"):
        read_yaml(path)


def test_misshapen_sections_reach_the_schema_not_a_traceback(tmp_path):
    path = tmp_path / "case.yaml"
    path.write_text(
        "foamtools: 1\nrecipe: cht-steady\nname: x\nregions: [a, b]\n"
        "geometry: { mode: stl, surfaces: [s] }\n"
    )
    raw, _ = load_config(path)
    assert "regions" in errors_of(raw)
    path.write_text("regions:\n  lid: { stl: 5 }\n")
    load_config(path)  # the schema says stl must be a string


def _celsius(raw, value):
    condition = raw["boundaries"]["cold_end"]["condition"]
    del condition["T_K"]
    condition["T_degC"] = value


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda r: r["boundaries"]["cold_end"]["condition"].update(T_K=float("nan")), "T_K"),
        (lambda r: r["regions"]["heater"]["heat_sources"][0].update(power_W=float("inf")),
         "power_W"),
        (lambda r: _celsius(r, None), "T_degC: a number"),
        (lambda r: _celsius(r, "hot"), "T_degC: a number"),
    ],
)  # fmt: skip
def test_nan_inf_and_non_numbers_are_rejected(wall_raw, change, message):
    raw = copy.deepcopy(wall_raw)
    change(raw)
    assert message in errors_of(raw)
