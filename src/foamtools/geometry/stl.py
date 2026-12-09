"""Read, scale, merge and write STL surfaces.

Only what the recipes need: triangles as vertex triples. ASCII and binary STL are
both read; output is always ASCII, written deterministically (fixed formatting), so
a generated case is identical for identical inputs.
"""

from __future__ import annotations

import hashlib
import math
import struct
from collections.abc import Iterable
from pathlib import Path


def _error(message: str) -> Exception:
    # Imported here: foamtools.recipes imports this module, so a top-level import
    # of foamtools.recipes.base would be circular.
    from foamtools.recipes.base import RecipeError

    return RecipeError(message)


Vertex = tuple[float, float, float]
Triangle = tuple[Vertex, Vertex, Vertex]


def read_stl(path: Path) -> list[Triangle]:
    """Triangles of an ASCII or binary STL file (all solids in it)."""
    data = Path(path).read_bytes()
    if _is_binary(data):
        tris = _read_binary(data, path)
    else:
        tris = _read_ascii(data.decode("utf-8", errors="replace"), path)
    if not all(math.isfinite(c) for t in tris for v in t for c in v):
        raise _error(f"{path}: has coordinates that aren't numbers (nan or inf)")
    return tris


def read_stl_groups(path: Path) -> dict[str, list[Triangle]]:
    """An ASCII STL's triangles per named solid (``solid <name>`` ... ``endsolid``), in
    file order; solids of the same name are merged. A binary STL has no names: {}."""
    data = Path(path).read_bytes()
    if _is_binary(data):
        return {}
    groups: dict[str, list[Triangle]] = {}
    name, start = "", 0
    lines = data.decode("utf-8", errors="replace").splitlines()
    for i, line in enumerate(lines):
        parts = line.split()
        if parts and parts[0] == "solid":
            name, start = (parts[1] if len(parts) > 1 else ""), i
        elif parts and parts[0] == "endsolid":
            tris = _read_ascii("\n".join(lines[start : i + 1]), path)
            groups.setdefault(name, []).extend(tris)
    return groups


def _is_binary(data: bytes) -> bool:
    if len(data) < 84:
        return False
    (n,) = struct.unpack_from("<I", data, 80)
    if 84 + 50 * n == len(data):
        return True  # size matches the binary layout exactly
    return not data.lstrip()[:5].lower() == b"solid"


def _read_binary(data: bytes, path: Path) -> list[Triangle]:
    (n,) = struct.unpack_from("<I", data, 80)
    if 84 + 50 * n > len(data):
        raise _error(f"{path}: binary STL is truncated")
    tris = []
    for i in range(n):
        v = struct.unpack_from("<12f", data, 84 + 50 * i)
        tris.append(((v[3], v[4], v[5]), (v[6], v[7], v[8]), (v[9], v[10], v[11])))
    return tris


def _read_ascii(text: str, path: Path) -> list[Triangle]:
    verts: list[Vertex] = []
    for line in text.splitlines():
        parts = line.split()
        if parts and parts[0] == "vertex":
            if len(parts) != 4:
                raise _error(f"{path}: malformed vertex line {line.strip()!r}")
            try:
                verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
            except ValueError:
                raise _error(f"{path}: malformed vertex line {line.strip()!r}") from None
    if len(verts) % 3:
        raise _error(f"{path}: vertex count isn't a multiple of 3")
    return [(verts[i], verts[i + 1], verts[i + 2]) for i in range(0, len(verts), 3)]


def scaled(tris: Iterable[Triangle], factor: float) -> list[Triangle]:
    if factor == 1.0:
        return list(tris)
    return [tuple(tuple(c * factor for c in v) for v in t) for t in tris]  # type: ignore[misc]


def bounds(tris: list[Triangle]) -> tuple[Vertex, Vertex]:
    xs = [v for t in tris for v in t]
    if not xs:
        raise _error("empty STL surface")
    lo = tuple(min(v[i] for v in xs) for i in range(3))
    hi = tuple(max(v[i] for v in xs) for i in range(3))
    return lo, hi  # type: ignore[return-value]


def write_stl(path: Path, name: str, tris: list[Triangle]) -> None:
    """Write one ASCII solid. Normals are left zero; OpenFOAM uses vertex order."""
    lines = [f"solid {name}"]
    for t in tris:
        lines.append("  facet normal 0 0 0")
        lines.append("    outer loop")
        lines.extend(f"      vertex {v[0]:.9e} {v[1]:.9e} {v[2]:.9e}" for v in t)
        lines.append("    endloop")
        lines.append("  endfacet")
    lines.append(f"endsolid {name}")
    Path(path).write_bytes(("\n".join(lines) + "\n").encode("ascii"))


def write_stl_groups(path: Path, groups: list[tuple[str, list[Triangle]]]) -> None:
    """Write several named ASCII solids into one file (a body with face groups), each
    as :func:`write_stl` writes one."""
    lines = []
    for name, tris in groups:
        lines.append(f"solid {name}")
        for t in tris:
            lines.append("  facet normal 0 0 0")
            lines.append("    outer loop")
            lines.extend(f"      vertex {v[0]:.9e} {v[1]:.9e} {v[2]:.9e}" for v in t)
            lines.append("    endloop")
            lines.append("  endfacet")
        lines.append(f"endsolid {name}")
    Path(path).write_bytes(("\n".join(lines) + "\n").encode("ascii"))


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _key(v: Vertex, tol: float) -> tuple[int, int, int]:
    return (round(v[0] / tol), round(v[1] / tol), round(v[2] / tol))


def open_edges(tris: list[Triangle]) -> int:
    """Number of edges not shared by exactly two triangles (0 for a closed surface).
    Vertices closer than 1e-9 of the surface's size count as the same vertex."""
    lo, hi = bounds(tris)
    tol = 1e-9 * max(h - lo_ for lo_, h in zip(lo, hi, strict=True)) or 1e-12
    count: dict[tuple, int] = {}
    for t in tris:
        k = [_key(v, tol) for v in t]
        for a, b in ((0, 1), (1, 2), (2, 0)):
            e = (k[a], k[b]) if k[a] <= k[b] else (k[b], k[a])
            count[e] = count.get(e, 0) + 1
    return sum(1 for n in count.values() if n != 2)


def _crossings(tris: list[Triangle], p: Vertex, d: Vertex) -> int:
    """Möller-Trumbore: how many triangles the ray p + s d (s > 0) crosses."""
    n = 0
    for v0, v1, v2 in tris:
        e1 = (v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2])
        e2 = (v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2])
        h = (d[1] * e2[2] - d[2] * e2[1], d[2] * e2[0] - d[0] * e2[2], d[0] * e2[1] - d[1] * e2[0])
        a = e1[0] * h[0] + e1[1] * h[1] + e1[2] * h[2]
        if abs(a) < 1e-300:
            continue
        f = 1.0 / a
        s = (p[0] - v0[0], p[1] - v0[1], p[2] - v0[2])
        u = f * (s[0] * h[0] + s[1] * h[1] + s[2] * h[2])
        if u < 0.0 or u > 1.0:
            continue
        q = (s[1] * e1[2] - s[2] * e1[1], s[2] * e1[0] - s[0] * e1[2], s[0] * e1[1] - s[1] * e1[0])
        v = f * (d[0] * q[0] + d[1] * q[1] + d[2] * q[2])
        if v < 0.0 or u + v > 1.0:
            continue
        if f * (e2[0] * q[0] + e2[1] * q[1] + e2[2] * q[2]) > 0.0:
            n += 1
    return n


# Ray directions with no special alignment: not along an axis, a face diagonal or a
# body diagonal, so a ray from a symmetric point (a box's centre) doesn't run into an
# edge or a corner, where crossing counts are unreliable. (The first version used
# ~(1,1,1)/sqrt(3), which from a cube's centre heads straight for a corner.)
_RAYS = tuple(
    tuple(c / sum(x * x for x in d) ** 0.5 for c in d)
    for d in (
        (0.2425356, 0.5354891, 0.8089338),
        (0.8414710, -0.3271947, 0.4300626),
        (-0.4161468, 0.8653570, -0.2794155),
    )
)


def inside(tris: list[Triangle], p: Vertex) -> bool:
    """Whether p is inside a closed surface: odd crossings, agreed by three rays."""
    return bool(inside_many(tris, [p])[0])


def inside_many(tris: list[Triangle], points: list[Vertex], chunk: int = 2_000_000) -> list[bool]:
    """``inside`` for many points at once, vectorised with numpy (same Möller-Trumbore
    test and the same three rays). Work is split so each block has at most ``chunk``
    point-triangle pairs."""
    import numpy as np

    T = np.asarray(tris, dtype=float)  # (n, 3, 3)
    v0, e1, e2 = T[:, 0], T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
    P = np.asarray(points, dtype=float)  # (m, 3)
    step = max(1, chunk // max(len(T), 1))
    votes = np.zeros(len(P), dtype=int)
    for d in _RAYS:
        d = np.asarray(d, dtype=float)
        h = np.cross(d, e2)  # (n, 3)
        a = np.einsum("ij,ij->i", e1, h)
        ok = np.abs(a) >= 1e-300
        f = np.where(ok, 1.0 / np.where(ok, a, 1.0), 0.0)
        for start in range(0, len(P), step):
            s = P[start : start + step, None, :] - v0[None, :, :]  # (k, n, 3)
            u = f * np.einsum("knj,nj->kn", s, h)
            q = np.cross(s, e1[None, :, :])
            v = f * (q @ d)
            t = f * np.einsum("knj,nj->kn", q, e2)
            hit = ok & (u >= 0.0) & (u <= 1.0) & (v >= 0.0) & (u + v <= 1.0) & (t > 0.0)
            votes[start : start + step] += hit.sum(axis=1) % 2
    return [bool(x) for x in votes >= 2]


def interior_point(
    tris: list[Triangle], box: tuple[Vertex, Vertex], clearance: float
) -> Vertex | None:
    """A point inside the surface and inside ``box``, for snappyHexMesh's
    locationsInMesh. Candidates are the centre of the overlap and a 6x6x6 grid, each
    nudged off the faces of a regular background mesh by a fraction of ``clearance``;
    of those inside, the one where the body is thickest (the least of its three
    axis-wise thicknesses there), so that the point lies in the body's cells after
    castellation and not in a thin fin. Bodies too thin for the grid go to
    ``thin_interior_point``. None if nothing is found."""
    lo, hi = bounds(tris)
    a = [max(lo[i], box[0][i]) for i in range(3)]
    b = [min(hi[i], box[1][i]) for i in range(3)]
    if any(a[i] >= b[i] for i in range(3)):
        return None
    centres = [tuple((a[i] + b[i]) / 2 for i in range(3))]
    n = 7
    for i in range(1, n):
        for j in range(1, n):
            for k in range(1, n):
                centres.append(
                    (
                        a[0] + (b[0] - a[0]) * i / n,
                        a[1] + (b[1] - a[1]) * j / n,
                        a[2] + (b[2] - a[2]) * k / n,
                    )
                )
    # nudge off exact cell faces of a regular background mesh
    candidates = [(c[0] + 0.123 * clearance, c[1] + 0.137 * clearance, c[2]) for c in centres]
    hits = inside_many(tris, candidates)  # type: ignore[arg-type]
    best: tuple[float, Vertex] | None = None
    for c, h in zip(candidates, hits, strict=True):
        if h and all(a[i] <= c[i] <= b[i] for i in range(3)):
            t = thickness(tris, c)  # type: ignore[arg-type]
            if best is None or t > best[0] * (1 + 1e-6):  # ties keep the earlier (centre)
                best = (t, c)  # type: ignore[assignment]
    if best is None:
        return thin_interior_point(tris, (tuple(a), tuple(b)))  # type: ignore[arg-type]
    return best[1]


def thickness(tris: list[Triangle], p: Vertex) -> float:
    """The least, over the three axes, of the length of the inside interval of the
    axis-parallel line through p (0 if p isn't inside along some axis)."""
    out = float("inf")
    for axis in range(3):
        h = _hits_along(tris, p, axis)
        k = sum(1 for z in h if z < p[axis])
        if k % 2 == 0 or k >= len(h):
            return 0.0
        out = min(out, h[k] - h[k - 1])
    return out


def _hits_along(tris: list[Triangle], p: Vertex, axis: int) -> list[float]:
    """Sorted coordinates (along ``axis``) where the axis-parallel line through p
    crosses the surface."""
    import numpy as np

    T = np.asarray(tris, dtype=float)
    o = [i for i in range(3) if i != axis]
    # 2D point-in-triangle in the plane of the other two axes (barycentric)
    A, B, C = T[:, 0], T[:, 1], T[:, 2]
    x, y = p[o[0]], p[o[1]]
    det = (B[:, o[1]] - C[:, o[1]]) * (A[:, o[0]] - C[:, o[0]]) + (C[:, o[0]] - B[:, o[0]]) * (
        A[:, o[1]] - C[:, o[1]]
    )
    ok = np.abs(det) > 1e-300
    det = np.where(ok, det, 1.0)
    l1 = (
        (B[:, o[1]] - C[:, o[1]]) * (x - C[:, o[0]]) + (C[:, o[0]] - B[:, o[0]]) * (y - C[:, o[1]])
    ) / det
    l2 = (
        (C[:, o[1]] - A[:, o[1]]) * (x - C[:, o[0]]) + (A[:, o[0]] - C[:, o[0]]) * (y - C[:, o[1]])
    ) / det
    l3 = 1.0 - l1 - l2
    hit = ok & (l1 > 0) & (l2 > 0) & (l3 > 0)
    z = l1 * A[:, axis] + l2 * B[:, axis] + l3 * C[:, axis]
    return sorted(float(v) for v in z[hit])


def thin_interior_point(tris: list[Triangle], box: tuple[Vertex, Vertex]) -> Vertex | None:
    """For bodies too thin for interior_point's grid (a 1 mm sheet tray): lines along
    each axis through a grid of off-centre columns; between crossings 0-1, 2-3, ... the
    line is inside. Returns a point 0.47 of the way through the thickest such interval
    within ``box`` (confirmed by ``inside``), or None."""
    n = 13
    best: tuple[float, Vertex] | None = None
    for axis in range(3):
        o = [i for i in range(3) if i != axis]
        for i in range(n):
            for j in range(n):
                p = [0.0, 0.0, 0.0]
                p[o[0]] = box[0][o[0]] + (box[1][o[0]] - box[0][o[0]]) * (i + 0.537) / n
                p[o[1]] = box[0][o[1]] + (box[1][o[1]] - box[0][o[1]]) * (j + 0.461) / n
                hits = _hits_along(tris, tuple(p), axis)  # type: ignore[arg-type]
                for k in range(0, len(hits) - 1, 2):
                    lo, hi = max(hits[k], box[0][axis]), min(hits[k + 1], box[1][axis])
                    if hi - lo > (best[0] if best else 0.0):
                        p[axis] = lo + 0.47 * (hi - lo)
                        if inside(tris, tuple(p)):  # type: ignore[arg-type]
                            best = (hi - lo, tuple(p))  # type: ignore[assignment]
    return best[1] if best else None


def orient(tris: list[Triangle], name: str, error=_error) -> list[Triangle]:
    """The triangles turned so neighbours agree (each shared edge run once each way) and
    every shell faces out of the solid: an outer shell outward, a void's shell (inside
    another) inward. The surface must be closed and manifold, else ``error(message)``
    is raised. Deterministic: the same triangles in give the same triangles out."""
    tol = 1e-8 * max(1e-9, math.dist(*bounds(tris)))

    def key(p):
        return tuple(round(c / tol) for c in p)

    keys = [tuple(key(p) for p in t) for t in tris]
    edges: dict[tuple, list[int]] = {}
    for i, k in enumerate(keys):
        for j in range(3):
            a, b = k[j], k[(j + 1) % 3]
            edges.setdefault((min(a, b), max(a, b)), []).append(i)
    bad = [e for e, owners in edges.items() if len(owners) != 2]
    if bad:
        raise error(
            f"body '{name}': its mesh isn't a closed surface ({len(bad)} edges not shared "
            "by exactly two facets)"
        )
    flip: list[bool | None] = [None] * len(tris)
    shell = [0] * len(tris)

    def turned(i):
        return keys[i] if not flip[i] else (keys[i][0], keys[i][2], keys[i][1])

    def runs(i, a, b):  # does triangle i (as turned) run edge a -> b?
        k = turned(i)
        return any(k[j] == a and k[(j + 1) % 3] == b for j in range(3))

    shells = 0
    for start in range(len(tris)):
        if flip[start] is not None:
            continue
        flip[start], shell[start] = False, shells
        stack = [start]
        while stack:
            i = stack.pop()
            k = turned(i)
            for j in range(3):
                a, b = k[j], k[(j + 1) % 3]
                for o in edges[(min(a, b), max(a, b))]:
                    if o == i:
                        continue
                    if flip[o] is None:
                        flip[o], shell[o] = runs(o, a, b), shells  # same way: turn it
                        stack.append(o)
                    elif runs(o, a, b):
                        raise error(f"body '{name}': its mesh can't be oriented")
        shells += 1
    out = [(t[0], t[2], t[1]) if f else t for t, f in zip(tris, flip, strict=True)]
    parts: list[list[int]] = [[] for _ in range(shells)]
    for i, s in enumerate(shell):
        parts[s].append(i)
    if shells == 1:
        depth = [0]
    else:  # a shell inside an odd number of others bounds a void: it faces inward
        meshes = [[out[i] for i in p] for p in parts]
        depth = [
            sum(1 for t in range(shells) if t != s and inside(meshes[t], meshes[s][0][0]))
            for s in range(shells)
        ]
    for s, members in enumerate(parts):
        v = volume([out[i] for i in members])
        if (v < 0) == (depth[s] % 2 == 0):
            for i in members:
                out[i] = (out[i][0], out[i][2], out[i][1])
    return out


def volume(tris: list[Triangle]) -> float:
    """Enclosed volume of a closed, outward-oriented surface (divergence theorem)."""
    total = 0.0
    for a, b, c in tris:
        total += (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            - a[1] * (b[0] * c[2] - b[2] * c[0])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        )
    return total / 6.0


def area(tris: list[Triangle]) -> float:
    """Total area of the triangles."""
    total = 0.0
    for a, b, c in tris:
        u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        v = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        total += 0.5 * (n[0] ** 2 + n[1] ** 2 + n[2] ** 2) ** 0.5
    return total
