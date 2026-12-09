"""Face groups (cht-steady 0.16.0): a solid's STL names groups of faces (ASCII ``solid
<name>`` sections); ``regions.<solid>.faces.<group>`` gives those faces their own
settings (an emissivity), as patches of their own after meshing. No solver here: the
built case is re-read; verification/face_emissivity_gap runs it."""

from __future__ import annotations

import copy
import importlib.util
import shutil
import sys
from pathlib import Path

import pytest
from foamlib import FoamFieldFile, FoamFile

from foamtools.config.load import load_config
from foamtools.geometry.stl import read_stl, read_stl_groups, write_stl
from foamtools.recipes import RecipeError, get_recipe
from foamtools.results.read import read_output, read_outputs

ROOT = Path(__file__).resolve().parents[1]
PROBLEM = ROOT / "verification" / "face_emissivity_gap"
GIT = {"commit": "0" * 40, "dirty": False}


@pytest.fixture
def raw():
    return load_config(PROBLEM / "case.yaml")


@pytest.fixture
def case(raw, tmp_path):
    cfg, base = raw
    return get_recipe("cht-steady").generate(
        copy.deepcopy(cfg), tmp_path / "face_emissivity_gap", git=GIT, base_dir=base
    )


def _build(raw, tmp_path, base=None):
    return get_recipe("cht-steady").generate(raw, tmp_path / "c", git=GIT, base_dir=base)


def test_named_solids_are_read_per_group(tmp_path):
    groups = read_stl_groups(PROBLEM / "geometry" / "wall_a.stl")
    assert list(groups) == ["gap_face", "back", "sides"]
    assert [len(t) for t in groups.values()] == [2, 2, 8]
    assert sum(groups.values(), []) == read_stl(PROBLEM / "geometry" / "wall_a.stl")
    # a binary STL has no names
    binary = tmp_path / "b.stl"
    tris = groups["back"]
    import struct

    data = b"\0" * 80 + struct.pack("<I", len(tris))
    for t in tris:
        data += struct.pack("<12fH", 0, 0, 0, *t[0], *t[1], *t[2], 0)
    binary.write_bytes(data)
    assert read_stl_groups(binary) == {}
    assert len(read_stl(binary)) == 2


def test_case_uses_topo_set_and_face_zones(case):
    allrun = (case / "Allrun").read_text()
    assert "rm -f constant/polyMesh/faceZones\n" in allrun
    assert "topoSet -dict system/topoSetDict.faceGroups" in allrun
    assert "splitMeshRegions -cellZones -useFaceZones -overwrite" in allrun
    assert allrun.index("faceZones") < allrun.index("topoSet") < allrun.index("splitMesh")
    actions = FoamFile(case / "system" / "topoSetDict.faceGroups")["actions"]
    assert [a["name"] for a in actions] == ["wall_a_back", "wall_a_gap_face", "wall_b_outer"]
    for a in actions:
        assert a["type"] == "faceZoneSet" and a["source"] == "searchableSurfaceToFaceZone"
        assert a["surfaceType"] == "triSurfaceMesh"
        assert a["surfaceName"] == f"{a['name']}.stl"
        assert (case / "constant" / "triSurface" / a["surfaceName"]).is_file()
    top = read_stl(case / "constant" / "triSurface" / "wall_a_gap_face.stl")
    assert top == read_stl_groups(PROBLEM / "geometry" / "wall_a.stl")["gap_face"]
    # snappy still sees each body whole, as one surface
    assert len(read_stl(case / "constant" / "triSurface" / "wall_a.stl")) == 12


def test_face_group_patches_copy_the_interface(case):
    """Each face group's share of an interface has the interface's own condition, in
    every region and for every neighbour, contact resistance included."""
    zones = ["wall_a_back", "wall_a_gap_face", "wall_b_outer"]
    regions = ["wall_a_out", "wall_a", "gap", "wall_b"]
    for region in regions:
        T = FoamFieldFile(case / "0.orig" / region / "T").boundary_field
        for nbr in regions:
            if nbr == region:
                continue
            base = dict(T[f"{region}_to_{nbr}"])
            for z in zones:
                assert dict(T[f"{z}_{region}_to_{nbr}"]) == base, (region, nbr, z)
    T = FoamFieldFile(case / "0.orig" / "wall_a" / "T").boundary_field
    assert T["wall_a_back_wall_a_to_wall_a_out"]["thicknessLayers"] == [1e-3]


def test_face_group_emissivities(case):
    props = FoamFile(case / "constant" / "gap" / "boundaryRadiationProperties")
    eps = {k: props[k]["emissivity"] for k in props}
    assert eps["wall_a_gap_face_gap_to_wall_a"] == 0.8  # the group
    assert eps["gap_to_wall_a"] == 0.3  # wall_a's other faces
    assert eps["wall_a_back_gap_to_wall_a"] == 0.05
    assert eps["wall_b_outer_gap_to_wall_b"] == 0.05
    assert eps["gap_to_wall_b"] == 0.6
    # a group's patch facing another solid takes that solid's emissivity
    assert eps["wall_a_gap_face_gap_to_wall_b"] == 0.6
    assert all(props[k]["absorptivity"] == props[k]["emissivity"] for k in props)
    intensity = FoamFieldFile(case / "0.orig" / "gap" / "IDefault").boundary_field
    assert set(eps) <= set(intensity)


def test_interface_outputs_cover_the_face_groups(case):
    recipe = get_recipe("cht-steady")
    raw, base = load_config(PROBLEM / "case.yaml")
    outs = {o.name: o for o in recipe.outputs(recipe.validate(raw))}
    t = outs["T_wall_a_to_gap"]
    assert t.patch == "wall_a_to_gap"
    assert t.pieces == (
        "wall_a_back_wall_a_to_gap", "wall_a_gap_face_wall_a_to_gap", "wall_b_outer_wall_a_to_gap",
    )  # fmt: skip
    fo = FoamFile(case / "system" / "controlDict")["functions"]["T_wall_a_to_gap"]
    assert fo["name"] == "wall_a_to_gap"
    assert fo["names"] == ["wall_a_to_gap", *t.pieces]
    assert outs["Q_gap_to_wall_a"].pieces == (
        "wall_a_back_gap_to_wall_a", "wall_a_gap_face_gap_to_wall_a", "wall_b_outer_gap_to_wall_a",
    )  # fmt: skip
    assert outs["Q_hot"].pieces == ()  # not an interface


def test_without_face_groups_nothing_changes(raw, tmp_path):
    cfg, base = raw
    cfg = copy.deepcopy(cfg)
    for r in cfg["regions"].values():
        r.pop("faces", None)
    case = _build(cfg, tmp_path, base)
    allrun = (case / "Allrun").read_text()
    assert "topoSet" not in allrun and "useFaceZones" not in allrun
    assert "faceZones" not in allrun
    assert not (case / "system" / "topoSetDict.faceGroups").exists()
    fo = FoamFile(case / "system" / "controlDict")["functions"]["T_wall_a_to_gap"]
    assert "names" not in fo


def test_wallheatflux_pieces_add_up(tmp_path):
    from foamtools.recipes.base import Output

    folder = tmp_path / "postProcessing" / "gap" / "Q_gap" / "0"
    folder.mkdir(parents=True)
    (folder / "wallHeatFlux.dat").write_text(
        "# Wall heat-flux\n# Time\tpatch\tmin\tmax\tintegral\n"
        "10\tgap_to_a\t0\t0\t1.0\n10\tz_gap_to_a\t0\t0\t2.0\n10\tgap_to_b\t0\t0\t-9\n"
        "20\tgap_to_a\t0\t0\t1.5\n20\tgap_to_b\t0\t0\t-9\n20\tz_gap_to_a\t0\t0\t2.25\n"
        "30\tgap_to_a\t0\t0\t1.5\n30\tz_gap_to_a\t0\t0\t2.",  # half-written last time
        encoding="utf-8",
    )
    o = Output("Q_gap_to_a", "heat_flow", "W", "Q_gap", "**/Q_gap/**/wallHeatFlux.dat",
               "integral", region="gap", patch="gap_to_a",
               pieces=("z_gap_to_a", "y_gap_to_a"))  # fmt: skip
    assert read_output(tmp_path, o) == pytest.approx(1.5 + 2.0)  # 30's row counted as 1.5+2.
    plain = Output("Q_gap_to_a", "heat_flow", "W", "Q_gap", "**/Q_gap/**/wallHeatFlux.dat",
                   "integral", region="gap", patch="gap_to_a")  # fmt: skip
    assert read_output(tmp_path, plain) == 1.5


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda r: r["regions"]["gap"].update(faces={"x": {"emissivity": 0.5}}),
         "regions.gap.faces: face groups are named solids in a solid's STL"),
        (lambda r: r["regions"]["wall_a"]["faces"].update(nowhere={"emissivity": 0.5}),
         "regions.wall_a.faces.nowhere: geometry/wall_a.stl has no solid named 'nowhere' "
         "(its named solids: back, gap_face, sides)"),
        (lambda r: r["regions"]["wall_a"]["faces"].update(Bad={"emissivity": 0.5}),
         "regions.wall_a.faces"),
        (lambda r: r["regions"]["wall_a"]["faces"]["gap_face"].update(emissivity=1.5),
         "regions.wall_a.faces.gap_face.emissivity"),
    ],
)  # fmt: skip
def test_bad_face_groups_are_rejected(raw, tmp_path, change, message):
    cfg, base = raw
    cfg = copy.deepcopy(cfg)
    change(cfg)
    with pytest.raises(RecipeError) as err:
        _build(cfg, tmp_path, base)
    assert message in str(err.value)


def test_zone_names_must_not_clash(raw, tmp_path):
    cfg, base = raw
    cfg = copy.deepcopy(cfg)
    # wall_a + group out_x and wall_a_out + group x: both wall_a_out_x
    shutil.copytree(PROBLEM / "geometry", tmp_path / "geometry")
    cfg["regions"]["wall_a"]["faces"] = {"out_x": {"emissivity": 0.5}}
    cfg["regions"]["wall_a_out"]["faces"] = {"x": {"emissivity": 0.5}}
    with pytest.raises(RecipeError) as err:
        _build(cfg, tmp_path, base)
    assert "rename one group" in str(err.value)


def test_binary_stl_has_no_face_groups(raw, tmp_path):
    cfg, _ = raw
    cfg = copy.deepcopy(cfg)
    shutil.copytree(PROBLEM / "geometry", tmp_path / "geometry")
    import struct

    tris = read_stl(PROBLEM / "geometry" / "wall_a.stl")
    data = b"\0" * 80 + struct.pack("<I", len(tris))
    for t in tris:
        data += struct.pack("<12fH", 0, 0, 0, *t[0], *t[1], *t[2], 0)
    (tmp_path / "geometry" / "wall_a.stl").write_bytes(data)
    with pytest.raises(RecipeError) as err:
        get_recipe("cht-steady").generate(cfg, tmp_path / "c", git=GIT, base_dir=tmp_path)
    assert "none: a binary STL has no names" in str(err.value)


def test_face_groups_need_two_regions(tmp_path):
    write_stl(tmp_path / "box.stl", "box", read_stl(PROBLEM / "geometry" / "wall_a.stl"))
    raw = {
        "foamtools": 1, "recipe": "cht-steady", "name": "one",
        "materials": {"m": {"phase": "solid", "k_W_per_mK": 1.0, "rho_kg_per_m3": 1.0,
                            "cp_J_per_kgK": 1.0}},
        "geometry": {"mode": "stl",
                     "domain": {"min_m": [0, 0, 0], "max_m": [0.02, 0.00025, 0.00025]}},
        "regions": {"box": {"type": "solid", "material": "m", "stl": "box.stl",
                            "faces": {"box": {"emissivity": 0.5}}}},
        "boundaries": {"x": {"where": {"domain": ["x-", "x+"]},
                             "condition": {"type": "fixed_temperature", "T_K": 300.0}},
                       "s": {"where": {"domain": ["y-", "y+", "z-", "z+"]},
                             "condition": {"type": "empty"}}},
        "mesh": {"background_cell_size_m": 0.00025},
        "run": {"iterations": 10, "write_interval": 10},
    }  # fmt: skip
    with pytest.raises(RecipeError) as err:
        get_recipe("cht-steady").generate(raw, tmp_path / "c", git=GIT, base_dir=tmp_path)
    assert "face groups (regions.<solid>.faces) set the faces between two regions" in str(err.value)


def _analytic(problem: Path):
    spec = importlib.util.spec_from_file_location(f"a_{problem.name}", problem / "analytic.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def test_problem_is_radiating_gap_with_a_contact_resistance():
    m = _analytic(PROBLEM)
    rg = _analytic(ROOT / "verification" / "radiating_gap")
    from dataclasses import replace

    no_R = m.solve(replace(m.Params(), R=0.0, area=1e-4))
    for k, v in rg.solve().items():
        assert no_R[k] == pytest.approx(v, rel=1e-12), k
    recipe = get_recipe("cht-steady")
    cfg = recipe.validate(load_config(PROBLEM / "case.yaml")[0])
    p = m.Params()
    assert cfg.interfaces[0].contact.R == p.R
    assert cfg.regions["wall_a"].faces["gap_face"].emissivity == p.eps_a
    assert cfg.regions["wall_b"].emissivity == p.eps_b
    d = cfg.geometry.domain
    assert (d.max_m[1] - d.min_m[1]) * (d.max_m[2] - d.min_m[2]) == pytest.approx(p.area)
    # measure.yaml's k_air A / L
    measure = (PROBLEM / "measure.yaml").read_text()
    assert f"{p.k_air * p.area / p.L:.12g}".replace("e-07", "e-7") in measure


# -- surface heat sources (0.17.0) ------------------------------------------------------

SOURCE = ROOT / "verification" / "face_source_wall"


@pytest.fixture
def source_case(tmp_path):
    cfg, base = load_config(SOURCE / "case.yaml")
    return get_recipe("cht-steady").generate(cfg, tmp_path / "fsw", git=GIT, base_dir=base)


def test_face_source_zone_and_fv_options(source_case):
    actions = FoamFile(source_case / "system" / "wall_a" / "topoSetDict")["actions"]
    assert [(a["name"], a["type"], a["source"]) for a in actions] == [
        ("wall_a_heater_faces", "faceSet", "patchToFace"),
        ("wall_a_heater_cells", "cellSet", "faceToCell"),
        ("wall_a_heater_source", "cellZoneSet", "setToCellZone"),
    ]
    assert actions[0]["patches"] == ["wall_a_heater_wall_a_to_wall_b"]
    assert actions[1]["set"] == "wall_a_heater_faces" and actions[1]["option"] == "owner"
    assert actions[2]["set"] == "wall_a_heater_cells"
    heat = FoamFile(source_case / "system" / "wall_a" / "fvOptions")["wall_a_heater_heat"]
    assert heat["type"] == "scalarSemiImplicitSource"
    assert heat["selectionMode"] == "cellZone" and heat["cellZone"] == "wall_a_heater_source"
    assert heat["volumeMode"] == "absolute"
    assert list(heat["sources"]["h"]) == [7.5e-6, 0]
    assert not (source_case / "system" / "wall_b" / "fvOptions").exists()
    assert not (source_case / "system" / "wall_b" / "topoSetDict").exists()


def test_face_source_topo_set_runs_after_the_split(source_case):
    allrun = (source_case / "Allrun").read_text()
    split = allrun.index("splitMeshRegions")
    zone = allrun.index("topoSet -region wall_a")
    assert split < zone < allrun.index("runApplication $(getApplication)")
    assert 'now size 0$" log.topoSet.wall_a' in allrun
    assert "topoSet -region wall_b" not in allrun


def test_face_source_counts_as_heat_in(source_case):
    raw, base = load_config(SOURCE / "case.yaml")
    cfg = get_recipe("cht-steady").validate(raw)
    assert cfg.regions["wall_a"].power_W == 0
    assert cfg.regions["wall_a"].face_power_W == pytest.approx(7.5e-6)
    assert cfg.total_power_W == pytest.approx(7.5e-6)


def test_face_source_beside_a_volume_source(tmp_path):
    raw, base = load_config(SOURCE / "case.yaml")
    raw["regions"]["wall_a"]["heat_sources"] = [{"power_W": 1e-6}]
    case = _build(raw, tmp_path, base)
    options = FoamFile(case / "system" / "wall_a" / "fvOptions")
    assert set(options) >= {"wall_a_heat", "wall_a_heater_heat"}
    assert options["wall_a_heat"]["selectionMode"] == "all"
    cfg = get_recipe("cht-steady").validate(raw)
    assert cfg.total_power_W == pytest.approx(8.5e-6)


def test_face_source_must_be_positive(tmp_path):
    raw, base = load_config(SOURCE / "case.yaml")
    raw["regions"]["wall_a"]["faces"]["heater"]["power_W"] = 0
    with pytest.raises(RecipeError) as err:
        _build(raw, tmp_path, base)
    assert "regions.wall_a.faces.heater.power_W" in str(err.value)


def test_face_source_shift_is_what_the_run_shows():
    """analytic.py's half-cell shifted source gives the recorded run's numbers: the
    tolerances on the split rest on it (README)."""
    spec = importlib.util.spec_from_file_location("fsw_analytic", SOURCE / "analytic.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    run = ROOT / "tests" / "data" / "face_source_wall_run"
    recipe = get_recipe("cht-steady")
    raw, _ = load_config(SOURCE / "case.yaml")
    values = read_outputs(run, recipe.outputs(recipe.validate(raw)))
    got = module.shifted()
    assert values["Q_hot"] == pytest.approx(got["Q_in"], rel=1e-6)
    assert values["T_wall_a_to_wall_b"] == pytest.approx(got["T_interface_A"], abs=1e-5)


def test_surface_goals(case, raw):
    """0.18.0: a surface goal's T mean, T max and Q, over its groups' patches on its
    solid's side (one per neighbour), optional: a group may have no mesh faces."""
    functions = FoamFile(case / "system" / "controlDict")["functions"]
    sides = [f"wall_a_gap_face_wall_a_to_{n}" for n in ("wall_a_out", "gap", "wall_b")]
    mean, top = functions["T_gap_face"], functions["Tmax_gap_face"]
    for fo, op in ((mean, "areaAverage"), (top, "max")):
        assert fo["type"] == "surfaceFieldValue" and fo["region"] == "wall_a"
        assert fo["operation"] == op and fo["errors"] == "warn"
        assert fo["name"] == sides[0] and list(fo["names"]) == sides
    assert functions["Q_wall_a"]["type"] == "wallHeatFlux"
    outs = {o.name: o for o in get_recipe("cht-steady").outputs(_model(raw[0]))}
    for goal in ("gap_face", "back"):
        assert all(outs[f"{k}_{goal}"].optional for k in ("T_mean", "T_max", "Q"))
    assert not any("outer" in n for n in outs)  # a group without a goal: no outputs
    assert outs["Q_back"].pieces == ("wall_a_back_wall_a_to_gap", "wall_a_back_wall_a_to_wall_b")


def _model(cfg):
    return get_recipe("cht-steady").validate(copy.deepcopy(cfg))


def test_surface_goal_over_several_groups(raw):
    cfg = copy.deepcopy(raw[0])
    cfg["regions"]["wall_a"]["faces"]["back"]["goal"] = "gap_face"
    outs = {o.name: o for o in get_recipe("cht-steady").outputs(_model(cfg))}
    assert "T_mean_back" not in outs
    o = outs["T_mean_gap_face"]
    nbrs = ("wall_a_out", "gap", "wall_b")
    assert (o.patch, *o.pieces) == tuple(
        f"wall_a_{g}_wall_a_to_{n}" for g in ("back", "gap_face") for n in nbrs
    )


def test_surface_goals_read_from_the_run():
    """The recorded run's goal outputs: each the face value the problem measures."""
    model = _model(load_config(PROBLEM / "case.yaml")[0])
    outs = [o for o in get_recipe("cht-steady").outputs(model) if "gap_face" in o.name]
    got = read_outputs(ROOT / "tests" / "data" / "face_emissivity_gap_run", outs)
    assert got["T_mean_gap_face"] == pytest.approx(got["T_max_gap_face"])
    assert got["T_mean_gap_face"] == pytest.approx(395.5974, abs=1e-3)
    assert got["Q_gap_face"] == pytest.approx(-4.586e-5, rel=1e-3)


def test_surface_goal_heat_on_an_orthotropic_solid(raw):
    """wallHeatFlux rates an orthotropic solid with |k|: its goal's Q is read from each
    neighbour's side and summed. On the recorded (isotropic) run the sum equals the
    solid's own reading."""
    cfg = copy.deepcopy(raw[0])
    cfg["materials"]["ortho"] = {**cfg["materials"]["wall_mat"], "k_W_per_mK": [1.0, 2, 2]}
    cfg["regions"]["wall_a"]["material"] = "ortho"
    outs = {o.name: o for o in get_recipe("cht-steady").outputs(_model(cfg))}
    q = outs["Q_gap_face"]
    assert q.parts == (
        "Q_gap_face_from_wall_a_out",
        "Q_gap_face_from_gap",
        "Q_gap_face_from_wall_b",
    )
    side = outs["Q_gap_face_from_gap"]
    assert (side.region, side.patch, side.scale) == ("gap", "wall_a_gap_face_gap_to_wall_a", -1.0)
    run = ROOT / "tests" / "data" / "face_emissivity_gap_run"
    iso = read_outputs(run, get_recipe("cht-steady").outputs(_model(raw[0])))
    got = read_outputs(run, [outs[n] for n in (*q.parts, "Q_gap_face")])
    assert got["Q_gap_face"] == pytest.approx(iso["Q_gap_face"], rel=1e-6)


@pytest.mark.parametrize(
    "goal, where, message",
    [
        ("wall_b", "wall_a", "its outputs would be named like a region's"),
        ("a_to_b", "wall_a", "or an interface's (a_to_b)"),
        ("back", "wall_b", "the goal back is on wall_a's faces too"),
    ],
)
def test_bad_surface_goals_are_rejected(raw, tmp_path, goal, where, message):
    cfg, base = raw
    cfg = copy.deepcopy(cfg)
    group = "gap_face" if where == "wall_a" else "outer"
    cfg["regions"][where]["faces"][group]["goal"] = goal
    with pytest.raises(RecipeError) as err:
        _build(cfg, tmp_path, base)
    assert message in str(err.value)
