"""The Fusion export script (tools/fusion/FoamtoolsExport) run against a stand-in for
Fusion's API, and `foamtools geometry import` / `check` on what it writes.

The stand-in implements only the calls the script makes, with Fusion's documented
behaviour: mesh coordinates and volumes in centimetres; a body inside a component is
a proxy whose bounding box and centre of mass are in the root's coordinates, while
its mesh may come back in the component's own (the case the script guards against).
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import types
from pathlib import Path

import pytest
from typer.testing import CliRunner

from foamtools.cli import app
from foamtools.geometry.stl import open_edges, read_stl, volume, write_stl

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "fusion" / "FoamtoolsExport" / "FoamtoolsExport.py"
runner = CliRunner()


# -- a stand-in for adsk.core / adsk.fusion ----------------------------------------------


class P:
    def __init__(self, x=0.0, y=0.0, z=0.0):
        self.x, self.y, self.z = x, y, z

    @staticmethod
    def create(x=0.0, y=0.0, z=0.0):
        return P(x, y, z)

    def transformBy(self, m):  # noqa: N802 (Fusion's name)
        self.x, self.y, self.z = self.x + m[0], self.y + m[1], self.z + m[2]
        return True


def ns(**kw):
    return types.SimpleNamespace(**kw)


def box_tris(lo, hi):
    """12 outward triangles of an axis-aligned box."""
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
         (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]  # fmt: skip
    quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (2, 3, 7, 6), (1, 2, 6, 5), (0, 4, 7, 3)]
    tris = []
    for a, b, c, d in quads:
        tris += [(v[a], v[b], v[c]), (v[a], v[c], v[d])]
    return tris


def fake_body(name, lo, hi, *, shift=(0.0, 0.0, 0.0), visible=True, solid=True):
    """A body whose true place (root coordinates, cm) is lo..hi; its mesh comes back
    ``shift`` away from there (in a component's coordinates) when shift isn't 0."""
    tris = box_tris([lo[i] - shift[i] for i in range(3)], [hi[i] - shift[i] for i in range(3)])
    nodes = [c for t in tris for p in t for c in p]
    mesh = ns(nodeCoordinatesAsDouble=nodes, nodeIndices=list(range(len(tris) * 3)))
    calc = ns(setQuality=lambda q: True, surfaceTolerance=0.0, calculate=lambda: mesh)
    vol = (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2])
    com = P(*[(lo[i] + hi[i]) / 2 for i in range(3)])
    occ = ns(transform2=shift) if any(shift) else None
    return ns(
        name=name, isVisible=visible, isSolid=solid,
        boundingBox=ns(minPoint=P(*lo), maxPoint=P(*hi)),
        physicalProperties=ns(volume=vol, centerOfMass=com),
        meshManager=ns(createMeshCalculator=lambda: calc), assemblyContext=occ,
    )  # fmt: skip


@pytest.fixture
def fusion(monkeypatch):
    adsk = types.ModuleType("adsk")
    core = types.ModuleType("adsk.core")
    fusion = types.ModuleType("adsk.fusion")
    core.Point3D = P
    core.DialogResults = ns(DialogOK=0, DialogCancel=1)
    fusion.TriangleMeshQualityOptions = ns(HighQualityTriangleMesh=13)
    adsk.core, adsk.fusion = core, fusion
    for name, mod in (("adsk", adsk), ("adsk.core", core), ("adsk.fusion", fusion)):
        monkeypatch.setitem(sys.modules, name, mod)
    spec = importlib.util.spec_from_file_location("FoamtoolsExport", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def design(root_bodies, occurrences):
    occs = [ns(fullPathName=path, bRepBodies=bodies) for path, bodies in occurrences]
    root = ns(bRepBodies=root_bodies, allOccurrences=occs)
    return ns(rootComponent=root, parentDocument=ns(name="Test assembly v1"))


def test_export_writes_metres_in_root_coordinates(fusion, tmp_path):
    d = design(
        [fake_body("Lid Body", (0, 0, 0), (2, 2, 2)), fake_body("hidden", (0, 0, 0), (1, 1, 1),
                                                                 visible=False)],
        [("Board:1", [fake_body("Lid Body", (10, 0, 0), (11, 3, 1), shift=(10, 0, 0)),
                      fake_body("sheet", (0, 0, 0), (1, 1, 1), solid=False)])],
    )  # fmt: skip
    report = fusion.export(d, str(tmp_path))
    assert "Wrote 2 STL files" in report and "hidden (hidden)" in report
    manifest = json.loads((tmp_path / "fusion_export.json").read_text())
    assert manifest["units"] == "m"
    by_name = {b["name"]: b for b in manifest["bodies"]}
    assert set(by_name) == {"lid_body", "board_lid_body"}  # second one prefixed
    assert by_name["board_lid_body"]["placement"] == "occurrence transform applied"
    assert by_name["lid_body"]["volume_m3"] == pytest.approx(8e-6)
    tris = read_stl(tmp_path / "board_lid_body.stl")
    xs = [p[0] for t in tris for p in t]
    assert min(xs) == pytest.approx(0.10) and max(xs) == pytest.approx(0.11)  # metres, root
    assert open_edges(tris) == 0 and volume(tris) == pytest.approx(3e-6, rel=1e-6)
    assert manifest["skipped"] == ["hidden (hidden)", "Board:1/sheet (not a closed solid)"]


def test_export_stops_on_a_body_that_does_not_line_up(fusion, tmp_path):
    body = fake_body("bad", (0, 0, 0), (1, 1, 1))
    body.physicalProperties.centerOfMass = P(5, 5, 5)
    body.boundingBox = ns(minPoint=P(4, 4, 4), maxPoint=P(6, 6, 6))
    good = fake_body("good", (0, 0, 0), (1, 1, 1))
    with pytest.raises(RuntimeError, match="doesn't line up"):
        fusion.export(design([good, body], []), str(tmp_path))
    assert not list(tmp_path.iterdir())  # nothing written, not even the good one


def test_geometry_import_checks_renames_and_writes(fusion, tmp_path):
    src = tmp_path / "export"
    src.mkdir()
    fusion.export(
        design([fake_body("Lid", (0, 0, 0), (2, 2, 2)), fake_body("Fin 1", (3, 0, 0), (4, 1, 1))],
               []),
        str(src),
    )  # fmt: skip
    out = tmp_path / "case" / "geometry"
    result = runner.invoke(
        app,
        ["geometry", "import", str(src), "--out", str(out), "--name", "fin_1=fin",
         "--config-dir", str(tmp_path / "case")],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert sorted(p.name for p in out.iterdir()) == ["fin.stl", "lid.stl"]
    assert (out / "fin.stl").read_text().startswith("solid fin\n")
    assert "fin: { type: solid, material: TODO, stl: geometry/fin.stl }" in result.output
    assert re.search(r"[+-]0.00%", result.output), result.output
    again = runner.invoke(app, ["geometry", "import", str(src), "--out", str(out)])
    assert again.exit_code == 1 and "--overwrite" in again.output
    bad = runner.invoke(
        app, ["geometry", "import", str(src), "--out", str(out), "--name", "nope=x"]
    )
    assert bad.exit_code == 1 and "no body called nope" in bad.output


def test_geometry_import_only_the_named_bodies(fusion, tmp_path):
    # a whole assembly exports hundreds of bodies (a board's components): import a few
    src = tmp_path / "export"
    src.mkdir()
    names = ["Lid", "Tie mount 1", "Tie mount 2", "R12"]
    parts = [fake_body(n, (2 * i, 0, 0), (2 * i + 1, 1, 1)) for i, n in enumerate(names)]
    fusion.export(design(parts, []), str(src))
    out = tmp_path / "geometry"
    result = runner.invoke(
        app,
        ["geometry", "import", str(src), "--out", str(out), "--only", "lid",
         "--only", "tie_mount_*", "--skip", "tie_mount_2", "--name", "lid=heatsink_lid"],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert sorted(p.name for p in out.iterdir()) == ["heatsink_lid.stl", "tie_mount_1.stl"]
    bad = runner.invoke(app, ["geometry", "import", str(src), "--out", str(out), "--only", "pcb*"])
    assert bad.exit_code == 1 and "--only pcb*: matches no body" in bad.output
    bad = runner.invoke(
        app, ["geometry", "import", str(src), "--out", str(out), "--only", "lid", "--skip", "r12"]
    )
    assert bad.exit_code == 1 and "no body called r12 among the --only bodies" in bad.output


def test_geometry_import_refuses_open_wrong_volume_and_unknown_units(tmp_path):
    src = tmp_path / "hand"
    src.mkdir()
    write_stl(src / "box.stl", "box", box_tris((0, 0, 0), (10, 10, 10)))  # mm
    result = runner.invoke(app, ["geometry", "import", str(src), "--out", str(tmp_path / "o")])
    assert result.exit_code == 1 and "give --units" in result.output
    result = runner.invoke(
        app, ["geometry", "import", str(src), "--out", str(tmp_path / "o"), "--units", "mm"]
    )
    assert result.exit_code == 0, result.output
    assert volume(read_stl(tmp_path / "o" / "box.stl")) == pytest.approx(1e-6)

    open_dir = tmp_path / "open"
    open_dir.mkdir()
    write_stl(open_dir / "lid.stl", "lid", box_tris((0, 0, 0), (1, 1, 1))[:-1])
    result = runner.invoke(
        app, ["geometry", "import", str(open_dir), "--out", str(tmp_path / "p"), "--units", "m"]
    )
    assert result.exit_code == 1 and "not closed" in result.output
    assert not (tmp_path / "p").exists()

    inside_out = tmp_path / "flip"
    inside_out.mkdir()
    tris = [(a, c, b) for a, b, c in box_tris((0, 0, 0), (1, 1, 1))]
    write_stl(inside_out / "cube.stl", "cube", tris)
    result = runner.invoke(
        app, ["geometry", "import", str(inside_out), "--out", str(tmp_path / "q"), "--units", "m"]
    )
    assert result.exit_code == 0 and "turned round" in result.output
    assert volume(read_stl(tmp_path / "q" / "cube.stl")) == pytest.approx(1.0)


def test_geometry_import_compares_with_the_cad_volume(fusion, tmp_path):
    src = tmp_path / "export"
    src.mkdir()
    fusion.export(design([fake_body("lid", (0, 0, 0), (2, 2, 2))], []), str(src))
    manifest = json.loads((src / "fusion_export.json").read_text())
    manifest["bodies"][0]["volume_m3"] *= 1.05  # Fusion says 5 % more than the mesh holds
    (src / "fusion_export.json").write_text(json.dumps(manifest))
    result = runner.invoke(app, ["geometry", "import", str(src), "--out", str(tmp_path / "o")])
    assert result.exit_code == 1 and "% off the CAD volume" in result.output


def test_geometry_check(tmp_path):
    write_stl(tmp_path / "a.stl", "a", box_tris((0, 0, 0), (100, 10, 10)))
    result = runner.invoke(app, ["geometry", "check", str(tmp_path / "a.stl")])
    assert result.exit_code == 0
    assert "closed" in result.output and "millimetres read as metres" in result.output
    result = runner.invoke(app, ["geometry", "check", str(tmp_path / "a.stl"), "--units", "mm"])
    assert "volume 10 cm3" in result.output and "read as" not in result.output


def test_damaged_manifests_and_stl_files_are_errors_not_tracebacks(fusion, tmp_path):
    src = tmp_path / "export"
    src.mkdir()
    fusion.export(design([fake_body("lid", (0, 0, 0), (2, 2, 2))], []), str(src))
    good = json.loads((src / "fusion_export.json").read_text())

    def attempt(manifest_text: str) -> str:
        (src / "fusion_export.json").write_text(manifest_text)
        r = runner.invoke(app, ["geometry", "import", str(src), "--out", str(tmp_path / "o")])
        assert r.exit_code == 1 and "Traceback" not in r.output
        return r.output

    assert "not readable JSON" in attempt("{oops")
    assert "not a foamtools CAD export" in attempt("[]")
    for change, message in [
        ({"file": "../elsewhere.stl"}, "needs a file"),
        ({"name": "Lid v2"}, "isn't a region name"),
        ({"volume_m3": "big"}, "volume_m3: a number"),
        ({"file": "gone.stl"}, "listed in the manifest but not in"),
    ]:
        doc = json.loads(json.dumps(good))
        doc["bodies"][0].update(change)
        assert message in attempt(json.dumps(doc))

    (src / "fusion_export.json").write_text(json.dumps(good))
    stl = src / good["bodies"][0]["file"]
    stl.write_text("solid x\n  facet normal 0 0 0\n    outer loop\n      vertex 1 2 x\n")
    for args in (["geometry", "import", str(src), "--out", str(tmp_path / "o")],
                 ["geometry", "check", str(stl)]):  # fmt: skip
        r = runner.invoke(app, args)
        assert r.exit_code == 1 and "malformed vertex line" in r.output
    stl.write_text("solid x\nendsolid x\n")
    r = runner.invoke(app, ["geometry", "check", str(stl)])
    assert r.exit_code == 1 and "no triangles" in r.output
    nan = "\n".join(["solid x", *["vertex nan 0 0"] * 3, "endsolid x"])
    stl.write_text(nan)
    r = runner.invoke(app, ["geometry", "check", str(stl)])
    assert r.exit_code == 1 and "aren't numbers" in r.output


def test_skipping_every_body_is_an_error(tmp_path):
    src = tmp_path / "hand"
    src.mkdir()
    write_stl(src / "box.stl", "box", box_tris((0, 0, 0), (1, 1, 1)))
    r = runner.invoke(
        app, ["geometry", "import", str(src), "--out", str(tmp_path / "o"), "--units", "m",
              "--skip", "box"],
    )  # fmt: skip
    assert r.exit_code == 1 and "nothing to import" in r.output


def test_orient_turns_single_triangles_and_faces_voids_inward():
    """Triangles flipped one by one leave the volume's sign (and, on a face through the
    origin, its value) unchanged: neighbours must agree. A void's shell faces inward."""
    from foamtools.geometry.stl import orient
    from foamtools.recipes.base import RecipeError

    cube = box_tris((0, 0, 0), (1, 1, 1))
    patchy = [(a, c, b) if i in (10, 11) else (a, b, c) for i, (a, b, c) in enumerate(cube)]
    assert volume(patchy) == pytest.approx(1.0)  # the x = 0 face: no volume either way
    assert orient(patchy, "cube") == cube
    hollow = box_tris((0, 0, 0), (10, 10, 10)) + box_tris((4, 4, 4), (6, 6, 6))  # void outward
    assert volume(hollow) == pytest.approx(1008.0)
    assert volume(orient(hollow, "hollow")) == pytest.approx(992.0)
    assert orient(orient(hollow, "hollow"), "hollow") == orient(hollow, "hollow")
    two = box_tris((0, 0, 0), (1, 1, 1)) + [(a, c, b) for a, b, c in box_tris((3, 0, 0), (4, 1, 1))]
    assert volume(orient(two, "two lumps")) == pytest.approx(2.0)
    with pytest.raises(RecipeError, match="isn't a closed surface"):
        orient(cube + cube[:2], "doubled")


def test_geometry_import_turns_patchy_and_hollow_bodies(tmp_path):
    src = tmp_path / "hand"
    src.mkdir()
    cube = box_tris((0, 0, 0), (10, 10, 10))
    patchy = [(a, c, b) if i in (10, 11) else (a, b, c) for i, (a, b, c) in enumerate(cube)]
    write_stl(src / "patchy.stl", "patchy", patchy)
    write_stl(src / "hollow.stl", "hollow", cube + box_tris((4, 4, 4), (6, 6, 6)))
    r = runner.invoke(app, ["geometry", "check", str(src / "patchy.stl"), "--units", "mm"])
    assert "some triangles inside-out" in r.output
    r = runner.invoke(
        app, ["geometry", "import", str(src), "--out", str(tmp_path / "o"), "--units", "mm"]
    )
    assert r.exit_code == 0, r.output
    assert "turned round" in r.output
    assert orient_free(read_stl(tmp_path / "o" / "patchy.stl"))
    assert volume(read_stl(tmp_path / "o" / "hollow.stl")) == pytest.approx(0.992e-6)


def orient_free(tris) -> bool:
    from foamtools.geometry.stl import orient

    return orient(tris, "x") == tris


def test_hand_stls_that_would_share_a_name_and_upper_case_suffixes(tmp_path):
    src = tmp_path / "hand"
    src.mkdir()
    write_stl(src / "LID.STL", "lid", box_tris((0, 0, 0), (1, 1, 1)))
    r = runner.invoke(
        app, ["geometry", "import", str(src), "--out", str(tmp_path / "o"), "--units", "m"]
    )
    assert r.exit_code == 0 and (tmp_path / "o" / "lid.stl").is_file()  # .STL found
    write_stl(src / "lid-1.stl", "lid", box_tris((2, 0, 0), (3, 1, 1)))
    write_stl(src / "lid_1.stl", "lid", box_tris((4, 0, 0), (5, 1, 1)))
    r = runner.invoke(
        app, ["geometry", "import", str(src), "--out", str(tmp_path / "p"), "--units", "m"]
    )
    assert r.exit_code == 1 and "lid-1.stl, lid_1.stl" in r.output


def test_both_manifests_and_an_only_for_a_body_the_export_left_out(fusion, tmp_path):
    src = tmp_path / "export"
    src.mkdir()
    fusion.export(design([fake_body("lid", (0, 0, 0), (2, 2, 2))], []), str(src))
    with pytest.raises(RuntimeError, match="already holds an export"):  # Fusion: empty folder
        fusion.export(design([fake_body("lid", (0, 0, 0), (2, 2, 2))], []), str(src))
    doc = json.loads((src / "fusion_export.json").read_text())
    doc["skipped"] = ["Base/gasket (hidden)"]
    (src / "fusion_export.json").write_text(json.dumps(doc))
    r = runner.invoke(
        app, ["geometry", "import", str(src), "--out", str(tmp_path / "o"), "--only", "gasket"]
    )
    assert r.exit_code == 1 and "the export left out: Base/gasket (hidden)" in r.output
    (src / "cad_export.json").write_text("{}")
    r = runner.invoke(app, ["geometry", "import", str(src), "--out", str(tmp_path / "o")])
    assert r.exit_code == 1 and "holds both" in r.output
