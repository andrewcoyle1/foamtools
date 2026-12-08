"""foamtools geometry solidworks against a stand-in for the SOLIDWORKS API.

The stand-in implements only the calls the exporter makes, with the behaviour the
SOLIDWORKS API Help 2026 documents (metres; GetBodies3 returns (bodies, info); a body's
mass properties are [CoMx, CoMy, CoMz, Volume, ...]). Its tessellation hands out fins
in a scrambled order and direction, which the API leaves undocumented. The real
program has been run against SOLIDWORKS separately.
"""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from foamtools.cli import app
from foamtools.geometry import solidworks
from foamtools.geometry.stl import open_edges, read_stl, volume
from foamtools.recipes.base import RecipeError

runner = CliRunner()

CUBE_FACES = [  # corner ids of a unit cube, two triangles per face (any winding)
    [(0, 1, 2), (0, 2, 3)], [(4, 6, 5), (4, 7, 6)], [(0, 4, 5), (0, 5, 1)],
    [(1, 5, 6), (1, 6, 2)], [(2, 6, 7), (2, 7, 3)], [(3, 7, 4), (3, 4, 0)],
]  # fmt: skip


def corners(lo, hi):
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    return [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
            (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]  # fmt: skip


class Xform:
    """A MathTransform: ArrayData = 3x3 rotation (rows), translation, scale, 3 unused."""

    def __init__(self, rot, t):
        self.ArrayData = (*[x for row in rot for x in row], *t, 1.0, 0.0, 0.0, 0.0)

    def apply(self, p):
        a = self.ArrayData
        r = [a[0:3], a[3:6], a[6:9]]
        return tuple(sum(p[i] * r[i][j] for i in range(3)) + a[9 + j] for j in range(3))


class Tess:
    def __init__(self, body):
        self.body = body
        self.NeedFaceFacetMap = self.ImprovedQuality = False
        self.MatchType = -1
        self.CurveChordTolerance = self.SurfacePlaneTolerance = None
        self.fins, self.facets = [], {}
        for f, tris in enumerate(body.faces):
            ids = []
            for tri in tris:
                fins = []
                for j in range(3):
                    a, b = tri[j], tri[(j + 1) % 3]
                    if (len(self.fins) + f) % 3 == 0:
                        a, b = b, a  # fins run either way
                    self.fins.append((a, b))
                    fins.append(len(self.fins) - 1)
                if len(ids) % 2:
                    fins.reverse()  # and in any order
                self.facets[len(self.facets)] = fins
                ids.append(len(self.facets) - 1)
            body.face_objs[f].facets = ids

    def Tessellate(self):  # noqa: N802 (SOLIDWORKS' names)
        assert self.NeedFaceFacetMap and self.MatchType == 0
        return True

    def GetFaceFacets(self, face):  # noqa: N802
        return tuple(face.facets)

    def GetFacetFins(self, facet):  # noqa: N802
        return tuple(self.facets[facet])

    def GetFinVertices(self, fin):  # noqa: N802
        return self.fins[fin]

    def GetVertexPoint(self, v):  # noqa: N802
        return self.body.points[v]


class Face:
    facets: list = []


class Body:
    def __init__(self, name, lo, hi, visible=True, faces=CUBE_FACES):
        self.Name, self.Visible = name, visible
        self.points = corners(lo, hi)
        self.faces = faces
        self.face_objs = [Face() for _ in faces]
        self.moved_mass_only = False

    def GetType(self):  # noqa: N802
        return 0

    def GetFaces(self):  # noqa: N802
        return tuple(self.face_objs)

    def GetTessellation(self, faces):  # noqa: N802
        # all faces: an empty VARIANT (SOLIDWORKS 2026 throws on None, a COM null)
        if faces is not None:
            import pythoncom

            assert faces.varianttype == pythoncom.VT_EMPTY
        return Tess(self)

    def Copy2(self, preserve):  # noqa: N802
        twin = Body(self.Name, (0, 0, 0), (1, 1, 1), self.Visible, self.faces)
        twin.points = list(self.points)
        twin.moved_mass_only = self.moved_mass_only
        return twin

    def ApplyTransform(self, xform):  # noqa: N802
        if self.moved_mass_only:  # a body whose mesh stays put while its mass moves
            self.com_shift = xform
            return True
        self.points = [xform.apply(p) for p in self.points]
        return True

    def GetMassProperties(self, density):  # noqa: N802
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        zs = [p[2] for p in self.points]
        com = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, (min(zs) + max(zs)) / 2)
        if getattr(self, "com_shift", None) is not None:
            com = self.com_shift.apply(com)
        vol = (max(xs) - min(xs)) * (max(ys) - min(ys)) * (max(zs) - min(zs))
        return (*com, vol, 0.0, vol * density, 0, 0, 0, 0, 0, 0)


class Component:
    def __init__(self, name, bodies, xform, hidden=False):
        self.Name2, self.bodies, self.Transform2, self.hidden = name, bodies, xform, hidden

    def IsHidden(self, consider_suppressed):  # noqa: N802
        return self.hidden

    def GetBodies3(self, kind, info):  # noqa: N802
        assert kind == 0
        return tuple(self.bodies), tuple(1 for _ in self.bodies)


class Assembly:
    def __init__(self, components, title="Enclosure.SLDASM"):
        self.components, self.title, self.resolved = components, title, False

    def GetType(self):  # noqa: N802
        return 2

    def GetTitle(self):  # noqa: N802
        return self.title

    def ResolveAllLightWeightComponents(self, warn):  # noqa: N802
        self.resolved = True
        return 0

    def GetComponents(self, top_only):  # noqa: N802
        assert top_only is False
        return tuple(self.components)


class Part:
    def __init__(self, bodies):
        self.bodies = bodies

    def GetType(self):  # noqa: N802
        return 1

    def GetTitle(self):  # noqa: N802
        return "Lid.SLDPRT"

    def GetBodies2(self, kind, visible_only):  # noqa: N802
        return tuple(self.bodies)


class App:
    def __init__(self, doc):
        self.ActiveDoc = doc
        self.CommandInProgress = False


QUARTER_TURN = ((0, 1, 0), (-1, 0, 0), (0, 0, 1))  # x axis -> +y
IDENTITY = ((1, 0, 0), (0, 1, 0), (0, 0, 1))


def enclosure():
    lid = Body("Boss-Extrude1", (0, 0, 0), (0.2, 0.1, 0.01))
    pedestal = Body("Boss-Extrude1", (0, 0, 0), (0.06, 0.04, 0.009))
    screw = Body("Screw", (0, 0, 0), (0.003, 0.003, 0.01))
    return Assembly([
        Component("Heatsink lid-1", [lid], Xform(IDENTITY, (0, 0, 0.02))),
        Component("Pedestal-1", [pedestal], Xform(QUARTER_TURN, (0.1, 0.0, 0.0))),
        Component("Screws/Screw-3", [screw], Xform(IDENTITY, (0, 0, 0)), hidden=True),
    ])  # fmt: skip


def test_assembly_bodies_land_in_the_assembly_and_import(tmp_path):
    doc = enclosure()
    exp = solidworks.export(tmp_path / "export", app=App(doc))
    assert doc.resolved
    manifest = json.loads((tmp_path / "export" / "cad_export.json").read_text())
    assert manifest["foamtools_cad_export"] == 1 and manifest["source"] == "solidworks"
    assert [b["name"] for b in manifest["bodies"]] == ["heatsink_lid", "pedestal"]
    assert manifest["skipped"] == ["Screws/Screw-3 (hidden or suppressed)"]
    assert {b["placement"] for b in exp.bodies} == {"component transform applied"}
    ped = read_stl(tmp_path / "export" / "pedestal.stl")
    assert open_edges(ped) == 0 and volume(ped) == pytest.approx(0.06 * 0.04 * 0.009, rel=1e-6)
    xs = [p[0] for t in ped for p in t]
    ys = [p[1] for t in ped for p in t]
    # turned a quarter: its 60 mm now along y, at x = 0.1 - 0.04 .. 0.1
    assert (min(xs), max(xs)) == pytest.approx((0.06, 0.1), abs=1e-6)
    assert (min(ys), max(ys)) == pytest.approx((0.0, 0.06), abs=1e-6)

    result = runner.invoke(
        app, ["geometry", "import", str(tmp_path / "export"), "--out", str(tmp_path / "g")]
    )
    assert result.exit_code == 0, result.output
    assert "+0.00%" in result.output


def test_only_names_and_errors(tmp_path):
    exp = solidworks.export(tmp_path / "a", app=App(enclosure()), only=("ped*",))
    assert [b["name"] for b in exp.bodies] == ["pedestal"]
    with pytest.raises(RecipeError, match="--only fan: matches no body"):
        solidworks.export(tmp_path / "b", app=App(enclosure()), only=("fan",))
    with pytest.raises(RecipeError, match="give an empty folder"):
        solidworks.export(tmp_path / "a", app=App(enclosure()))
    with pytest.raises(RecipeError, match="no document open"):
        solidworks.export(tmp_path / "c", app=App(None))
    with pytest.raises(RecipeError, match="above 0"):
        solidworks.export(tmp_path / "d", app=App(enclosure()), tolerance_mm=0)


def test_a_mesh_that_does_not_line_up_stops_the_export(tmp_path):
    doc = enclosure()
    doc.components[1].bodies[0].moved_mass_only = True
    with pytest.raises(RecipeError, match="centre of mass"):
        solidworks.export(tmp_path / "x", app=App(doc))
    assert not (tmp_path / "x").exists()  # nothing written, not even the lid


def test_an_open_body_is_left_out_and_said_why(tmp_path):
    # as an imported reference body with two overlapping faces did on a real assembly
    holed = Body("Shell", (0, 0, 0), (1, 1, 1), faces=CUBE_FACES[:-1])
    doc = Assembly([Component("Shell-1", [holed], Xform(IDENTITY, (0, 0, 0)))])
    with pytest.raises(RecipeError, match="no body to export.*shell.*isn't a closed surface"):
        solidworks.export(tmp_path / "x", app=App(doc))
    assert not (tmp_path / "x").exists()
    doc = enclosure()
    doc.components.append(Component("Shell-1", [holed], Xform(IDENTITY, (5, 0, 0))))
    exp = solidworks.export(tmp_path / "y", app=App(doc))
    assert "shell" not in [b["name"] for b in exp.bodies] and len(exp.bodies) >= 2
    assert any(s.startswith("shell (its mesh isn't a closed surface") for s in exp.skipped)
    manifest = json.loads((tmp_path / "y" / "cad_export.json").read_text(encoding="utf-8"))
    assert manifest["skipped"] == exp.skipped


def test_command_in_progress_while_reading_and_put_back(tmp_path, monkeypatch):
    app, seen, facets = App(enclosure()), [], solidworks._facets
    app.CommandInProgress = "theirs"

    def watched(body, tol):
        seen.append(app.CommandInProgress)
        return facets(body, tol)

    monkeypatch.setattr(solidworks, "_facets", watched)
    solidworks.export(tmp_path / "a", app=app)
    assert seen and set(seen) == {True} and app.CommandInProgress == "theirs"
    doc = enclosure()
    doc.components[1].bodies[0].moved_mass_only = True
    app = App(doc)
    with pytest.raises(RecipeError, match="centre of mass"):
        solidworks.export(tmp_path / "b", app=app)
    assert app.CommandInProgress is False


def test_instances_of_a_part_take_their_component_names(tmp_path):
    # as a real assembly lists screws: component "ISO 4762 M4 x 8 - 8C-37", part "ISO ..."
    doc = Assembly([
        Component(f"ISO 4762 M4 x 8 - 8C-{k}", [Body("Screw", (k, 0, 0), (k + 1, 1, 1))],
                  Xform(IDENTITY, (0, 0, 0)))
        for k in (1, 37)
    ])  # fmt: skip
    exp = solidworks.export(tmp_path / "s", app=App(doc))
    assert [b["name"] for b in exp.bodies] == ["iso_4762_m4_x_8_8c", "iso_4762_m4_x_8_8c_37"]


def test_a_part_and_bodies_with_the_same_name(tmp_path):
    part = Part([Body("Lid", (0, 0, 0), (1, 1, 1)), Body("Lid", (2, 0, 0), (3, 1, 1)),
                 Body("Hidden", (0, 0, 0), (1, 1, 1), visible=False)])  # fmt: skip
    exp = solidworks.export(tmp_path / "p", app=App(part))
    assert [b["name"] for b in exp.bodies] == ["lid", "lid_2"]
    assert {b["placement"] for b in exp.bodies} == {"as in the part"}
    assert exp.skipped == ["Hidden (hidden)"]


def test_cli_without_solidworks(tmp_path, monkeypatch):
    def nothing_running():
        raise RecipeError("SOLIDWORKS isn't running")

    monkeypatch.setattr(solidworks, "connect", nothing_running)
    result = runner.invoke(app, ["geometry", "solidworks", str(tmp_path / "o")])
    assert result.exit_code == 1 and "isn't running" in result.output


def test_a_solidworks_failure_names_the_body_not_a_traceback(tmp_path, monkeypatch):
    """pywintypes.com_error isn't an OSError, and a None from SOLIDWORKS isn't a list:
    both come out as a RecipeError naming the body, and nothing is written."""

    class ComError(Exception):  # stands in for pywintypes.com_error
        pass

    doc = enclosure()

    def gone(self, faces):
        raise ComError("The RPC server is unavailable.")

    monkeypatch.setattr(Body, "GetTessellation", gone)
    with pytest.raises(RecipeError, match="body 'heatsink_lid': SOLIDWORKS failed.*RPC"):
        solidworks.export(tmp_path / "x", app=App(doc))
    monkeypatch.undo()
    monkeypatch.setattr(Body, "GetMassProperties", lambda self, density: None)
    with pytest.raises(RecipeError, match="gave no mass properties"):
        solidworks.export(tmp_path / "y", app=App(enclosure()))
    assert not (tmp_path / "x").exists() and not (tmp_path / "y").exists()

    class Busy:
        CommandInProgress = False

        @property
        def ActiveDoc(self):  # noqa: N802
            raise ComError("Call was rejected by callee.")

    with pytest.raises(RecipeError, match="listing the bodies.*rejected"):
        solidworks.export(tmp_path / "z", app=Busy())


def test_the_same_model_exports_byte_identical_files(tmp_path):
    for k in (1, 2):
        solidworks.export(tmp_path / f"e{k}", app=App(enclosure()))
    one = {p.name: p.read_bytes() for p in (tmp_path / "e1").iterdir()}
    two = {p.name: p.read_bytes() for p in (tmp_path / "e2").iterdir()}
    assert one == two and "cad_export.json" in one
