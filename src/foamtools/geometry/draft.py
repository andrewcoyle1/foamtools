"""A first config from imported bodies: ``foamtools geometry import ... --config FILE``.

What the geometry tells is worked out; what it can't tell is marked TODO.

- **Materials:** each body's CAD material, with the properties the export recorded
  (SOLIDWORKS: from its material database). A body without one gets ``material: TODO``.
  A missing conductivity is TODO; a missing density or specific heat gets a placeholder,
  which steady runs don't use.
- **Regions:**
  - a solid per body, with a snappyHexMesh level from its wall thickness (the
    area-weighted median depth of a ray shot inward from each facet: a sheet's or a
    fin's thickness), so that about one cell (CELLS_ACROSS) spans it, at most level 5;
    finer where a quarter of its surface faces itself across a narrow gap (between
    fins: GAP_CELLS across the air there, where the heat goes into the air).
    A body thinner than a cell would vanish from the mesh; finer than that refines the
    air on both sides of it too, for little gain: a thin metal wall has almost no
    temperature difference across it, and its heat spreads along it;
  - the outside air, seeded above the bodies;
  - every space the bodies enclose (found on a voxel grid) as a sealed fluid, or a
    comment when it is small.
- **Domain:** a box around the bodies, one model length on each side and two above
  (against gravity), all faces open.
- **Contacts:** flat contacts between bodies, with their areas (a resistance given in
  K/W becomes R'' = R x area), written as commented interface entries.
- **Overlaps:** bodies that overlap are reported (snappyHexMesh can't give a cell to two
  regions: fix them in the CAD).

Left TODO: heat sources, the description. Radiation is off (it needs an emissivity on
every solid), and so are gravity and ambient, which are the caller's choice.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field

import numpy as np

from foamtools.geometry.stl import inside_many
from foamtools.recipes.base import RecipeError

CONTACT_GAP_M = 5e-5  # faces this close, and facing each other, are in contact
OVERLAP_DEPTH_M = 1e-4  # overlaps shallower than this aren't seen
MAX_LEVEL = 5
CELLS_ACROSS = 1.25  # cells across a body's wall thickness at its level (snappy keeps it)
GAP_CELLS = 8  # cells across a channel between a body's own faces (air between fins)
GAP_SHARE = 0.25  # ... if at least this share of its surface faces one
GAP_REACH = 0.1  # ... narrower than this x the model size
KEEP_VOID = 0.1  # an enclosed space smaller than this x the largest is only a comment
G = 9.81
AXES = {"x": 0, "y": 1, "z": 2}


def _array(tris) -> np.ndarray:
    return np.asarray(tris, dtype=float).reshape(-1, 3, 3)


def _areas_normals(t: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    e = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    a2 = np.linalg.norm(e, axis=1)
    n = np.divide(e, a2[:, None], out=np.zeros_like(e), where=a2[:, None] > 0)
    return a2 / 2, n


def area(tris) -> float:
    return float(_areas_normals(_array(tris))[0].sum())


def _ray_depths(t: np.ndarray, sign: float, chunk: int = 256):
    """(facet areas, distance from each facet's centre along sign x its normal to the
    body's surface again; inf where the ray leaves): inward (-1) the wall's thickness,
    outward (+1) the gap to the body's own faces opposite (between fins)."""
    areas, n = _areas_normals(t)
    origin, direction = t.mean(axis=1), sign * n
    v0, e1, e2 = t[:, 0], t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
    depth = np.full(len(t), np.inf)
    for s in range(0, len(t), chunk):  # Moller-Trumbore, a chunk of rays at a time
        d = direction[s : s + chunk, None, :]
        o = origin[s : s + chunk, None, :]
        p = np.cross(d, e2[None])
        det = np.einsum("ijk,jk->ij", p, e1)
        ok = np.abs(det) > 1e-30
        inv = np.divide(1.0, det, out=np.zeros_like(det), where=ok)
        tv = o - v0[None]
        u = np.einsum("ijk,ijk->ij", tv, p) * inv
        q = np.cross(tv, e1[None])
        v = np.einsum("ijk,ijk->ij", np.broadcast_to(d, q.shape), q) * inv
        dist = np.einsum("ijk,jk->ij", q, e2) * inv
        hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (dist > 1e-7)
        depth[s : s + chunk] = np.where(hit, dist, np.inf).min(axis=1)
    return areas, depth


def _weighted_median(values: np.ndarray, weights: np.ndarray) -> float:
    order = np.argsort(values, kind="stable")
    w = np.cumsum(weights[order])
    return float(values[order][np.searchsorted(w, w[-1] / 2)])


def wall_thickness(tris) -> float:
    """The thickness most of the body's surface sees: from each facet's centre, the
    distance to the body's far side straight inward; the median of those, weighted by
    facet area (a fin's faces give the fin's thickness, a plate's its own). 2V/A if no
    ray finds the far side."""
    t = _array(tris)
    areas, depth = _ray_depths(t, -1.0)
    found = np.isfinite(depth) & (areas > 0)
    if not found.any():
        vol = abs(float(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum())) / 6
        return 2 * vol / float(areas.sum())
    return _weighted_median(depth[found], areas[found])


def channel_gap(tris, reach: float) -> float | None:
    """The gap between a body's own faces where they face each other closer than
    reach (fin channels): the area-weighted median, if at least GAP_SHARE of the
    surface faces such a gap; else None."""
    areas, gap = _ray_depths(_array(tris), 1.0)
    near = (gap < reach) & (areas > 0)
    if areas[near].sum() < GAP_SHARE * areas.sum():
        return None
    return _weighted_median(gap[near], areas[near])


def level_for(thickness_m: float, background_m: float, cells: float = CELLS_ACROSS) -> int:
    """The snappyHexMesh level that puts `cells` cells across the thickness."""
    if thickness_m <= 0:
        return MAX_LEVEL
    need = math.log2(cells * background_m / thickness_m)
    return min(MAX_LEVEL, max(0, math.ceil(need - 1e-9)))


# -- contacts and overlaps -------------------------------------------------------------


@dataclass(frozen=True)
class Contact:
    a: str
    b: str
    area_m2: float


def _planes(t: np.ndarray):
    """(normals, offsets, triangle index lists) of the body's planes: triangles grouped
    by their plane (a flat CAD face is one group; a curved one, one per facet)."""
    areas, n = _areas_normals(t)
    keep = np.nonzero(areas > 0)[0]
    d = np.einsum("ij,ij->i", n[keep], t[keep, 0])
    key = np.round(np.c_[n[keep] / 1e-4, d / 1e-5]).astype(np.int64)
    _, inv = np.unique(key, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    groups = [keep[inv == g] for g in range(inv.max() + 1)]
    normals = np.array([n[g].mean(axis=0) for g in groups])
    normals /= np.linalg.norm(normals, axis=1)[:, None]
    offsets = np.array([np.einsum("ij,j->i", t[g, 0], normals[k]).mean()
                        for k, g in enumerate(groups)])  # fmt: skip
    return normals, offsets, groups


def _raster(p2: np.ndarray, lo, r: float, shape) -> np.ndarray:
    """Grid cells (centres) covered by 2D triangles p2 (k, 3, 2)."""
    mask = np.zeros(shape, dtype=bool)
    for tri in p2:
        i0 = max(int(math.floor((tri[:, 0].min() - lo[0]) / r)), 0)
        i1 = min(int(math.ceil((tri[:, 0].max() - lo[0]) / r)), shape[0])
        j0 = max(int(math.floor((tri[:, 1].min() - lo[1]) / r)), 0)
        j1 = min(int(math.ceil((tri[:, 1].max() - lo[1]) / r)), shape[1])
        if i0 >= i1 or j0 >= j1:
            continue
        x = lo[0] + (np.arange(i0, i1) + 0.5) * r
        y = lo[1] + (np.arange(j0, j1) + 0.5) * r
        X, Y = np.meshgrid(x, y, indexing="ij")
        s = []
        for k in range(3):
            a, b = tri[k], tri[(k + 1) % 3]
            s.append((b[0] - a[0]) * (Y - a[1]) - (b[1] - a[1]) * (X - a[0]))
        eps = 1e-12
        inside = ((s[0] >= -eps) & (s[1] >= -eps) & (s[2] >= -eps)) | (
            (s[0] <= eps) & (s[1] <= eps) & (s[2] <= eps)
        )
        mask[i0:i1, j0:j1] |= inside
    return mask


def _shared_area(ta: np.ndarray, tb: np.ndarray, n: np.ndarray) -> float:
    """Area where two sets of coplanar triangles cover the same ground (rasterised to
    1/600 of the overlap's size: within about 1 %)."""
    axis = int(np.argmin(np.abs(n)))
    e = np.zeros(3)
    e[axis] = 1.0
    u = np.cross(n, e)
    u /= np.linalg.norm(u)
    v = np.cross(n, u)
    a2 = np.stack([ta @ u, ta @ v], axis=-1)
    b2 = np.stack([tb @ u, tb @ v], axis=-1)
    lo = np.maximum(a2.reshape(-1, 2).min(axis=0), b2.reshape(-1, 2).min(axis=0))
    hi = np.minimum(a2.reshape(-1, 2).max(axis=0), b2.reshape(-1, 2).max(axis=0))
    if np.any(hi - lo <= 0):
        return 0.0
    r = max(float((hi - lo).max()) / 600, 2e-6)
    shape = tuple(max(int(math.ceil(float(x) / r)), 1) for x in hi - lo)
    both = _raster(a2, lo, r, shape) & _raster(b2, lo, r, shape)
    return float(both.sum()) * r * r


def _boxes_near(a: np.ndarray, b: np.ndarray, gap: float) -> bool:
    alo, ahi = a.reshape(-1, 3).min(axis=0), a.reshape(-1, 3).max(axis=0)
    blo, bhi = b.reshape(-1, 3).min(axis=0), b.reshape(-1, 3).max(axis=0)
    return bool(np.all(alo <= bhi + gap) and np.all(blo <= ahi + gap))


def contacts(bodies: dict[str, np.ndarray]) -> list[Contact]:
    """Every pair of bodies with flat faces against each other, and how much area."""
    names = list(bodies)
    planes = {name: _planes(bodies[name]) for name in names}
    found = []
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            if not _boxes_near(bodies[a], bodies[b], CONTACT_GAP_M):
                continue
            na, da, ga = planes[a]
            nb, db, gb = planes[b]
            facing = (na @ nb.T < -1 + 1e-6) & (np.abs(da[:, None] + db[None, :]) < CONTACT_GAP_M)
            total = 0.0
            for p, q in zip(*np.nonzero(facing), strict=True):
                total += _shared_area(bodies[a][ga[p]], bodies[b][gb[q]], na[p])
            if total > 0:
                found.append(Contact(a, b, total))
    return found


def overlaps(bodies: dict[str, np.ndarray]) -> list[tuple[str, str, float]]:
    """Pairs of bodies that share volume, with the area of one's surface inside the
    other (each triangle tested at its centre, OVERLAP_DEPTH_M inside its own body)."""
    names = list(bodies)
    found = []
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            if not _boxes_near(bodies[a], bodies[b], -OVERLAP_DEPTH_M):
                continue
            worst = 0.0
            for one, other in ((a, b), (b, a)):
                t = bodies[one]
                areas, n = _areas_normals(t)
                points = t.mean(axis=1) - n * OVERLAP_DEPTH_M  # normals point out
                hit = np.array(inside_many(bodies[other].tolist(), points.tolist()))
                worst = max(worst, float(areas[hit].sum()))
            if worst > 0:
                found.append((a, b, worst))
    return found


# -- enclosed spaces -------------------------------------------------------------------


@dataclass(frozen=True)
class Space:
    volume_m3: float  # free voxels only: a little under the real volume
    point: tuple[float, float, float]  # the voxel deepest inside it


_WEIGHTS: dict[int, np.ndarray] = {}


def _weights(m: int) -> np.ndarray:
    """Barycentric weights of a triangular grid of points, m steps along each edge."""
    if m not in _WEIGHTS:
        i, j = np.meshgrid(np.arange(m + 1), np.arange(m + 1), indexing="ij")
        keep = i + j <= m
        i, j = i[keep], j[keep]
        _WEIGHTS[m] = np.c_[1 - (i + j) / m, i / m, j / m]
    return _WEIGHTS[m]


def _surface_voxels(arrays: list[np.ndarray], origin, h: float, shape) -> np.ndarray:
    """Voxels a body's surface passes through (points every h/4 on each triangle)."""
    blocked = np.zeros(shape, dtype=bool)
    step = h / 4
    for t in arrays:
        for tri in t:
            edge = max(np.linalg.norm(tri[1] - tri[0]), np.linalg.norm(tri[2] - tri[1]),
                       np.linalg.norm(tri[0] - tri[2]))  # fmt: skip
            pts = _weights(max(1, math.ceil(edge / step))) @ tri
            idx = np.floor((pts - origin) / h).astype(np.int64)
            blocked[idx[:, 0], idx[:, 1], idx[:, 2]] = True
    return blocked


def _components(free: np.ndarray):
    """Connected (6-neighbour) pieces of the free voxels, as runs along x: (row, start,
    end) per run (row = y * nz + z, end exclusive) and each run's component label."""
    nx, ny, nz = free.shape
    rows = free.transpose(1, 2, 0).reshape(ny * nz, nx)
    padded = np.zeros((rows.shape[0], nx + 2), dtype=np.int8)
    padded[:, 1:-1] = rows
    d = np.diff(padded, axis=1)
    sr, sx = np.nonzero(d == 1)
    _, ex = np.nonzero(d == -1)
    w = nx + 1
    kstart, kend = sr * w + sx, sr * w + ex
    y, z = sr // nz, sr % nz
    aa, bb = [], []
    for step, ok in ((1, z + 1 < nz), (nz, y + 1 < ny)):
        a = np.nonzero(ok)[0]
        s = sr[a] + step
        lo = np.searchsorted(kend, s * w + sx[a], side="right")
        hi = np.searchsorted(kstart, s * w + ex[a], side="left")
        cnt = np.maximum(hi - lo, 0)
        aa.append(np.repeat(a, cnt))
        bb.append(np.repeat(lo - (np.cumsum(cnt) - cnt), cnt) + np.arange(cnt.sum()))
    ea, eb = np.concatenate(aa), np.concatenate(bb)
    label = np.arange(len(sr))
    while True:
        la, lb = label[ea], label[eb]
        if np.array_equal(la, lb):
            break
        m = np.minimum(la, lb)
        np.minimum.at(label, la, m)
        np.minimum.at(label, lb, m)
        while True:  # point every run at its root
            jumped = label[label]
            if np.array_equal(jumped, label):
                break
            label = jumped
    return sr, sx, ex, label


def _deepest(mask: np.ndarray) -> tuple[int, int, int]:
    """The voxel of mask (a box around one piece) farthest from its edge, by erosion."""
    cur = np.pad(mask, 1)
    while True:
        e = cur.copy()
        for ax in range(3):
            e &= np.roll(cur, 1, axis=ax) & np.roll(cur, -1, axis=ax)
        if not e.any():
            break
        cur = e
    idx = np.argwhere(cur)
    c = idx.mean(axis=0)
    best = idx[np.argmin(((idx - c) ** 2).sum(axis=1))]
    return tuple(int(i) - 1 for i in best)  # type: ignore[return-value]


def enclosed_spaces(arrays: list[np.ndarray], h: float, limit: int = 40) -> list[Space]:
    """Spaces the bodies enclose, largest first: the free voxels not connected to the
    outside, less the bodies' own insides. A gap narrower than about a voxel counts as
    closed."""
    pts = np.concatenate([a.reshape(-1, 3) for a in arrays])
    origin = pts.min(axis=0) - 3 * h
    shape = tuple(int(math.ceil(float(x))) + 1 for x in (pts.max(axis=0) + 3 * h - origin) / h)
    blocked = _surface_voxels(arrays, origin, h, shape)
    sr, sx, ex, label = _components(~blocked)
    nz = shape[2]
    lengths = ex - sx
    outside = label[0]  # the run at the grid's corner, outside every body
    roots, inv = np.unique(label, return_inverse=True)
    sizes = np.bincount(inv, weights=lengths)
    order = [k for k in np.argsort(-sizes, kind="stable") if roots[k] != outside]
    spaces = []
    for k in order[:limit]:
        runs = np.nonzero(inv == k)[0]
        y, z = sr[runs] // nz, sr[runs] % nz
        lo = np.array([sx[runs].min(), y.min(), z.min()])
        hi = np.array([ex[runs].max(), y.max() + 1, z.max() + 1])
        mask = np.zeros(tuple(hi - lo), dtype=bool)
        for r, yy, zz in zip(runs, y, z, strict=True):
            mask[sx[r] - lo[0] : ex[r] - lo[0], yy - lo[1], zz - lo[2]] = True
        i, j, kk = _deepest(mask)
        p = origin + (np.array([i, j, kk]) + lo + 0.5) * h
        point = (float(p[0]), float(p[1]), float(p[2]))
        if any(inside_many(a.tolist(), [point])[0] for a in arrays):
            continue  # a body's own inside
        spaces.append(Space(float(sizes[k]) * h**3, point))
    return spaces


# -- the config ------------------------------------------------------------------------


@dataclass
class Draft:
    text: str
    contacts: list[Contact] = field(default_factory=list)
    overlaps: list[tuple[str, str, float]] = field(default_factory=list)
    spaces: list[Space] = field(default_factory=list)
    todo: int = 0
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class BodyFacts:
    name: str
    body: str  # the CAD body's own name
    material: dict | None  # as the export recorded it
    volume_m3: float
    thickness_m: float  # wall thickness (wall_thickness)
    gap_m: float | None  # narrow channel between its own faces (channel_gap)
    lo: tuple[float, float, float] = (0.0, 0.0, 0.0)  # its box, m
    hi: tuple[float, float, float] = (0.0, 0.0, 0.0)


@dataclass(frozen=True)
class Facts:
    """What the bodies show, before any choice: see the module docstring."""

    bodies: list[BodyFacts]
    contacts: list[Contact]
    overlaps: list[tuple[str, str, float]]
    spaces: list[Space]  # largest first
    lo: tuple[float, float, float]
    hi: tuple[float, float, float]
    background_m: float  # model size / 15, to 0.5 mm

    @property
    def size(self) -> float:
        return max(h - lo for lo, h in zip(self.lo, self.hi, strict=True))

    def level(self, b: BodyFacts, background: float) -> int:
        level = level_for(b.thickness_m, background)
        if b.gap_m is not None:
            level = max(level, level_for(b.gap_m, background, GAP_CELLS))
        return level

    def to_json(self, background: float | None = None) -> dict:
        """For the SOLIDWORKS add-in (facts.json beside the STLs)."""
        bg = background or self.background_m
        return {
            "foamtools_facts": 1,
            "lo_m": list(self.lo),
            "hi_m": list(self.hi),
            "background_cell_size_m": self.background_m,
            "bodies": [
                {"name": b.name, "body": b.body, "material": b.material,
                 "volume_m3": b.volume_m3, "thickness_m": b.thickness_m, "gap_m": b.gap_m,
                 "level": self.level(b, bg), "lo_m": list(b.lo), "hi_m": list(b.hi)}
                for b in self.bodies
            ],
            "contacts": [{"between": [c.a, c.b], "area_m2": c.area_m2} for c in self.contacts],
            "overlaps": [{"between": [a, b], "depth_m": d} for a, b, d in self.overlaps],
            "spaces": [{"point_m": list(s.point), "volume_m3": s.volume_m3}
                       for s in self.spaces],
        }  # fmt: skip


def survey(bodies, tris: dict[str, list], *, voxel_m: float | None = None) -> Facts:
    """Contacts, overlaps, enclosed spaces and wall thicknesses of ``bodies``
    (importer.Body, in import order)."""
    arrays = {b.name: _array(tris[b.name]) for b in bodies}
    pts = np.concatenate(list(arrays.values())).reshape(-1, 3)
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    size = float((hi - lo).max())
    background = max(round(size / 15 / 5e-4) * 5e-4, 5e-4)
    h = voxel_m or min(max(size / 250, 3e-4), 3e-3)
    facts = [
        BodyFacts(b.name, getattr(b, "cad_name", "") or b.name, b.material,
                  float(getattr(b, "volume_m3", 0.0)), wall_thickness(arrays[b.name]),
                  channel_gap(arrays[b.name], GAP_REACH * size),
                  tuple(float(x) for x in arrays[b.name].reshape(-1, 3).min(0)),
                  tuple(float(x) for x in arrays[b.name].reshape(-1, 3).max(0)))
        for b in bodies
    ]  # fmt: skip
    return Facts(
        facts, contacts(arrays), overlaps(arrays), enclosed_spaces(list(arrays.values()), h),
        tuple(float(x) for x in lo), tuple(float(x) for x in hi), background,
    )  # fmt: skip


def gravity_vector(text: str) -> list[float]:
    m = re.fullmatch(r"([+-]?)([xyz])", text.strip().lower())
    if not m:
        raise ValueError(f"--gravity {text!r}: the way down, e.g. -y or -z")
    g = [0.0, 0.0, 0.0]
    g[AXES[m.group(2)]] = -G if m.group(1) == "-" else G
    return g


def _num(x: float) -> str:
    s = f"{x:.6g}"
    return "0" if s == "-0" else s


def _vec(v) -> str:
    return "[" + ", ".join(_num(float(x)) for x in v) + "]"


def _str(s: str) -> str:
    return s if re.fullmatch(r"[A-Za-z0-9_./-]+", s) else json.dumps(s)


def _material_key(name: str, used: set[str]) -> str:
    key = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "material"
    if not key[0].isalpha():
        key = f"m_{key}"
    base, k = key, 2
    while key in used:
        key, k = f"{base}_{k}", k + 1
    used.add(key)
    return key


def _k(k) -> str:
    return _vec(k) if isinstance(k, (list, tuple)) else _num(k)


def draft_config(
    bodies,  # importer.Body, in import order
    tris: dict[str, list],
    *,
    name: str,
    stl_paths: dict[str, str],
    source: str,
    gravity: str = "-y",
    ambient_degC: float = 25.0,
    voxel_m: float | None = None,
) -> Draft:
    """The draft config's text and what was found (see the module docstring)."""
    from foamtools.geometry.choices import Choices

    choices = Choices(gravity=gravity, ambient_degC=ambient_degC)
    facts = survey(bodies, tris, voxel_m=voxel_m)
    return render(facts, name=name, stl_paths=stl_paths, source=source, choices=choices)


STILL_AIR = "still_air"  # internal_air: solid
# A two-resistor component's junction (cht-steady 0.21.0): Flow Simulation models it as
# "a high conductivity body" (Technical Reference, Two-resistor Components) and gives no
# value. 1000 W/(m K): a 1 mm package of 10 mm x 10 mm then adds t/(k A) = 0.01 K/W
# across itself, small beside the theta_jc and theta_jb of real packages (0.1-10 K/W).
JUNCTION = "two_resistor_junction"
JUNCTION_K = 1000.0


def wall_name(face: str, kind: str = "wall") -> str:
    """The boundary a chosen wall (or inlet) on a domain face becomes: x- ->
    wall_x_minus (inlet_x_minus)."""
    return f"{kind}_{face[0]}_{'minus' if face[1] == '-' else 'plus'}"


def plot_planes(facts: Facts, c, region: dict[str, str]) -> list[str]:
    """plots: three planes, one per axis, through the centre of the body with the most
    heat (its own power and the surface sources on its faces), for ``foamtools plot``
    (cht-steady 0.19.0). Nudged 1 um off the centre so a plane doesn't lie on mesh faces
    of a grid through it."""
    if not getattr(c, "plots", True):
        return []
    heat: dict[str, float] = {}
    for b in facts.bodies:
        bc = c.bodies.get(b.name)
        if bc is not None and bc.power_W:
            heat[b.name] = heat.get(b.name, 0.0) + bc.power_W
    for src in c.sources.values():  # a surface source counts for its first face's body
        body = src.faces[0].body
        heat[body] = heat.get(body, 0.0) + src.power_W
    boxes = {b.name: b for b in facts.bodies}
    found = [n for n in sorted(heat, key=lambda n: (-heat[n], n)) if n in boxes]
    if not found:
        return ["", "# plots: none (planes go through the body with the most heat; there's none)"]
    b = boxes[found[0]]
    centre = [round((lo + hi) / 2, 4) + 1e-6 for lo, hi in zip(b.lo, b.hi, strict=True)]
    r = region[b.name]
    return [
        "",
        f"plots:   # through {r}'s centre (the most heat, {_num(heat[b.name])} W): "
        "foamtools plot draws them",
        "  planes:",
        *(f"    - {{ name: {r}_{a}, normal: {a}, at_m: {centre[i]:.6g} }}"
          for i, a in enumerate("xyz")),
    ]  # fmt: skip


def render(
    facts: Facts,
    *,
    name: str,
    stl_paths: dict[str, str],
    source: str,
    choices,  # choices.Choices
    choices_file: str | None = None,
    face_groups: dict | None = None,  # {body: faces.BodyGroups}
    unmatched_faces: list | None = None,  # [faces.Unmatched]
) -> Draft:
    """The config's text from what the bodies show and what was chosen. Without a
    choices file (``choices_file`` None) it is the draft of ``geometry import --config``:
    what can't be known is TODO and the contacts are comments."""
    from foamtools.config.load import material_library

    c = choices
    warnings: list[str] = []
    here = {b.name for b in facts.bodies}
    for key in c.bodies:
        if key not in here:
            warnings.append(f"choices: bodies.{key}: no such body"
                            + (" (left out)" if key in c.exclude else "; ignored"))  # fmt: skip
    region = {b.name: (c.bodies.get(b.name) and c.bodies[b.name].region) or b.name
              for b in facts.bodies}  # fmt: skip
    taken = {"air"}
    for b in facts.bodies:
        r = region[b.name]
        if r in taken or r.startswith("inner_air"):
            raise RecipeError(f"choices: bodies.{b.name}.region {r!r}: taken (two regions "
                              "can't share a name; air and inner_air* are the air's)")  # fmt: skip
        taken.add(r)

    g = gravity_vector(c.gravity)
    up = next(i for i in range(3) if g[i] != 0)
    up_sign = 1.0 if g[up] < 0 else -1.0  # up is against gravity
    lo, hi = np.array(facts.lo), np.array(facts.hi)
    size = facts.size
    background = c.background_cell_size_m or facts.background_m

    dlo, dhi = lo - size, hi + size
    if up_sign > 0:
        dhi[up] = hi[up] + 2 * size
    else:
        dlo[up] = lo[up] - 2 * size
    dlo = np.floor(dlo * 1000) / 1000
    dhi = np.ceil(dhi * 1000) / 1000
    mount = c.mounting
    if c.domain is not None:
        dlo, dhi = np.array(c.domain.min_m), np.array(c.domain.max_m)
    if mount is not None:  # the domain face at the bodies (rounded towards them), chosen
        # domain or not: Flow Simulation's box takes in the wall body it stands on
        ax = AXES[mount.face[0]]
        if mount.face[1] == "-":
            dlo[ax] = math.ceil(lo[ax] * 1e6) / 1e6
        else:
            dhi[ax] = math.floor(hi[ax] * 1e6) / 1e6
    seed = (lo + hi) / 2
    above = up_sign > 0
    if mount is not None and AXES[mount.face[0]] == up and (mount.face[1] == "+") == above:
        above = not above  # hung from the top face: seed the air below
    seed[up] = (hi[up] + dhi[up]) / 2 if above else (lo[up] + dlo[up]) / 2
    seed = np.round(seed, 4)

    big = facts.spaces[0].volume_m3 if facts.spaces else 0.0
    kept = [s for s in facts.spaces if s.volume_m3 >= KEEP_VOID * big]
    small = [s for s in facts.spaces if s.volume_m3 < KEEP_VOID * big]

    todo = 0
    if choices_file is None:
        out = [
            f"# Draft config from {source}, written by foamtools geometry import --config.",
            "# Fill in every TODO (foamtools check names what's left), then check the guesses:",
            "# the domain, the mesh levels, gravity and ambient, and which spaces are air.",
        ]
    else:
        out = [
            f"# Config from {source}, written by foamtools geometry import --choices",
            f"# {choices_file}. Change the choices (the SOLIDWORKS add-in, or that file) and",
            "# import again: edits here are replaced. foamtools check names any TODO left.",
        ]
    out += [
        "foamtools: 1",
        "recipe: cht-steady",
        f"name: {name}",
        f"description: {_str(c.description) if c.description else 'TODO'}",
        "",
        "materials:",
    ]
    if not c.description:
        todo += 1

    # materials: the user's (used ones), then the CAD's of bodies without a choice
    library = material_library()
    used: set[str] = {"air"} | set(c.materials)
    chosen: dict[str, str] = {}  # body -> material key
    emitted: list[str] = []
    mat_key: dict[tuple[str, str], str] = {}
    for b in facts.bodies:
        bc = c.bodies.get(b.name)
        if bc is not None and bc.material:
            m = bc.material
            if m not in c.materials and m not in library:
                raise RecipeError(
                    f"choices: bodies.{b.name}.material {m!r}: not among the choices' "
                    f"materials ({', '.join(c.materials) or 'none'}) nor the library's "
                    f"({', '.join(k for k, v in library.items() if v.get('phase') == 'solid')})"
                )
            chosen[b.name] = m
            if m in c.materials and m not in emitted:
                emitted.append(m)
                mc = c.materials[m]
                note = f"  # {mc.note}" if mc.note else ""
                out.append(
                    f"  {m}: {{ phase: solid, k_W_per_mK: {_k(mc.k_W_per_mK)}, "
                    f"rho_kg_per_m3: {_num(mc.rho_kg_per_m3)}, "
                    f"cp_J_per_kgK: {_num(mc.cp_J_per_kgK)} }}{note}"
                )
            continue
        m = b.material
        if not m or (m["name"], m.get("database", "")) in mat_key:
            continue
        key = _material_key(m["name"], used)
        mat_key[(m["name"], m.get("database", ""))] = key
        k = m.get("k_W_per_mK")
        rho, cp = m.get("rho_kg_per_m3"), m.get("cp_J_per_kgK")
        if k is None:
            todo += 1
        notes = [f"{m.get('database') or 'CAD'}: {m['name']}"]
        if m.get("temperature_dependent"):
            notes.append("k(T) there: a constant here")
        if rho is None or cp is None:
            notes.append("rho/cp placeholder, unused by steady runs")
        out.append(
            f"  {key}: {{ phase: solid, k_W_per_mK: {_num(k) if k is not None else 'TODO'}, "
            f"rho_kg_per_m3: {_num(rho) if rho is not None else '1000'}, "
            f"cp_J_per_kgK: {_num(cp) if cp is not None else '1000'} }}  # {'; '.join(notes)}"
        )
    here_names = {b.name for b in facts.bodies}
    components = {comp.body: (cname, comp) for cname, comp in c.components.items()
                  if comp.body in here_names}  # fmt: skip
    for cname, comp in c.components.items():
        if comp.body not in here_names:
            warnings.append(f"choices: components.{cname}: no body {comp.body} imported; ignored")
    if components:
        out.append(
            f"  {JUNCTION}: {{ phase: solid, k_W_per_mK: {_num(JUNCTION_K)}, rho_kg_per_m3: 1000, "
            "cp_J_per_kgK: 1000 }  # two-resistor components' junction: a high-conductivity "
            "plate (Flow Simulation)"
        )
    pipes = {hp.body: (hname, hp) for hname, hp in c.heat_pipes.items() if hp.body in here_names}
    for hname, hp in c.heat_pipes.items():
        if hp.body not in here_names:
            warnings.append(f"choices: heat_pipes.{hname}: no body {hp.body} imported; ignored")
    for hname, hp in c.heat_pipes.items():
        if hp.body in pipes:
            out.append(
                f"  heat_pipe_{hname.lower()}: {{ phase: solid, k_W_per_mK: {_num(hp.k_W_per_mK)}, "
                "rho_kg_per_m3: 1000, cp_J_per_kgK: 1000 }  # heat pipe "
                f"{hname}: a solid of high conductivity (Flow Simulation's)"
            )
    if kept and c.internal_air == "solid":
        air = library["air"]
        k_air = air["mu_Pa_s"] * air["cp_J_per_kgK"] / air["Pr"]
        out.append(f"  {STILL_AIR}: {{ phase: solid, k_W_per_mK: {_num(k_air)}, "
                   "rho_kg_per_m3: 1.1, cp_J_per_kgK: 1007 }  # the enclosed air, "
                   "conducting only: k = mu cp / Pr of the library air")  # fmt: skip
    if out[-1] == "materials:":
        out[-1] = "materials: {}  # none recorded by the CAD export: add them here"

    def emissivity(bc) -> list[str]:
        nonlocal todo
        if not c.radiation:
            return []
        own = bc.emissivity if bc is not None else None
        named = bc.surface if bc is not None else None
        e = c.surfaces[named] if named is not None else own
        if e is None:
            e = c.default_emissivity
        if e is None:
            todo += 1
            return ["    emissivity: TODO"]
        return [f"    emissivity: {_num(e)}" + (f"   # {named}" if named is not None else "")]

    face_groups = face_groups or {}
    lost: dict[str, list] = {}
    for u in unmatched_faces or []:
        lost.setdefault(u.body, []).append(u)

    def faces(body: str) -> list[str]:
        """regions.<body>.faces: the faces chosen with their own emissivity (with
        radiation), a surface heat source's share or a surface goal (named groups in the
        body's STL); a chosen face the export doesn't have is TODO (a goal's: a warning)."""
        nonlocal todo
        bg = face_groups.get(body)
        lines = []
        for g in bg.groups if bg is not None else []:
            if g.component is not None:
                n = f"{g.faces} face" + ("s" if g.faces != 1 else "")
                lines.append(f"      {g.name}: {{}}   # the {g.side} of component "
                             f"{g.component}: {n}")  # fmt: skip
                continue
            settings, what = [], []
            if c.radiation and g.emissivity is not None:
                settings.append(f"emissivity: {_num(g.emissivity)}")
                what += [g.surface] if g.surface else []
            if g.source is not None:
                settings.append(f"power_W: {g.power_W:.8g}")
                total = c.sources[g.source].power_W
                share = "" if abs(g.power_W - total) <= 1e-9 * total else f" of {_num(total)} W"
                what.append(f"source {g.source}{share}")
            if g.goal is not None:
                settings.append(f"goal: {g.goal}")
                what.append(f"goal {g.goal}")
            if g.outer is not None:
                settings.append(f"h_W_per_m2K: {_num(g.h_W_per_m2K)}, "
                                f"T_ambient_degC: {_num(g.T_degC)}")  # fmt: skip
                what.append(f"outer wall {g.outer}")
            if not settings:
                continue
            n = f"{g.faces} face" + ("s" if g.faces != 1 else "")
            what.append(n)
            lines.append(f"      {g.name}: {{ {', '.join(settings)} }}   # {': '.join(what)}")
        for k, u in enumerate(lost.get(body, []), 1):
            ch = u.choice
            where = f"{1e6 * ch.area_m2:.4g} mm2 near {_vec(np.round(ch.point_m, 5))} m"
            if u.component is not None:
                continue  # two_resistor's top or bottom: TODO there
            if u.outer is not None:
                setting = f"outer wall {u.outer}"
                todo_line = "{ h_W_per_m2K: TODO, T_ambient_degC: TODO }"
            elif u.source is not None:
                setting = f"source {u.source}, {_num(u.power_W)} W of it"
                todo_line = "{ power_W: TODO }"
            elif not c.radiation:
                continue
            else:
                setting = (ch.surface if ch.surface is not None
                           else f"emissivity {_num(ch.emissivity)}")  # fmt: skip
                todo_line = "{ emissivity: TODO }"
            todo += 1
            lines.append(
                f"      unmatched_{k}: {todo_line}   # a face picked in the CAD ({setting}, "
                f"{where}): {u.why}; pick it again"
            )
        if not lines:
            return []
        return ["    faces:   # chosen per face: named solids in the STL", *lines]

    out += [
        "",
        "geometry:",
        "  mode: stl",
        "  domain:  # chosen"
        if c.domain is not None
        else "  domain:  # one model length around the bodies, two above: check",
        f"    min_m: {_vec(dlo)}",
        f"    max_m: {_vec(dhi)}",
        "",
        "regions:",
        "  air:",
        "    type: fluid",
        "    material: air",
        f"    point_inside_m: {_vec(seed)}   # {'above' if above else 'below'} the bodies",
    ]
    for b in facts.bodies:
        bc = c.bodies.get(b.name)
        level = facts.level(b, background)
        if bc is not None and bc.level is not None:
            level = bc.level
        if b.name in chosen:
            mat = chosen[b.name]
        else:
            m = b.material
            mat = mat_key.get((m["name"], m.get("database", ""))) if m else None
        if b.name in components:
            mat = JUNCTION
        if b.name in pipes:
            mat = f"heat_pipe_{pipes[b.name][0].lower()}"
        if mat is None:
            todo += 1
        cells = background / 2**level
        note = f"walls about {1e3 * b.thickness_m:.2g} mm thick"
        if b.gap_m is not None:
            note += f", gaps between its own faces about {1e3 * b.gap_m:.2g} mm"
        note += f": {1e3 * cells:.3g} mm cells"
        if b.thickness_m / cells < CELLS_ACROSS - 1e-9:
            note += f", fewer than {CELLS_ACROSS} across"
        if bc is not None and bc.level is not None:
            note += " (level chosen)"
        power = bc.power_W if bc is not None else None
        comp_lines: list[str] = []
        if b.name in components:
            cname, comp = components[b.name]
            if power and comp.power_W:
                warnings.append(
                    f"choices: bodies.{b.name}.power_W: the body is the component {cname}; "
                    f"its power_W ({_num(comp.power_W)} W) counts"
                )
            power = comp.power_W or power
            bg = face_groups.get(b.name)
            side_group = {g.side: g.name for g in (bg.groups if bg else []) if g.component}
            ends = []
            for side in ("top", "bottom"):
                if side in side_group:
                    ends.append(f"{side}: {side_group[side]}")
                else:
                    todo += 1
                    ends.append(f"{side}: TODO")
            note = f"   # component {cname}" + (f": {comp.note}" if comp.note else "")
            if any(e.endswith("TODO") for e in ends):
                note += "; a face picked in the CAD wasn't found: pick it again"
            comp_lines = [
                f"    two_resistor: {{ theta_jc_K_per_W: {_num(comp.theta_jc_K_per_W)}, "
                f"theta_jb_K_per_W: {_num(comp.theta_jb_K_per_W)}, {', '.join(ends)} }}{note}"
            ]
        out += [
            f"  {region[b.name]}:" + (f"   # {bc.note}" if bc is not None and bc.note else ""),
            "    type: solid",
            f"    material: {mat or 'TODO'}" + ("" if mat else "   # no material in the CAD"),
            f"    stl: {_str(stl_paths[b.name])}",
            f"    mesh: {{ level: [{level}, {level}] }}   # {note}",
            f"    heat_sources: [{{ power_W: {_num(power)} }}]"
            if power
            else "    # heat_sources: [{ power_W: TODO }]",
            *emissivity(bc),
            *faces(b.name),
            *comp_lines,
        ]
    here_faces = {u.body for u in unmatched_faces or []} - here
    for body in sorted(here_faces):
        warnings.append(f"choices: faces of {body}: no such body imported; ignored")
    for i, s in enumerate(kept):
        rname = "inner_air" if i == 0 else f"inner_air_{i + 1}"
        cm3 = f"about {1e6 * s.volume_m3:.3g} cm3 enclosed by the bodies"
        point = f"    point_inside_m: {_vec(np.round(s.point, 5))}"
        if c.internal_air == "fluid":
            out += [f"  {rname}:", "    type: fluid", "    material: air", point,
                    f"    sealed: true   # {cm3}"]  # fmt: skip
        elif c.internal_air == "solid":
            out += [f"  {rname}:   # {cm3}: conducting only (choices: internal_air solid)",
                    "    type: solid", f"    material: {STILL_AIR}", point]  # fmt: skip
            if c.radiation:  # required on every solid; it faces no radiating air
                out.append("    emissivity: 1   # sealed inside the bodies: unused")
        else:
            out.append(f"  # {rname}: {cm3}, around {_vec(np.round(s.point, 5))}: left out "
                       "(choices: internal_air void): a void, adiabatic walls")  # fmt: skip
    for s in small:
        out.append(
            f"  # also enclosed: about {1e6 * s.volume_m3:.3g} cm3 around "
            f"{_vec(np.round(s.point, 5))} (left out: meshed as a void, adiabatic walls)"
        )

    # contacts: the chosen resistances, then the rest (perfect contact)
    found = {frozenset((x.a, x.b)): x for x in facts.contacts}
    resist: list[tuple[Contact, float, str]] = []
    for i, cc in enumerate(c.contacts):
        a, b = cc.between
        gone = [n for n in (a, b) if n not in here]
        if gone:
            warnings.append(f"choices: contacts[{i}] ({a}, {b}): no body {', '.join(gone)}; "
                            "ignored")  # fmt: skip
            continue
        hit = found.get(frozenset((a, b)))
        if hit is None:
            raise RecipeError(f"choices: contacts[{i}]: {a} and {b} don't touch (no flat "
                              "contact found between them)")  # fmt: skip
        if any(x is hit for x, _, _ in resist):
            raise RecipeError(f"choices: contacts[{i}]: {a} and {b} given twice")
        if cc.R_K_per_W is not None:
            r2 = cc.R_K_per_W * hit.area_m2
            why = f"{_num(cc.R_K_per_W)} K/W x {1e6 * hit.area_m2:.4g} mm2"
        else:
            r2 = cc.R_m2K_per_W
            why = f"{1e6 * hit.area_m2:.4g} mm2"
        resist.append((hit, r2, why + (f"; {cc.note}" if cc.note else "")))
    # heat pipes: the Effective Thermal Resistance over all their heat-in contacts
    for b_name, (hname, hp) in pipes.items():
        hits = []
        for other in hp.heat_in:
            if other not in here:
                warnings.append(f"choices: heat_pipes.{hname}.heat_in: no body {other}; ignored")
                continue
            hit = found.get(frozenset((b_name, other)))
            if hit is None:
                raise RecipeError(f"choices: heat_pipes.{hname}: {hp.body} and {other} don't "
                                  "touch (no flat contact found between them)")  # fmt: skip
            if any(x is hit for x, _, _ in resist):
                raise RecipeError(f"choices: heat_pipes.{hname}: {hp.body}-{other} already "
                                  "has a contact resistance")  # fmt: skip
            hits.append(hit)
        area = sum(h.area_m2 for h in hits)
        if not hits or hp.R_K_per_W == 0:
            continue
        r2 = hp.R_K_per_W * area
        why = (f"heat pipe {hname}: Effective Thermal Resistance {_num(hp.R_K_per_W)} K/W x "
               f"{1e6 * area:.4g} mm2 of heat-in contact")  # fmt: skip
        for h in hits:
            resist.append((h, r2, why))
    rest = [x for x in facts.contacts if not any(x is y for y, _, _ in resist)]
    if resist:
        out += ["", "interfaces:   # resistances chosen (K/W x the contact area found)"]
        for x, r2, why in resist:
            out += [f"  - between: [{region[x.a]}, {region[x.b]}]   # {why}",
                    f"    contact: {{ R_m2K_per_W: {_num(r2)} }}"]  # fmt: skip
        if rest:
            pairs = [f"{region[x.a]}-{region[x.b]} ({1e6 * x.area_m2:.4g} mm2)" for x in rest]
            out.append("# perfect contact: " + ", ".join(pairs))
    else:
        out += ["", "# Bodies that touch are in perfect contact; flat contacts found, with areas:"]
        if rest:
            out.append("interfaces: []   # for a resistance, replace [] with entries like these:")
            for x in rest:
                out += [
                    f"# - between: [{region[x.a]}, {region[x.b]}]   # {1e6 * x.area_m2:.4g} "
                    f"mm2: R'' = R(K/W) x {x.area_m2:.4g} m2",
                    "#   contact: { R_m2K_per_W: TODO }",
                ]
        else:
            out.append("interfaces: []   # none found")

    g_text = "[" + ", ".join(_num(x) for x in g) + "]"
    every = ("x-", "x+", "y-", "y+", "z-", "z+")

    def plate(f: str) -> float | None:  # a perforated plate's loss coefficient (0.25.0)
        b = c.boundaries.get(f)
        return None if b is None else b.perforated_loss_coefficient

    opened = [f for f in every if c.domain_condition(f) == "open"]
    faces = [f for f in opened if plate(f) is None]
    walls = [f for f in every if c.domain_condition(f) == "wall"]
    out += ["", "boundaries:"]
    if faces:
        out += [
            "  open_faces:",
            f"    where: {{ domain: [{', '.join(faces)}] }}",
            "    condition: { type: open }",
        ]
    for f in [f for f in opened if plate(f) is not None]:
        b = c.boundaries[f]  # type: ignore[index]
        out += [
            f"  {wall_name(f, 'open')}:   # chosen: open, behind a perforated plate"
            + (f" ({b.note})" if b.note else ""),
            f"    where: {{ domain: {f} }}",
            "    condition: { type: open, perforated_plate: "
            f"{{ loss_coefficient: {_num(plate(f))} }} }}",
        ]
    for f in walls:  # chosen per face: a still wall where the domain is
        b = c.boundaries[f]  # type: ignore[index]
        wall = "type: wall"
        if b.h_W_per_m2K is not None:  # Flow Simulation's outer wall (cht-steady 0.22.0)
            wall = (f"type: convective, h_W_per_m2K: {_num(b.h_W_per_m2K)}, "
                    f"T_ambient_degC: {_num(b.T_degC)}")  # fmt: skip
        elif b.T_degC is not None:
            wall += f", T_degC: {_num(b.T_degC)}"
        if c.radiation:  # (not with h: the choices refuse it)
            e = b.emissivity if b.emissivity is not None else c.default_emissivity
            wall += f", emissivity: {_num(e) if e is not None else 'TODO'}"
            todo += e is None
        what = "adiabatic" if b.T_degC is None else f"at {_num(b.T_degC)} degC"
        if b.h_W_per_m2K is not None:
            what = f"cooled by h {_num(b.h_W_per_m2K)} W/(m2 K) to {_num(b.T_degC)} degC"
        out += [
            f"  {wall_name(f)}:   # chosen: a still wall, {what}"
            + (f" ({b.note})" if b.note else ""),
            f"    where: {{ domain: {f} }}",
            f"    condition: {{ {wall} }}",
        ]
    for f in [f for f in every if c.domain_condition(f) == "inlet"]:  # cht-steady 0.23.0
        b = c.boundaries[f]  # type: ignore[index]
        T = b.T_degC if b.T_degC is not None else c.ambient_degC
        if b.velocity_m_per_s is not None:
            cond = f"type: velocity_inlet, speed_m_per_s: {_num(b.velocity_m_per_s)}"
            what = f"{_num(b.velocity_m_per_s)} m/s"
        else:
            cond = f"type: mass_flow_inlet, mass_flow_kg_per_s: {_num(b.mass_flow_kg_per_s)}"
            what = f"{_num(b.mass_flow_kg_per_s)} kg/s"
        out += [
            f"  {wall_name(f, 'inlet')}:   # chosen: air blown in, {what} at {_num(T)} degC"
            + (f" ({b.note})" if b.note else ""),
            f"    where: {{ domain: {f} }}",
            f"    condition: {{ {cond}, T_degC: {_num(T)} }}",
        ]
    for f in [f for f in every if c.domain_condition(f) == "fan"]:  # cht-steady 0.24.0
        b = c.boundaries[f]  # type: ignore[index]
        curve = ", ".join(f"[{_num(q)}, {_num(dp)}]" for q, dp in b.curve_m3_per_s_Pa or [])
        out += [
            f"  {wall_name(f, 'fan')}:   # chosen: an external inlet fan drawing ambient air in"
            + (f" ({b.note})" if b.note else ""),
            f"    where: {{ domain: {f} }}",
            f"    condition: {{ type: fan_inlet, curve_m3_per_s_Pa: [{curve}]"
            + (
                f", perforated_plate: {{ loss_coefficient: {_num(plate(f))} }}"
                if plate(f) is not None
                else ""
            )
            + " }",
        ]
    if mount is None and not walls:
        out += [
            "  # a mounting face: take it out of open_faces and add, e.g.",
            "  # mounting: { where: { domain: z- }, condition: { type: wall } }",
        ]
    elif mount is not None:
        e = mount.emissivity if mount.emissivity is not None else c.default_emissivity
        wall = "type: wall"
        if c.radiation:
            wall += f", emissivity: {_num(e) if e is not None else 'TODO'}"
            todo += e is None
        out += [
            "  mounting:   # the bodies stand on it: still, adiabatic",
            f"    where: {{ domain: {mount.face} }}",
            f"    condition: {{ {wall} }}",
        ]
    radiation = (
        "  radiation: { model: fvDOM }"
        if c.radiation
        else '  radiation: { model: "off" }   # fvDOM needs an emissivity on every solid'
    )
    out += plot_planes(facts, c, region)
    out += [
        "",
        "physics:",
        f"  gravity_m_per_s2: {g_text}   # check which way is down",
        f"  ambient: {{ T_degC: {_num(c.ambient_degC)}, p_Pa: 101325 }}",
        "  flow: laminar",
        radiation,
        "",
        "mesh:",
        f"  background_cell_size_m: {_num(background)}   "
        + ("# chosen" if c.background_cell_size_m else "# model size / 15"),
        f"  max_cells: {c.max_cells}   # snappyHexMesh stops refining here (its default: 2 M)",
        "",
        "run:",
        f"  iterations: {c.iterations}",
        "  write_interval: 250",
        "  convergence:",
        "    residual: 1.0e-6",
        "    energy_balance_rel: 0.005",
        "    stop_when_settled: { T_K: 0.02, Q_W: 0.02 }",
        f"  parallel: {{ processes: {c.processes} }}"
        if c.processes
        else "  # parallel: { processes: 8 }",
        "",
    ]
    return Draft("\n".join(out), facts.contacts, facts.overlaps, facts.spaces, todo, warnings)
