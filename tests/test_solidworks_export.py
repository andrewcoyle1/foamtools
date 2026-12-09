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

    def __init__(self, body=None, tris=()):
        self.body, self.tris = body, tris

    def GetArea(self):  # noqa: N802 (m2, from the body's corners as they are now)
        import math

        total = 0.0
        for a, b, c in self.tris:
            p, q, r = (self.body.points[i] for i in (a, b, c))
            u = [q[i] - p[i] for i in range(3)]
            v = [r[i] - p[i] for i in range(3)]
            n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            total += 0.5 * math.sqrt(sum(x * x for x in n))
        return total


class Body:
    def __init__(self, name, lo, hi, visible=True, faces=CUBE_FACES):
        self.Name, self.Visible = name, visible
        self.points = corners(lo, hi)
        self.faces = faces
        self.face_objs = [Face(self, f) for f in faces]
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


class Configured:
    """IModelDoc2's configuration calls; one configuration, "Default", unless given."""

    configs: dict | None = None
    active = "Default"

    def GetActiveConfiguration(self):  # noqa: N802
        return type("Configuration", (), {"Name": self.active})()

    def GetConfigurationNames(self):  # noqa: N802
        return tuple(self.configs or ("Default",))

    def ShowConfiguration2(self, name):  # noqa: N802
        if name not in (self.configs or ("Default",)):
            return False
        self.active = name
        return True


class Assembly(Configured):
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


class Part(Configured):
    def __init__(self, bodies, configs=None, active="Default"):
        self._bodies, self.configs, self.active = bodies, configs, active

    @property
    def bodies(self):
        return self.configs[self.active] if self.configs else self._bodies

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

    with pytest.raises(RecipeError, match="reading the open document.*rejected"):
        solidworks.export(tmp_path / "z", app=Busy())


def test_the_same_model_exports_byte_identical_files(tmp_path):
    for k in (1, 2):
        solidworks.export(tmp_path / f"e{k}", app=App(enclosure()))
    one = {p.name: p.read_bytes() for p in (tmp_path / "e1").iterdir()}
    two = {p.name: p.read_bytes() for p in (tmp_path / "e2").iterdir()}
    assert one == two and "cad_export.json" in one


def test_a_method_whose_result_came_back_as_a_com_object():
    """Late binding fetches a no-argument method's result as if it were a property; a
    COM object result (it has _oleobj_) is callable, but calling it invokes its default
    member. Found listing a part's configurations (GetActiveConfiguration)."""

    class Configuration:
        _oleobj_ = object()
        Name = "Default"

        def __call__(self):
            raise AssertionError("Member not found")

    class Doc:
        GetActiveConfiguration = Configuration()
        GetTitle = "box.SLDPRT"

        def GetType(self):  # noqa: N802
            return 1

    doc = Doc()
    assert solidworks._call(doc, "GetActiveConfiguration").Name == "Default"
    assert solidworks._call(doc, "GetTitle") == "box.SLDPRT"
    assert solidworks._call(doc, "GetType") == 1


def test_body_names_lose_their_folder_and_count():
    # as a real part listed its bodies (SOLIDWORKS 2026)
    assert solidworks._body_name("heatsink_lid[1]") == "heatsink_lid"
    assert solidworks._body_name("<ssd_bodies>-<ssd_block[1]>") == "ssd_block"
    assert solidworks._body_name("Boss-Extrude1") == "Boss-Extrude1"
    assert solidworks._body_name("a-b") == "a-b"


def configured_part():
    lid = Body("heatsink_lid[1]", (0, 0, 0), (0.2, 0.1, 0.01))
    ssd = Body("<ssd_bodies>-<ssd_block[1]>", (0, 0, 0.02), (0.02, 0.02, 0.03))
    return Part(None, configs={"Default": [lid], "With SSD": [lid, ssd]}, active="Default")


def test_a_configuration_is_shown_for_the_export_then_put_back(tmp_path):
    part = configured_part()
    exp = solidworks.export(tmp_path / "a", app=App(part), configuration="With SSD")
    assert [b["name"] for b in exp.bodies] == ["heatsink_lid", "ssd_block"]
    assert [b["body"] for b in exp.bodies] == ["heatsink_lid[1]", "<ssd_bodies>-<ssd_block[1]>"]
    assert part.active == "Default"
    manifest = json.loads((tmp_path / "a" / "cad_export.json").read_text(encoding="utf-8"))
    assert manifest["configuration"] == "With SSD"
    # without --configuration: the active one, recorded
    exp = solidworks.export(tmp_path / "b", app=App(part))
    assert [b["name"] for b in exp.bodies] == ["heatsink_lid"] and exp.configuration == "Default"


def test_an_unknown_configuration_or_a_failed_export_puts_it_back(tmp_path):
    part = configured_part()
    with pytest.raises(RecipeError, match="--configuration Tall: .*has no such.*With SSD"):
        solidworks.export(tmp_path / "a", app=App(part), configuration="Tall")
    assert part.active == "Default" and not (tmp_path / "a").exists()
    with pytest.raises(RecipeError, match="--only fan: matches no body"):
        solidworks.export(tmp_path / "b", app=App(part), configuration="With SSD", only=("fan",))
    assert part.active == "Default"


def test_a_configuration_that_cannot_be_shown_again_is_said(tmp_path, monkeypatch):
    part = configured_part()
    show = Part.ShowConfiguration2
    monkeypatch.setattr(Part, "ShowConfiguration2",
                        lambda self, n: n != "Default" and show(self, n))  # fmt: skip
    with pytest.raises(RecipeError, match="exported to .*still shows configuration 'With SSD'"):
        solidworks.export(tmp_path / "a", app=App(part), configuration="With SSD")
    assert (tmp_path / "a" / "cad_export.json").exists()


def test_cli_configuration(tmp_path, monkeypatch):
    part = configured_part()
    monkeypatch.setattr(solidworks, "connect", lambda: App(part))
    result = runner.invoke(
        app, ["geometry", "solidworks", str(tmp_path / "o"), "--configuration", "With SSD"]
    )
    assert result.exit_code == 0, result.output
    assert "of Lid.SLDPRT (With SSD)" in result.output and "ssd_block.stl" in result.output


SLDMAT = """<?xml version="1.0" encoding="utf-16"?>
<mstns:materials xmlns:mstns="http://www.solidworks.com/sldmaterials" version="2008.03">
  <classification name="Aluminium Alloys">
    <material name="6063-T4" matid="1">
      <physicalproperties>
        <EX displayname="Elastic Modulus" value="69000000000" />
        <KX displayname="Thermal Conductivity" value="200" />
        <DENS displayname="Density" value="0.27E+04" />
        <C displayname="Specific Heat" value="900" usepropertycurve="1" />
      </physicalproperties>
    </material>
  </classification>
  <classification name="Other">
    <material name="Silicon Rubber" matid="2">
      <physicalproperties><DENS displayname="Density" value="1246.5" /></physicalproperties>
    </material>
  </classification>
</mstns:materials>
"""


class MaterialApp(App):
    """App with the material database calls: the installed folder under ``install``,
    and one more folder from the options."""

    def __init__(self, doc, install, extra=""):
        super().__init__(doc)
        self.install, self.extra = install, extra

    def GetExecutablePath(self):  # noqa: N802
        return str(self.install)

    def GetCurrentLanguage(self):  # noqa: N802
        return "english"

    def GetUserPreferenceStringValue(self, which):  # noqa: N802
        assert which == solidworks.MATERIAL_FOLDERS
        return self.extra


class MaterialBody(Body):
    def __init__(self, *args, material=("", ""), **kw):
        super().__init__(*args, **kw)
        self.material = material

    def GetMaterialPropertyName(self, config):  # noqa: N802
        assert config == "Default"
        return self.material


class MaterialPart(Part):
    def __init__(self, bodies, material=("", "")):
        super().__init__(bodies)
        self.material = material

    def GetMaterialPropertyName2(self, config):  # noqa: N802
        return self.material


def install(tmp_path):
    folder = tmp_path / "SW" / "lang" / "english" / "sldmaterials"
    folder.mkdir(parents=True)
    (folder / "solidworks materials.sldmat").write_text(SLDMAT, encoding="utf-16")
    return tmp_path / "SW"


def test_materials_recorded_with_properties(tmp_path):
    part = MaterialPart([
        MaterialBody("lid", (0, 0, 0), (0.1, 0.1, 0.01),
                     material=("6063-T4", "SOLIDWORKS Materials")),
        MaterialBody("gasket", (0, 0, 0.01), (0.1, 0.1, 0.012),
                     material=("Silicon Rubber", "SOLIDWORKS Materials")),
        MaterialBody("pcb", (0, 0, 0.02), (0.05, 0.05, 0.021)),  # the part's material
        MaterialBody("odd", (0, 0, 0.03), (0.01, 0.01, 0.031), material=("Foam", "Mine")),
    ], material=("Unobtainium", "SOLIDWORKS Materials"))  # fmt: skip
    exp = solidworks.export(tmp_path / "out", app=MaterialApp(part, install(tmp_path)))
    got = {b["name"]: b["material"] for b in exp.bodies}
    assert got["lid"] == {
        "name": "6063-T4", "database": "SOLIDWORKS Materials", "k_W_per_mK": 200.0,
        "rho_kg_per_m3": 2700.0, "cp_J_per_kgK": 900.0,
        "temperature_dependent": ["cp_J_per_kgK"],
    }  # fmt: skip
    assert got["gasket"]["rho_kg_per_m3"] == 1246.5
    assert got["gasket"]["note"] == "SOLIDWORKS has no k_W_per_mK, cp_J_per_kgK"
    assert got["pcb"]["name"] == "Unobtainium"
    assert got["pcb"]["note"] == "'Unobtainium' not in database 'SOLIDWORKS Materials'"
    assert got["odd"]["note"] == "database 'Mine' not found"
    manifest = json.loads((tmp_path / "out" / "cad_export.json").read_text())
    assert manifest["bodies"][0]["material"]["k_W_per_mK"] == 200.0


def test_no_material_and_custom_folder(tmp_path):
    custom = tmp_path / "custom"
    custom.mkdir()
    (custom / "Mine.sldmat").write_text(SLDMAT.replace("Silicon Rubber", "Foam"), encoding="utf-16")
    part = MaterialPart([
        MaterialBody("bare", (0, 0, 0), (0.1, 0.1, 0.01)),
        MaterialBody("foam", (0, 0, 0.01), (0.1, 0.1, 0.012), material=("Foam", "Mine")),
    ])  # fmt: skip
    app_ = MaterialApp(part, tmp_path / "nowhere", extra=f" {custom} ;")
    exp = solidworks.export(tmp_path / "out", app=app_)
    got = {b["name"]: b["material"] for b in exp.bodies}
    assert got["bare"] is None
    assert got["foam"]["rho_kg_per_m3"] == 1246.5


def test_manifest_records_each_face_as_a_run_of_triangles(tmp_path):
    """faces: [{area_m2, triangles}] in GetFaces order; the runs tile the STL's triangles
    in order (orient turns triangles but keeps them in place), each run's area the face's."""
    from foamtools.geometry.draft import area

    solidworks.export(tmp_path / "x", app=App(enclosure()))
    manifest = json.loads((tmp_path / "x" / "cad_export.json").read_text(encoding="utf-8"))
    for b in manifest["bodies"]:
        tris = read_stl(tmp_path / "x" / b["file"])
        assert sum(f["triangles"] for f in b["faces"]) == len(tris) == b["triangles"]
        start = 0
        for f in b["faces"]:
            run = tris[start : start + f["triangles"]]
            start += f["triangles"]
            assert area(run) == pytest.approx(f["area_m2"], rel=1e-6)
            # one face: its triangles share a plane (a cube's face)
            normals = {tuple(round(c, 6) for c in _unit(t)) for t in run}
            assert len(normals) == 1


def _unit(t):
    p, q, r = t
    u = [q[i] - p[i] for i in range(3)]
    v = [r[i] - p[i] for i in range(3)]
    n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    ln = sum(x * x for x in n) ** 0.5
    return tuple(x / ln for x in n)
