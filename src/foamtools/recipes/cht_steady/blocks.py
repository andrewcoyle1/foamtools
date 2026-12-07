"""blockMesh geometry for blocks mode: one hex block per region, zone = region name.

Vertex order within a block follows the blockMesh convention:
    0 (x0 y0 z0)  1 (x1 y0 z0)  2 (x1 y1 z0)  3 (x0 y1 z0)
    4 (x0 y0 z1)  5 (x1 y0 z1)  6 (x1 y1 z1)  7 (x0 y1 z1)
Face vertex lists are ordered so the normal (right-hand rule) points out of the block.
Regions that share a face share its vertices, so blockMesh merges them into internal
faces, which splitMeshRegions later turns into <a>_to_<b> interface patches.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from foamtools.config.schema import CaseConfig

FACE_VERTICES: dict[str, tuple[int, int, int, int]] = {
    "x-": (0, 4, 7, 3),
    "x+": (1, 2, 6, 5),
    "y-": (0, 1, 5, 4),
    "y+": (3, 7, 6, 2),
    "z-": (0, 3, 2, 1),
    "z+": (4, 5, 6, 7),
}

_DIGITS = 12  # round coordinates so equal corners from different boxes dedupe


@dataclass
class BlockMesh:
    vertices: list[tuple[float, float, float]] = field(default_factory=list)
    hexes: dict[str, list[int]] = field(default_factory=dict)  # region -> 8 vertex ids

    def vertex(self, p: tuple[float, float, float]) -> int:
        key = tuple(round(c, _DIGITS) for c in p)
        try:
            return self.vertices.index(key)  # type: ignore[arg-type]
        except ValueError:
            self.vertices.append(key)  # type: ignore[arg-type]
            return len(self.vertices) - 1

    def face(self, region: str, face: str) -> list[int]:
        hexv = self.hexes[region]
        return [hexv[i] for i in FACE_VERTICES[face]]


def build_block_mesh(cfg: CaseConfig) -> BlockMesh:
    mesh = BlockMesh()
    for name, region in cfg.regions.items():
        (x0, y0, z0), (x1, y1, z1) = region.box_m  # type: ignore[misc]
        corners = [
            (x0, y0, z0),
            (x1, y0, z0),
            (x1, y1, z0),
            (x0, y1, z0),
            (x0, y0, z1),
            (x1, y0, z1),
            (x1, y1, z1),
            (x0, y1, z1),
        ]
        mesh.hexes[name] = [mesh.vertex(c) for c in corners]
    return mesh


def block_mesh_dict(cfg: CaseConfig) -> dict:
    """Contents of system/blockMeshDict."""
    mesh = build_block_mesh(cfg)
    cells = cfg.refined_cells()  # the given counts at refinement_offset 0
    blocks: list = []
    for name in cfg.regions:
        blocks += ["hex", mesh.hexes[name], name, list(cells[name]), "simpleGrading", [1, 1, 1]]
    boundary: list = []
    for bname, b in cfg.boundaries.items():
        faces = [mesh.face(b.where.region, f) for f in b.where.face]  # type: ignore[union-attr]
        ptype = "empty" if b.condition.type == "empty" else "wall"
        boundary.append((bname, {"type": ptype, "faces": faces}))
    return {
        "convertToMeters": 1,
        "vertices": [list(v) for v in mesh.vertices],
        "blocks": blocks,
        "edges": [],
        "boundary": boundary,
        "mergePatchPairs": [],
    }
