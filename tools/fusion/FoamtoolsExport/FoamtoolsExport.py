"""Fusion script: export every visible solid body of the active design as its own STL
(binary, in METRES, in the root component's coordinates) plus fusion_export.json, a
manifest that `foamtools geometry import` reads to check and rename the bodies.

Install: in Fusion, Utilities > Scripts and Add-Ins > "+" > "Script or add-in from
device", and pick this folder (FoamtoolsExport). Run it with the design open; it asks
for an output folder.

How: each body is meshed with Fusion's own mesh calculator (BRepBody.meshManager),
whose coordinates are always in centimetres (Fusion's internal unit), whatever units
the document displays, so the file is written in metres without guessing. A body
inside a component is used through its proxy (Occurrence.bRepBodies), which reports
geometry in the root component's context; each mesh's bounding box is compared with
the body's own (BRepBody.boundingBox) and the export stops if they disagree, so a
body can't silently land in the wrong place. Hidden bodies and surface (open) bodies
are skipped and listed.

API names used (checked against the Fusion API reference, Dec 2026):
Application.get, Product -> Design, Design.rootComponent, Component.bRepBodies,
Component.allOccurrences, Occurrence.bRepBodies, Occurrence.fullPathName,
BRepBody.isVisible/isSolid/name/boundingBox/physicalProperties/meshManager/
assemblyContext, MeshManager.createMeshCalculator, TriangleMeshCalculator.setQuality/
surfaceTolerance/calculate, TriangleMeshQualityOptions, TriangleMesh.
nodeCoordinatesAsDouble/nodeIndices/triangleCount, PhysicalProperties.volume (cm3),
PhysicalProperties.centerOfMass, Occurrence.transform2, Point3D.create/transformBy,
Product.parentDocument, Document.name, UserInterface.createFolderDialog,
FolderDialog.title/showDialog/folder, DialogResults.DialogOK, UserInterface.messageBox.
"""

import json
import math
import os
import re
import struct
import traceback

import adsk.core
import adsk.fusion

CM = 0.01  # Fusion's internal length unit, in metres
# Mesh fineness. None: TriangleMeshCalculator.setQuality(HighQualityTriangleMesh), a
# surface tolerance of the body's bounding-box diagonal / 2^13. Or a tolerance in mm.
SURFACE_TOLERANCE_MM = None
MANIFEST = "fusion_export.json"


def run(context):
    app = adsk.core.Application.get()
    ui = app.userInterface
    try:
        design = adsk.fusion.Design.cast(app.activeProduct)
        if not design:
            ui.messageBox("Open a design (the Design workspace) first.", "foamtools export")
            return
        dialog = ui.createFolderDialog()
        dialog.title = "Folder for the STL files (one per body)"
        if dialog.showDialog() != adsk.core.DialogResults.DialogOK:
            return
        report = export(design, dialog.folder)
        ui.messageBox(report, "foamtools export")
    except Exception:
        ui.messageBox(f"Export failed:\n{traceback.format_exc()}", "foamtools export")


def bodies(design):
    """(body, occurrence path or "") for every body: the root's, then each
    occurrence's (as proxies, in the root's coordinates)."""
    root = design.rootComponent
    for body in root.bRepBodies:
        yield body, ""
    for occ in root.allOccurrences:
        for body in occ.bRepBodies:
            yield body, occ.fullPathName


def slug(text):
    """A file and region name: lower case letters, digits and _."""
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    if not s or not s[0].isalpha():
        s = "body_" + s
    return s


def mesh_of(body):
    calc = body.meshManager.createMeshCalculator()
    if SURFACE_TOLERANCE_MM is None:
        calc.setQuality(adsk.fusion.TriangleMeshQualityOptions.HighQualityTriangleMesh)
    else:
        calc.surfaceTolerance = SURFACE_TOLERANCE_MM / 10.0  # mm -> cm
    mesh = calc.calculate()
    if mesh is None:
        raise RuntimeError(f"Fusion couldn't mesh body '{body.name}'")
    xyz = list(mesh.nodeCoordinatesAsDouble)
    nodes = [(xyz[i], xyz[i + 1], xyz[i + 2]) for i in range(0, len(xyz), 3)]
    idx = list(mesh.nodeIndices)
    tris = [(nodes[idx[i]], nodes[idx[i + 1]], nodes[idx[i + 2]]) for i in range(0, len(idx), 3)]
    return tris


def box_of(tris):
    pts = [p for t in tris for p in t]
    return [min(p[i] for p in pts) for i in range(3)], [max(p[i] for p in pts) for i in range(3)]


def same_box(a, b, tol):
    return all(abs(a[k][i] - b[k][i]) <= tol for k in range(2) for i in range(3))


def body_box(body):
    bb = body.boundingBox
    return [bb.minPoint.x, bb.minPoint.y, bb.minPoint.z], [
        bb.maxPoint.x,
        bb.maxPoint.y,
        bb.maxPoint.z,
    ]


def centroid(tris):
    """Volume centroid of a closed mesh (signed tetrahedra from the origin)."""
    v6 = cx = cy = cz = 0.0
    for a, b, c in tris:
        d = (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            - a[1] * (b[0] * c[2] - b[2] * c[0])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        )
        v6 += d
        cx += d * (a[0] + b[0] + c[0])
        cy += d * (a[1] + b[1] + c[1])
        cz += d * (a[2] + b[2] + c[2])
    if v6 == 0:
        return None
    return cx / (4 * v6), cy / (4 * v6), cz / (4 * v6)


def lines_up(body, tris, want, tol):
    """The mesh's centre of mass matches the body's, or (Fusion's bounding boxes can be
    loose on curved bodies) its bounding box matches the body's."""
    com = body.physicalProperties.centerOfMass
    c = centroid(tris)
    if c is not None and math.dist(c, (com.x, com.y, com.z)) <= tol:
        return True
    return same_box(box_of(tris), want, tol)


def placed(body, tris):
    """The mesh in the root's coordinates, checked against the body's centre of mass
    and bounding box. A proxy's mesh may come back in its component's coordinates:
    then the occurrence's transform is applied and checked again."""
    want = body_box(body)
    diag = math.dist(want[0], want[1])
    tol = max(1e-2 * diag, 1e-3)  # cm
    if lines_up(body, tris, want, tol):
        return tris, "as meshed"
    occ = body.assemblyContext
    if occ is not None:
        m = occ.transform2
        moved = []
        for t in tris:
            tri = []
            for p in t:
                q = adsk.core.Point3D.create(p[0], p[1], p[2])
                q.transformBy(m)
                tri.append((q.x, q.y, q.z))
            moved.append(tuple(tri))
        if lines_up(body, moved, want, tol):
            return moved, "occurrence transform applied"
    raise RuntimeError(
        f"Body '{body.name}': its mesh doesn't line up with the body "
        f"(mesh box {box_of(tris)}, body box {want} cm); nothing was written."
    )


def write_binary_stl(path, name, tris_m):
    header = (f"foamtools {name}").encode("ascii", "replace")[:80].ljust(80, b" ")
    with open(path, "wb") as f:
        f.write(header)
        f.write(struct.pack("<I", len(tris_m)))
        for a, b, c in tris_m:
            u = [b[i] - a[i] for i in range(3)]
            v = [c[i] - a[i] for i in range(3)]
            n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
            ln = math.sqrt(sum(x * x for x in n)) or 1.0
            f.write(struct.pack("<3f", *(x / ln for x in n)))
            for p in (a, b, c):
                f.write(struct.pack("<3f", *p))
            f.write(b"\0\0")


def export(design, folder):
    old = [f for f in os.listdir(folder) if f.lower().endswith((".stl", ".json"))]
    if old:  # an earlier export's STLs and manifest would mix with this one's
        raise RuntimeError(
            f"{folder} already holds an export ({', '.join(sorted(old)[:5])}"
            f"{' ...' if len(old) > 5 else ''}): choose an empty folder."
        )
    entries, skipped, used, meshes = [], [], set(), []
    for body, path in bodies(design):
        label = (path + "/" if path else "") + body.name
        if not body.isVisible:
            skipped.append(f"{label} (hidden)")
            continue
        if not body.isSolid:
            skipped.append(f"{label} (not a closed solid)")
            continue
        name = slug(body.name)
        if name in used:
            name = slug((path.split("+")[-1].split(":")[0] if path else "root") + "_" + body.name)
        base, k = name, 2
        while name in used:
            name, k = f"{base}_{k}", k + 1
        used.add(name)
        tris, how = placed(body, mesh_of(body))
        tris_m = [tuple(tuple(x * CM for x in p) for p in t) for t in tris]
        filename = name + ".stl"
        meshes.append((filename, name, tris_m))
        lo, hi = box_of(tris_m)
        entries.append(
            {
                "file": filename,
                "name": name,
                "body": body.name,
                "occurrence": path,
                "triangles": len(tris_m),
                "volume_m3": body.physicalProperties.volume * CM**3,
                "bounds_m": [lo, hi],
                "placement": how,
            }
        )
    # Every body is meshed and checked before anything is written.
    for filename, name, tris_m in meshes:
        write_binary_stl(os.path.join(folder, filename), name, tris_m)
    doc = design.parentDocument
    manifest = {
        "foamtools_fusion_export": 1,
        "units": "m",
        "document": doc.name if doc else "",
        "surface_tolerance_mm": SURFACE_TOLERANCE_MM,
        "bodies": entries,
        "skipped": skipped,
    }
    with open(os.path.join(folder, MANIFEST), "w", newline="\n") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")
    lines = [f"Wrote {len(entries)} STL files (metres) and {MANIFEST} to\n{folder}", ""]
    lines += ["  {}  ({} triangles)".format(e["file"], e["triangles"]) for e in entries]
    if skipped:
        lines += ["", "Skipped:"] + ["  " + s for s in skipped]
    lines += ["", f'Next: foamtools geometry import "{folder}" --out <case geometry folder>']
    return "\n".join(lines)
