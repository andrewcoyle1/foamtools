"""Faces picked in CAD (choices ``faces`` and ``sources``) found among an export's
bodies, and the bodies' STLs written with those faces as named groups (cht-steady
0.16.0 face groups; their power, 0.17.0).

The SOLIDWORKS export records each body's faces as runs of its triangles, in order
(``faces: [{area_m2, triangles}]`` in cad_export.json). A face the add-in picked is
known by its body, its area and a point on it (SOLIDWORKS' numbers, metres). Here it is
the face of that body whose triangles come nearest the point, within a thousandth of
the body's size, whose area agrees to 1 %; nearest first, then the closest area, so a
point on an edge between two faces goes to the right one. A face that isn't found (the
body changed, was left out, or the export has no faces) is reported, never guessed.

A body with chosen faces is written as one ASCII STL with a named solid per setting
(``surface`` name or emissivity, a source, or both) and ``rest`` for its other faces;
the config's ``regions.<body>.faces`` gives each group its emissivity and power.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np

DISTANCE_REL = 1e-3  # of the body's box diagonal
DISTANCE_ABS = 1e-6  # m
AREA_REL = 0.01


@dataclass
class Group:
    name: str  # the STL solid's name: a config key
    emissivity: float | None  # None: a source's faces only (the body's own emissivity)
    surface: str | None  # the named radiative surface it came from, if any
    faces: int = 0
    source: str | None = None  # the surface heat source on these faces, if any
    power_W: float = 0.0  # the source's share on these faces
    goal: str | None = None  # the surface goal these faces are in (its config key)
    component: str | None = None  # a two-resistor component's top or bottom faces:
    side: str | None = None  # its name (lower case) and "top" or "bottom" (0.21.0)
    outer: str | None = None  # an outer wall (choices outer_walls), its name, h and T
    h_W_per_m2K: float | None = None
    T_degC: float | None = None


@dataclass
class BodyGroups:
    groups: list[Group] = field(default_factory=list)  # chosen ones, by name
    of_face: dict[int, str] = field(default_factory=dict)  # face index -> group name


@dataclass
class Unmatched:
    body: str
    choice: object  # choices.FaceChoice, or a FaceRef of a source
    why: str
    source: str | None = None  # a source's face: its name and its share of the power
    power_W: float = 0.0
    component: str | None = None  # a component's top or bottom face: its name and side
    side: str | None = None
    outer: str | None = None  # an outer wall's face: its name


def point_triangle_distance(p: np.ndarray, t: np.ndarray) -> np.ndarray:
    """Distance from point p (3,) to each triangle of t (n, 3, 3): the closest point on
    each triangle by its Voronoi regions (Ericson, Real-Time Collision Detection 5.1.5)."""
    a, b, c = t[:, 0], t[:, 1], t[:, 2]
    ab, ac, ap = b - a, c - a, p - a
    d1 = np.einsum("ij,ij->i", ab, ap)
    d2 = np.einsum("ij,ij->i", ac, ap)
    bp = p - b
    d3 = np.einsum("ij,ij->i", ab, bp)
    d4 = np.einsum("ij,ij->i", ac, bp)
    cp = p - c
    d5 = np.einsum("ij,ij->i", ab, cp)
    d6 = np.einsum("ij,ij->i", ac, cp)
    va = d3 * d6 - d5 * d4
    vb = d5 * d2 - d1 * d6
    vc = d1 * d4 - d3 * d2
    with np.errstate(divide="ignore", invalid="ignore"):
        denom = va + vb + vc
        v = np.where(denom != 0, vb / denom, 0.0)
        w = np.where(denom != 0, vc / denom, 0.0)
        closest = a + ab * v[:, None] + ac * w[:, None]  # inside the face
        # edges
        t_ab = np.where(d1 - d3 != 0, d1 / (d1 - d3), 0.0)
        on_ab = (vc <= 0) & (d1 >= 0) & (d3 <= 0)
        closest = np.where(on_ab[:, None], a + ab * t_ab[:, None], closest)
        t_ac = np.where(d2 - d6 != 0, d2 / (d2 - d6), 0.0)
        on_ac = (vb <= 0) & (d2 >= 0) & (d6 <= 0)
        closest = np.where(on_ac[:, None], a + ac * t_ac[:, None], closest)
        t_bc = np.where((d4 - d3) + (d5 - d6) != 0, (d4 - d3) / ((d4 - d3) + (d5 - d6)), 0.0)
        on_bc = (va <= 0) & (d4 - d3 >= 0) & (d5 - d6 >= 0)
        closest = np.where(on_bc[:, None], b + (c - b) * t_bc[:, None], closest)
    # vertices
    closest = np.where(((d1 <= 0) & (d2 <= 0))[:, None], a, closest)
    closest = np.where(((d3 >= 0) & (d4 <= d3))[:, None], b, closest)
    closest = np.where(((d6 >= 0) & (d5 <= d6))[:, None], c, closest)
    return np.linalg.norm(p - closest, axis=1)


def group_name(choice, surfaces: dict[str, float]) -> tuple[str, float, str | None]:
    """(STL solid name, emissivity, surface name) for a face choice: the surface's name
    made a config key, or emissivity_<value>."""
    if choice.surface is not None:
        key = re.sub(r"[^a-z0-9]+", "_", choice.surface.lower()).strip("_")
        if not key or not key[0].isalpha():
            key = f"surface_{key}".rstrip("_")
        return key, surfaces[choice.surface], choice.surface
    e = float(choice.emissivity)
    return "emissivity_" + f"{e:g}".replace(".", "_").replace("-", "m"), e, None


def source_name(name: str) -> str:
    """The STL solid name for a surface heat source's faces: ``source_<name>``, or the
    name alone if it already starts with "source" (``source1``, not ``source_source1``)."""
    key = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return key if key.startswith("source") else "source_" + key


def _find(choice, body, arrays: dict, tris: dict) -> tuple[int | None, str]:
    """(face index, "") for a picked face (FaceChoice or FaceRef) among its body's
    faces, or (None, why)."""
    if not body.faces:
        return None, "the export has no faces for it (export it again: geometry solidworks)"
    if body.name not in arrays:
        arrays[body.name] = np.asarray(tris[body.name], dtype=float)
    t = arrays[body.name]
    diag = float(np.linalg.norm(t.reshape(-1, 3).max(0) - t.reshape(-1, 3).min(0)))
    tol = DISTANCE_REL * diag + DISTANCE_ABS
    points = [choice.point_m] + ([choice.point_alt_m] if choice.point_alt_m else [])
    best = None  # (distance, area error, face)
    start = 0
    for k, f in enumerate(body.faces):
        run = t[start : start + f["triangles"]]
        start += f["triangles"]
        if not len(run):
            continue
        d = min(float(point_triangle_distance(np.asarray(p, float), run).min())
                for p in points)  # fmt: skip
        if d > tol:
            continue
        err = abs(f["area_m2"] / choice.area_m2 - 1.0)
        if err > AREA_REL:
            continue
        cand = (round(d / tol, 3), err, k)
        if best is None or cand < best:
            best = cand
    if best is None:
        return None, "no face of it there has that area at that point (the body has changed?)"
    return best[2], ""


def match(faces_chosen, bodies, tris: dict[str, list], surfaces: dict[str, float],
          sources: dict | None = None, goals: dict | None = None,
          components: dict | None = None, outer: dict | None = None):  # fmt: skip
    """({body: BodyGroups}, [Unmatched], warnings) for the chosen faces (choices
    ``faces``: emissivities) and the faces of the surface heat sources (choices
    ``sources``) among the imported ``bodies`` (importer.Body, with ``faces`` from the
    manifest) and their triangles (metres, the export's order). A face's group is named
    by its emissivity setting, its source, or both (``<emissivity>_<source>``); a
    source's power is shared among its faces by area (the areas picked), so a face
    that isn't found keeps its share in an Unmatched entry. The faces of a surface goal
    (choices ``surface_goals``) are grouped by goal too (``..._<goal>``); a goal's face
    that isn't found only makes the goal smaller: a warning. The top and bottom faces of a
    two-resistor component (choices ``components``) are groups ``<component>_top`` and
    ``<component>_bottom``, whatever else was chosen on them (their resistances are the
    package's; an emissivity, source or goal there is dropped with a warning). The faces of
    an outer wall (choices ``outer_walls``: a heat transfer coefficient) are grouped by it
    too (``..._<wall>``); one not found is TODO; on a component's top or bottom it is
    dropped with a warning."""
    by_name = {b.name: b for b in bodies}
    unmatched: list[Unmatched] = []
    warnings: list[str] = []
    picked: dict[tuple[str, int], int] = {}
    arrays: dict[str, np.ndarray] = {}
    radiative: dict[tuple[str, int], tuple[str, float, str | None]] = {}
    for i, choice in enumerate(faces_chosen):
        body = by_name.get(choice.body)
        k, why = (
            (None, "its body isn't imported") if body is None else _find(choice, body, arrays, tris)
        )
        if k is None:
            unmatched.append(Unmatched(choice.body, choice, why))
            continue
        if (body.name, k) in picked:
            warnings.append(f"choices: faces.{i}: the same face as faces.{picked[body.name, k]}"
                            " of " + body.name + "; this one counts")  # fmt: skip
        picked[body.name, k] = i
        radiative[body.name, k] = group_name(choice, surfaces)
    heated: dict[tuple[str, int], tuple[str, float]] = {}  # face -> (source, W)
    for sname, src in (sources or {}).items():
        total = sum(f.area_m2 for f in src.faces)
        for j, ref in enumerate(src.faces):
            share = src.power_W * ref.area_m2 / total
            body = by_name.get(ref.body)
            k, why = (
                (None, "its body isn't imported")
                if body is None
                else _find(ref, body, arrays, tris)
            )
            if k is None:
                unmatched.append(Unmatched(ref.body, ref, why, sname, share))
                continue
            if (body.name, k) in heated:
                other = heated[body.name, k][0]
                warnings.append(
                    f"choices: sources.{sname}.faces.{j}: a face of {body.name} already in "
                    f"sources.{other}; its share joins that one"
                )
                heated[body.name, k] = (other, heated[body.name, k][1] + share)
                continue
            heated[body.name, k] = (sname, share)
    in_goal: dict[tuple[str, int], str] = {}  # face -> goal key
    for gname_, goal in (goals or {}).items():
        key_ = gname_.lower()
        for j, ref in enumerate(goal.faces):
            body = by_name.get(ref.body)
            k, why = (
                (None, "its body isn't imported")
                if body is None
                else _find(ref, body, arrays, tris)
            )
            if k is None:
                warnings.append(
                    f"choices: surface_goals.{gname_}.faces.{j} ({ref.body}): {why}; the goal "
                    "goes without it: pick it again"
                )
            elif in_goal.setdefault((body.name, k), key_) != key_:
                warnings.append(
                    f"choices: surface_goals.{gname_}.faces.{j}: a face of {body.name} already "
                    f"in the goal {in_goal[body.name, k]}; it stays there (a face is in one goal)"
                )
    cooled: dict[tuple[str, int], str] = {}  # face -> outer wall name
    for wname, wall in (outer or {}).items():
        for j, ref in enumerate(wall.faces):
            body = by_name.get(ref.body)
            k, why = (
                (None, "its body isn't imported")
                if body is None
                else _find(ref, body, arrays, tris)
            )
            if k is None:
                unmatched.append(Unmatched(ref.body, ref, why, outer=wname))
            elif cooled.setdefault((body.name, k), wname) != wname:
                warnings.append(
                    f"choices: outer_walls.{wname}.faces.{j}: a face of {body.name} already in "
                    f"outer_walls.{cooled[body.name, k]}; it stays there"
                )
    role: dict[tuple[str, int], tuple[str, str]] = {}  # face -> (component, side)
    for cname, comp in (components or {}).items():
        key_ = cname.lower()
        for side in ("top", "bottom"):
            for j, ref in enumerate(getattr(comp, side)):
                body = by_name.get(ref.body)
                k, why = (
                    (None, "its body isn't imported")
                    if body is None
                    else _find(ref, body, arrays, tris)
                )
                if k is None:
                    unmatched.append(Unmatched(ref.body, ref, why, component=key_, side=side))
                    continue
                if role.setdefault((body.name, k), (key_, side)) != (key_, side):
                    warnings.append(
                        f"choices: components.{cname}.{side}.{j}: a face of {body.name} "
                        f"already the {role[body.name, k][1]} of {role[body.name, k][0]}; it "
                        "stays there"
                    )
                for what, table in (("emissivity", radiative), ("source", heated),
                                    ("goal", in_goal), ("outer wall", cooled)):  # fmt: skip
                    if table.pop((body.name, k), None) is not None:
                        warnings.append(
                            f"choices: components.{cname}.{side}.{j}: the {what} chosen on "
                            f"this face of {body.name} is dropped (the component's {side})"
                        )
    found: dict[str, BodyGroups] = {}
    # one name per setting: a surface's key can read like a source's ("Source 1" and the
    # source source_1), and two settings under one name would share one group's faces
    names: dict[tuple, str] = {}
    taken: set[str] = set()
    for key in sorted({*radiative, *heated, *in_goal, *role, *cooled}):
        name_, k = key
        rad, heat, goal_ = radiative.get(key), heated.get(key), in_goal.get(key)
        comp, wall_ = role.get(key), cooled.get(key)
        setting = ("component", *comp) if comp else (rad, heat[0] if heat else None, goal_, wall_)
        gname = names.get(setting)
        if gname is None:
            parts = ([rad[0]] if rad else []) + ([source_name(heat[0])] if heat else [])
            parts += [goal_] if goal_ else []
            parts += [re.sub(r"[^a-z0-9]+", "_", wall_.lower()).strip("_")] if wall_ else []
            parts = [f"{comp[0]}_{comp[1]}"] if comp else parts
            gname = base = "_".join(parts)
            n = 2
            while gname in taken:
                gname, n = f"{base}_{n}", n + 1
            names[setting] = gname
            taken.add(gname)
        bg = found.setdefault(name_, BodyGroups())
        bg.of_face[k] = gname
        g = next((g for g in bg.groups if g.name == gname), None)
        if g is None:
            g = Group(gname, rad[1] if rad else None, rad[2] if rad else None,
                      source=heat[0] if heat else None, goal=goal_,
                      component=comp[0] if comp else None,
                      side=comp[1] if comp else None)  # fmt: skip
            if wall_ and not comp:
                w = outer[wall_]  # type: ignore[index]
                g.outer, g.h_W_per_m2K, g.T_degC = wall_, w.h_W_per_m2K, w.T_degC
            bg.groups.append(g)
        g.faces += 1
        if heat:
            g.power_W += heat[1]
    for bg in found.values():
        bg.groups.sort(key=lambda g: g.name)
    return found, unmatched, warnings


def rest_name(bg: BodyGroups) -> str:
    """The group of a body's faces that weren't chosen."""
    taken = {g.name for g in bg.groups}
    name = "rest"
    while name in taken:
        name += "_faces"
    return name


def grouped(body, tris: list, bg: BodyGroups) -> list[tuple[str, list]]:
    """The body's triangles as [(group name, triangles)]: the chosen groups by name, then
    the rest (if any)."""
    rest = rest_name(bg)
    out: dict[str, list] = {g.name: [] for g in bg.groups}
    out[rest] = []
    start = 0
    for k, f in enumerate(body.faces):
        out[bg.of_face.get(k, rest)].extend(tris[start : start + f["triangles"]])
        start += f["triangles"]
    return [(n, ts) for n, ts in out.items() if ts]
