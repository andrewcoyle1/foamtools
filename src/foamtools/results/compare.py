"""Compare measured quantities against reference values with tolerances.

A verification problem's ``measure.yaml`` says how each reference quantity is
measured from the case's outputs, as an arithmetic expression over output names:

    T_adiabatic_face: T_hot_end
    contact_jump: T_heater_to_spreader - T_spreader_to_heater
    Q_cold_face: -Q_cold_end

Expressions allow output names, numbers, + - * / and parentheses, nothing else.
"""

from __future__ import annotations

import ast
import operator
from dataclasses import dataclass
from typing import Any

from foamtools.config.schema import CaseConfig, SolidMaterial
from foamtools.recipes.base import RecipeError

_BINOPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.Div: operator.truediv}  # fmt: skip
_UNOPS = {ast.USub: operator.neg, ast.UAdd: operator.pos}


def evaluate(expression: str, values: dict[str, float]) -> float:
    """Evaluate a measure expression safely over named output values."""

    def walk(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, (int, float))
            and not isinstance(node.value, bool)
        ):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id not in values:
                raise RecipeError(f"measure: unknown output {node.id!r} in {expression!r}")
            return values[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
            return _BINOPS[type(node.op)](walk(node.left), walk(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNOPS:
            return _UNOPS[type(node.op)](walk(node.operand))
        raise RecipeError(f"measure: unsupported expression {expression!r}")

    try:
        tree = ast.parse(str(expression), mode="eval")
    except SyntaxError:
        raise RecipeError(f"measure: can't parse {expression!r}") from None
    try:
        return walk(tree)
    except ZeroDivisionError:
        return float("nan")  # e.g. a ratio of heat flows that are both still 0: fails


# A quantity has settled when it moved by at most this fraction of its tolerance over
# the last write interval.
SETTLED_FRACTION = 0.1


@dataclass(frozen=True)
class Check:
    name: str
    unit: str
    expected: float
    measured: float
    tolerance: float
    earlier: float | None = None  # value one write interval before the end, if known

    @property
    def error(self) -> float:
        return self.measured - self.expected

    @property
    def passed(self) -> bool:
        return abs(self.error) <= self.tolerance

    @property
    def drift(self) -> float | None:
        return None if self.earlier is None else self.measured - self.earlier

    @property
    def settled(self) -> bool | None:
        """True/False when the drift is known, None when it isn't."""
        d = self.drift
        return None if d is None else abs(d) <= SETTLED_FRACTION * self.tolerance


def compare(
    expected: dict[str, Any],
    measure: dict[str, str],
    values: dict[str, float],
    earlier: dict[str, float] | None = None,
) -> list[Check]:
    """One Check per quantity in ``expected['quantities']``. ``earlier`` holds output
    values one write interval before the end; a quantity whose outputs all have one
    gets its drift."""
    quantities = expected.get("quantities") if isinstance(expected, dict) else None
    if not isinstance(quantities, dict) or not quantities:
        raise RecipeError("expected.yaml: no quantities (rerun analytic.py --write)")
    if not isinstance(measure, dict):
        raise RecipeError("measure.yaml: a mapping of quantity -> expression")
    checks = []
    for name, entry in quantities.items():
        if not isinstance(entry, dict) or any(
            k not in entry for k in ("value", "unit", "tolerance")
        ):
            raise RecipeError(f"expected.yaml: quantities.{name} needs value, unit, tolerance")
        if name not in measure:
            raise RecipeError(f"measure.yaml: no measurement for {name!r}")
        checks.append(
            Check(
                name=name,
                unit=entry["unit"],
                expected=float(entry["value"]),
                measured=evaluate(measure[name], values),
                tolerance=float(entry["tolerance"]),
                # a mean of something still changing: no drift test (verification.py)
                earlier=(
                    _evaluate_or_none(measure[name], earlier)
                    if entry.get("stationary", True)
                    else None
                ),
            )
        )
    return checks


def _evaluate_or_none(expression: str, values: dict[str, float] | None) -> float | None:
    if not values:
        return None
    try:
        return evaluate(expression, values)
    except RecipeError:  # some output has no earlier value
        return None


@dataclass(frozen=True)
class EnergyBalance:
    """Heat in against heat out, over the whole case.

    ``in_W`` is the volumetric sources plus heat entering through external patches;
    ``out_W`` is heat leaving through external patches. Interfaces between regions
    are internal and don't count. ``stored_W`` (transient runs) is the heat the
    regions took up, on average over the averaging window: in = out + stored.
    """

    in_W: float
    out_W: float
    stored_W: float = 0.0

    @property
    def rel_error(self) -> float:
        scale = max(self.in_W, self.out_W)
        if scale <= 0:
            return 0.0  # nothing flows: trivially balanced
        return abs(self.in_W - self.out_W - self.stored_W) / scale


R_UNIVERSAL = 8314.46261815324  # J/(kmol K), as fields.py
DEFAULT_P_Pa = 1e5


def stored_heat_W(cfg: CaseConfig, values: dict[str, float]) -> float:
    """Transient runs: heat taken up by all regions, sum of rho cp V dT_mean/dt over
    the averaging window (``dTdt_<region>`` outputs). V is the box (blocks mode) or the
    meshed volume (``V_<region>``, stl mode). For air, rho at its mean temperature and
    the reference pressure (incompressiblePerfectGas); exact for solids (rhoConst,
    hConst), close for air, whose share is small."""
    total = 0.0
    for name, region in cfg.regions.items():
        rate = values.get(f"dTdt_{name}")
        if rate is None:
            raise RecipeError(f"energy balance: no output dTdt_{name}")
        if region.box_m is not None:
            lo, hi = region.box_m
            volume = (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2])
        elif f"V_{name}" in values:
            volume = values[f"V_{name}"]
        else:
            raise RecipeError(f"energy balance: no meshed volume V_{name} (log.checkMesh.{name})")
        mat = cfg.materials[region.material]
        if isinstance(mat, SolidMaterial):
            rho = mat.rho_kg_per_m3
        else:
            ambient = getattr(cfg.physics, "ambient", None)
            p = ambient.p_Pa if ambient is not None else DEFAULT_P_Pa
            rho = p * mat.molar_mass_kg_per_kmol / (R_UNIVERSAL * values[f"T_mean_{name}"])
        total += rho * mat.cp_J_per_kgK * volume * rate
    return total


def energy_balance(cfg: CaseConfig, values: dict[str, float]) -> EnergyBalance:
    """Balance from the ``Q_<patch>`` outputs (positive into the region), with the
    heat stored in a transient run."""
    heat_in = cfg.total_power_W
    heat_out = 0.0
    for bname, b in cfg.boundaries.items():
        if b.condition.type == "empty":
            continue
        key = f"Q_{bname}"
        if key not in values:
            raise RecipeError(f"energy balance: no output {key}")
        q = values[key]
        if q >= 0:
            heat_in += q
        else:
            heat_out -= q
    # 0.22.0: face groups with a heat transfer coefficient lose heat as a boundary does
    for name, region in cfg.regions.items():
        for group, g in (region.faces or {}).items():
            if getattr(g, "h_W_per_m2K", None) is None:
                continue
            key = f"Q_{name}_{group}"
            if key not in values:
                raise RecipeError(f"energy balance: no output {key}")
            q = values[key]
            if q >= 0:
                heat_in += q
            else:
                heat_out -= q
    stored = stored_heat_W(cfg, values) if cfg.run.transient is not None else 0.0
    return EnergyBalance(in_W=heat_in, out_W=heat_out, stored_W=stored)


def format_checks(checks: list[Check]) -> str:
    """A plain-text table of checks."""
    with_drift = any(c.drift is not None for c in checks)
    head = f"{'quantity':20s} {'expected':>14s} {'measured':>14s} {'error':>11s} {'tolerance':>10s}"
    lines = [head + (f" {'drift':>11s}" if with_drift else "") + "  result"]
    for c in checks:
        row = (
            f"{c.name:20s} {c.expected:14.9g} {c.measured:14.9g} {c.error:+11.3e} "
            f"{c.tolerance:10.4g}"
        )
        if with_drift:
            row += f" {c.drift:+11.2e}" if c.drift is not None else f" {'?':>11s}"
        result = "PASS" if c.passed else "FAIL"
        if c.settled is False:
            result += " MOVING"
        lines.append(f"{row}  {result}  [{c.unit}]")
    return "\n".join(lines)
