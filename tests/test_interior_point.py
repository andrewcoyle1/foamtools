"""A point inside an STL body for snappyHexMesh's locationsInMesh, thin bodies included
(a 1 mm sheet-metal tray is too thin for the sampling grid)."""

from __future__ import annotations

from foamtools.geometry.stl import inside, interior_point


def box(lo, hi):
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
         (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]  # fmt: skip
    quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (3, 7, 6, 2), (0, 4, 7, 3), (1, 2, 6, 5)]
    return [t for i, j, k, m in quads for t in ((v[i], v[j], v[k]), (v[i], v[k], v[m]))]


def open_tray(t=0.001, w=0.1, h=0.03):
    """A tray of sheet t: floor plus four walls, as one closed surface would be too
    much work here, so the walls and floor are separate closed boxes merged."""
    return (
        box((0, 0, 0), (w, w, t))
        + box((0, 0, t), (t, w, h))
        + box((w - t, 0, t), (w, w, h))
        + box((t, 0, t), (w - t, t, h))
        + box((t, w - t, t), (w - t, w, h))
    )


def test_thick_body_unchanged():
    tris = box((0, 0, 0), (0.02, 0.02, 0.02))
    p = interior_point(tris, ((-1, -1, -1), (1, 1, 1)), 0.001)
    # the centre, nudged off cell faces as before
    assert p == (0.01 + 0.000123, 0.01 + 0.000137, 0.01)


def test_thin_sheet_found():
    tris = box((0, 0, 0), (0.1, 0.1, 0.001))
    p = interior_point(tris, ((-1, -1, -1), (1, 1, 1)), 0.012)
    assert p is not None and inside(tris, p)
    assert 0 < p[2] < 0.001


def test_thin_tray_found_and_inside_the_domain():
    tris = open_tray()
    domain = ((-0.05, -0.05, 0.0), (0.15, 0.15, 0.1))  # floor on the domain's z- face
    p = interior_point(tris, domain, 0.012)
    assert p is not None and inside(tris, p)
    assert all(domain[0][i] <= p[i] <= domain[1][i] for i in range(3))


def test_thick_part_preferred_over_a_fin():
    """A block with a long thin fin: the grid's first hit is in the fin (which a coarse
    castellation loses); the point chosen is in the block."""
    from foamtools.geometry.stl import thickness

    block = box((0, 0, 0), (0.02, 0.02, 0.02))
    fin = box((0.02, 0.0095, 0), (0.1, 0.0105, 0.02))  # 1 mm thick, 80 mm long
    tris = block + fin
    p = interior_point(tris, ((-1, -1, -1), (1, 1, 1)), 0.001)
    assert p is not None and inside(tris, p)
    assert p[0] < 0.02 and thickness(tris, p) > 0.01
