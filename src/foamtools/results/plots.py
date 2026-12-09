"""Cut plots (cht-steady 0.19.0): the planes a case sampled at the end of its run, read
from ``postProcessing/plots_<region>/<time>/<plane>.vtk`` (legacy ASCII VTK polydata,
one value per polygon), and drawn as PNGs.

Each region is its own mesh, so a plane comes as one piece per region it cuts (a region
it misses writes no file). Values are the cut cells' own (no interpolation).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from foamtools.recipes.base import RecipeError


@dataclass
class Piece:
    region: str
    points: np.ndarray  # (n, 3), m
    polygons: list[np.ndarray]  # indices into points
    values: dict[str, np.ndarray] = field(default_factory=dict)  # per polygon

    def centroids(self) -> np.ndarray:
        """Each polygon's area centroid (m)."""
        out = np.empty((len(self.polygons), 3))
        for i, poly in enumerate(self.polygons):
            p = self.points[poly]
            fan = [(p[0], p[j], p[j + 1]) for j in range(1, len(p) - 1)]
            areas = np.array([np.linalg.norm(np.cross(b - a, c - a)) / 2 for a, b, c in fan])
            centres = np.array([(a + b + c) / 3 for a, b, c in fan])
            out[i] = (areas[:, None] * centres).sum(0) / max(areas.sum(), 1e-300)
        return out


@dataclass
class Plane:
    name: str
    time: str
    pieces: list[Piece]

    def values(self, name: str = "T") -> np.ndarray:
        return np.concatenate([p.values[name] for p in self.pieces if name in p.values])


def read_vtk(path: Path) -> tuple[np.ndarray, list[np.ndarray], dict[str, np.ndarray]]:
    """(points, polygons, cell fields) of a legacy ASCII VTK polydata file, as OpenFOAM's
    vtkSurfaceWriter writes it (``legacy true; format ascii``)."""
    words = path.read_text(encoding="utf-8", errors="replace").split()
    points = np.zeros((0, 3))
    polygons: list[np.ndarray] = []
    fields: dict[str, np.ndarray] = {}
    i, n_cells, in_cells = 0, 0, False
    while i < len(words):
        w = words[i]
        if w == "POINTS":
            n = int(words[i + 1])
            points = np.array(words[i + 3 : i + 3 + 3 * n], dtype=float).reshape(n, 3)
            i += 3 + 3 * n
        elif w == "POLYGONS":
            n, size = int(words[i + 1]), int(words[i + 2])
            flat = np.array(words[i + 3 : i + 3 + size], dtype=int)
            j = 0
            for _ in range(n):
                k = flat[j]
                polygons.append(flat[j + 1 : j + 1 + k])
                j += 1 + k
            i += 3 + size
        elif w in ("CELL_DATA", "POINT_DATA"):
            in_cells, n_cells = w == "CELL_DATA", int(words[i + 1])
            i += 2
        elif w == "FIELD":
            count = int(words[i + 2])
            i += 3
            for _ in range(count):
                name, comps, tuples = words[i], int(words[i + 1]), int(words[i + 2])
                data = np.array(words[i + 4 : i + 4 + comps * tuples], dtype=float)
                if in_cells and tuples == n_cells:
                    fields[name] = data.reshape(tuples, comps) if comps > 1 else data
                i += 4 + comps * tuples
        else:
            i += 1
    if fields and any(len(v) != len(polygons) for v in fields.values()):
        raise RecipeError(f"{path}: {len(polygons)} polygons but a field of another length")
    return points, polygons, fields


def read_planes(case: Path) -> list[Plane]:
    """Every plane the case sampled, at its last time, with a piece per region."""
    found: dict[str, Plane] = {}
    root = case / "postProcessing"
    for folder in sorted(root.glob("plots_*"), key=lambda p: p.name):
        region = folder.name[len("plots_") :]
        times = [t for t in folder.iterdir() if t.is_dir() and _is_time(t.name)]
        if not times:
            continue
        last = max(times, key=lambda t: float(t.name))
        for f in sorted(last.glob("*.vtk"), key=lambda p: p.name):
            points, polygons, fields = read_vtk(f)
            if not polygons:
                continue
            plane = found.setdefault(f.stem, Plane(f.stem, last.name, []))
            plane.pieces.append(Piece(region, points, polygons, fields))
    return [found[k] for k in sorted(found)]


def _is_time(name: str) -> bool:
    try:
        float(name)
    except ValueError:
        return False
    return True


# The validated sequential ramp (one hue, light -> dark): light is the coolest, dark the
# hottest. One hue, not a rainbow: equal steps in T read as equal steps in colour.
RAMP = ["#cce3fd", "#b6d5f8", "#9dc8f7", "#84b9f3", "#6aabf1", "#519ced", "#338ced",
        "#257de0", "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e"]  # fmt: skip
AXES = {"x": (1, 2), "y": (0, 2), "z": (0, 1)}  # the two in-plane axes per normal


def draw_planes(
    planes: list[Plane],
    normals: dict[str, tuple[str, float]],
    out: Path,
    title: str,
) -> list[Path]:
    """One PNG per plane in ``out`` (``<plane>.png``): the cut cells coloured by T, in
    °C, on one colour scale across all the planes, with the hottest face marked.
    ``normals``: plane name -> (normal axis, position in m), from the config."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection, PolyCollection
    from matplotlib.colors import LinearSegmentedColormap, Normalize

    cmap = LinearSegmentedColormap.from_list("foamtools_t", RAMP)
    temps = [p.values("T") for p in planes if any("T" in c.values for c in p.pieces)]
    if not temps:
        raise RecipeError("no cut plots with T in this case (plots: planes in the config)")
    lo, hi = float(min(t.min() for t in temps)), float(max(t.max() for t in temps))
    norm = Normalize(lo - 273.15, max(hi, lo + 1e-6) - 273.15)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for plane in planes:
        normal, at = normals.get(plane.name, ("?", float("nan")))
        a, b = AXES.get(normal, (0, 1))
        fig, ax = plt.subplots(figsize=(8, 6), dpi=120)
        hottest = (-1e300, None)
        for piece in plane.pieces:
            if "T" not in piece.values:
                continue
            verts = [1e3 * piece.points[p][:, [a, b]] for p in piece.polygons]
            t_c = piece.values["T"] - 273.15
            # an edge in the face's own colour closes the hairline gaps between faces
            coll = PolyCollection(verts, array=t_c, cmap=cmap, norm=norm, linewidths=0.3)
            coll.set_edgecolor("face")
            ax.add_collection(coll)
            # the region's outline: edges of one polygon only (keyed by rounded
            # coordinates: points merged from processors may repeat)
            edges: dict[tuple, int] = {}
            for v in verts:
                keys = [tuple(np.round(q, 6)) for q in v]
                for j in range(len(keys)):
                    e = tuple(sorted((keys[j], keys[(j + 1) % len(keys)])))
                    edges[e] = edges.get(e, 0) + 1
            outline = [np.array(e) for e, n in edges.items() if n == 1]
            ax.add_collection(LineCollection(outline, colors="#303030", linewidths=0.7, zorder=3))
            k = int(np.argmax(t_c))
            if t_c[k] > hottest[0]:
                hottest = (float(t_c[k]), verts[k].mean(0))
        ax.autoscale_view()
        ax.set_aspect("equal")
        ax.set_xlabel(f"{'xyz'[a]} (mm)")
        ax.set_ylabel(f"{'xyz'[b]} (mm)")
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        where = f"{normal} = {1e3 * at:.4g} mm" if normal != "?" else plane.name
        ax.set_title(f"{title}: temperature on {plane.name} ({where})", fontsize=10, loc="left")
        if hottest[1] is not None:
            x, y = hottest[1]
            ax.plot([x], [y], marker="o", markersize=8, markerfacecolor="none",
                    markeredgecolor="#202020", markeredgewidth=1.5)  # fmt: skip
            ax.annotate(f"max {hottest[0]:.2f} °C", (x, y), xytext=(8, 8),
                        textcoords="offset points", fontsize=9, color="#202020",
                        bbox={"boxstyle": "round,pad=0.2", "fc": "white", "ec": "none",
                              "alpha": 0.85})  # fmt: skip
        bar = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap), ax=ax, shrink=0.85)
        bar.set_label("T (°C), the same scale on every plane")
        bar.outline.set_visible(False)
        fig.tight_layout()
        path = out / f"{plane.name}.png"
        fig.savefig(path)
        plt.close(fig)
        written.append(path)
    return written
