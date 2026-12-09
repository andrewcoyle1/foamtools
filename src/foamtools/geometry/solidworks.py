"""Export the part or assembly open in SOLIDWORKS: one STL per visible solid body, in
metres, in the assembly's coordinates, plus cad_export.json for ``geometry import``.

Talks to a running SOLIDWORKS over COM (pywin32: ``pip install -e .[solidworks]``).
Nothing in SOLIDWORKS is changed or saved; lightweight components are resolved in the
session so their bodies can be read.

API names used, checked against the SOLIDWORKS API Help 2026 (help.solidworks.com):
ProgID SldWorks.Application; ISldWorks.ActiveDoc; IModelDoc2.GetType (swDocumentTypes_e:
part 1, assembly 2), IModelDoc2.GetTitle; IAssemblyDoc.GetComponents(ToplevelOnly),
ResolveAllLightWeightComponents(WarnUser); IComponent2.Name2, IsHidden(ConsiderSuppressed),
GetBodies3(BodyType, out BodiesInfo), Transform2; IPartDoc.GetBodies2(BodyType,
VisibleOnly); swBodyType_e swSolidBody 0; IBody2.Name, Visible, GetType, Copy2
(PreserveFaceIDs), ApplyTransform(MathTransform), GetMassProperties(Density) ->
[CoMx, CoMy, CoMz, Volume, ...], GetFaces, GetTessellation(FaceList); ITessellation
NeedFaceFacetMap, ImprovedQuality, MatchType (swTesselationMatchFacetTopology 0:
"matching facet vertices across a common edge"), CurveChordTolerance,
SurfacePlaneTolerance, Tessellate, GetFaceFacets(face), GetFacetFins(facet),
GetFinVertices(fin), GetVertexPoint(vertex). The API works in metres whatever the
document's units. Configurations, checked in the installed type library (SOLIDWORKS
2026): IModelDoc2.GetConfigurationNames(), ShowConfiguration2(Name) -> bool,
GetActiveConfiguration() -> IConfiguration (.Name).

Not documented: whether a body from GetBodies3 is in its component's or the assembly's
space. Each body is copied and moved by its component's Transform2, as the API's
"Combine Assembly Components into Part" example does. The centre-of-mass check below
compares the mesh with that moved copy, so it catches facets that don't belong to the
body, not a transform applied twice; the placement itself was checked on a real
assembly instead (8 Dec 2026: lid, gasket and tray boxes equal to a Fusion export's to
0.001 mm after one rigid move between the two models' frames). Nor is the order of a
facet's fins documented: each body's triangles are oriented from their shared edges
(stl.orient: outward, a void's shell inward) and must form a closed surface.

Materials, checked in the installed interop libraries (SOLIDWORKS 2026, 8 Dec 2026):
IBody2.GetMaterialPropertyName(ConfigName, out Database) -> name (a body's own material;
'' if none), IPartDoc.GetMaterialPropertyName2(ConfigName, out Database) (the part's),
IComponent2.ReferencedConfiguration, IComponent2.GetModelDoc2(),
ISldWorks.GetExecutablePath(), GetCurrentLanguage(), GetUserPreferenceStringValue(
swFileLocationsMaterialDatabases = 28, swconst). The properties are read from the
material database files (.sldmat: XML; per material, physicalproperties KX, DENS, C in
SI units, as the installed "solidworks materials.sldmat" holds them): the installed
ones in <install>/lang/<language>/sldmaterials and the folders in Options, File
Locations, Material Databases. Run on a real part 8 Dec 2026: a body's own material
came back as (name, database), the part's needed a by-reference out argument.

Found on the first real run (SOLIDWORKS 2026 SP4.1, 8 Dec 2026): GetTessellation needs
an empty VARIANT, not None; and ISldWorks.CommandInProgress (in the installed type
library) set while reading facets makes them ~7x faster in a SOLIDWORKS with a window,
with the same triangles. It is put back as it was afterwards.

Faces (9 Dec 2026): the triangles are read face by face (IBody2.GetFaces order), so the
manifest records each face as a run of them, with IFace2.GetArea() (m2; checked in the
installed interop 34.4.1.1011): ``faces: [{area_m2, triangles}, ...]``. ``geometry import
--choices`` finds a face the add-in picked (its body, area and a point on it) among
them, and writes the body's STL with that face in a named group.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from fnmatch import fnmatchcase
from pathlib import Path

from foamtools.geometry.cadexport import Export, Tri, box_of, centroid
from foamtools.geometry.stl import orient as _orient
from foamtools.recipes.base import RecipeError

PROGID = "SldWorks.Application"
DOC_PART, DOC_ASSEMBLY = 1, 2  # swDocumentTypes_e
SOLID_BODY = 0  # swBodyType_e.swSolidBody
MATCH_FACET_TOPOLOGY = 0  # swTesselationMatchType_e (sic)
MATERIAL_FOLDERS = 28  # swUserPreferenceStringValue_e.swFileLocationsMaterialDatabases
# .sldmat physical properties foamtools uses, and the config keys they become
PROPERTIES = {"KX": "k_W_per_mK", "DENS": "rho_kg_per_m3", "C": "cp_J_per_kgK"}


class BadMesh(RecipeError):
    """A flaw in one body's own mesh (open, non-manifold, degenerate): an export of
    several bodies leaves that body out and says why, rather than stopping."""


def _call(obj, name, *args):
    """A COM method with late binding: pywin32 may already have fetched a no-argument
    method's value as if it were a property."""
    attr = getattr(obj, name)
    if args:
        return attr(*args)
    # A COM object (it has _oleobj_) is the method's result already, e.g. the
    # IConfiguration from GetActiveConfiguration: calling it would invoke its default
    # member ("Member not found").
    if callable(attr) and getattr(attr, "_oleobj_", None) is None:
        return attr()
    return attr


def _empty():
    """An empty VARIANT, the API examples' `Empty` (all faces): None goes over COM as a
    null, and SOLIDWORKS 2026's GetTessellation throws on it (found on a real run)."""
    try:
        import pythoncom
        from win32com.client import VARIANT
    except ImportError:  # the tests' stand-in API
        return None
    return VARIANT(pythoncom.VT_EMPTY, None)


def connect():
    """The running SOLIDWORKS (ISldWorks)."""
    try:
        import pythoncom  # noqa: F401
        import win32com.client
    except ImportError:
        raise RecipeError("needs pywin32 (Windows): pip install -e .[solidworks]") from None
    try:
        app = win32com.client.GetActiveObject(PROGID)
    except Exception:  # pywintypes.com_error: not running
        raise RecipeError(
            "SOLIDWORKS isn't running (or isn't reachable): open the part or assembly in "
            "SOLIDWORKS, then try again"
        ) from None
    try:  # early binding (makepy): methods stay methods, out arguments come back
        return win32com.client.gencache.EnsureDispatch(app)
    except Exception:
        return app


def _base_name(component_name: str) -> str:
    """'sub-1/Heatsink lid-2' -> 'Heatsink lid': the component's part, without the
    subassembly path and instance number."""
    leaf = component_name.split("/")[-1]
    return re.sub(r"-\d+$", "", leaf)


def _body_name(name: str) -> str:
    """'<ssd_bodies>-<ssd_block[1]>' -> 'ssd_block', 'heatsink_lid[1]' -> 'heatsink_lid':
    a body's own name, as a real part listed them (SOLIDWORKS 2026, 8 Dec 2026: bodies
    in a body folder come as <folder>-<body>, inserted bodies with a [n] count). The
    manifest keeps SOLIDWORKS' name as `body`."""
    m = re.fullmatch(r"<[^<>]*>-<(.+)>", name)
    if m:
        name = m.group(1)
    return re.sub(r"\[\d+\]$", "", name).strip() or name


def _bodies3(comp):
    """IComponent2.GetBodies3(swSolidBody, out BodiesInfo): early binding returns
    (bodies, info); late binding needs a by-reference VARIANT for the out argument."""
    try:
        return _call(comp, "GetBodies3", SOLID_BODY, None)
    except Exception:
        import pythoncom
        import win32com.client

        out = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None)
        return _call(comp, "GetBodies3", SOLID_BODY, out)


def _with_out_string(obj, method, *args) -> tuple[str, str]:
    """(result, out string) of a call whose last argument is an out BSTR: early binding
    returns both; late binding needs a by-reference VARIANT for it."""
    try:
        got = _call(obj, method, *args)
    except Exception:  # noqa: BLE001  (late binding: "Parameter not optional")
        import pythoncom
        import win32com.client

        out = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BSTR, "")
        return str(_call(obj, method, *args, out) or ""), str(out.value or "")
    if isinstance(got, tuple) and len(got) == 2:
        return str(got[0] or ""), str(got[1] or "")
    return str(got or ""), ""


def material_of(body, config: str, owner_doc=None, owner_config: str = "") -> tuple[str, str]:
    """(material, database) of a body in a configuration: its own, else its part's;
    ('', '') if neither has one."""
    name, db = _with_out_string(body, "GetMaterialPropertyName", config)
    if not name and owner_doc is not None:
        try:
            name, db = _with_out_string(owner_doc, "GetMaterialPropertyName2", owner_config)
        except Exception:  # noqa: BLE001  (an assembly, or a doc without materials)
            return "", ""
    return name, db


class MaterialDatabases:
    """SOLIDWORKS' material databases (.sldmat), read when first needed."""

    def __init__(self, folders: list[Path]):
        self.folders = folders
        self._files: dict[str, Path] | None = None
        self._read: dict[Path, ET.Element | None] = {}

    @classmethod
    def of(cls, app) -> MaterialDatabases:
        """The installed databases and the folders set in SOLIDWORKS' options."""
        folders: list[Path] = []
        try:
            exe = str(_call(app, "GetExecutablePath") or "")
            lang = str(_call(app, "GetCurrentLanguage") or "english")
            if exe:
                folders.append(Path(exe) / "lang" / lang / "sldmaterials")
        except Exception:  # noqa: BLE001
            pass
        try:
            pref = str(_call(app, "GetUserPreferenceStringValue", MATERIAL_FOLDERS) or "")
            folders += [Path(f.strip()) for f in pref.split(";") if f.strip()]
        except Exception:  # noqa: BLE001
            pass
        return cls(folders)

    def _database(self, name: str) -> ET.Element | None:
        if self._files is None:
            self._files = {}
            for folder in self.folders:
                if folder.is_dir():
                    for f in sorted(folder.glob("*.sldmat"), key=lambda f: f.name.lower()):
                        self._files.setdefault(f.stem.lower(), f)
        path = self._files.get(name.lower())
        if path is None:
            return None
        if path not in self._read:
            try:
                self._read[path] = ET.parse(path).getroot()
            except (OSError, ET.ParseError):
                self._read[path] = None
        return self._read[path]

    def properties(self, material: str, database: str) -> dict:
        """The material's thermal properties (config keys, SI), and a note on what's
        missing: SOLIDWORKS leaves some out (its Silicon has no specific heat)."""
        root = self._database(database)
        if root is None:
            return {"note": f"database '{database}' not found"}
        found = next((m for m in root.iter("material") if m.get("name") == material), None)
        if found is None:
            return {"note": f"'{material}' not in database '{database}'"}
        out: dict = {}
        curves = []
        props = found.find("physicalproperties")
        for el in props if props is not None else ():
            key = PROPERTIES.get(el.tag)
            if key is None:
                continue
            try:
                out[key] = float(el.get("value", ""))
            except ValueError:
                continue
            if el.get("usepropertycurve") == "1":
                curves.append(key)
        if curves:
            out["temperature_dependent"] = curves  # the constant value is recorded
        missing = [k for k in PROPERTIES.values() if k not in out]
        if missing:
            out["note"] = "SOLIDWORKS has no " + ", ".join(missing)
        return out


def bodies(doc, configuration: str = ""):
    """(body, transform or None, owner label, default name, (material, database)) for
    every solid body, and the list of what was left out (hidden, suppressed, not
    solid)."""
    found, skipped = [], []
    kind = _call(doc, "GetType")
    if kind == DOC_PART:
        title = _call(doc, "GetTitle")
        for body in _call(doc, "GetBodies2", SOLID_BODY, False) or ():
            name = body.Name
            if not body.Visible:
                skipped.append(f"{name} (hidden)")
                continue
            material = _material_or_none(body, configuration, doc, configuration)
            found.append((body, None, "", _body_name(name), material))
        return found, skipped, title
    if kind != DOC_ASSEMBLY:
        raise RecipeError("the active SOLIDWORKS document isn't a part or an assembly")
    title = _call(doc, "GetTitle")
    _call(doc, "ResolveAllLightWeightComponents", False)
    for comp in _call(doc, "GetComponents", False) or ():
        cname = comp.Name2
        if _call(comp, "IsHidden", True):
            skipped.append(f"{cname} (hidden or suppressed)")
            continue
        got = _bodies3(comp)
        solids = (
            got[0]
            if isinstance(got, tuple) and len(got) == 2 and isinstance(got[0], tuple)
            else got
        )
        solids = [b for b in (solids or ()) if b is not None]
        visible = []
        for body in solids:
            if not body.Visible:
                skipped.append(f"{cname}/{body.Name} (hidden body)")
            else:
                visible.append(body)
        part = _base_name(cname)
        conf = str(getattr(comp, "ReferencedConfiguration", "") or "")
        model = None
        for body in visible:
            name = part if len(visible) == 1 else f"{part} {_body_name(body.Name)}"
            if model is None:
                try:
                    model = _call(comp, "GetModelDoc2")
                except Exception:  # noqa: BLE001
                    model = None
            material = _material_or_none(body, conf, model, conf)
            found.append((body, comp.Transform2, cname, name, material))
    return found, skipped, title


def _material_or_none(body, config, owner_doc, owner_config) -> tuple[str, str]:
    """material_of, or ('', '') if SOLIDWORKS can't say (an export doesn't stop for it)."""
    try:
        return material_of(body, config, owner_doc, owner_config)
    except Exception:  # noqa: BLE001
        return "", ""


def _facets(body, tolerance_m: float | None) -> tuple[list[Tri], list[dict]]:
    """The body's triangles, as the API's 'Tessellate a Body' example reads them, face
    by face, and each face's area and number of triangles (in that order)."""
    tess = _call(body, "GetTessellation", _empty())
    if tess is None:
        raise BadMesh(f"body '{body.Name}': SOLIDWORKS returned no tessellation")
    tess.NeedFaceFacetMap = True
    tess.ImprovedQuality = True
    tess.MatchType = MATCH_FACET_TOPOLOGY
    if tolerance_m is not None:
        tess.CurveChordTolerance = tolerance_m
        tess.SurfacePlaneTolerance = tolerance_m
    if not _call(tess, "Tessellate"):
        raise BadMesh(f"body '{body.Name}': SOLIDWORKS couldn't tessellate it")
    points: dict[int, tuple[float, float, float]] = {}

    def point(v: int) -> tuple[float, float, float]:
        if v not in points:
            x, y, z = _call(tess, "GetVertexPoint", v)
            points[v] = (float(x), float(y), float(z))
        return points[v]

    tris: list[Tri] = []
    faces: list[dict] = []
    for face in _call(body, "GetFaces") or ():
        start = len(tris)
        for facet in _call(tess, "GetFaceFacets", face) or ():
            fins = list(_call(tess, "GetFacetFins", facet) or ())
            if len(fins) != 3:
                raise BadMesh(f"body '{body.Name}': a facet with {len(fins)} fins")
            ends = [tuple(_call(tess, "GetFinVertices", f)) for f in fins]
            tris.append(_chain(ends, body.Name, point))
        faces.append({"area_m2": float(_call(face, "GetArea")), "triangles": len(tris) - start})
    return tris, faces


def _chain(ends, name, point) -> Tri:
    """A triangle from its three fins (vertex pairs), however they are ordered."""
    a, b = ends[0]
    nxt = next((e for e in ends[1:] if b in e), None)
    if nxt is None:
        raise BadMesh(f"body '{name}': a facet whose fins don't form a triangle")
    c = nxt[1] if nxt[0] == b else nxt[0]
    if len({a, b, c}) != 3:
        raise BadMesh(f"body '{name}': a degenerate facet")
    return point(a), point(b), point(c)


def orient(tris: list[Tri], name: str) -> list[Tri]:
    """:func:`foamtools.geometry.stl.orient`, raising BadMesh (the body is left out)."""
    return _orient(tris, name, error=BadMesh)


def _read_body(body, xform, name: str, tol_m: float | None):
    """(the body in the assembly's space, how it got there, its triangles, its faces
    (area, triangles: :func:`_facets`), its mass properties)."""
    work = body
    placement = "as in the part"
    if xform is not None:
        work = _call(body, "Copy2", False)
        if work is None or not _call(work, "ApplyTransform", xform):
            raise RecipeError(f"body '{name}': couldn't move it into the assembly's space")
        placement = "component transform applied"
    tris, faces = _facets(work, tol_m)
    tris = orient(tris, name)  # turns triangles, keeps their order: faces still match
    props = _call(work, "GetMassProperties", 1.0)
    if props is None or len(props) < 4:
        raise RecipeError(f"body '{name}': SOLIDWORKS gave no mass properties")
    return work, placement, tris, faces, props


def _active_configuration(doc) -> str:
    conf = _call(doc, "GetActiveConfiguration")
    return str(conf.Name) if conf is not None else ""


def _show_configuration(doc, name: str) -> None:
    """IModelDoc2.ShowConfiguration2(name): make it the active configuration."""
    names = [str(n) for n in (_call(doc, "GetConfigurationNames") or ())]
    if name not in names:
        raise RecipeError(
            f"--configuration {name}: {_call(doc, 'GetTitle')} has no such configuration "
            f"(it has: {', '.join(names)})"
        )
    if not _call(doc, "ShowConfiguration2", name):
        raise RecipeError(f"SOLIDWORKS couldn't show configuration '{name}'")


def export(
    out,
    *,
    app=None,
    only: tuple[str, ...] = (),
    tolerance_mm: float | None = None,
    configuration: str | None = None,
    progress=None,
):
    """Mesh and check every visible solid body (or those whose names match ``only``) of
    the active configuration, or of ``configuration`` (shown for the export, then the
    one that was active is shown again), then write them and the manifest to ``out``.
    Returns the Export."""
    app = app if app is not None else connect()
    try:
        doc = app.ActiveDoc
        if doc is None:
            raise RecipeError("SOLIDWORKS has no document open: open the part or assembly")
        active = _active_configuration(doc)
        switch = configuration is not None and configuration != active
        if switch:
            _show_configuration(doc, configuration)
    except RecipeError:
        raise
    except Exception as exc:  # noqa: BLE001  (a COM error: SOLIDWORKS closed or busy)
        raise RecipeError(f"SOLIDWORKS failed while reading the open document ({exc})") from None
    done = False
    try:
        exp = _export(app, doc, out, only, tolerance_mm, configuration or active, progress)
        done = True
        return exp
    finally:
        if switch:
            why = ""
            try:
                ok = _call(doc, "ShowConfiguration2", active)
            except Exception as exc:  # noqa: BLE001
                ok, why = False, f" ({exc})"
            if not ok and done:  # an earlier error is the one to report
                raise RecipeError(
                    f"exported to {out}, but SOLIDWORKS still shows configuration "
                    f"'{configuration}': it couldn't show '{active}' again{why}"
                )


def _export(app, doc, out, only, tolerance_mm, configuration, progress):
    try:
        found, skipped, title = bodies(doc, configuration)
    except RecipeError:
        raise
    except Exception as exc:  # noqa: BLE001  (a COM error: SOLIDWORKS closed or busy)
        raise RecipeError(f"SOLIDWORKS failed while listing the bodies ({exc})") from None
    exp = Export(source="solidworks", document=str(title), tolerance_mm=tolerance_mm,
                 configuration=configuration or None, skipped=list(skipped))  # fmt: skip
    names = [exp.name_for(name, owner) for _, _, owner, name, _ in found]
    unmatched = [o for o in only if not any(fnmatchcase(n, o) for n in names)]
    if unmatched:
        shown = ", ".join(sorted(names)[:30]) + (" ..." if len(names) > 30 else "")
        raise RecipeError(f"--only {', '.join(unmatched)}: matches no body (bodies: {shown})")
    if tolerance_mm is not None and not tolerance_mm > 0:
        raise RecipeError(f"--tolerance-mm {tolerance_mm}: give a length above 0")
    tol_m = tolerance_mm / 1000.0 if tolerance_mm is not None else None
    todo = [(f, n) for f, n in zip(found, names, strict=True)
            if not only or any(fnmatchcase(n, o) for o in only)]  # fmt: skip
    # every facet is a call into SOLIDWORKS: with CommandInProgress set they run ~7x
    # faster in a SOLIDWORKS with a window (8.3 -> 1.2 ms a triangle, SOLIDWORKS 2026)
    databases = MaterialDatabases.of(app)
    was = getattr(app, "CommandInProgress", False)
    app.CommandInProgress = True
    try:
        for k, ((body, xform, owner, _, (mat, db)), name) in enumerate(todo, 1):
            if progress:
                progress(k, len(todo), name)
            try:
                work, placement, tris, faces, props = _read_body(body, xform, name, tol_m)
            except BadMesh as exc:  # e.g. an imported body whose faces overlap
                exp.skipped.append(f"{name} ({str(exc).split(': ', 1)[-1]})")
                continue
            except RecipeError:
                raise
            except Exception as exc:  # noqa: BLE001  (a COM error, or None from SOLIDWORKS)
                raise RecipeError(
                    f"body '{name}': SOLIDWORKS failed while reading it ({exc}); nothing "
                    "was written"
                ) from None
            com, vol = (props[0], props[1], props[2]), props[3]
            c = centroid(tris)
            lo, hi = box_of(tris)
            tol = max(1e-2 * math.dist(lo, hi), 1e-6)
            if c is None or math.dist(c, com) > tol:
                raise RecipeError(
                    f"body '{name}': its mesh's centre of mass {c} isn't the body's {com} (m); "
                    "nothing was written"
                )
            exp.bodies.append({
                "file": f"{name}.stl", "name": name, "body": body.Name, "occurrence": owner,
                "triangles": len(tris), "volume_m3": float(vol), "bounds_m": [lo, hi],
                "placement": placement,
                "material": {"name": mat, "database": db, **databases.properties(mat, db)}
                if mat else None,
                "faces": faces,
            })  # fmt: skip
            exp.meshes.append((f"{name}.stl", name, tris))
    finally:
        app.CommandInProgress = was
    exp.write(out)
    return exp
