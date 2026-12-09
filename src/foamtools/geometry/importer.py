"""Bring CAD bodies into a project: one closed STL per body, in metres, named.

Input is a folder of STL files, normally written by ``foamtools geometry solidworks``
(``cad_export.json``) or the Fusion script tools/fusion/FoamtoolsExport
(``fusion_export.json``), whose manifest gives the units and each body's volume as the
CAD program computed it. Without a manifest (STLs saved by hand), the units must be
given. Each body is

- scaled to metres,
- checked closed (no open edges) and its triangles turned so they agree with their
  neighbours and face out of the solid (a void's shell inward); a body that needed
  turning round is said so,
- checked against the CAD volume where the manifest has one (a mesh that lost a
  feature, or a body exported twice, shows up here),
- renamed if asked (``--name old=new``) and written as ``<name>.stl`` (ASCII, solid
  named after the body, written deterministically as foamtools writes every STL).

The result is a list of bodies to paste into a config's ``regions:``.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from foamtools.geometry.stl import bounds, open_edges, orient, read_stl, volume, write_stl
from foamtools.recipes.base import RecipeError

MANIFEST = "cad_export.json"  # foamtools geometry solidworks (source: solidworks)
FUSION_MANIFEST = "fusion_export.json"  # tools/fusion/FoamtoolsExport
UNITS = {"m": 1.0, "cm": 0.01, "mm": 0.001, "in": 0.0254, "um": 1e-6}
VOLUME_TOLERANCE = 0.01  # a body's mesh volume vs the CAD's (its facets cut curved faces)
_REGION = re.compile(r"^[a-z][a-z0-9_]*$")


@dataclass
class Body:
    name: str  # region name, the file's stem
    source: Path
    triangles: int
    volume_m3: float
    bounds_m: tuple[tuple[float, float, float], tuple[float, float, float]]
    cad_volume_m3: float | None = None
    flipped: bool = False
    cad_name: str = ""
    material: dict | None = None  # from the export's manifest: name, database, properties
    # from the export's manifest (SOLIDWORKS): each CAD face as a run of the triangles,
    # in order: [{area_m2, triangles}]; None if not recorded or not matching
    faces: list[dict] | None = None

    @property
    def volume_error(self) -> float | None:
        if not self.cad_volume_m3:
            return None
        return self.volume_m3 / self.cad_volume_m3 - 1.0


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return s if s and s[0].isalpha() else f"body_{s}"


def read_manifest(folder: Path) -> dict | None:
    """The export's manifest: cad_export.json (SOLIDWORKS) or fusion_export.json (Fusion),
    the same layout apart from the version key."""
    kinds = ((MANIFEST, "foamtools_cad_export"), (FUSION_MANIFEST, "foamtools_fusion_export"))
    if all((Path(folder) / name).is_file() for name, _ in kinds):
        raise RecipeError(
            f"{folder}: holds both {MANIFEST} and {FUSION_MANIFEST}, so its STLs may be "
            "from either export: export into an empty folder"
        )
    for name, key in kinds:
        path = Path(folder) / name
        if not path.is_file():
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise RecipeError(f"{path}: not readable JSON ({exc})") from None
        if (
            not isinstance(doc, dict)
            or doc.get(key) != 1
            or not isinstance(doc.get("bodies"), list)
        ):
            raise RecipeError(f"{path}: not a foamtools CAD export (version 1)")
        for i, b in enumerate(doc["bodies"]):
            ok = isinstance(b, dict) and all(isinstance(b.get(k), str) for k in ("file", "name"))
            if not ok or Path(b["file"]).name != b["file"]:
                raise RecipeError(f"{path}: bodies[{i}] needs a file (in the folder) and a name")
            if not _REGION.match(b["name"]):
                raise RecipeError(f"{path}: bodies[{i}]: {b['name']!r} isn't a region name")
            v = b.get("volume_m3")
            if v is not None and not (isinstance(v, (int, float)) and math.isfinite(v)):
                raise RecipeError(f"{path}: bodies[{i}].volume_m3: a number")
            m = b.get("material")
            if m is not None and not (isinstance(m, dict) and isinstance(m.get("name"), str)):
                raise RecipeError(f"{path}: bodies[{i}].material: an object with a name")
        doc["_manifest"] = name
        return doc
    return None


def _faces(faces, n: int) -> list[dict] | None:
    """The manifest's faces if they tile the body's n triangles, else None."""
    if not isinstance(faces, list) or not faces:
        return None
    try:
        out = [{"area_m2": float(f["area_m2"]), "triangles": int(f["triangles"])} for f in faces]
    except (TypeError, KeyError, ValueError):
        return None
    if sum(f["triangles"] for f in out) != n or any(f["triangles"] < 0 for f in out):
        return None
    return out


def parse_renames(pairs: list[str]) -> dict[str, str]:
    out = {}
    for pair in pairs:
        old, sep, new = pair.partition("=")
        if not sep or not old or not new:
            raise RecipeError(f"--name {pair!r}: give old=new, e.g. --name lid_v3=lid")
        if not _REGION.match(new):
            raise RecipeError(f"--name {pair!r}: {new!r} isn't a region name (a-z, 0-9, _)")
        out[old] = new
    return out


def import_bodies(
    src: Path,
    out: Path,
    *,
    units: str | None = None,
    renames: dict[str, str] | None = None,
    skip: tuple[str, ...] = (),
    only: tuple[str, ...] = (),
    overwrite: bool = False,
) -> list[Body]:
    """Check, convert and write every body (see the module docstring), or only those
    whose names match ``only`` (exact names or globs: a whole assembly exports
    hundreds of bodies, of which a few are regions). Nothing is written unless every
    body passes."""
    src, out = Path(src), Path(out)
    renames = dict(renames or {})
    manifest = read_manifest(src)
    if manifest is not None:
        if units is not None and units != manifest.get("units"):
            raise RecipeError(
                f"--units {units}: {src / manifest['_manifest']} says the files are in "
                f"{manifest.get('units')}; leave --units out"
            )
        units = manifest.get("units")
        entries = [(src / b["file"], b) for b in manifest["bodies"]]
    else:
        if units is None:
            raise RecipeError(
                f"{src}: no {MANIFEST} or {FUSION_MANIFEST}, so the STL units are unknown: "
                f"give --units ({', '.join(UNITS)}). A CAD program's own STL export uses the "
                "document's units."
            )
        files = sorted(
            (p for p in src.iterdir() if p.suffix.lower() == ".stl" and p.is_file()),
            key=lambda p: (p.name.lower(), p.name),
        )
        if not files:
            raise RecipeError(f"{src}: no .stl files")
        entries = [(f, {"name": _slug(f.stem), "body": f.stem}) for f in files]
        by_name: dict[str, list[str]] = {}
        for f, e in entries:
            by_name.setdefault(e["name"], []).append(f.name)
        same = [", ".join(v) for v in by_name.values() if len(v) > 1]
        if same:
            raise RecipeError(
                "these files would all be called the same body (rename one of each on "
                "disk): " + "; ".join(same)
            )
    if units not in UNITS:
        raise RecipeError(f"units {units!r}: one of {', '.join(UNITS)}")
    factor = UNITS[units]

    names = sorted(e["name"] for _, e in entries)
    listed = ", ".join(names[:30]) + (f", ... ({len(names)} in all)" if len(names) > 30 else "")
    unmatched = [o for o in only if not any(fnmatchcase(n, o) for n in names)]
    if unmatched:
        left_out = [s for s in (manifest or {}).get("skipped", []) if isinstance(s, str)]
        why = [s for s in left_out if any(fnmatchcase(_slug(s.split(" (")[0].split("/")[-1]), o)
                                          for o in unmatched)]  # fmt: skip
        note = f"; the export left out: {'; '.join(why)}" if why else ""
        raise RecipeError(
            f"--only {', '.join(unmatched)}: matches no body (bodies: {listed}){note}"
        )
    if only:
        entries = [(p, e) for p, e in entries if any(fnmatchcase(e["name"], o) for o in only)]
    known = {e["name"] for _, e in entries}
    unknown = sorted((set(renames) | set(skip)) - known)
    if unknown:
        among = " among the --only bodies" if only else ""
        raise RecipeError(f"no body called {', '.join(unknown)}{among} (bodies: {listed})")
    bodies: list[tuple[Body, list]] = []
    problems = []
    for path, entry in entries:
        if entry["name"] in skip:
            continue
        name = renames.get(entry["name"], entry["name"])
        if not path.is_file():
            problems.append(f"{path.name}: listed in the manifest but not in {src}")
            continue
        tris = read_stl(path)
        if not tris:
            problems.append(f"{path.name}: no triangles")
            continue
        if factor != 1.0:
            tris = [tuple(tuple(x * factor for x in v) for v in t) for t in tris]  # type: ignore[misc]
        edges = open_edges(tris)
        if edges:
            problems.append(f"{path.name}: not closed ({edges} open edges); fix it in the CAD")
            continue
        try:
            turned = orient(tris, name)
        except RecipeError as exc:
            problems.append(f"{path.name}: {str(exc).split(': ', 1)[-1]}; fix it in the CAD")
            continue
        flipped = turned != tris
        tris = turned
        v = volume(tris)
        body = Body(
            name=name, source=path, triangles=len(tris), volume_m3=v,
            bounds_m=bounds(tris), cad_volume_m3=entry.get("volume_m3"),
            flipped=flipped, cad_name=entry.get("body", ""), material=entry.get("material"),
            faces=_faces(entry.get("faces"), len(tris)),
        )  # fmt: skip
        err = body.volume_error
        if err is not None and abs(err) > VOLUME_TOLERANCE:
            problems.append(
                f"{path.name}: mesh volume {v:.6g} m3 is {100 * err:+.2f} % off the CAD "
                f"volume {body.cad_volume_m3:.6g} m3 (limit {100 * VOLUME_TOLERANCE:g} %): "
                "export it finer (Fusion: SURFACE_TOLERANCE_MM in the script; SOLIDWORKS: "
                "--tolerance-mm)"
            )
            continue
        bodies.append((body, tris))
    names = [b.name for b, _ in bodies]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        problems.append(f"two bodies would both be called {', '.join(dupes)}: rename one")
    if problems:
        raise RecipeError("\n".join(problems))
    if not bodies:
        raise RecipeError("nothing to import: every body was left out (--skip)")
    out.mkdir(parents=True, exist_ok=True)
    clash = [b.name for b, _ in bodies if (out / f"{b.name}.stl").exists()]
    if clash and not overwrite:
        raise RecipeError(
            f"{out}: {', '.join(c + '.stl' for c in clash)} already there; --overwrite "
            "replaces them"
        )
    for body, tris in bodies:
        write_stl(out / f"{body.name}.stl", body.name, tris)
    return [b for b, _ in bodies]


def summary(bodies: list[Body], out: Path, config_dir: Path | None = None) -> str:
    """A table of the bodies and a regions: snippet with their STL paths."""
    lines = [f"{'body':24s} {'triangles':>9s} {'volume cm3':>12s} {'vs CAD':>8s}  bounds (mm)"]
    for b in bodies:
        err = b.volume_error
        vs = f"{100 * err:+.2f}%" if err is not None else "-"
        lo, hi = b.bounds_m
        box = " ".join(f"{1e3 * lo[i]:.1f}..{1e3 * hi[i]:.1f}" for i in range(3))
        note = "  (triangles were inside-out: turned round)" if b.flipped else ""
        lines.append(
            f"{b.name:24s} {b.triangles:9d} {1e6 * b.volume_m3:12.4f} {vs:>8s}  {box}{note}"
        )
    if bodies:
        lo = [min(b.bounds_m[0][i] for b in bodies) for i in range(3)]
        hi = [max(b.bounds_m[1][i] for b in bodies) for i in range(3)]
        lines.append(f"all bodies: min_m {_vec(lo)}, max_m {_vec(hi)}")
    lines += ["", "regions:  # paste into the config; set each material"]
    for b in bodies:
        stl = out / f"{b.name}.stl"
        if config_dir is not None:
            try:
                stl = stl.resolve().relative_to(Path(config_dir).resolve())
            except ValueError:
                pass
        lines.append(f"  {b.name}: {{ type: solid, material: TODO, stl: {stl.as_posix()} }}")
    return "\n".join(lines)


def _vec(v: list[float]) -> str:
    return "[" + ", ".join(f"{x:.6g}" for x in v) + "]"


def check_stl(path: Path, units: str = "m") -> str:
    """One line about an STL file: triangles, closed or not, volume, bounds."""
    if units not in UNITS:
        raise RecipeError(f"--units {units!r}: one of {', '.join(UNITS)}")
    f = UNITS[units]
    tris = read_stl(path)
    if not tris:
        raise RecipeError("no triangles")
    edges = open_edges(tris)
    v = volume(tris) * f**3
    lo, hi = bounds(tris)
    box = " ".join(f"{1e3 * f * lo[i]:.2f}..{1e3 * f * hi[i]:.2f}" for i in range(3))
    state = "closed" if not edges else f"NOT CLOSED ({edges} open edges)"
    if not edges:
        try:
            turned = orient(tris, Path(path).name)
        except RecipeError:
            state = "NOT CLOSED (non-manifold or can't be oriented)"
        else:
            if turned == [(t[0], t[2], t[1]) for t in tris]:
                state += ", inside-out"
            elif turned != tris:
                state += ", some triangles inside-out (geometry import turns them)"
            v = volume(turned) * f**3
    size = max(hi[i] - lo[i] for i in range(3)) * f
    hint = ""
    if size > 5:
        hint = "  (over 5 m across: millimetres read as metres?)"
    elif 0 < size < 1e-3:
        hint = "  (under 1 mm across: metres read as millimetres?)"
    return (
        f"{Path(path).name}: {len(tris)} triangles, {state}, volume "
        f"{1e6 * abs(v):.6g} cm3, bounds (mm) {box}{hint}"
    ) + ("" if math.isfinite(v) else " (bad numbers)")
