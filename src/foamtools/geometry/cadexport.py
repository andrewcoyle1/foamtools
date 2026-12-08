"""What every CAD exporter shares: body names, the placement check, binary STL files
and the manifest (cad_export.json) that ``foamtools geometry import`` reads.

An exporter meshes every body first and checks it; only then is anything written, so
a failed export leaves the folder as it was.
"""

from __future__ import annotations

import json
import math
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

from foamtools.geometry.importer import MANIFEST
from foamtools.recipes.base import RecipeError

Point = tuple[float, float, float]
Tri = tuple[Point, Point, Point]


def slug(text: str) -> str:
    """A file and region name: lower case letters, digits and _."""
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return s if s and s[0].isalpha() else f"body_{s}"


def box_of(tris: list[Tri]) -> tuple[list[float], list[float]]:
    pts = [p for t in tris for p in t]
    return [min(p[i] for p in pts) for i in range(3)], [max(p[i] for p in pts) for i in range(3)]


def centroid(tris: list[Tri]) -> Point | None:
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


def write_binary_stl(path: Path, name: str, tris: list[Tri]) -> None:
    header = f"foamtools {name}".encode("ascii", "replace")[:80].ljust(80, b" ")
    with open(path, "wb") as f:
        f.write(header)
        f.write(struct.pack("<I", len(tris)))
        for a, b, c in tris:
            u = [b[i] - a[i] for i in range(3)]
            v = [c[i] - a[i] for i in range(3)]
            n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
            ln = math.sqrt(sum(x * x for x in n)) or 1.0
            f.write(struct.pack("<3f", *(x / ln for x in n)))
            for p in (a, b, c):
                f.write(struct.pack("<3f", *p))
            f.write(b"\0\0")


@dataclass
class Export:
    """Bodies meshed so far (in metres, in the assembly's coordinates) and those left out."""

    source: str  # "solidworks"
    document: str
    tolerance_mm: float | None = None
    configuration: str | None = None  # the CAD configuration exported, where it has them
    bodies: list[dict] = field(default_factory=list)
    meshes: list[tuple[str, str, list[Tri]]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    _used: set[str] = field(default_factory=set)

    def name_for(self, body_name: str, owner: str) -> str:
        """The body's name; a second body of that name gets its owner's name in front,
        then a number."""
        name = slug(body_name)
        if name in self._used and owner:
            # a part's second instance: its component name ("ISO 4762 M4 x 8-37") already
            # holds the part's, so it alone is the name, not both run together
            whole = slug(owner)
            name = whole if whole.startswith(name) else slug(f"{owner}_{body_name}")
        base, k = name, 2
        while name in self._used:
            name, k = f"{base}_{k}", k + 1
        self._used.add(name)
        return name

    def write(self, folder: Path) -> Path:
        folder = Path(folder)
        if not self.bodies:
            left = f" (left out: {'; '.join(self.skipped[:10])})" if self.skipped else ""
            raise RecipeError("no body to export: none visible, or none meshed closed" + left)
        folder.mkdir(parents=True, exist_ok=True)
        clash = [f for f, _, _ in self.meshes if (folder / f).exists()]
        if clash or (folder / MANIFEST).exists():
            raise RecipeError(f"{folder}: holds an earlier export; give an empty folder")
        for filename, name, tris in self.meshes:
            write_binary_stl(folder / filename, name, tris)
        manifest = {
            "foamtools_cad_export": 1,
            "source": self.source,
            "units": "m",
            "document": self.document,
            "configuration": self.configuration,
            "surface_tolerance_mm": self.tolerance_mm,
            "bodies": self.bodies,
            "skipped": self.skipped,
        }
        path = folder / MANIFEST
        path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
        return path
