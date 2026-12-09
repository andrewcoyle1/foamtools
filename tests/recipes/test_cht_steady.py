"""cht-steady: builds composite_wall without OpenFOAM and checks what it wrote."""

from __future__ import annotations

import copy
import os
from pathlib import Path

import pytest
from foamlib import FoamFieldFile, FoamFile

from foamtools.config.load import load_config
from foamtools.provenance import read_provenance
from foamtools.recipes import RecipeError, get_recipe

ROOT = Path(__file__).resolve().parents[2]
WALL = ROOT / "verification" / "composite_wall" / "case.yaml"
GIT = {"commit": "0" * 40, "dirty": False}


@pytest.fixture
def raw():
    return load_config(WALL)[0]


@pytest.fixture
def case(raw, tmp_path):
    return get_recipe("cht-steady").generate(raw, tmp_path / "composite_wall", git=GIT)


def files_of(case: Path) -> list[Path]:
    return sorted(p.relative_to(case) for p in case.rglob("*") if p.is_file())


def test_expected_files(case):
    names = {str(p).replace("\\", "/") for p in files_of(case)}
    assert names == {
        "Allclean",
        "Allrun",
        "composite_wall.foam",  # ParaView's reader opens the case by it (0.20.0)
        "foamtools.json",
        "0.orig/heater/T",
        "0.orig/heater/p",
        "0.orig/spreader/T",
        "0.orig/spreader/p",
        "constant/g",
        "constant/regionProperties",
        "constant/heater/thermophysicalProperties",
        "constant/spreader/thermophysicalProperties",
        "system/blockMeshDict",
        "system/controlDict",
        "system/fvSchemes",
        "system/fvSolution",
        "system/heater/fvOptions",
        "system/heater/fvSchemes",
        "system/heater/fvSolution",
        "system/spreader/fvSchemes",
        "system/spreader/fvSolution",
    }


def test_every_dictionary_rereads(case):
    for rel in files_of(case):
        if rel.name in ("Allrun", "Allclean", "foamtools.json") or rel.suffix == ".foam":
            continue
        f = FoamFile(case / rel)
        assert "FoamFile" in f, rel
        assert len(list(f.keys())) >= 1, rel


def test_build_is_deterministic(raw, tmp_path):
    recipe = get_recipe("cht-steady")
    a = recipe.generate(copy.deepcopy(raw), tmp_path / "a" / "composite_wall", git=GIT)
    b = recipe.generate(copy.deepcopy(raw), tmp_path / "b" / "composite_wall", git=GIT)
    assert files_of(a) == files_of(b)
    for rel in files_of(a):
        assert (a / rel).read_bytes() == (b / rel).read_bytes(), rel


def test_scripts_are_lf_and_executable(case):
    for name in ("Allrun", "Allclean"):
        data = (case / name).read_bytes()
        assert data.startswith(b"#!/bin/sh\n")
        assert b"\r\n" not in data
        if os.name != "nt":  # Windows has no executable bit; foam-remote.sh sets it
            assert os.access(case / name, os.X_OK)


def test_allrun_stops_on_failure(case):
    text = (case / "Allrun").read_text()
    for step in ("blockMesh", "splitMeshRegions -cellZones -overwrite", "$(getApplication)"):
        assert f"runApplication {step} || exit 1" in text


def test_block_mesh(case):
    d = FoamFile(case / "system" / "blockMeshDict")
    assert len(d["vertices"]) == 12  # two boxes sharing four corners
    blocks = d["blocks"]
    assert blocks[2] == "heater" and list(blocks[3]) == [20, 1, 1]
    assert blocks[8] == "spreader" and list(blocks[9]) == [40, 1, 1]


def test_regions_and_solver(case):
    assert FoamFile(case / "constant" / "regionProperties")["regions"] == [
        "fluid",
        [],
        "solid",
        ["heater", "spreader"],
    ]
    assert FoamFile(case / "system" / "controlDict")["application"] == "chtMultiRegionSimpleFoam"


def test_material_properties(case):
    heater = FoamFile(case / "constant" / "heater" / "thermophysicalProperties")
    assert heater["mixture", "transport", "kappa"] == 150
    spreader = FoamFile(case / "constant" / "spreader" / "thermophysicalProperties")
    assert spreader["mixture", "transport", "kappa"] == 167
    assert spreader["thermoType", "type"] == "heSolidThermo"


def test_heat_source_is_absolute_total_power(case):
    opts = FoamFile(case / "system" / "heater" / "fvOptions")["heater_heat"]
    assert opts["type"] == "scalarSemiImplicitSource"
    assert opts["volumeMode"] == "absolute"
    assert list(opts["sources"]["h"]) == [5.0, 0]
    assert not (case / "system" / "spreader" / "fvOptions").exists()


def test_contact_resistance_on_both_sides(case):
    for region, patch in (("heater", "heater_to_spreader"), ("spreader", "spreader_to_heater")):
        bc = FoamFieldFile(case / "0.orig" / region / "T").boundary_field[patch]
        assert bc["type"] == "compressible::turbulentTemperatureRadCoupledMixed"
        assert list(bc["thicknessLayers"]) == [1.0e-4]
        assert list(bc["kappaLayers"]) == [1.0]


def test_boundary_conditions(case):
    heater = FoamFieldFile(case / "0.orig" / "heater" / "T").boundary_field
    spreader = FoamFieldFile(case / "0.orig" / "spreader" / "T").boundary_field
    assert heater["hot_end"]["type"] == "zeroGradient"
    assert spreader["cold_end"]["type"] == "fixedValue"
    assert spreader["cold_end"]["value"] == pytest.approx(323.15)
    # Placeholders for the other region's patches must match the patch type.
    assert heater["sides_spreader"]["type"] == "empty"
    assert spreader["hot_end"]["type"] == "zeroGradient"


def test_every_output_has_a_function_object(case, raw):
    recipe = get_recipe("cht-steady")
    cfg = recipe.validate(raw)
    functions = FoamFile(case / "system" / "controlDict")["functions"]
    names = {o.function_object for o in recipe.outputs(cfg)}
    assert names == set(functions.keys())
    assert {
        "T_hot_end",
        "T_cold_end",
        "T_heater_to_spreader",
        "T_spreader_to_heater",
        "T_max_heater",
        "T_mean_spreader",
        "Q_spreader",
    } <= names


def test_provenance_records_recipe(case):
    prov = read_provenance(case)
    assert prov["recipe"]["name"] == "cht-steady"
    assert prov["recipe"]["base_tutorial"].endswith("cpuCabinet")
    assert prov["config"]["regions"]["heater"]["heat_sources"] == [{"power_W": 5.0}]


def test_orthotropic_solid_conducts_along_its_axes(raw, tmp_path):
    raw["materials"]["heater_si"]["k_W_per_mK"] = [150, 100, 15]
    case = get_recipe("cht-steady").generate(raw, tmp_path / "wall", git=GIT)
    thermo = FoamFile(case / "constant/heater/thermophysicalProperties")
    assert thermo["thermoType"]["transport"] == "constAnIso"
    assert list(thermo["mixture"]["transport"]["kappa"]) == [150, 100, 15]
    assert thermo["coordinateSystem"]["type"] == "cartesian"
    assert thermo["coordinateSystem"]["rotation"]["type"] == "none"
    other = FoamFile(case / "constant/spreader/thermophysicalProperties")
    assert other["thermoType"]["transport"] == "constIso" and "coordinateSystem" not in other
    # the coupled wall: n.K.n on the orthotropic side, the usual k on the other
    heater = FoamFieldFile(case / "0.orig/heater/T")["boundaryField"]["heater_to_spreader"]
    assert heater["kappaMethod"] == "directionalSolidThermo"
    assert heater["alphaAni"] == "Anialpha"
    spreader = FoamFieldFile(case / "0.orig/spreader/T")["boundaryField"]["spreader_to_heater"]
    assert spreader["kappaMethod"] == "solidThermo" and "alphaAni" not in spreader
    # the heater's heat through the contact is read from the spreader's side
    outs = {o.name: o for o in get_recipe("cht-steady").outputs(
        get_recipe("cht-steady").validate(raw))}  # fmt: skip
    q = outs["Q_heater_to_spreader"]
    assert (q.region, q.patch, q.scale) == ("spreader", "spreader_to_heater", -1.0)


@pytest.mark.parametrize(
    "change, message",
    [
        # the spreader owns cold_end (fixed temperature): its heat flow couldn't be read
        (lambda r: r["materials"]["spreader_al"].update(k_W_per_mK=[167, 167, 50]),
         "boundaries.cold_end: fixed_temperature on the orthotropic solid spreader"),
        (lambda r: [r["materials"][m].update(k_W_per_mK=[1, 2, 3]) for m in r["materials"]],
         "two orthotropic solids that may touch"),
    ],
)  # fmt: skip
def test_unsupported_features_are_rejected(raw, tmp_path, change, message):
    change(raw)
    with pytest.raises(RecipeError, match=message):
        get_recipe("cht-steady").generate(raw, tmp_path / "x", git=GIT)
    assert not (tmp_path / "x").exists()


def test_orthotropic_stl_solid_is_kept_off_heat_carrying_domain_faces(tmp_path):
    problem = ROOT / "verification" / "orthotropic_wall_stl"
    raw, base = load_config(problem / "case.yaml")
    case = get_recipe("cht-steady").generate(raw, tmp_path / "o", git=GIT, base_dir=base)
    allrun = (case / "Allrun").read_text(encoding="utf-8")
    # cold_end (fixed T) is split over both solids: only the meshed case shows which
    # touches it, so the Allrun refuses the heater there; hot_end (adiabatic) is fine
    assert "n=$(patch_faces heater cold_end)" in allrun
    assert "patch_faces heater hot_end" not in allrun
    assert "patch_faces spreader" not in allrun


def test_stl_mode_allows_one_unsealed_fluid_region_at_most(tmp_path):
    air = {
        "phase": "gas",
        "model": "ideal_gas",
        "molar_mass_kg_per_kmol": 28.96,
        "cp_J_per_kgK": 1007.0,
        "mu_Pa_s": 1.8e-5,
        "Pr": 0.7,
    }
    raw = {
        "foamtools": 1,
        "recipe": "cht-steady",
        "name": "box",
        "geometry": {"mode": "stl", "domain": {"min_m": [0, 0, 0], "max_m": [1, 1, 1]}},
        "materials": {"air": air},
        "regions": {
            "inner": {"type": "fluid", "material": "air", "point_inside_m": [0.1, 0.1, 0.1]},
            "outer": {"type": "fluid", "material": "air", "point_inside_m": [0.9, 0.9, 0.9]},
        },
        "boundaries": {
            "all": {
                "where": {"domain": ["x-", "x+", "y-", "y+", "z-", "z+"]},
                "condition": {"type": "wall"},
            }
        },
        "physics": {
            "gravity_m_per_s2": [0, -9.81, 0],
            "flow": "laminar",
            "radiation": {"model": "off"},
        },
        "mesh": {"background_cell_size_m": 0.1},
        "run": {"iterations": 10},
    }
    with pytest.raises(RecipeError, match="one fluid that isn.t sealed"):
        get_recipe("cht-steady").generate(raw, tmp_path / "box", git=GIT, base_dir=tmp_path)


def test_single_region_meshes_into_the_region(tmp_path):
    raw = load_config(ROOT / "verification" / "convective_slab" / "case.yaml")[0]
    case = get_recipe("cht-steady").generate(raw, tmp_path / "slab", git=GIT)
    assert (case / "system" / "slab" / "blockMeshDict").exists()
    assert not (case / "system" / "blockMeshDict").exists()
    allrun = (case / "Allrun").read_text()
    assert "runApplication -s slab blockMesh -region slab || exit 1" in allrun
    assert "splitMeshRegions" not in allrun


def test_multi_region_still_splits(case):
    allrun = (case / "Allrun").read_text()
    assert "runApplication splitMeshRegions -cellZones -overwrite || exit 1" in allrun
    assert (case / "system" / "blockMeshDict").exists()


CAVITY = ROOT / "verification" / "heated_cavity" / "case.yaml"


@pytest.fixture
def cavity(tmp_path):
    raw = load_config(CAVITY)[0]
    return get_recipe("cht-steady").generate(raw, tmp_path / "heated_cavity", git=GIT)


def test_fluid_region_files(cavity):
    for rel in (
        "0.orig/cavity/U",
        "0.orig/cavity/p_rgh",
        "constant/cavity/turbulenceProperties",
        "system/cavity/fvSolution",
    ):
        assert (cavity / rel).exists(), rel
    assert FoamFile(cavity / "constant/regionProperties")["regions"] == [
        "fluid",
        ["cavity"],
        "solid",
        [],
    ]
    thermo = FoamFile(cavity / "constant/cavity/thermophysicalProperties")
    assert thermo["thermoType", "type"] == "heRhoThermo"
    assert thermo["thermoType", "equationOfState"] == "incompressiblePerfectGas"
    assert thermo["mixture", "equationOfState", "pRef"] == 1e5
    assert thermo["mixture", "transport", "Pr"] == 0.71
    turb = FoamFile(cavity / "constant/cavity/turbulenceProperties")
    assert turb["simulationType"] == "laminar"


def test_fluid_wall_conditions(cavity):
    U = FoamFieldFile(cavity / "0.orig/cavity/U").boundary_field
    prgh = FoamFieldFile(cavity / "0.orig/cavity/p_rgh").boundary_field
    T = FoamFieldFile(cavity / "0.orig/cavity/T").boundary_field
    for wall in ("hot", "cold", "insulated"):
        assert U[wall]["type"] == "noSlip"
        assert prgh[wall]["type"] == "fixedFluxPressure"
    assert T["hot"]["type"] == "fixedValue" and T["insulated"]["type"] == "zeroGradient"
    assert U["sides"]["type"] == "empty"


def test_fluid_solution_settings(cavity):
    sol = FoamFile(cavity / "system/cavity/fvSolution")
    assert sol["SIMPLE", "pRefCell"] == 0  # closed cavity needs a pressure reference
    assert sol["SIMPLE", "pRefValue"] == 0  # gauge pressure in fluids
    for f in ("p", "p_rgh"):
        assert FoamFieldFile(cavity / "0.orig/cavity" / f).internal_field == 0
    schemes = FoamFile(cavity / "system/cavity/fvSchemes")
    assert "linearUpwind" in str(schemes["divSchemes", "div(phi,U)"])  # second order
    assert list(FoamFile(cavity / "constant/g")["value"]) == [0, -9.81, 0]


@pytest.mark.parametrize(
    "change, message",
    [
        (
            lambda r: r["physics"].update(radiation={"model": "viewFactor"}),
            "viewFactor isn.t supported",
        ),
        (lambda r: r["physics"].update(flow="k_omega_sst"), "only laminar"),
    ],
)
def test_unsupported_fluid_features(tmp_path, change, message):
    raw = load_config(CAVITY)[0]
    change(raw)
    with pytest.raises(RecipeError, match=message):
        get_recipe("cht-steady").generate(raw, tmp_path / "x", git=GIT)


def test_unquoted_off_means_off(tmp_path):
    raw = load_config(CAVITY)[0]
    raw["physics"]["radiation"] = {"model": False}
    get_recipe("cht-steady").generate(raw, tmp_path / "x", git=GIT)


# -- stl mode ---------------------------------------------------------------------------

ANNULUS = ROOT / "verification" / "annulus_conduction"


@pytest.fixture
def annulus(tmp_path):
    raw, base = load_config(ANNULUS / "case.yaml")
    return get_recipe("cht-steady").generate(raw, tmp_path / "annulus", git=GIT, base_dir=base)


def test_stl_background_mesh_and_snappy(annulus):
    bm = FoamFile(annulus / "system/blockMeshDict")
    assert list(bm["blocks"][2]) == [120, 120, 1]  # 0.06 m / 0.5 mm; one cell deep
    snappy = FoamFile(annulus / "system/snappyHexMeshDict")
    assert set(snappy["geometry"]) == {"hot.stl", "cold.stl"}  # one patch per boundary
    assert snappy["geometry", "hot.stl", "name"] == "hot"
    assert list(snappy["castellatedMeshControls", "locationInMesh"]) == [0.018, 0.0001, 0.00025]
    assert snappy["snapControls", "implicitFeatureSnap"] is False  # 2D: keep faces planar
    assert (annulus / "constant/triSurface/hot.stl").read_text().startswith("solid hot")


def test_stl_allrun_meshes_into_the_region_and_checks_it(annulus):
    allrun = (annulus / "Allrun").read_text()
    assert allrun.index("snappyHexMesh") < allrun.index("mv constant/polyMesh constant/air")
    assert 'grep -q "Mesh OK" log.checkMesh.air' in allrun


def test_stl_mode_uses_corrected_schemes(annulus):
    schemes = FoamFile(annulus / "system/air/fvSchemes")
    assert "corrected" in str(schemes["laplacianSchemes", "default"])
    assert "uncorrected" not in str(schemes["laplacianSchemes", "default"])


def test_blocks_mode_keeps_uncorrected_schemes(cavity):
    schemes = FoamFile(cavity / "system/cavity/fvSchemes")
    assert "uncorrected" in str(schemes["laplacianSchemes", "default"])


def test_stl_provenance_records_input_hashes(annulus):
    import hashlib
    import json

    inputs = json.loads((annulus / "foamtools.json").read_text())["inputs"]
    stl = ANNULUS / "geometry" / "inner.stl"
    assert inputs["geometry/inner.stl"] == hashlib.sha256(stl.read_bytes()).hexdigest()


def test_domain_patches_may_vanish(tmp_path):
    raw, _ = load_config(ANNULUS / "case.yaml")
    recipe = get_recipe("cht-steady")
    outs = {o.name: o for o in recipe.outputs(recipe.validate(raw))}
    assert outs["Q_box"].optional and outs["Q_box"].missing_value == 0.0
    assert outs["T_box"].optional and outs["T_box"].missing_value is None
    assert not outs["Q_hot"].optional


def test_stl_build_needs_the_config_folder(tmp_path):
    raw, _ = load_config(ANNULUS / "case.yaml")
    with pytest.raises(RecipeError, match="build it from a config file"):
        get_recipe("cht-steady").generate(raw, tmp_path / "x", git=GIT)


ROD = ROOT / "verification" / "heated_rod"


@pytest.fixture
def rod(tmp_path):
    raw, base = load_config(ROD / "case.yaml")
    return get_recipe("cht-steady").generate(raw, tmp_path / "rod", git=GIT, base_dir=base)


def test_stl_solid_gets_a_cell_zone(rod):
    from foamtools.geometry.stl import inside, read_stl

    snappy = FoamFile(rod / "system/snappyHexMeshDict")
    zones = {name: point for point, name in snappy["castellatedMeshControls", "locationsInMesh"]}
    assert set(zones) == {"rod", "air"}
    tris = read_stl(rod / "constant/triSurface/rod.stl")
    assert inside(tris, tuple(zones["rod"]))  # computed point is inside the rod
    assert not inside(tris, tuple(zones["air"]))
    assert "patchInfo" not in snappy["castellatedMeshControls", "refinementSurfaces", "rod"]


def test_stl_solids_split_and_check_every_region(rod):
    allrun = (rod / "Allrun").read_text()
    assert allrun.index("snappyHexMesh") < allrun.index("splitMeshRegions -cellZones")
    # the unsplit mesh must pass outright, before the split (0.10.1)
    assert allrun.index('grep -q "Mesh OK" log.checkMesh.unsplit') < allrun.index(
        "splitMeshRegions -cellZones"
    )
    for region in ("rod", "air"):
        assert f"mesh_ok log.checkMesh.{region} ||" in allrun


def test_stl_solid_coupling_entries(rod):
    T = FoamFieldFile(rod / "0.orig/rod/T").boundary_field
    assert T["rod_to_air"]["kappaMethod"] == "solidThermo"
    T_air = FoamFieldFile(rod / "0.orig/air/T").boundary_field
    assert T_air["air_to_rod"]["kappaMethod"] == "fluidThermo"


def test_open_stl_solid_is_rejected(tmp_path):
    import shutil

    from foamtools.geometry.stl import read_stl, write_stl

    work = tmp_path / "problem"
    shutil.copytree(ROD, work)
    tris = read_stl(work / "geometry/rod.stl")
    write_stl(work / "geometry/rod.stl", "rod", tris[:-4])  # drop part of a cap
    raw, base = load_config(work / "case.yaml")
    with pytest.raises(RecipeError, match="isn't closed"):
        get_recipe("cht-steady").generate(raw, tmp_path / "x", git=GIT, base_dir=base)


CC_STL = ROOT / "verification" / "conjugate_cavity_stl"


@pytest.fixture
def cc_stl(tmp_path):
    raw, base = load_config(CC_STL / "case.yaml")
    return get_recipe("cht-steady").generate(raw, tmp_path / "cc", git=GIT, base_dir=base)


def test_domain_conditions_apply_to_every_region(cc_stl):
    for region in ("wall", "cavity"):
        T = FoamFieldFile(cc_stl / f"0.orig/{region}/T").boundary_field
        assert T["hot"]["type"] == "fixedValue"  # whichever region touches it
        assert T["ends"]["type"] == "zeroGradient"


def test_domain_heat_flow_is_summed_over_regions(tmp_path):
    from foamtools.recipes.base import Output
    from foamtools.results.read import read_outputs

    raw, _ = load_config(CC_STL / "case.yaml")
    recipe = get_recipe("cht-steady")
    outs = {o.name: o for o in recipe.outputs(recipe.validate(raw))}
    assert outs["Q_hot"].parts == ("Q_hot_wall", "Q_hot_cavity")
    assert outs["Q_hot_cavity"].optional and outs["Q_hot_cavity"].missing_value == 0.0
    # the sum, with one part missing (no faces in that region)
    d = tmp_path / "postProcessing" / "wall" / "Q_wall" / "0"
    d.mkdir(parents=True)
    (d / "wallHeatFlux.dat").write_text(
        "# Time\tpatch\tmin\tmax\tintegral\n10\thot\t1\t1\t0.25\n", encoding="utf-8"
    )
    parts = [outs["Q_hot_wall"], outs["Q_hot_cavity"], outs["Q_hot"]]
    values = read_outputs(tmp_path, parts)
    assert values["Q_hot"] == pytest.approx(0.25) and values["Q_hot_cavity"] == 0.0
    assert isinstance(outs["Q_hot"], Output)


CUBE = ROOT / "verification" / "heated_cube"


@pytest.fixture
def cube(tmp_path):
    raw, base = load_config(CUBE / "case.yaml")
    return get_recipe("cht-steady").generate(raw, tmp_path / "cube", git=GIT, base_dir=base)


def test_3d_stl_snaps_to_feature_edges(cube):
    allrun = (cube / "Allrun").read_text()
    assert allrun.index("surfaceFeatureExtract") < allrun.index("snappyHexMesh")
    assert "cube.stl" in FoamFile(cube / "system/surfaceFeatureExtractDict")
    snappy = FoamFile(cube / "system/snappyHexMeshDict")
    features = snappy["castellatedMeshControls", "features"]
    assert features[0]["file"] == "cube.extendedFeatureEdgeMesh"
    assert snappy["snapControls", "explicitFeatureSnap"] is True
    assert snappy["snapControls", "implicitFeatureSnap"] is False
    assert list(snappy["castellatedMeshControls", "refinementSurfaces", "cube", "level"]) == [1, 1]


def test_2d_stl_has_no_feature_extraction(annulus):
    assert "surfaceFeatureExtract" not in (annulus / "Allrun").read_text()


def test_meshed_volume_outputs(tmp_path):
    from foamtools.results.read import read_outputs

    raw, _ = load_config(CUBE / "case.yaml")
    recipe = get_recipe("cht-steady")
    outs = [o for o in recipe.outputs(recipe.validate(raw)) if o.name.startswith("V_")]
    assert {o.name for o in outs} == {"V_cube", "V_air"}
    (tmp_path / "log.checkMesh.cube").write_text(
        "    Min volume = 5e-10. Max volume = 9e-09.  Total volume = 8.0000003e-06.  OK.\n"
    )
    values = read_outputs(tmp_path, outs)  # V_air: no log, optional, left out
    assert values == {"V_cube": pytest.approx(8.0000003e-06)}


def test_stl_volume():
    from foamtools.geometry.stl import read_stl, volume

    assert volume(read_stl(CUBE / "geometry/cube.stl")) == pytest.approx(8e-6, rel=1e-12)


def test_vectorised_inside_matches_scalar():
    import random

    from foamtools.geometry import stl

    tris = stl.read_stl(CUBE / "geometry/cube.stl")
    random.seed(1)
    pts = [tuple(random.uniform(-0.012, 0.012) for _ in range(3)) for _ in range(200)]
    scalar = [sum(stl._crossings(tris, p, d) % 2 for d in stl._RAYS) >= 2 for p in pts]
    assert stl.inside_many(tris, pts) == scalar


def test_interior_point_when_the_centre_is_outside():
    # An L-shaped part: the centre of its bounding box lies outside it.
    import importlib.util
    import sys

    from foamtools.geometry import stl

    spec = importlib.util.spec_from_file_location(
        "heated_cube_analytic", ROOT / "verification" / "heated_cube" / "analytic.py"
    )
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m  # dataclasses need the module registered
    spec.loader.exec_module(m)
    L = m.box_tris((0, 0, 0), (0.03, 0.01, 0.01)) + m.box_tris((0, 0.01, 0), (0.01, 0.03, 0.01))
    assert not stl.inside(L, (0.015, 0.015, 0.005))
    p = stl.interior_point(L, ((-1, -1, -1), (1, 1, 1)), 0.0005)
    assert p is not None and stl.inside(L, p)


def test_refinement_offset_is_honoured_not_ignored(tmp_path):
    # 0.6.0 rejected any offset (it would have been ignored); 0.7.0 builds it. Either
    # way the case must never be the unrefined mesh. More in tests/test_refinement.py.
    raw, base = load_config(ANNULUS / "case.yaml")
    raw["mesh"]["refinement_offset"] = 1
    case = get_recipe("cht-steady").generate(raw, tmp_path / "x", git=GIT, base_dir=base)
    blocks = FoamFile(case / "system" / "blockMeshDict")["blocks"]
    assert list(blocks[2]) == [240, 240, 1]  # 120 x 120 x 1 at offset 0
    raw["mesh"]["refinement_offset"] = -7  # 120 / 128 rounds to 1 cell
    with pytest.raises(RecipeError, match="refinement_offset"):
        get_recipe("cht-steady").generate(raw, tmp_path / "y", git=GIT, base_dir=base)


CW_STL = ROOT / "verification" / "composite_wall_stl"


def test_solids_only_stl_case(tmp_path):
    raw, base = load_config(CW_STL / "case.yaml")
    case = get_recipe("cht-steady").generate(raw, tmp_path / "cw", git=GIT, base_dir=base)
    assert FoamFile(case / "constant/regionProperties")["regions"] == [
        "fluid",
        [],
        "solid",
        ["heater", "spreader"],
    ]
    snappy = FoamFile(case / "system/snappyHexMeshDict")
    seeds = snappy["castellatedMeshControls", "locationsInMesh"]
    assert [name for _, name in seeds] == ["heater", "spreader"]  # no fluid seed
    T = FoamFieldFile(case / "0.orig/heater/T").boundary_field["heater_to_spreader"]
    assert list(T["thicknessLayers"]) == [1.0e-4] and list(T["kappaLayers"]) == [1.0]


def test_surfaces_need_a_fluid(tmp_path):
    raw, base = load_config(CW_STL / "case.yaml")
    raw["geometry"]["surfaces"] = {"plate": {"stl": "geometry/heater.stl"}}
    raw["boundaries"]["plate"] = {
        "where": {"surface": "plate"},
        "condition": {"type": "adiabatic"},
    }
    with pytest.raises(RecipeError, match="surfaces bound the fluid"):
        get_recipe("cht-steady").generate(raw, tmp_path / "x", git=GIT, base_dir=base)


def test_2d_stl_has_no_patch_smoothing(annulus, cube):
    snap_2d = FoamFile(annulus / "system/snappyHexMeshDict")["snapControls"]
    snap_3d = FoamFile(cube / "system/snappyHexMeshDict")["snapControls"]
    assert snap_2d["nSmoothPatch"] == 0  # smoothing bent the slab at coincident surfaces
    assert snap_3d["nSmoothPatch"] == 3  # the tutorial's value; exact in 3D
