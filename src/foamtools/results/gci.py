"""Grid-convergence estimate from three meshes: observed order, extrapolated value, GCI.

The procedure is Celik, Ghia, Roache, Freitas, Coleman and Raad (2008), "Procedure for
Estimation and Reporting of Uncertainty Due to Discretization in CFD Applications",
J. Fluids Eng. 130(7), 078001, doi:10.1115/1.2960953. Equation numbers below are the
paper's (checked against the ASME-hosted copy, JFENumAccuracy.pdf, 7 Dec 2026):

    (1), (2)  h = [ (1/N) sum dV_i ]^(1/3)   (3D);  [ (1/N) sum dA_i ]^(1/2)   (2D)
              meshes ordered h1 < h2 < h3;  r21 = h2/h1,  r32 = h3/h2
    (3a)      p = | ln|e32/e21| + q(p) | / ln(r21)
    (3b)      q(p) = ln( (r21^p - s) / (r32^p - s) )        (0 when r21 = r32)
    (3c)      s = 1 * sign(e32/e21),   e32 = phi3 - phi2,  e21 = phi2 - phi1
    (4)       phi_ext21 = (r21^p phi1 - phi2) / (r21^p - 1)
    (5)       e_a21 = | (phi1 - phi2) / phi1 |
    (6)       e_ext21 = | (phi_ext21 - phi1) / phi_ext21 |
    (7)       GCI_fine21 = 1.25 e_a21 / (r21^p - 1)

(3) is solved by fixed-point iteration from the first term, as the paper says. The
paper also says r should exceed 1.3, that e32/e21 < 0 signals oscillatory convergence,
and that the procedure fails when e21 or e32 is very close to zero; its Appendix A
asks for iteration error at least ten times smaller than the discretisation error.
These become flags on the result, never a silently quoted number.

Here a mesh's "volume" is whatever measure its h is built from: the meshed volume in
3D, the area (volume / thickness) in 2D, the length in 1D; ``dims`` says which.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

#: Celik et al.: "It is desirable that the grid refinement factor ... be greater than 1.3"
MIN_RATIO = 1.3
#: safety factor in GCI_fine (Celik et al. Eq. 7)
SAFETY_FACTOR = 1.25
#: differences this small, relative to the value, are round-off: no order can be found
ROUND_OFF = 1e-10
#: Appendix A: iteration error should be at least ten times below the discretisation error
NOISE_MARGIN = 10.0


def cell_size(n_cells: int, measure: float, dims: int) -> float:
    """Representative cell size h = (measure / N) ** (1 / dims) (Eq. 1 and 2)."""
    if n_cells <= 0 or measure <= 0 or dims not in (1, 2, 3):
        raise ValueError(f"cell_size: need N > 0, measure > 0, dims 1-3 (got {n_cells}, "
                         f"{measure}, {dims})")  # fmt: skip
    return (measure / n_cells) ** (1.0 / dims)


@dataclass(frozen=True)
class GridConvergence:
    """One quantity on three meshes, fine (1) to coarse (3)."""

    h: tuple[float, float, float]
    phi: tuple[float, float, float]
    r21: float
    r32: float
    s: float  # +1 monotonic, -1 oscillatory
    p: float  # observed order; nan when it can't be found
    phi_ext: float  # extrapolated to h = 0 (nan without p)
    e_a: float  # approximate relative error, fine vs medium
    e_ext: float  # extrapolated relative error of the fine value
    gci_fine: float  # fine-grid convergence index, a fraction of |phi1|
    flags: tuple[str, ...]

    @property
    def e21(self) -> float:
        return self.phi[1] - self.phi[0]

    @property
    def e32(self) -> float:
        return self.phi[2] - self.phi[1]

    @property
    def band(self) -> tuple[float, float]:
        """phi1 -/+ GCI_fine * |phi1|: where the fine value says the answer lies."""
        half = self.gci_fine * abs(self.phi[0])
        return self.phi[0] - half, self.phi[0] + half

    def contains(self, reference: float) -> bool:
        lo, hi = self.band
        return lo <= reference <= hi


def observed_order(
    r21: float, r32: float, e21: float, e32: float, *, max_iter: int = 1000, tol: float = 1e-14
) -> tuple[float, float, bool]:
    """(p, s, converged) from Eq. 3a-3c by fixed-point iteration from the first term
    (q = 0). Raises ZeroDivisionError for e21 = 0 (no order exists)."""
    s = math.copysign(1.0, e32 / e21)
    ln_ratio = math.log(abs(e32 / e21))
    ln_r21 = math.log(r21)

    def g(p: float) -> float:
        q = 0.0
        if r21 != r32:
            num, den = r21**p - s, r32**p - s
            if num <= 0 or den <= 0:  # only for s = +1 and p <= 0: no order
                return math.nan
            q = math.log(num / den)
        return abs(ln_ratio + q) / ln_r21

    p = abs(ln_ratio) / ln_r21
    if p < 1e-6 and r21 != r32:
        # The first term is 0 when e32 = e21, which is a real answer only for equal
        # ratios; q(0) is undefined (0/0), so start the iteration from 1 instead.
        p = 1.0
    for _ in range(max_iter):
        nxt = g(p)
        if not math.isfinite(nxt):
            return math.nan, s, False
        if abs(nxt - p) <= tol * max(1.0, abs(nxt)):
            return nxt, s, True
        p = nxt
    return p, s, False


def grid_convergence(
    meshes: list[tuple[float, float]],
    *,
    formal_order: float = 2.0,
    noise: float = 0.0,
) -> GridConvergence:
    """The estimate for one quantity. ``meshes`` is three (h, phi) pairs in any order.
    ``noise`` is the largest iteration error of phi on any mesh (e.g. its drift over
    the last write interval), in phi's units; 0 if unknown."""
    if len(meshes) != 3:
        raise ValueError(f"need exactly three meshes, got {len(meshes)}")
    (h1, f1), (h2, f2), (h3, f3) = sorted(meshes)  # fine first
    if not h1 < h2 < h3:
        raise ValueError(f"the three meshes need different cell sizes (h = {h1}, {h2}, {h3})")
    r21, r32 = h2 / h1, h3 / h2
    e21, e32 = f2 - f1, f3 - f2
    flags: list[str] = []
    if min(r21, r32) < MIN_RATIO:
        flags.append(f"refinement ratio below {MIN_RATIO} (r21 {r21:.3f}, r32 {r32:.3f})")
    scale = max(abs(f1), abs(f2), abs(f3), 1e-300)
    small = [n for n, e in (("e21", e21), ("e32", e32)) if abs(e) <= ROUND_OFF * scale]
    nan = math.nan
    e_a = abs((f1 - f2) / f1) if f1 != 0 else nan
    if small:
        flags.append(f"{' and '.join(small)} at round-off level: no observed order")
        s = 1.0 if e21 * e32 >= 0 else -1.0
        return GridConvergence((h1, h2, h3), (f1, f2, f3), r21, r32, s, nan, nan, e_a, nan,
                               nan, tuple(flags))  # fmt: skip
    if noise > 0 and NOISE_MARGIN * noise > min(abs(e21), abs(e32)):
        flags.append(
            f"iteration noise {noise:.3g} is not ten times below the mesh differences "
            f"(|e21| {abs(e21):.3g}, |e32| {abs(e32):.3g})"
        )
    p, s, converged = observed_order(r21, r32, e21, e32)
    if s < 0:
        flags.append("oscillatory convergence (e32/e21 < 0)")
    if not math.isfinite(p) or p <= 0:
        flags.append("no observed order (Eq. 3 has no positive solution)")
        return GridConvergence((h1, h2, h3), (f1, f2, f3), r21, r32, s, nan, nan, e_a, nan,
                               nan, tuple(flags))  # fmt: skip
    if not converged:
        flags.append("fixed-point iteration for p did not converge")
    if not 0.5 <= p <= formal_order + 1:
        flags.append(f"observed order {p:.2f} outside 0.5..{formal_order + 1:g}")
    rp = r21**p
    phi_ext = (rp * f1 - f2) / (rp - 1)
    e_ext = abs((phi_ext - f1) / phi_ext) if phi_ext != 0 else nan
    gci = SAFETY_FACTOR * e_a / (rp - 1)
    return GridConvergence((h1, h2, h3), (f1, f2, f3), r21, r32, s, p, phi_ext, e_a, e_ext,
                           gci, tuple(flags))  # fmt: skip
