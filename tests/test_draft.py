"""geometry import --config: a draft config from bodies, on a sealed box of six plates
with a chip inside (contacts, enclosed air, levels, overlaps, materials)."""

from __future__ import annotations

import copy
import json

import numpy as np
import pytest
import yaml
from foamlib import FoamFile
from typer.testing import CliRunner

from foamtools.cli import app
from foamtools.config.load import load_config
from foamtools.geometry import draft
from foamtools.geometry.stl import volume, write_stl
from foamtools.recipes import get_recipe

runner = CliRunner()
MM = 1e-3
FACES = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
         (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]  # fmt: skip


def box(lo, hi):
    """A closed box, outward triangles, from corners in mm."""
    (x0, y0, z0), (x1, y1, z1) = [[c * MM for c in p] for p in (lo, hi)]
    p = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
         (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]  # fmt: skip
    return [(p[a], p[b], p[c]) for a, b, c in FACES]


# a 100 x 80 x 40 mm box of 2 mm plates (flush, touching), a 20 x 20 x 3 mm chip on its floor
BODIES = {
    "floor": box((0, 0, 0), (100, 80, 2)),
    "roof": box((0, 0, 38), (100, 80, 40)),
    "wall_xm": box((0, 0, 2), (2, 80, 38)),
    "wall_xp": box((98, 0, 2), (100, 80, 38)),
    "wall_ym": box((2, 0, 2), (98, 2, 38)),
    "wall_yp": box((2, 78, 2), (98, 80, 38)),
    "chip": box((40, 30, 2), (60, 50, 5)),
}
AL = {"name": "6061 Alloy", "database": "SOLIDWORKS Materials",
      "k_W_per_mK": 170.0, "rho_kg_per_m3": 2700.0, "cp_J_per_kgK": 1300.0}  # fmt: skip
SI = {"name": "Silicon", "database": "SOLIDWORKS Materials", "k_W_per_mK": 124.0,
      "rho_kg_per_m3": 2330.0, "note": "SOLIDWORKS has no cp_J_per_kgK"}  # fmt: skip


def test_box_is_closed():
    for tris in BODIES.values():
        assert volume(tris) > 0


def export(folder, bodies=BODIES, materials=None):
    folder.mkdir(parents=True)
    materials = materials if materials is not None else {"chip": None}
    entries = []
    for name, tris in bodies.items():
        write_stl(folder / f"{name}.stl", name, tris)
        entries.append({"file": f"{name}.stl", "name": name, "body": name,
                        "volume_m3": volume(tris),
                        "material": materials.get(name, AL)})  # fmt: skip
    manifest = {"foamtools_cad_export": 1, "source": "solidworks", "units": "m",
                "document": "Box.SLDPRT", "configuration": "Default", "bodies": entries,
                "skipped": []}  # fmt: skip
    (folder / "cad_export.json").write_text(json.dumps(manifest), encoding="utf-8")
    return folder


def run_import(tmp_path, *extra, bodies=BODIES, materials=None):
    src = export(tmp_path / "export", bodies, materials)
    config = tmp_path / "project" / "box.yaml"
    args = ["geometry", "import", str(src), "--out", str(tmp_path / "geometry")]
    result = runner.invoke(app, [*args, "--config", str(config), *extra])
    assert result.exit_code == 0, result.output
    return config, result.output


def test_draft_of_a_sealed_box(tmp_path):
    config, output = run_import(tmp_path)
    text = config.read_text(encoding="utf-8")
    raw = yaml.safe_load(text)
    assert raw["name"] == "box" and "Box.SLDPRT (configuration Default)" in text
    assert raw["regions"]["floor"]["stl"] == "../geometry/floor.stl"
    assert raw["regions"]["chip"]["material"] == "TODO"
    assert raw["materials"]["m_6061_alloy"]["k_W_per_mK"] == 170
    # the air inside: one sealed fluid, seeded in the air, not in the chip
    inner = raw["regions"]["inner_air"]
    assert inner["type"] == "fluid" and inner["sealed"] is True
    x, y, z = (c / MM for c in inner["point_inside_m"])
    assert 2 < x < 98 and 2 < y < 78 and 2 < z < 38
    assert not (40 <= x <= 60 and 30 <= y <= 50 and z <= 5)
    assert "enclosed space: about" in output
    # the outside air above the box (gravity -y: up is +y), inside the domain
    lo, hi = raw["geometry"]["domain"]["min_m"], raw["geometry"]["domain"]["max_m"]
    seed = raw["regions"]["air"]["point_inside_m"]
    assert seed[1] > 0.080 and all(lo[i] < seed[i] < hi[i] for i in range(3))
    assert hi[1] - 0.080 == pytest.approx(0.2, abs=1e-3)  # two model lengths above
    assert 0 - lo[0] == pytest.approx(0.1, abs=1e-3)  # one on the sides
    # levels: 2 mm plates and the 3 mm chip, background 100/15 mm -> 6.5 mm
    assert raw["mesh"]["background_cell_size_m"] == pytest.approx(0.0065)
    assert raw["regions"]["floor"]["mesh"]["level"] == [3, 3]  # 0.81 mm cells: 2.5 across
    # contacts as comments, with areas
    assert raw["interfaces"] == []
    assert "between: [floor, chip]   # 400 mm2" in text
    assert "between: [floor, wall_xm]   # 160 mm2" in text
    # filled in, it validates and builds
    filled = copy.deepcopy(raw)
    filled["description"] = "box"
    filled["regions"]["chip"]["material"] = "silicon"
    filled["regions"]["chip"]["heat_sources"] = [{"power_W": 1.0}]
    out = tmp_path / "project" / "filled.yaml"
    out.write_text(yaml.safe_dump(filled), encoding="utf-8")
    loaded, base = load_config(out)
    case = get_recipe("cht-steady").generate(
        loaded, tmp_path / "case", git={"commit": "0" * 40, "dirty": False}, base_dir=base
    )
    assert (case / "Allrun").is_file()


def test_todo_count_and_gravity(tmp_path):
    config, output = run_import(
        tmp_path, "--gravity", "-z", "--ambient-degc", "40",
        materials={"chip": SI, "roof": {"name": "Rubber", "database": "x", "note": "?"}},
    )  # fmt: skip
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    assert raw["physics"]["gravity_m_per_s2"] == [0, 0, -9.81]
    assert raw["physics"]["ambient"]["T_degC"] == 40
    assert raw["regions"]["air"]["point_inside_m"][2] > 0.040  # above in z now
    assert raw["materials"]["silicon"]["cp_J_per_kgK"] == 1000  # placeholder
    assert raw["materials"]["rubber"]["k_W_per_mK"] == "TODO"
    assert "2 TODO" in output  # the description and Rubber's k


def test_open_box_has_no_inner_air(tmp_path):
    bodies = {k: v for k, v in BODIES.items() if k != "roof"}
    config, output = run_import(tmp_path, bodies=bodies)
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    assert "inner_air" not in raw["regions"] and "enclosed space: about" not in output


def test_overlap_reported(tmp_path):
    bodies = dict(BODIES, screw=box((10, 10, 30), (14, 14, 40)))  # through the roof
    _, output = run_import(tmp_path, bodies=bodies)
    assert "OVERLAP: roof and screw" in output
    assert "OVERLAP" not in run_import(tmp_path / "b")[1]


def test_refuses_existing_config_and_bad_gravity(tmp_path):
    src = export(tmp_path / "export")
    config = tmp_path / "box.yaml"
    config.write_text("x", encoding="utf-8")
    args = ["geometry", "import", str(src), "--out", str(tmp_path / "g"), "--config"]
    result = runner.invoke(app, [*args, str(config)])
    assert result.exit_code == 1 and "already there" in result.output
    result = runner.invoke(app, [*args, str(tmp_path / "new.yaml"), "--gravity", "down"])
    assert result.exit_code == 1 and "the way down" in result.output


def test_levels():
    assert draft.level_for(0.002, 0.0065) == 3  # 0.81 mm cells: 2.5 across (2: 1.2)
    assert draft.level_for(0.001, 0.0125) == 4  # 0.78 mm: 1.28 across
    assert draft.level_for(0.0009, 0.0125) == 5  # 0.78 would be 1.15 across: 0.39
    assert draft.level_for(0.0002, 0.012) == 5  # capped
    assert draft.level_for(0.05, 0.012) == 0


def test_wall_thickness():
    plate = box((0, 0, 0), (100, 80, 2))
    assert draft.wall_thickness(plate) == pytest.approx(0.002)
    block = box((0, 0, 0), (20, 20, 4))  # the big faces' thickness wins
    assert draft.wall_thickness(block) == pytest.approx(0.004)
    # a finned plate: base 4 mm, ten fins 1.5 mm thick and 30 mm tall -> the fins'
    fins = [box((10 * i, 0, 4), (10 * i + 1.5, 50, 34)) for i in range(10)]
    finned = box((0, 0, 0), (100, 50, 4)) + [t for f in fins for t in f]
    assert draft.wall_thickness(finned) == pytest.approx(0.0015)
    # the gaps between the fins: 8.5 mm; a plate and a block have none
    assert draft.channel_gap(finned, 0.02) == pytest.approx(0.0085)
    assert draft.channel_gap(plate, 0.02) is None and draft.channel_gap(block, 0.02) is None
    assert draft.channel_gap(finned, 0.005) is None  # wider than the reach


def test_components_count_separate_spaces():
    free = np.ones((12, 10, 8), dtype=bool)
    free[5, :, :] = False  # a wall across x: two pieces
    free[8:10, 3:5, 2:4] = False  # a block in the second piece (not a new piece)
    _, _, _, label = draft._components(free)
    assert len(np.unique(label)) == 2


def test_enclosed_spaces_volume():
    arrays = [draft._array(t) for t in BODIES.values()]
    spaces = draft.enclosed_spaces(arrays, 1.0 * MM)
    assert len(spaces) == 1
    exact = (96 * 76 * 36 - 20 * 20 * 3) * MM**3
    # free voxels only: the surface voxels on each side take about one voxel layer
    assert 0.85 * exact < spaces[0].volume_m3 <= exact


def test_shared_area_partial():
    floor = draft._array(box((0, 0, 0), (10, 10, 1)))
    half = draft._array(box((5, -5, 1), (15, 5, 2)))  # 5 x 5 mm on the floor's top
    (c,) = draft.contacts({"floor": floor, "half": half})
    assert c.area_m2 == pytest.approx(25 * MM**2, rel=0.01)


# -- --choices: the config rendered from the user's choices (the SOLIDWORKS add-in) ------


def import_with(tmp_path, choices, *, bodies=BODIES, materials=None, code=0):
    src = tmp_path / "export"
    if not src.exists():
        export(src, bodies, materials)
    path = tmp_path / "project" / "box.choices.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(choices), encoding="utf-8")
    config = tmp_path / "project" / "box.yaml"
    args = ["geometry", "import", str(src), "--out", str(tmp_path / "geometry"),
            "--config", str(config), "--choices", str(path)]  # fmt: skip
    result = runner.invoke(app, args)
    assert result.exit_code == code, result.output
    return config, result.output


FULL = {
    "description": "box with a chip",
    "gravity": "-z",
    "ambient_degC": 40,
    "radiation": True,
    "default_emissivity": 0.85,
    "internal_air": "solid",
    "mounting": {"face": "z-", "emissivity": 0.9},
    "materials": {"die": {"k_W_per_mK": [150, 150, 20], "rho_kg_per_m3": 2330}},
    "bodies": {
        "chip": {"region": "soc", "material": "die", "power_W": 2.5, "emissivity": 0.9},
        "roof": {"material": "copper", "level": 2},
    },
    "contacts": [{"between": ["chip", "floor"], "R_K_per_W": 0.5, "note": "TIM"}],
    "iterations": 3000,
    "processes": 4,
}


def test_choices_render_a_complete_config(tmp_path):
    config, output = import_with(tmp_path, FULL)
    assert "0 TODO" in output
    text = config.read_text(encoding="utf-8")
    assert "edits here are replaced" in text
    raw = yaml.safe_load(text)
    assert raw["description"] == "box with a chip"
    assert raw["materials"]["die"]["k_W_per_mK"] == [150, 150, 20]
    soc = raw["regions"]["soc"]
    assert soc["material"] == "die" and soc["heat_sources"] == [{"power_W": 2.5}]
    assert soc["emissivity"] == 0.9 and soc["stl"] == "../geometry/chip.stl"
    assert raw["regions"]["roof"]["material"] == "copper"  # the library's
    assert raw["regions"]["roof"]["mesh"]["level"] == [2, 2]
    assert raw["regions"]["floor"]["emissivity"] == 0.85  # the default
    # the air inside conducts only
    assert raw["regions"]["inner_air"]["material"] == "still_air"
    assert raw["materials"]["still_air"]["k_W_per_mK"] == pytest.approx(2e-5 * 1007 / 0.71)
    # R'' = 0.5 K/W x the 400 mm2 the chip stands on
    (i,) = raw["interfaces"]
    assert sorted(i["between"]) == ["floor", "soc"]
    assert i["contact"]["R_m2K_per_W"] == pytest.approx(0.5 * 400 * MM**2)
    # mounted on z- at the floor's underside: the domain starts there, no open face
    assert raw["geometry"]["domain"]["min_m"][2] == 0
    assert raw["boundaries"]["open_faces"]["where"]["domain"] == ["x-", "x+", "y-", "y+", "z+"]
    assert raw["boundaries"]["mounting"]["condition"] == {"type": "wall", "emissivity": 0.9}
    assert raw["physics"]["radiation"] == {"model": "fvDOM"}
    assert raw["physics"]["gravity_m_per_s2"] == [0, 0, -9.81]
    assert raw["run"]["parallel"] == {"processes": 4} and raw["run"]["iterations"] == 3000
    # cut plots through the chip (the only heat): its centre, 1 um off
    planes = raw["plots"]["planes"]
    assert [(p["name"], p["normal"]) for p in planes] == [
        ("soc_x", "x"), ("soc_y", "y"), ("soc_z", "z")]  # fmt: skip
    assert [p["at_m"] for p in planes] == pytest.approx([0.050001, 0.040001, 0.003501])
    # the facts for the add-in
    facts = json.loads((tmp_path / "geometry" / "facts.json").read_text(encoding="utf-8"))
    assert {b["name"] for b in facts["bodies"]} == set(BODIES)
    (c,) = [c for c in facts["contacts"] if set(c["between"]) == {"chip", "floor"}]
    assert c["area_m2"] == pytest.approx(400 * MM**2, rel=0.01)
    assert facts["library"]["copper"]["k_W_per_mK"] > 0 and "air" not in facts["library"]
    # it validates and builds
    loaded, base = load_config(config)
    case = get_recipe("cht-steady").generate(
        loaded, tmp_path / "case", git={"commit": "0" * 40, "dirty": False}, base_dir=base
    )
    assert (case / "Allrun").is_file()


def test_choices_without_plots(tmp_path):
    config, _ = import_with(tmp_path, {**FULL, "plots": False})
    assert "plots" not in yaml.safe_load(config.read_text(encoding="utf-8"))


def test_choices_walls_on_domain_faces(tmp_path):
    """`boundaries`: a domain face as a still wall where the domain is, adiabatic or at a
    temperature, each its own boundary; the faces not listed stay open."""
    walls = {
        "x+": {"type": "wall", "T_degC": 30, "note": "chassis"},
        "y-": {"type": "wall", "emissivity": 0.2},
        "y+": {"type": "open"},
    }
    config, output = import_with(tmp_path, {**FULL, "boundaries": walls})
    assert "0 TODO" in output
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    b = raw["boundaries"]
    assert b["open_faces"]["where"]["domain"] == ["x-", "y+", "z+"]
    assert b["wall_x_plus"] == {
        "where": {"domain": "x+"},
        "condition": {"type": "wall", "T_degC": 30, "emissivity": 0.85},  # the default
    }
    assert b["wall_y_minus"]["condition"] == {"type": "wall", "emissivity": 0.2}
    assert b["mounting"]["where"] == {"domain": "z-"}
    loaded, base = load_config(config)
    assert loaded["boundaries"]["wall_x_plus"]["condition"]["T_degC"] == 30
    case = get_recipe("cht-steady").generate(
        loaded, tmp_path / "case", git={"commit": "0" * 40, "dirty": False}, base_dir=base
    )
    assert (case / "Allrun").is_file()


def test_choices_wall_without_emissivity_is_a_todo(tmp_path):
    no_default = {**FULL, "default_emissivity": None,
                  "bodies": {k: {**v, "emissivity": 0.9} for k, v in FULL["bodies"].items()},
                  "boundaries": {"x+": {"type": "wall"}}}  # fmt: skip
    config, output = import_with(tmp_path, no_default)
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    assert raw["boundaries"]["wall_x_plus"]["condition"]["emissivity"] == "TODO"


@pytest.mark.parametrize(
    "boundaries, message",
    [
        ({"z-": {"type": "wall"}}, "it is the mounting face"),
        ({f: {"type": "wall"} for f in ("x-", "x+", "y-", "y+", "z+")}, "no domain face is open"),
        ({"x+": {"type": "open", "T_degC": 20}}, "an open face takes no"),
        ({"q+": {"type": "wall"}}, "q+"),
    ],
)
def test_choices_boundaries_rejected(boundaries, message):
    from foamtools.geometry.choices import Choices

    with pytest.raises(ValueError, match=message):
        Choices.model_validate({"mounting": {"face": "z-"}, "boundaries": boundaries})


def test_choices_title_names_the_study_not_the_config(tmp_path):
    """The add-in's study name (several studies per configuration) is read, not rendered."""
    config, output = import_with(tmp_path, {**FULL, "title": "Rev B filler"})
    assert "0 TODO" in output
    titled = config.read_text(encoding="utf-8")
    config, _ = import_with(tmp_path, FULL)
    assert config.read_text(encoding="utf-8") == titled


def test_choices_named_surface_gives_its_emissivity(tmp_path):
    """A body's `surface` (one of `surfaces`) renders as that emissivity, named."""
    bodies = {**FULL["bodies"], "chip": {**FULL["bodies"]["chip"], "emissivity": None,
                                          "surface": "Solder mask"}}  # fmt: skip
    named = {**FULL, "surfaces": {"Solder mask": 0.9, "unused": 0.1}, "bodies": bodies}
    config, output = import_with(tmp_path, named)
    assert "0 TODO" in output
    text = config.read_text(encoding="utf-8")
    assert "    emissivity: 0.9   # Solder mask" in text
    config, _ = import_with(tmp_path, FULL)  # the same emissivity given as a number
    assert config.read_text(encoding="utf-8") == text.replace("   # Solder mask", "")


def test_choices_surface_must_be_named_and_alone(tmp_path):
    chip = FULL["bodies"]["chip"]
    _, output = import_with(tmp_path, {**FULL, "bodies": {"chip": {**chip, "surface": "x"}}},
                            code=1)  # fmt: skip
    assert "emissivity or surface, not both" in output
    unknown = {**chip, "emissivity": None, "surface": "Gold"}
    _, output = import_with(tmp_path, {**FULL, "bodies": {"chip": unknown}}, code=1)
    assert "bodies.chip.surface 'Gold': not one of surfaces" in output
    for bad in ("a # b", "two\nlines", " padded", ""):  # the config names it in a comment
        _, output = import_with(tmp_path, {**FULL, "surfaces": {bad: 0.5}}, code=1)
        assert "surfaces." in output


def test_choices_equation_goals_are_not_in_the_config(tmp_path):
    goal = {"name": "Tj", "expression": "T_max_soc + 0.5 * Q_soc_to_floor", "unit": "K"}
    config, output = import_with(tmp_path, {**FULL, "equation_goals": [goal]})
    assert "0 TODO" in output
    with_goal = config.read_text(encoding="utf-8")
    config, _ = import_with(tmp_path, FULL)
    assert config.read_text(encoding="utf-8") == with_goal
    _, output = import_with(tmp_path, {**FULL, "equation_goals": [{"name": "Tj"}]}, code=1)
    assert "equation_goals.0.expression" in output


def test_choices_left_out_bodies_and_stale_stls(tmp_path):
    config, _ = import_with(tmp_path, {})
    assert (tmp_path / "geometry" / "roof.stl").is_file()
    first = config.read_text(encoding="utf-8")
    config, output = import_with(tmp_path, {"exclude": ["roof", "gone"]})
    assert not (tmp_path / "geometry" / "roof.stl").exists()  # the earlier import's
    assert "removed roof.stl" in output
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    assert "roof" not in raw["regions"] and "inner_air" not in raw["regions"]  # open now
    previous = config.with_name("box.yaml.previous")
    assert previous.read_text(encoding="utf-8") == first


def test_choices_missing_emissivity_is_todo(tmp_path):
    config, output = import_with(tmp_path, {"description": "x", "radiation": True},
                                 materials={})  # fmt: skip
    assert f"{len(BODIES)} TODO" in output  # an emissivity per body
    assert (
        yaml.safe_load(config.read_text(encoding="utf-8"))["regions"]["chip"]["emissivity"]
        == "TODO"
    )


@pytest.mark.parametrize(
    "choices, message",
    [
        ({"bodies": {"chip": {"material": "unobtainium"}}}, "bodies.chip.material"),
        ({"contacts": [{"between": ["chip", "roof"], "R_K_per_W": 1}]}, "don't touch"),
        ({"bodies": {"chip": {"region": "floor"}}}, "taken"),
        ({"contacts": [{"between": ["chip", "floor"]}]}, "R_K_per_W or R_m2K_per_W"),
        ({"bodies": {"chip": {"emissivity": 2}}}, "bodies.chip.emissivity"),
        ({"gravity": "down"}, "the way down"),
        ({"domain": {"min_m": [0, 0, 1], "max_m": [1, 1, 0]}}, "min_m must be below"),
    ],
)
def test_choices_errors_name_the_key(tmp_path, choices, message):
    _, output = import_with(tmp_path, choices, code=1)
    assert message in output


def test_choices_warn_of_unknown_bodies_and_refuse_gravity_option(tmp_path):
    _, output = import_with(tmp_path, {"bodies": {"lid": {"power_W": 1}}})
    assert "bodies.lid: no such body" in output
    src = tmp_path / "export"
    args = ["geometry", "import", str(src), "--out", str(tmp_path / "g"), "--config",
            str(tmp_path / "c.yaml"), "--choices", str(tmp_path / "project" / "box.choices.json"),
            "--gravity", "-z"]  # fmt: skip
    result = runner.invoke(app, args)
    assert result.exit_code == 1 and "come from the choices file" in result.output


def test_choices_domain(tmp_path):
    box_domain = {"min_m": [-0.1, -0.1, -0.1], "max_m": [0.2, 0.2, 0.3]}
    config, _ = import_with(tmp_path, {"domain": box_domain})
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    assert raw["geometry"]["domain"] == box_domain


def test_choices_domain_with_a_mounting_face(tmp_path):
    """A chosen box (as Flow Simulation's, which takes in the wall body below) keeps its
    other faces; the mounting face still sits at the bodies."""
    box_domain = {"min_m": [-0.1, -0.1, -0.1], "max_m": [0.2, 0.2, 0.3]}
    config, _ = import_with(tmp_path, {"domain": box_domain, "mounting": {"face": "z-"}})
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    assert raw["geometry"]["domain"] == {"min_m": [-0.1, -0.1, 0], "max_m": [0.2, 0.2, 0.3]}


# -- faces with their own emissivity (choices `faces`; cht-steady 0.16.0 face groups) ----

# box()'s triangles two per face, in this order (the export records runs like these)
BOX_FACES = ["z-", "z+", "y-", "x+", "y+", "x-"]


def export_with_faces(folder, bodies=BODIES):
    export(folder, bodies)
    path = folder / "cad_export.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    for entry in manifest["bodies"]:
        tris = bodies[entry["name"]]
        entry["faces"] = [{"area_m2": draft.area(tris[k : k + 2]), "triangles": 2}
                          for k in range(0, 12, 2)]  # fmt: skip
    path.write_text(json.dumps(manifest), encoding="utf-8")


def _face(body, which, **setting):
    """A face choice as the add-in writes it: area and a point inside the face."""
    tris = BODIES[body][2 * BOX_FACES.index(which) : 2 * BOX_FACES.index(which) + 2]
    pts = np.array([p for t in tris for p in t])
    return {"body": body, "area_m2": draft.area(tris), "point_m": list(pts.mean(0)), **setting}


def test_choices_faces_become_named_groups(tmp_path):
    from foamtools.geometry.stl import read_stl, read_stl_groups

    export_with_faces(tmp_path / "export")
    chosen = {
        **FULL,
        "surfaces": {"Solder mask": 0.9},
        "faces": [_face("chip", "z+", surface="Solder mask"),
                  _face("floor", "z+", emissivity=0.12),
                  _face("floor", "x-", emissivity=0.12)],
    }  # fmt: skip
    config, output = import_with(tmp_path, chosen)
    assert "0 TODO" in output, output
    chip = read_stl_groups(tmp_path / "geometry" / "chip.stl")
    assert {k: len(v) for k, v in chip.items()} == {"solder_mask": 2, "rest": 10}
    assert sorted(sum(chip.values(), [])) == sorted(read_stl(tmp_path / "export" / "chip.stl"))
    floor = read_stl_groups(tmp_path / "geometry" / "floor.stl")
    assert {k: len(v) for k, v in floor.items()} == {"emissivity_0_12": 4, "rest": 8}
    roof = read_stl_groups(tmp_path / "geometry" / "roof.stl")
    assert list(roof) == ["roof"]  # no faces chosen: written as before
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    assert raw["regions"]["soc"]["faces"] == {"solder_mask": {"emissivity": 0.9}}
    assert raw["regions"]["soc"]["emissivity"] == 0.9  # the body's own, for its other faces
    assert raw["regions"]["floor"]["faces"] == {"emissivity_0_12": {"emissivity": 0.12}}
    assert "      solder_mask: { emissivity: 0.9 }   # Solder mask: 1 face" in config.read_text()
    loaded, base = load_config(config)
    case = get_recipe("cht-steady").generate(
        loaded, tmp_path / "case", git={"commit": "0" * 40, "dirty": False}, base_dir=base
    )
    assert "useFaceZones" in (case / "Allrun").read_text()
    assert (case / "constant" / "triSurface" / "soc_solder_mask.stl").is_file()


def test_choices_faces_not_found_are_todo(tmp_path):
    export_with_faces(tmp_path / "export")
    moved = _face("chip", "z+", emissivity=0.5)
    moved["point_m"] = [p + 0.01 for p in moved["point_m"]]  # nowhere on the chip
    resized = _face("chip", "x-", emissivity=0.5)
    resized["area_m2"] *= 1.05  # the face has changed
    gone = _face("roof", "z+", emissivity=0.5)
    config, output = import_with(tmp_path, {**FULL, "faces": [moved, resized, gone],
                                            "exclude": ["roof"]})  # fmt: skip
    assert "2 TODO" in output
    text = config.read_text(encoding="utf-8")
    assert "unmatched_1: { emissivity: TODO }" in text and "unmatched_2" in text
    assert "no face of it there has that area at that point" in text
    assert "choices: faces of roof: no such body imported; ignored" in output


def test_choices_face_on_an_edge_goes_by_area_and_alt_point(tmp_path):
    from foamtools.geometry.stl import read_stl_groups

    export_with_faces(tmp_path / "export")
    edge = _face("chip", "z+", emissivity=0.5)
    edge["point_m"] = [50 * MM, 30 * MM, 5 * MM]  # on the top's edge with the y- side
    alt = _face("floor", "z+", emissivity=0.3)
    alt["point_alt_m"], alt["point_m"] = alt["point_m"], [1.0, 1.0, 1.0]  # in another space
    import_with(tmp_path, {**FULL, "faces": [edge, alt]})
    chip = read_stl_groups(tmp_path / "geometry" / "chip.stl")
    tris = BODIES["chip"]
    assert chip["emissivity_0_5"] == tris[2:4]  # the top, not the side it borders
    floor = read_stl_groups(tmp_path / "geometry" / "floor.stl")
    assert floor["emissivity_0_3"] == BODIES["floor"][2:4]


def test_choices_faces_without_faces_in_the_export_are_todo(tmp_path):
    config, output = import_with(tmp_path, {**FULL, "faces": [_face("chip", "z+", emissivity=0.5)]})
    assert "1 TODO" in output
    assert "the export has no faces for it" in config.read_text(encoding="utf-8")


def _ref(body, which):
    f = _face(body, which)
    return {k: f[k] for k in ("body", "area_m2", "point_m")}


def test_choices_sources_share_power_by_area(tmp_path):
    """A surface heat source's W shared among its faces by area; a face with an
    emissivity and a source makes one group with both (cht-steady 0.17.0)."""
    from foamtools.geometry.stl import read_stl_groups

    export_with_faces(tmp_path / "export")
    chosen = {
        **FULL,
        "surfaces": {"Solder mask": 0.9},
        "faces": [_face("chip", "z+", surface="Solder mask")],
        "sources": {"Pad": {"power_W": 4.6, "faces": [_ref("chip", "z+"), _ref("chip", "x-")]},
                    "film": {"power_W": 1.0, "faces": [_ref("floor", "z-")]}},
    }  # fmt: skip
    config, output = import_with(tmp_path, chosen)
    assert "0 TODO" in output, output
    chip = read_stl_groups(tmp_path / "geometry" / "chip.stl")
    assert {k: len(v) for k, v in chip.items()} == {
        "solder_mask_source_pad": 2, "source_pad": 2, "rest": 8,
    }  # fmt: skip
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    # top 20 x 20 mm, side 20 x 3 mm: 400 and 60 of 460 mm2
    assert raw["regions"]["soc"]["faces"] == {
        "solder_mask_source_pad": {"emissivity": 0.9, "power_W": pytest.approx(4.0)},
        "source_pad": {"power_W": pytest.approx(0.6)},
    }
    assert raw["regions"]["soc"]["heat_sources"] == [{"power_W": 2.5}]  # the body's own
    assert raw["regions"]["floor"]["faces"] == {"source_film": {"power_W": 1.0}}
    assert raw["plots"]["planes"][0]["name"] == "soc_x"  # 2.5 + 4.6 W, the floor 1 W
    text = config.read_text(encoding="utf-8")
    assert "source_pad: { power_W: 0.6 }   # source Pad of 4.6 W: 1 face" in text
    assert "source_film: { power_W: 1 }   # source film: 1 face" in text
    loaded, base = load_config(config)
    cfg = get_recipe("cht-steady").validate(copy.deepcopy(loaded))
    assert cfg.total_power_W == pytest.approx(2.5 + 4.6 + 1.0)
    case = get_recipe("cht-steady").generate(
        loaded, tmp_path / "case", git={"commit": "0" * 40, "dirty": False}, base_dir=base
    )
    options = FoamFile(case / "system" / "soc" / "fvOptions")
    assert set(options) >= {"soc_heat", "soc_source_pad_heat", "soc_solder_mask_source_pad_heat"}
    assert (case / "system" / "floor" / "topoSetDict").is_file()


def test_choices_sources_without_radiation_and_lost_faces(tmp_path):
    """Without radiation only the power is written; a source's face not found keeps its
    share as a TODO."""
    export_with_faces(tmp_path / "export")
    gone = _ref("chip", "y-")
    gone["point_m"] = [p + 0.01 for p in gone["point_m"]]
    chosen = {
        **FULL, "radiation": False,
        "faces": [_face("chip", "z+", emissivity=0.5)],
        "sources": {"pad": {"power_W": 2.0, "faces": [_ref("chip", "z+"), gone]}},
    }  # fmt: skip
    config, output = import_with(tmp_path, chosen)
    assert "1 TODO" in output, output
    raw_text = config.read_text(encoding="utf-8")
    assert (
        "emissivity_0_5_source_pad: { power_W: 1.7391304 }   # source pad of 2 W: 1 face"
        in raw_text
    )
    assert "unmatched_1: { power_W: TODO }   # a face picked in the CAD (source pad, " in raw_text


def test_choices_source_names(tmp_path):
    """A source named source1 makes the group source1, not source_source1; a surface
    whose key reads like a source's gets a name of its own (two settings, two groups)."""
    from foamtools.geometry.faces import source_name
    from foamtools.geometry.stl import read_stl_groups

    assert source_name("source1") == "source1"
    assert source_name("Source 2") == "source_2"
    assert source_name("Pad") == "source_pad"
    assert source_name("resource") == "source_resource"
    export_with_faces(tmp_path / "export")
    chosen = {
        **FULL,
        "surfaces": {"Source 1": 0.3},
        "faces": [_face("chip", "x-", surface="Source 1")],
        "sources": {"source_1": {"power_W": 2.0, "faces": [_ref("chip", "z+")]}},
    }  # fmt: skip
    config, output = import_with(tmp_path, chosen)
    assert "0 TODO" in output, output
    chip = read_stl_groups(tmp_path / "geometry" / "chip.stl")
    assert {k: len(v) for k, v in chip.items()} == {"source_1": 2, "source_1_2": 2, "rest": 8}
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    groups = raw["regions"]["soc"]["faces"]
    assert sorted(groups.values(), key=str) == sorted(
        [{"emissivity": 0.3}, {"power_W": 2.0}], key=str
    )


@pytest.mark.parametrize(
    "sources, message",
    [
        ({"pad": {"power_W": 0, "faces": []}}, "sources.pad.power_W"),
        ({"pad": {"power_W": 1, "faces": []}}, "sources.pad.faces"),
        ({"1pad": {"power_W": 1, "faces": [{"body": "chip", "area_m2": 1, "point_m": [0, 0, 0]}]}},
         "sources.1pad"),
    ],
)  # fmt: skip
def test_choices_bad_sources_are_rejected(tmp_path, sources, message):
    _, output = import_with(tmp_path, {**FULL, "sources": sources}, code=1)
    assert message in output, output


def test_point_triangle_distance_matches_sampling():
    from foamtools.geometry.faces import point_triangle_distance

    rng = np.random.default_rng(7)
    t = rng.normal(size=(40, 3, 3))
    u, v = np.meshgrid(np.linspace(0, 1, 121), np.linspace(0, 1, 121))
    keep = u + v <= 1
    u, v = u[keep], v[keep]
    for p in rng.normal(scale=2, size=(25, 3)):
        got = point_triangle_distance(p, t)
        for k in range(len(t)):
            a, b, c = t[k]
            samples = a + np.outer(u, b - a) + np.outer(v, c - a)
            brute = np.linalg.norm(samples - p, axis=1).min()
            assert got[k] <= brute + 1e-12  # the true minimum is at most the sampled one
            assert got[k] == pytest.approx(brute, abs=0.05 * np.ptp(t[k]) + 1e-9)


def test_choices_surface_goals(tmp_path):
    """A surface goal's faces become groups with its `goal` (beside a source on one of
    them: a group per setting), and the case reports T_mean_/T_max_/Q_<goal>."""
    from foamtools.config.load import load_config
    from foamtools.geometry.stl import read_stl_groups
    from foamtools.recipes import get_recipe

    export_with_faces(tmp_path / "export")
    lost = {**_ref("chip", "y+"), "area_m2": 2 * _ref("chip", "y+")["area_m2"]}
    chosen = {
        **FULL,
        "sources": {"pad": {"power_W": 1.0, "faces": [_ref("chip", "z+")]}},
        "surface_goals": {"Chip_top": {"faces": [_ref("chip", "z+"), _ref("chip", "x-"), lost]}},
    }  # fmt: skip
    config, output = import_with(tmp_path, chosen)
    assert "0 TODO" in output, output
    assert "surface_goals.Chip_top.faces.2 (chip)" in output and "pick it again" in output
    chip = read_stl_groups(tmp_path / "geometry" / "chip.stl")
    assert {k: len(v) for k, v in chip.items()} == {
        "chip_top": 2, "source_pad_chip_top": 2, "rest": 8
    }  # fmt: skip
    text = config.read_text(encoding="utf-8")
    assert "chip_top: { goal: chip_top }   # goal chip_top: 1 face" in text
    raw = yaml.safe_load(text)
    assert raw["regions"]["soc"]["faces"] == {
        "chip_top": {"goal": "chip_top"},
        "source_pad_chip_top": {"power_W": 1.0, "goal": "chip_top"},
    }
    cfg = get_recipe("cht-steady").validate(load_config(config)[0])
    names = {o.name for o in get_recipe("cht-steady").outputs(cfg)}
    assert {"T_mean_chip_top", "T_max_chip_top", "Q_chip_top"} <= names


@pytest.mark.parametrize(
    "goals, message",
    [
        ({"g": {"faces": []}}, "surface_goals.g.faces"),
        ({"g": {"faces": [_ref("chip", "z+"), _ref("floor", "z+")]}}, "on chip, floor"),
        ({"Top": {"faces": [_ref("chip", "z+")]}, "top": {"faces": [_ref("chip", "x-")]}},
         "named like Top"),
    ],
)  # fmt: skip
def test_choices_bad_surface_goals_are_rejected(tmp_path, goals, message):
    config, output = import_with(tmp_path, {**FULL, "surface_goals": goals}, code=1)
    assert message in output, output


# -- two-resistor components (choices `components`; cht-steady 0.21.0) ------------------


def test_choices_component_renders_two_resistor(tmp_path):
    """A chip as Flow Simulation's two-resistor component: its top and bottom faces as
    groups, the junction material, theta x each group's area as the resistance layers
    of the built case, and the component's power over the body's."""
    from foamlib import FoamFieldFile

    from foamtools.geometry.stl import read_stl_groups

    export_with_faces(tmp_path / "export")
    chosen = {
        **FULL,
        "contacts": [],
        "faces": [_face("chip", "z+", emissivity=0.5)],  # dropped: the component's top
        "components": {"CPU": {"body": "chip", "theta_jc_K_per_W": 0.5,
                               "theta_jb_K_per_W": 4.0, "power_W": 3.0,
                               "top": [_ref("chip", "z+")], "bottom": [_ref("chip", "z-")]}},
    }  # fmt: skip
    config, output = import_with(tmp_path, chosen)
    assert "0 TODO" in output, output
    assert "the emissivity chosen on this face of chip is dropped" in output
    assert "bodies.chip.power_W: the body is the component CPU" in output
    chip = read_stl_groups(tmp_path / "geometry" / "chip.stl")
    assert {k: len(v) for k, v in chip.items()} == {"cpu_bottom": 2, "cpu_top": 2, "rest": 8}
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    soc = raw["regions"]["soc"]
    assert soc["material"] == draft.JUNCTION
    assert raw["materials"][draft.JUNCTION]["k_W_per_mK"] == draft.JUNCTION_K
    assert soc["heat_sources"] == [{"power_W": 3.0}]
    assert soc["faces"] == {"cpu_bottom": {}, "cpu_top": {}}
    assert soc["two_resistor"] == {"theta_jc_K_per_W": 0.5, "theta_jb_K_per_W": 4.0,
                                   "top": "cpu_top", "bottom": "cpu_bottom"}  # fmt: skip
    loaded, base = load_config(config)
    case = get_recipe("cht-steady").generate(
        loaded, tmp_path / "case", git={"commit": "0" * 40, "dirty": False}, base_dir=base
    )
    T = FoamFieldFile(case / "0.orig" / "soc" / "T").boundary_field
    top = T["soc_cpu_top_soc_to_floor"]  # every zone's piece on every interface
    assert list(top["thicknessLayers"]) == pytest.approx([0.5 * 400e-6])  # 20 x 20 mm
    bottom = T["soc_cpu_bottom_soc_to_floor"]
    assert list(bottom["thicknessLayers"]) == pytest.approx([4.0 * 400e-6])
    assert T["soc_to_floor"]["type"] == "zeroGradient"


def test_choices_component_face_not_found_is_todo(tmp_path):
    export_with_faces(tmp_path / "export")
    gone = _ref("chip", "z-")
    gone["point_m"] = [p + 0.01 for p in gone["point_m"]]
    chosen = {**FULL, "contacts": [],
              "components": {"cpu": {"body": "chip", "theta_jc_K_per_W": 0.5,
                                     "theta_jb_K_per_W": 4.0, "top": [_ref("chip", "z+")],
                                     "bottom": [gone]}}}  # fmt: skip
    config, output = import_with(tmp_path, chosen)
    assert "1 TODO" in output, output
    text = config.read_text(encoding="utf-8")
    assert "top: cpu_top, bottom: TODO }   # component cpu; a face picked in the CAD" in text


@pytest.mark.parametrize(
    "components, extra, message",
    [
        (
            {
                "a": {
                    "body": "chip",
                    "theta_jc_K_per_W": 1,
                    "theta_jb_K_per_W": 1,
                    "top": [],
                    "bottom": [],
                }
            },
            {},
            "at least 1",
        ),  # fmt: skip
        (
            {
                "a": {
                    "body": "chip",
                    "theta_jc_K_per_W": 1,
                    "theta_jb_K_per_W": 1,
                    "top": [{"body": "floor", "area_m2": 1e-4, "point_m": [0, 0, 0]}],
                    "bottom": [{"body": "chip", "area_m2": 1e-4, "point_m": [0, 0, 0]}],
                }
            },
            {},
            "not floor",
        ),  # fmt: skip
        (
            {
                "a": {
                    "body": "chip",
                    "theta_jc_K_per_W": 1,
                    "theta_jb_K_per_W": 1,
                    "top": [{"body": "chip", "area_m2": 1e-4, "point_m": [0, 0, 0]}],
                    "bottom": [{"body": "chip", "area_m2": 1e-4, "point_m": [0, 0, 0]}],
                }
            },
            {"contacts": [{"between": ["chip", "floor"], "R_K_per_W": 1}]},
            "its resistances",
        ),
    ],
)
def test_choices_bad_components_are_rejected(tmp_path, components, extra, message):
    _, output = import_with(tmp_path, {**FULL, **extra, "components": components}, code=1)
    assert message in output


def test_choices_outer_wall_renders_h_on_its_faces(tmp_path):
    """Flow Simulation's outer wall with a heat transfer coefficient on picked faces: a
    group with h and the outside fluid's temperature (cht-steady 0.22.0), the built
    case's solid side an externalWallHeatFluxTemperature, the other side adiabatic."""
    from foamlib import FoamFieldFile

    from foamtools.geometry.stl import read_stl_groups

    export_with_faces(tmp_path / "export")
    chosen = {
        **FULL,
        "faces": [_face("roof", "z+", emissivity=0.3)],  # beside the wall: a face of its own
        "materials": {"die": {"k_W_per_mK": 150, "rho_kg_per_m3": 2330}},  # isotropic
        "outer_walls": {"Cold_plate": {"h_W_per_m2K": 500.0, "T_degC": 30.0,
                                       "faces": [_ref("chip", "z-")], "note": "a liquid loop"}},
    }  # fmt: skip
    config, output = import_with(tmp_path, chosen)
    assert "0 TODO" in output, output
    chip = read_stl_groups(tmp_path / "geometry" / "chip.stl")
    assert {k: len(v) for k, v in chip.items()} == {"cold_plate": 2, "rest": 10}
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    assert raw["regions"]["soc"]["faces"]["cold_plate"] == {
        "h_W_per_m2K": 500.0, "T_ambient_degC": 30.0}  # fmt: skip
    assert "# outer wall Cold_plate: 1 face" in config.read_text(encoding="utf-8")
    loaded, base = load_config(config)
    case = get_recipe("cht-steady").generate(
        loaded, tmp_path / "case", git={"commit": "0" * 40, "dirty": False}, base_dir=base
    )
    T = FoamFieldFile(case / "0.orig" / "soc" / "T").boundary_field
    assert T["soc_cold_plate_soc_to_floor"]["type"] == "externalWallHeatFluxTemperature"
    assert T["soc_cold_plate_soc_to_floor"]["Ta"][1] == pytest.approx(303.15)
    Tf = FoamFieldFile(case / "0.orig" / "floor" / "T").boundary_field
    assert Tf["soc_cold_plate_floor_to_soc"]["type"] == "zeroGradient"


def test_choices_outer_wall_face_not_found_is_todo(tmp_path):
    export_with_faces(tmp_path / "export")
    gone = _ref("chip", "z-")
    gone["point_m"] = [p + 0.01 for p in gone["point_m"]]
    chosen = {**FULL, "outer_walls": {"plate": {"h_W_per_m2K": 500.0, "T_degC": 30.0,
                                                "faces": [gone]}}}  # fmt: skip
    config, output = import_with(tmp_path, chosen)
    assert "1 TODO" in output, output
    assert (
        "{ h_W_per_m2K: TODO, T_ambient_degC: TODO }   # a face picked in the CAD (outer "
        "wall plate" in config.read_text(encoding="utf-8")
    )


def test_choices_domain_wall_with_h_is_convective(tmp_path):
    chosen = {
        **FULL,
        "radiation": False,
        "mounting": None,
        "boundaries": {"x+": {"type": "wall", "T_degC": 20.0, "h_W_per_m2K": 15.0}},
    }
    config, output = import_with(tmp_path, chosen)
    assert "0 TODO" in output, output
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    walls = [b for b in raw["boundaries"].values() if b["where"] == {"domain": "x+"}]
    assert walls[0]["condition"] == {"type": "convective", "h_W_per_m2K": 15.0,
                                     "T_ambient_degC": 20.0}  # fmt: skip
    assert "cooled by h 15 W/(m2 K) to 20 degC" in config.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "change, message",
    [
        ({"boundaries": {"x+": {"type": "wall", "h_W_per_m2K": 15.0}}}, "needs T_degC"),
        ({"boundaries": {"x+": {"type": "open", "h_W_per_m2K": 15.0}}}, "open face takes"),
        (
            {"boundaries": {"x+": {"type": "wall", "T_degC": 2, "h_W_per_m2K": 15.0}}},
            "isn't supported with radiation",
        ),
        ({"outer_walls": {"p": {"h_W_per_m2K": 5.0, "T_degC": 20.0, "faces": []}}}, "at least 1"),
        ({"outer_walls": {"p": {"h_W_per_m2K": 0, "T_degC": 20.0, "faces": []}}}, "greater than 0"),
    ],
)
def test_choices_bad_outer_walls_are_rejected(change, message):
    from foamtools.geometry.choices import Choices

    with pytest.raises(ValueError, match=message):
        Choices.model_validate({**FULL, **change})


def test_choices_inlets_on_domain_faces(tmp_path):
    chosen = {
        **FULL,
        "radiation": False,
        "mounting": None,
        "boundaries": {
            "x-": {"type": "inlet", "velocity_m_per_s": 0.5, "T_degC": 20.0},
            "x+": {"type": "inlet", "mass_flow_kg_per_s": 0.002},
        },
    }
    config, output = import_with(tmp_path, chosen)
    assert "0 TODO" in output, output
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    assert raw["boundaries"]["inlet_x_minus"] == {
        "where": {"domain": "x-"},
        "condition": {"type": "velocity_inlet", "speed_m_per_s": 0.5, "T_degC": 20.0},
    }
    assert raw["boundaries"]["inlet_x_plus"]["condition"] == {
        "type": "mass_flow_inlet", "mass_flow_kg_per_s": 0.002,
        "T_degC": FULL.get("ambient_degC", 25.0),
    }  # fmt: skip
    assert "x-" not in raw["boundaries"]["open_faces"]["where"]["domain"]
    assert "x+" not in raw["boundaries"]["open_faces"]["where"]["domain"]


def test_choices_fan_on_a_domain_face(tmp_path):
    """cht-steady 0.24.0: Flow Simulation's External Inlet Fan, rendered as fan_inlet."""
    chosen = {
        **FULL,
        "radiation": False,
        "mounting": None,
        "boundaries": {
            "y-": {"type": "fan", "curve_m3_per_s_Pa": [[0, 30], [0.01, 20], [0.02, 0]],
                   "note": "case fan"},
        },
    }  # fmt: skip
    config, output = import_with(tmp_path, chosen)
    assert "0 TODO" in output, output
    text = config.read_text(encoding="utf-8")
    assert "an external inlet fan drawing ambient air in (case fan)" in text
    raw = yaml.safe_load(text)
    assert raw["boundaries"]["fan_y_minus"] == {
        "where": {"domain": "y-"},
        "condition": {"type": "fan_inlet", "curve_m3_per_s_Pa": [[0, 30], [0.01, 20], [0.02, 0]]},
    }
    assert "y-" not in raw["boundaries"]["open_faces"]["where"]["domain"]


@pytest.mark.parametrize(
    "change, message",
    [
        ({"boundaries": {"x+": {"type": "fan"}}}, "takes curve_m3_per_s_Pa"),
        (
            {
                "boundaries": {
                    "x+": {"type": "fan", "curve_m3_per_s_Pa": [[0, 1], [1, 0]], "T_degC": 30}
                }
            },
            "takes no T_degC",
        ),  # fmt: skip
        (
            {"boundaries": {"x+": {"type": "open", "curve_m3_per_s_Pa": [[0, 1], [1, 0]]}}},
            "for a fan",
        ),
        (
            {"boundaries": {"x+": {"type": "fan", "curve_m3_per_s_Pa": [[0, 1], [1, 0]]}}},
            "with radiation",
        ),
    ],
)
def test_choices_bad_fans_are_rejected(change, message):
    from foamtools.geometry.choices import Choices

    with pytest.raises(ValueError, match=message):
        Choices.model_validate({**FULL, "radiation": True, **change})


@pytest.mark.parametrize(
    "change, message",
    [
        ({"boundaries": {"x+": {"type": "inlet"}}}, "one of velocity_m_per_s"),
        (
            {
                "boundaries": {
                    "x+": {"type": "inlet", "velocity_m_per_s": 1, "mass_flow_kg_per_s": 1e-3}
                }
            },
            "one of velocity_m_per_s",
        ),  # fmt: skip
        ({"boundaries": {"x+": {"type": "wall", "velocity_m_per_s": 1}}}, "are for an inlet"),
        (
            {"boundaries": {"x+": {"type": "inlet", "velocity_m_per_s": 1, "emissivity": 0.5}}},
            "takes no emissivity",
        ),
        ({"boundaries": {"x+": {"type": "inlet", "velocity_m_per_s": 1}}}, "with radiation"),
    ],
)
def test_choices_bad_inlets_are_rejected(change, message):
    from foamtools.geometry.choices import Choices

    with pytest.raises(ValueError, match=message):
        Choices.model_validate({**FULL, "radiation": True, **change})


def test_choices_perforated_plates_on_open_faces_and_fans(tmp_path):
    """cht-steady 0.25.0: Flow Simulation's Perforated Plate (Complex holes, a loss
    coefficient) on an open face and on a fan; the other open faces stay together."""
    chosen = {
        **FULL,
        "radiation": False,
        "mounting": None,
        "boundaries": {
            "y+": {"type": "open", "perforated_loss_coefficient": 3.2, "note": "vent"},
            "y-": {"type": "fan", "curve_m3_per_s_Pa": [[0, 30], [0.02, 0]],
                   "perforated_loss_coefficient": 1.5},
        },
    }  # fmt: skip
    config, output = import_with(tmp_path, chosen)
    assert "0 TODO" in output, output
    text = config.read_text(encoding="utf-8")
    assert "open, behind a perforated plate (vent)" in text
    raw = yaml.safe_load(text)
    assert raw["boundaries"]["open_y_plus"] == {
        "where": {"domain": "y+"},
        "condition": {"type": "open", "perforated_plate": {"loss_coefficient": 3.2}},
    }
    assert raw["boundaries"]["fan_y_minus"]["condition"] == {
        "type": "fan_inlet",
        "curve_m3_per_s_Pa": [[0, 30], [0.02, 0]],
        "perforated_plate": {"loss_coefficient": 1.5},
    }
    assert "y+" not in raw["boundaries"]["open_faces"]["where"]["domain"]


def test_choices_plate_on_a_wall_is_rejected():
    from foamtools.geometry.choices import Choices

    with pytest.raises(ValueError, match="for an open face or a fan"):
        Choices.model_validate(
            {**FULL, "boundaries": {"x+": {"type": "wall", "perforated_loss_coefficient": 2}}}
        )


def test_choices_heat_pipe_renders_its_material_and_resistance(tmp_path):
    """Flow Simulation's Heat Pipe (help t/5x.html): the body at k 50000, its Effective
    Thermal Resistance (K/W) over its heat-in contacts (here the floor: 2 x 80 mm)."""
    chosen = {
        **FULL,
        "heat_pipes": {
            "hp1": {"body": "wall_xm", "heat_in": ["floor"], "R_K_per_W": 2, "note": "sintered"}
        },
    }
    config, output = import_with(tmp_path, chosen)
    assert "0 TODO" in output, output
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    assert raw["materials"]["heat_pipe_hp1"]["k_W_per_mK"] == 50000
    assert raw["regions"]["wall_xm"]["material"] == "heat_pipe_hp1"
    pipe = [i for i in raw["interfaces"] if sorted(i["between"]) == ["floor", "wall_xm"]]
    assert len(pipe) == 1
    assert pipe[0]["contact"]["R_m2K_per_W"] == pytest.approx(2 * 160 * MM**2)
    assert len(raw["interfaces"]) == 2  # and the chip's TIM
    assert "Effective Thermal Resistance 2 K/W x 160 mm2" in config.read_text(encoding="utf-8")


def test_choices_heat_pipe_with_no_resistance_is_a_material_only(tmp_path):
    chosen = {**FULL, "heat_pipes": {"hp": {"body": "wall_xm", "heat_in": ["floor"],
                                            "k_W_per_mK": 20000}}}  # fmt: skip
    config, output = import_with(tmp_path, chosen)
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    assert raw["materials"]["heat_pipe_hp"]["k_W_per_mK"] == 20000
    assert len(raw["interfaces"]) == 1


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"heat_pipes": {"hp": {"body": "wall_xm", "heat_in": ["chip"], "R_K_per_W": 1}}},
         "don't touch"),
        ({"heat_pipes": {"hp": {"body": "chip", "heat_in": ["chip"]}}}, "the heat pipe itself"),
        ({"heat_pipes": {"hp": {"body": "chip", "heat_in": ["floor"]}}}, "material"),
        ({"heat_pipes": {"hp": {"body": "wall_xm", "heat_in": ["floor"]}},
          "contacts": [{"between": ["floor", "wall_xm"], "R_K_per_W": 1}]},
         "Effective Thermal Resistance"),
        ({"heat_pipes": {"a": {"body": "wall_xm", "heat_in": ["floor"]},
                         "b": {"body": "wall_xm", "heat_in": ["roof"]}}}, "already the heat pipe"),
        ({"heat_pipes": {"hp": {"body": "wall_xm", "heat_in": []}}}, "at least 1"),
    ],
)  # fmt: skip
def test_choices_heat_pipe_mistakes(tmp_path, change, message):
    from foamtools.geometry.choices import Choices

    chosen = {**FULL, **change}
    try:
        Choices.model_validate(chosen)
    except ValueError as e:
        assert message in str(e)
        return
    _, output = import_with(tmp_path, chosen, code=1)
    assert message in output
