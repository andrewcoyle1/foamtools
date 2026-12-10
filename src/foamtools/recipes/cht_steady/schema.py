"""Config for the ``cht-steady`` recipe (chtMultiRegionSimpleFoam).

Adds typed ``physics`` to the shared :class:`CaseConfig`. The recipe class itself
comes next; this module only defines and checks the config.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import PositiveFloat, PositiveInt, model_validator

from foamtools.config.schema import (
    FLOWS,
    CaseConfig,
    Identifier,
    Strict,
    Vec3,
    normalise_temperature,
)


class Ambient(Strict):
    T_K: PositiveFloat
    p_Pa: PositiveFloat = 101325.0

    @model_validator(mode="before")
    @classmethod
    def _temp(cls, data: Any) -> Any:
        return normalise_temperature(data, "T", required=True)


class Radiation(Strict):
    model: Literal["off", "fvDOM", "viewFactor"]
    environment_T_K: PositiveFloat | None = None  # defaults to the ambient temperature
    # fvDOM settings (0.12.0); None: hotRadiationRoomFvDOM's (3, 5, every 10 iterations)
    n_phi: PositiveInt | None = None
    n_theta: PositiveInt | None = None
    solver_freq: PositiveInt | None = None

    @model_validator(mode="before")
    @classmethod
    def _temp(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("model") is False:
            data = {**data, "model": "off"}  # YAML reads an unquoted off as false
        return normalise_temperature(data, "environment_T", required=False)


class ChtPhysics(Strict):
    gravity_m_per_s2: Vec3 | None = None
    ambient: Ambient | None = None
    flow: Literal["laminar", "k_omega_sst"] | None = None
    radiation: Radiation | None = None


class Plane(Strict):
    """A cut plot (0.19.0): the plane ``<normal> = at_m`` through the whole model."""

    name: Identifier
    normal: Literal["x", "y", "z"]
    at_m: float


class Plots(Strict):
    """Fields sampled at the end of the run, for pictures (``foamtools plot``)."""

    planes: tuple[Plane, ...] = ()


class ChtSteadyConfig(CaseConfig):
    recipe: Literal["cht-steady"]
    physics: ChtPhysics = ChtPhysics()
    plots: Plots | None = None

    @model_validator(mode="after")
    def _plot_checks(self) -> ChtSteadyConfig:
        if self.plots is None:
            return self
        errors: list[str] = []
        lo, hi = self.extent_m()
        seen: set[str] = set()
        for i, p in enumerate(self.plots.planes):
            k = "xyz".index(p.normal)
            if p.name in seen:
                errors.append(f"plots.planes.{i}.name: {p.name} twice")
            seen.add(p.name)
            if not lo[k] < p.at_m < hi[k]:
                errors.append(
                    f"plots.planes.{i}.at_m: {p.at_m:g} m is outside the model "
                    f"({p.normal} from {lo[k]:g} to {hi[k]:g} m)"
                )
        if errors:
            raise ValueError("\n".join(errors))
        return self

    def extent_m(self) -> tuple[list[float], list[float]]:
        """The meshed space's box: the domain (stl mode) or the regions' boxes."""
        if not self.blocks:
            d = self.geometry.domain  # type: ignore[union-attr]
            return list(d.min_m), list(d.max_m)
        boxes = [r.box_m for r in self.regions.values() if r.box_m is not None]
        lo = [min(b[0][i] for b in boxes) for i in range(3)]
        hi = [max(b[1][i] for b in boxes) for i in range(3)]
        return lo, hi

    @model_validator(mode="after")
    def _physics_checks(self) -> ChtSteadyConfig:
        errors: list[str] = []
        p = self.physics
        if self.fluids():
            # With any fluid, these change the answer, so they must be stated.
            for key in ("gravity_m_per_s2", "flow", "radiation"):
                if getattr(p, key) is None:
                    errors.append(f"physics.{key}: required when the case has a fluid region")
        else:
            if p.flow is not None or p.gravity_m_per_s2 is not None:
                errors.append("physics: flow and gravity need a fluid region")
            if p.radiation is not None and p.radiation.model != "off":
                errors.append("physics.radiation: needs a fluid region to radiate through")
        uses_open = any(b.condition.type in FLOWS for b in self.boundaries.values())
        radiating = p.radiation is not None and p.radiation.model != "off"
        if (uses_open or radiating) and p.ambient is None:
            errors.append("physics.ambient: required with open boundaries or radiation")
        if errors:
            raise ValueError("\n".join(errors))
        return self

    @property
    def environment_T_K(self) -> float | None:
        """Temperature open boundaries radiate to."""
        rad = self.physics.radiation
        if rad is None or rad.model == "off":
            return None
        if rad.environment_T_K is not None:
            return rad.environment_T_K
        return self.physics.ambient.T_K if self.physics.ambient else None
