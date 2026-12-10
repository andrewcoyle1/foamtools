"""Shared config models. The spec is docs/config-format.md.

Recipe-specific parts (``physics``) live with each recipe, which subclasses
:class:`CaseConfig`. Every model forbids unknown keys, so a typo is an error, not a
silently ignored setting.
"""

from __future__ import annotations

from itertools import combinations
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    StringConstraints,
    model_validator,
)

ZERO_CELSIUS_K = 273.15
_TOL = 1e-12  # m, for comparing box coordinates

Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]
RecipeName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]*$")]
Vec3 = tuple[float, float, float]
Face = Literal["x-", "x+", "y-", "y+", "z-", "z+"]
FACES: tuple[str, ...] = ("x-", "x+", "y-", "y+", "z-", "z+")
Fraction01 = Annotated[float, Field(ge=0.0, le=1.0)]


class Strict(BaseModel):
    # nan and inf are never physical here (YAML spells them .nan and .inf)
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


def normalise_temperature(data: Any, stem: str, *, required: bool) -> Any:
    """Turn ``<stem>_degC`` into ``<stem>_K``. Exactly one of the two may be given."""
    if not isinstance(data, dict):
        return data
    k_key, c_key = f"{stem}_K", f"{stem}_degC"
    if k_key in data and c_key in data:
        raise ValueError(f"give {k_key} or {c_key}, not both")
    if c_key in data:
        data = dict(data)
        value = data.pop(c_key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{c_key}: a number, not {value!r}")
        data[k_key] = float(value) + ZERO_CELSIUS_K
    if required and k_key not in data:
        raise ValueError(f"{k_key} (or {c_key}) is required")
    return data


# -- materials ------------------------------------------------------------------------


class SolidMaterial(Strict):
    phase: Literal["solid"]
    k_W_per_mK: PositiveFloat | tuple[PositiveFloat, PositiveFloat, PositiveFloat]
    axes: Literal["global"] = "global"  # orthotropic k along x, y, z (v1: global only)
    rho_kg_per_m3: PositiveFloat
    cp_J_per_kgK: PositiveFloat
    note: str = ""

    @property
    def orthotropic(self) -> bool:
        return isinstance(self.k_W_per_mK, tuple)


class GasMaterial(Strict):
    phase: Literal["gas"]
    model: Literal["ideal_gas"]
    molar_mass_kg_per_kmol: PositiveFloat
    mu_Pa_s: PositiveFloat
    Pr: PositiveFloat
    cp_J_per_kgK: PositiveFloat
    note: str = ""


Material = Annotated[SolidMaterial | GasMaterial, Field(discriminator="phase")]


# -- geometry ---------------------------------------------------------------------------


class BlocksGeometry(Strict):
    mode: Literal["blocks"]


class Domain(Strict):
    min_m: Vec3
    max_m: Vec3

    @model_validator(mode="after")
    def _ordered(self) -> Domain:
        if any(lo >= hi for lo, hi in zip(self.min_m, self.max_m, strict=True)):
            raise ValueError("domain.min_m must be below domain.max_m on every axis")
        return self

    def contains(self, p: Vec3) -> bool:
        return all(lo < x < hi for lo, x, hi in zip(self.min_m, p, self.max_m, strict=True))


class Surface(Strict):
    """An STL surface that bounds the fluid: the mesh stops at it and it becomes a wall
    with a condition (a hot cylinder, an obstacle). Not a region: nothing is meshed on
    the far side of it."""

    stl: str
    level: tuple[NonNegativeInt, NonNegativeInt] = (0, 0)

    @model_validator(mode="after")
    def _ordered(self) -> Surface:
        if self.level[0] > self.level[1]:
            raise ValueError("level is [min, max]; min must not exceed max")
        return self


class StlGeometry(Strict):
    mode: Literal["stl"]
    scale: PositiveFloat = 1.0
    domain: Domain
    surfaces: dict[Identifier, Surface] = {}


Geometry = Annotated[BlocksGeometry | StlGeometry, Field(discriminator="mode")]


# -- regions ----------------------------------------------------------------------------


class HeatSource(Strict):
    power_W: PositiveFloat


class RegionMesh(Strict):
    level: tuple[NonNegativeInt, NonNegativeInt]

    @model_validator(mode="after")
    def _ordered(self) -> RegionMesh:
        if self.level[0] > self.level[1]:
            raise ValueError("mesh.level is [min, max]; min must not exceed max")
        return self


class FaceGroup(Strict):
    """Settings for one named face group of a solid's STL (an ASCII STL's ``solid
    <name>`` section; 0.16.0): what differs on those faces from the region's own."""

    emissivity: Fraction01 | None = None
    # a surface heat source (0.17.0): W generated at these faces, put into the solid's
    # cells beside them (a heater film, a lumped part's footprint)
    power_W: PositiveFloat | None = None
    # a surface goal (0.18.0, Flow Simulation's goals on faces): reports T_mean_<goal>,
    # T_max_<goal> and Q_<goal> over every group of this solid with that goal
    goal: Identifier | None = None
    # a heat transfer coefficient (0.22.0, Flow Simulation's outer wall with a heat
    # transfer coefficient): these faces lose heat to an outside fluid at T_ambient_K,
    # q = h (T - T_ambient), and nothing to what they touch in the model (adiabatic on
    # the other side)
    h_W_per_m2K: PositiveFloat | None = None
    T_ambient_K: PositiveFloat | None = None

    @model_validator(mode="before")
    @classmethod
    def _temp(cls, data: Any) -> Any:
        return normalise_temperature(data, "T_ambient", required=False)

    @model_validator(mode="after")
    def _h_and_T(self) -> FaceGroup:
        if (self.h_W_per_m2K is None) != (self.T_ambient_K is None):
            raise ValueError("h_W_per_m2K and T_ambient_K go together (the outside fluid's)")
        return self


class TwoResistor(Strict):
    """Flow Simulation's two-resistor component (0.21.0): a small package as a flat
    plate whose junction (the region, a high-conductivity body heated by its
    heat_sources) reaches its surroundings only through its top face group (theta_jc,
    junction to case) and its bottom face group (theta_jb, junction to board); every
    other face is adiabatic. The resistances are the package's, in K/W: spread over
    each group's area."""

    theta_jc_K_per_W: PositiveFloat
    theta_jb_K_per_W: PositiveFloat
    top: Identifier
    bottom: Identifier

    @model_validator(mode="after")
    def _two_groups(self) -> TwoResistor:
        if self.top == self.bottom:
            raise ValueError("top and bottom are two different face groups")
        return self


class Region(Strict):
    type: Literal["solid", "fluid"]
    material: Identifier
    box_m: tuple[Vec3, Vec3] | None = None
    cells: tuple[PositiveInt, PositiveInt, PositiveInt] | None = None
    stl: str | None = None
    point_inside_m: Vec3 | None = None
    heat_sources: tuple[HeatSource, ...] = ()
    emissivity: Fraction01 | None = None
    mesh: RegionMesh | None = None
    # stl mode, fluids: enclosed by STL bodies (an enclosure's internal air), so it
    # touches no open boundary. None, not False, by default (verify ignores unset keys).
    sealed: bool | None = None
    # stl mode, solids with an STL: settings per face group (a named solid in the STL),
    # e.g. one face's emissivity; the region's own settings apply to its other faces.
    faces: dict[Identifier, FaceGroup] | None = None
    # stl mode, solids: Flow Simulation's two-resistor component (0.21.0)
    two_resistor: TwoResistor | None = None

    @model_validator(mode="after")
    def _two_resistor_groups(self) -> Region:
        tr = self.two_resistor
        if tr is None:
            return self
        if self.type != "solid":
            raise ValueError("two_resistor: a component is a solid region")
        missing = [g for g in (tr.top, tr.bottom) if g not in (self.faces or {})]
        if missing:
            raise ValueError(
                f"two_resistor: face group(s) {', '.join(missing)} not in this region's "
                "faces; list them there (e.g. faces: {top: {}, bottom: {}})"
            )
        cooled = [g for g in (tr.top, tr.bottom) if self.faces[g].h_W_per_m2K is not None]  # type: ignore[index]
        if cooled:
            raise ValueError(
                f"faces.{cooled[0]}.h_W_per_m2K: the component's {cooled[0]} faces carry "
                "its theta; a heat transfer coefficient there would replace it"
            )
        return self

    @model_validator(mode="after")
    def _box_ordered(self) -> Region:
        if self.box_m is not None:
            lo, hi = self.box_m
            if any(a >= b for a, b in zip(lo, hi, strict=True)):
                raise ValueError("box_m is [min corner, max corner]; min must be below max")
        return self

    @property
    def power_W(self) -> float:
        """Volume sources only (the region's fvOptions); see face_power_W."""
        return sum(s.power_W for s in self.heat_sources)

    @property
    def face_power_W(self) -> float:
        """Surface sources on the region's face groups (0.17.0)."""
        return sum(g.power_W or 0.0 for g in (self.faces or {}).values())


# -- interfaces -------------------------------------------------------------------------


class Contact(Strict):
    R_m2K_per_W: PositiveFloat | None = None
    thickness_m: PositiveFloat | None = None
    k_W_per_mK: PositiveFloat | None = None

    @model_validator(mode="after")
    def _one_form(self) -> Contact:
        layer = (self.thickness_m, self.k_W_per_mK)
        if self.R_m2K_per_W is not None and any(v is not None for v in layer):
            raise ValueError("give R_m2K_per_W, or thickness_m with k_W_per_mK, not both")
        if self.R_m2K_per_W is None and None in layer:
            raise ValueError("give R_m2K_per_W, or both thickness_m and k_W_per_mK")
        return self

    @property
    def R(self) -> float:
        """Contact resistance per unit area, m2 K/W."""
        if self.R_m2K_per_W is not None:
            return self.R_m2K_per_W
        return self.thickness_m / self.k_W_per_mK  # type: ignore[operator]


class Interface(Strict):
    between: tuple[Identifier, Identifier]
    contact: Contact

    @model_validator(mode="after")
    def _distinct(self) -> Interface:
        if self.between[0] == self.between[1]:
            raise ValueError("an interface needs two different regions")
        return self


# -- boundaries -------------------------------------------------------------------------


def _faces(value: Any) -> Any:
    return (value,) if isinstance(value, str) else value


class RegionFaces(Strict):
    region: Identifier
    face: tuple[Face, ...]

    @model_validator(mode="before")
    @classmethod
    def _one_or_many(cls, data: Any) -> Any:
        if isinstance(data, dict) and "face" in data:
            data = {**data, "face": _faces(data["face"])}
        return data


class DomainFaces(Strict):
    domain: tuple[Face, ...]

    @model_validator(mode="before")
    @classmethod
    def _one_or_many(cls, data: Any) -> Any:
        if isinstance(data, dict) and "domain" in data:
            data = {**data, "domain": _faces(data["domain"])}
        return data


class SurfaceFaces(Strict):
    """stl mode: one or more of ``geometry.surfaces``."""

    surface: tuple[Identifier, ...]

    @model_validator(mode="before")
    @classmethod
    def _one_or_many(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("surface"), str):
            data = {**data, "surface": (data["surface"],)}
        return data


class Adiabatic(Strict):
    type: Literal["adiabatic"]


class FixedTemperature(Strict):
    type: Literal["fixed_temperature"]
    T_K: PositiveFloat

    @model_validator(mode="before")
    @classmethod
    def _temp(cls, data: Any) -> Any:
        return normalise_temperature(data, "T", required=True)


class HeatFlux(Strict):
    type: Literal["heat_flux"]
    q_W_per_m2: float


class Convective(Strict):
    type: Literal["convective"]
    h_W_per_m2K: PositiveFloat
    T_ambient_K: PositiveFloat
    emissivity: Fraction01 | None = None

    @model_validator(mode="before")
    @classmethod
    def _temp(cls, data: Any) -> Any:
        return normalise_temperature(data, "T_ambient", required=True)


class PerforatedPlate(Strict):
    """Flow Simulation's Perforated Plate (help "Perforated Plates", t/6g.html, and
    "Perforated Plate's Properties", t/2s.html): an infinitely thin plate with holes on an
    open face or a fan, its resistance a loss coefficient that "regards to the resistance of
    the perforated plate to incoming flow" (its Complex holes): dp = zeta rho U^2 / 2 for
    the velocity U through the face. Its Round, Rectangular and Regular Polygon holes work
    the resistance out from the free area ratio and a Reynolds number by a relation the help
    doesn't give: not built. cht-steady 0.25.0."""

    loss_coefficient: PositiveFloat

    def zeta(self) -> float:
        return self.loss_coefficient


class Open(Strict):
    type: Literal["open"]
    perforated_plate: PerforatedPlate | None = None  # 0.25.0


class VelocityInlet(Strict):
    """Air blown in at a speed normal to the face (Flow Simulation's Inlet Velocity) and
    a temperature. 0.23.0."""

    type: Literal["velocity_inlet"]
    speed_m_per_s: PositiveFloat
    T_K: PositiveFloat

    @model_validator(mode="before")
    @classmethod
    def _temp(cls, data: Any) -> Any:
        return normalise_temperature(data, "T", required=True)


class MassFlowInlet(Strict):
    """A mass flow blown in through the face (Flow Simulation's Inlet Mass Flow) at a
    temperature. In a 2D case, the flow through the slab's depth. 0.23.0."""

    type: Literal["mass_flow_inlet"]
    mass_flow_kg_per_s: PositiveFloat
    T_K: PositiveFloat

    @model_validator(mode="before")
    @classmethod
    def _temp(cls, data: Any) -> Any:
        return normalise_temperature(data, "T", required=True)


class FanInlet(Strict):
    """An external inlet fan (Flow Simulation's External Inlet Fan): still ambient air
    drawn in through the face, its total pressure raised by the fan curve's rise at the
    volume flow through the face (linear between points; Flow Simulation's Total pressure
    increase). In a 2D case, the flow through the slab's depth. 0.24.0."""

    type: Literal["fan_inlet"]
    perforated_plate: PerforatedPlate | None = None  # 0.25.0
    # (volume flow m3/s, total pressure rise Pa): from no flow, flows rising, the rise
    # not rising
    curve_m3_per_s_Pa: list[tuple[NonNegativeFloat, NonNegativeFloat]]

    @model_validator(mode="after")
    def _curve(self) -> FanInlet:
        c = self.curve_m3_per_s_Pa
        if len(c) < 2:
            raise ValueError("curve_m3_per_s_Pa: two points at least")
        if c[0][0] != 0:
            raise ValueError("curve_m3_per_s_Pa: the first point is at no flow (0)")
        if any(b[0] <= a[0] for a, b in zip(c, c[1:], strict=False)):
            raise ValueError("curve_m3_per_s_Pa: the flows must rise from point to point")
        if any(b[1] > a[1] for a, b in zip(c, c[1:], strict=False)):
            raise ValueError("curve_m3_per_s_Pa: the pressure rise must not rise with the flow")
        if c[0][1] <= 0:
            raise ValueError("curve_m3_per_s_Pa: the fan must raise the pressure at no flow")
        return self


class Wall(Strict):
    type: Literal["wall"]
    T_K: PositiveFloat | None = None  # None: adiabatic
    emissivity: Fraction01 | None = None  # the wall's, for radiation in the fluid

    @model_validator(mode="before")
    @classmethod
    def _temp(cls, data: Any) -> Any:
        return normalise_temperature(data, "T", required=False)


class Empty(Strict):
    type: Literal["empty"]


Condition = Annotated[
    Adiabatic
    | FixedTemperature
    | HeatFlux
    | Convective
    | Open
    | VelocityInlet
    | MassFlowInlet
    | FanInlet
    | Wall
    | Empty,
    Field(discriminator="type"),
]

#: conditions that only make sense on a solid, or only on a fluid
SOLID_ONLY = {"heat_flux", "convective"}
FLUID_ONLY = {"open", "velocity_inlet", "mass_flow_inlet", "fan_inlet"}
#: conditions where air crosses the boundary (0.23.0: inlets beside open faces; 0.24.0 fans)
INLETS = {"velocity_inlet", "mass_flow_inlet", "fan_inlet"}
FLOWS = {"open"} | INLETS


class Boundary(Strict):
    where: RegionFaces | DomainFaces | SurfaceFaces
    condition: Condition


# -- mesh and run -----------------------------------------------------------------------


#: the refinement ratio used when ``mesh.refinement_ratio`` isn't given
DEFAULT_REFINEMENT_RATIO = 2.0


class Mesh(Strict):
    background_cell_size_m: PositiveFloat | None = None
    refinement_offset: int = 0
    # None means DEFAULT_REFINEMENT_RATIO, but stays null in the dumped config: verify
    # ignores null keys, so cases recorded before this field existed still verify
    refinement_ratio: PositiveFloat | None = None
    # stl mode: snappyHexMesh's cell limit (maxGlobalCells, and maxLocalCells as it
    # runs serial); refinement stops part-way once it is reached. None: 2 000 000.
    max_cells: PositiveInt | None = None

    @model_validator(mode="after")
    def _ratio_above_one(self) -> Mesh:
        if self.refinement_ratio is not None and self.refinement_ratio <= 1:
            raise ValueError("refinement_ratio must be above 1 (cells get smaller by it)")
        return self

    @property
    def refinement_factor(self) -> float:
        """How many times finer than the given mesh: ratio ** offset (exactly 1 at
        offset 0, so an unrefined case builds exactly as before)."""
        if self.refinement_offset == 0:
            return 1.0
        ratio = self.refinement_ratio or DEFAULT_REFINEMENT_RATIO
        return ratio**self.refinement_offset


class Settled(Strict):
    """Stop the run once every temperature and heat-flow output changes by less than
    these over one write interval (the drift test ``verify`` applies). Bounds the
    drift, not the error: a slowly creeping case can settle far from its answer, which
    the energy balance still catches."""

    T_K: PositiveFloat
    Q_W: PositiveFloat


class Convergence(Strict):
    residual: PositiveFloat = 1e-6
    energy_balance_rel: PositiveFloat = 0.005
    stop_when_settled: Settled | None = None


class Parallel(Strict):
    processes: PositiveInt


CaseName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")]


class Transient(Strict):
    """Time-accurate run (chtMultiRegionFoam) instead of steady iterations.

    Outputs are reported as their time-weighted means over [average_from_s,
    end_time_s], for flows that never settle in steady state (a plume oscillating
    through an open face). ``start_from`` names a finished case in the same parent
    folder (built from a config with the same mesh): its latest fields are mapped onto
    this case's mesh at time 0 (mapFields), so the run starts from that solution.
    """

    end_time_s: PositiveFloat
    write_interval_s: PositiveFloat
    average_from_s: NonNegativeFloat
    max_co: PositiveFloat = 0.6
    max_di: PositiveFloat = 10.0
    initial_time_step_s: PositiveFloat = 1e-3
    start_from: CaseName | None = None

    @model_validator(mode="after")
    def _window(self) -> Transient:
        if self.average_from_s >= self.end_time_s:
            raise ValueError("average_from_s must be before end_time_s")
        if self.write_interval_s > self.end_time_s:
            raise ValueError("write_interval_s must be at most end_time_s")
        return self


class Run(Strict):
    iterations: PositiveInt | None = None
    write_interval: PositiveInt | None = None
    transient: Transient | None = None
    convergence: Convergence = Convergence()
    parallel: Parallel | None = None

    @property
    def write_every(self) -> float:
        """Steady: iterations between writes. Transient: seconds between writes."""
        if self.transient is not None:
            return self.transient.write_interval_s
        assert self.iterations is not None
        return self.write_interval or self.iterations

    @property
    def window(self) -> tuple[float, float] | None:
        """Transient: the averaging window (start, end) in seconds; steady: None."""
        t = self.transient
        return None if t is None else (t.average_from_s, t.end_time_s)

    @model_validator(mode="after")
    def _settle_window(self) -> Run:
        if (self.iterations is None) == (self.transient is None):
            raise ValueError("give exactly one of run.iterations (steady) or run.transient")
        if self.transient is not None:
            if self.write_interval is not None:
                raise ValueError(
                    "run.write_interval counts iterations: in a transient run use "
                    "run.transient.write_interval_s"
                )
            if self.convergence.stop_when_settled is not None:
                raise ValueError(
                    "convergence.stop_when_settled is for steady runs: a transient run "
                    "goes to end_time_s and reports means over its averaging window"
                )
            return self
        assert self.iterations is not None
        if self.convergence.stop_when_settled and 2 * self.write_every > self.iterations:
            raise ValueError(
                "convergence.stop_when_settled judges change over a write interval: set "
                "write_interval to at most half of iterations so there's room to stop early"
            )
        return self


# -- blocks-mode geometry helpers -------------------------------------------------------

_AXIS = {"x": 0, "y": 1, "z": 2}


def _face_axis(face: str) -> tuple[int, bool]:
    """(axis index, True for the max side)."""
    return _AXIS[face[0]], face[1] == "+"


def shared_face(a: tuple[Vec3, Vec3], b: tuple[Vec3, Vec3]) -> tuple[str, str] | None:
    """If boxes a and b meet over a whole face, return (a's face, b's face).

    Returns None when they don't touch. Raises ValueError when they overlap in volume
    or share only part of a face, neither of which blocks mode supports.
    """
    (alo, ahi), (blo, bhi) = a, b
    overlap = [min(ahi[i], bhi[i]) - max(alo[i], blo[i]) for i in range(3)]
    if all(o > _TOL for o in overlap):
        raise ValueError("boxes overlap")
    for axis in range(3):
        others = [i for i in range(3) if i != axis]
        if abs(ahi[axis] - blo[axis]) < _TOL:
            faces = (f"{'xyz'[axis]}+", f"{'xyz'[axis]}-")
        elif abs(bhi[axis] - alo[axis]) < _TOL:
            faces = (f"{'xyz'[axis]}-", f"{'xyz'[axis]}+")
        else:
            continue
        if any(overlap[i] <= _TOL for i in others):
            return None  # meet only along an edge or not at all
        same = all(abs(alo[i] - blo[i]) < _TOL and abs(ahi[i] - bhi[i]) < _TOL for i in others)
        if not same:
            raise ValueError("boxes share only part of a face")
        return faces
    return None


# -- the case ---------------------------------------------------------------------------


class CaseConfig(Strict):
    """Everything recipe-independent. Recipes subclass this and type ``physics``."""

    foamtools: Literal[1]
    recipe: RecipeName
    name: Identifier
    description: str = ""
    materials: dict[Identifier, Material] = {}
    geometry: Geometry
    regions: dict[Identifier, Region] = Field(min_length=1)
    interfaces: tuple[Interface, ...] = ()
    boundaries: dict[Identifier, Boundary] = Field(min_length=1)
    physics: dict[str, Any] = {}
    mesh: Mesh = Mesh()
    run: Run

    @property
    def blocks(self) -> bool:
        return self.geometry.mode == "blocks"

    @property
    def total_power_W(self) -> float:
        return sum(r.power_W + r.face_power_W for r in self.regions.values())

    def solids(self) -> list[str]:
        return [n for n, r in self.regions.items() if r.type == "solid"]

    def fluids(self) -> list[str]:
        return [n for n, r in self.regions.items() if r.type == "fluid"]

    def thin_axis(self, axis: str) -> bool:
        """stl mode: the domain is exactly one background cell thick along ``axis``.

        Judged from the given (unrefined) cell size: a 2D case is one *base* cell
        thick, and stays one cell thick when refined."""
        size = self.mesh.background_cell_size_m
        if self.blocks or size is None:
            return False
        i = "xyz".index(axis)
        d = self.geometry.domain  # type: ignore[union-attr]
        return abs((d.max_m[i] - d.min_m[i]) - size) <= 1e-9 * max(size, 1e-12)

    def thin_axes(self) -> tuple[bool, bool, bool]:
        """Axes that are one cell thick and stay so when refined (2D and 1D cases).
        Blocks mode: one cell in every region; stl mode: :meth:`thin_axis`."""
        if self.blocks:
            return tuple(  # type: ignore[return-value]
                all(r.cells[i] == 1 for r in self.regions.values())  # type: ignore[index]
                for i in range(3)
            )
        return tuple(self.thin_axis(a) for a in "xyz")  # type: ignore[return-value]

    def refined_cells(self) -> dict[str, tuple[int, int, int]]:
        """Blocks mode: each region's cell counts after ``mesh.refinement_offset``.
        Each count n becomes round(n * factor), except on thin axes, which stay 1.
        Regions sharing a face have equal counts along it, which round equally."""
        f = self.mesh.refinement_factor
        thin = self.thin_axes()
        return {
            name: tuple(  # type: ignore[misc]
                1 if thin[i] else max(1, round(r.cells[i] * f))  # type: ignore[index]
                for i in range(3)
            )
            for name, r in self.regions.items()
        }

    def background_cell_size(self) -> float | None:
        """stl mode: the background cell size after ``mesh.refinement_offset``."""
        size = self.mesh.background_cell_size_m
        return None if size is None else size / self.mesh.refinement_factor

    def block_neighbours(self) -> dict[tuple[str, str], str]:
        """Blocks mode: {(region, face): neighbouring region} for every shared face."""
        found: dict[tuple[str, str], str] = {}
        for (na, ra), (nb, rb) in combinations(self.regions.items(), 2):
            try:
                faces = shared_face(ra.box_m, rb.box_m)  # type: ignore[arg-type]
            except ValueError as exc:
                raise ValueError(f"regions '{na}' and '{nb}': {exc}") from None
            if faces:
                found[(na, faces[0])] = nb
                found[(nb, faces[1])] = na
        return found

    # -- cross-checks ---------------------------------------------------------------

    @model_validator(mode="after")
    def _cross_checks(self) -> CaseConfig:
        errors: list[str] = []
        self._check_materials(errors)
        self._check_region_geometry(errors)
        if errors:  # later checks rely on the geometry being complete
            raise ValueError("\n".join(errors))
        self._check_sources(errors)
        neighbours = self._check_interfaces(errors)
        self._check_boundaries(errors, neighbours)
        if not self.blocks and self.mesh.background_cell_size_m is None:
            errors.append("mesh.background_cell_size_m is required in stl mode")
        if errors:
            raise ValueError("\n".join(errors))
        return self

    def _check_materials(self, errors: list[str]) -> None:
        for name, region in self.regions.items():
            mat = self.materials.get(region.material)
            key = f"regions.{name}.material"
            if mat is None:
                errors.append(f"{key}: no material '{region.material}' is defined")
            elif region.type == "solid" and mat.phase != "solid":
                errors.append(f"{key}: '{region.material}' is a {mat.phase}, region is solid")
            elif region.type == "fluid" and mat.phase == "solid":
                errors.append(f"{key}: '{region.material}' is a solid, region is fluid")

    def _check_region_geometry(self, errors: list[str]) -> None:
        for name, r in self.regions.items():
            key = f"regions.{name}"
            if self.blocks:
                if r.box_m is None or r.cells is None:
                    errors.append(f"{key}: blocks mode needs box_m and cells")
                if r.stl is not None or r.point_inside_m is not None or r.mesh is not None:
                    errors.append(f"{key}: stl, point_inside_m and mesh are for stl mode")
                if r.sealed is not None:
                    errors.append(f"{key}.sealed: for stl mode (blocks-mode faces are explicit)")
            else:
                if r.box_m is not None or r.cells is not None:
                    errors.append(f"{key}: box_m and cells are for blocks mode")
                if r.type == "solid":
                    # A solid is an STL body, or (no STL) the space around point_inside_m
                    # that the other regions' STLs and the domain enclose, as a fluid is.
                    if (r.stl is None) == (r.point_inside_m is None):
                        errors.append(
                            f"{key}: a solid in stl mode needs stl (a body) or "
                            "point_inside_m (the space around it), not both"
                        )
                    elif r.point_inside_m is not None:
                        if not self.geometry.domain.contains(r.point_inside_m):  # type: ignore[union-attr]
                            errors.append(f"{key}.point_inside_m: outside geometry.domain")
                        if r.mesh is not None:
                            errors.append(
                                f"{key}.mesh: refinement levels need an STL; a solid without "
                                "one is meshed at its neighbours' surface levels"
                            )
                if r.type == "solid" and r.sealed is not None:
                    errors.append(f"{key}.sealed: only a fluid can be sealed")
                if r.type == "fluid":
                    if r.stl is not None:
                        errors.append(f"{key}.stl: fluids fill the domain, they have no STL")
                    if r.point_inside_m is None:
                        errors.append(f"{key}.point_inside_m: required for a fluid region")
                    elif not self.geometry.domain.contains(r.point_inside_m):  # type: ignore[union-attr]
                        errors.append(f"{key}.point_inside_m: outside geometry.domain")

    def _check_sources(self, errors: list[str]) -> None:
        for name, r in self.regions.items():
            if r.type == "fluid" and r.heat_sources:
                errors.append(f"regions.{name}.heat_sources: only solids can have sources")
            if r.type == "fluid" and r.emissivity is not None:
                errors.append(f"regions.{name}.emissivity: only solid surfaces have one")
            if r.faces is not None and (r.type != "solid" or self.blocks or r.stl is None):
                errors.append(
                    f"regions.{name}.faces: face groups are named solids in a solid's STL "
                    "(stl mode)"
                )
        zones: dict[str, str] = {}
        for name, r in self.regions.items():
            for group in r.faces or {}:
                zone = f"{name}_{group}"
                if zone in zones:
                    errors.append(
                        f"regions.{name}.faces.{group}: its patches would be named like "
                        f"{zones[zone]}'s ({zone}_...); rename one group"
                    )
                zones[zone] = f"regions.{name}.faces.{group}"
        # 0.18.0: a goal's outputs are T_mean_/T_max_/Q_<goal>, beside the regions'
        # (T_mean_<region>) and the boundaries' and interfaces' (T_<patch>, Q_<patch>)
        goals: dict[str, str] = {}
        for name, r in self.regions.items():
            for group, g in (r.faces or {}).items():
                if g.goal is None:
                    continue
                where = f"regions.{name}.faces.{group}.goal"
                if goals.setdefault(g.goal, name) != name:
                    errors.append(
                        f"{where}: the goal {g.goal} is on {goals[g.goal]}'s faces too; a "
                        "surface goal's faces are on one solid"
                    )
                elif g.goal in self.regions or g.goal in self.boundaries or "_to_" in g.goal:
                    errors.append(
                        f"{where}: its outputs would be named like a region's, a boundary's "
                        f"or an interface's ({g.goal}); rename the goal"
                    )

    def _check_interfaces(self, errors: list[str]) -> dict[tuple[str, str], str]:
        neighbours: dict[tuple[str, str], str] = {}
        if self.blocks:
            try:
                neighbours = self.block_neighbours()
            except ValueError as exc:
                errors.append(f"regions: {exc}")
        touching = {frozenset((r, n)) for (r, _), n in neighbours.items()}
        for (r, face), n in neighbours.items():
            if face.endswith("+"):  # each shared face once
                axis = "xyz".index(face[0])
                a, b = self.regions[r].cells, self.regions[n].cells
                if any(a[i] != b[i] for i in range(3) if i != axis):  # type: ignore[index]
                    errors.append(
                        f"regions.{r}.cells / regions.{n}.cells: the shared {face[0]} face "
                        "needs the same cell counts along its two edges"
                    )
        seen: set[frozenset[str]] = set()
        for i, itf in enumerate(self.interfaces):
            key = f"interfaces.{i}"
            pair = frozenset(itf.between)
            missing = [n for n in itf.between if n not in self.regions]
            if missing:
                errors.append(f"{key}.between: no region named {missing}")
                continue
            if pair in seen:
                errors.append(f"{key}.between: {sorted(pair)} is listed twice")
            seen.add(pair)
            if any(self.regions[n].type != "solid" for n in itf.between):
                errors.append(f"{key}: contact resistance applies between two solids only")
            if self.blocks and pair not in touching:
                errors.append(f"{key}.between: {sorted(pair)} don't share a face")
        return neighbours

    def _check_boundaries(self, errors: list[str], neighbours: dict[tuple[str, str], str]) -> None:
        covered: dict[tuple[str, str], str] = {}
        for bname, b in self.boundaries.items():
            key = f"boundaries.{bname}"
            ctype = b.condition.type
            if isinstance(b.where, RegionFaces):
                if not self.blocks:
                    errors.append(f"{key}.where: region faces are for blocks mode; use domain")
                    continue
                region = self.regions.get(b.where.region)
                if region is None:
                    errors.append(f"{key}.where.region: no region '{b.where.region}'")
                    continue
                if ctype in SOLID_ONLY and region.type != "solid":
                    errors.append(f"{key}.condition: {ctype} needs a solid region")
                if ctype in FLUID_ONLY and region.type != "fluid":
                    errors.append(f"{key}.condition: {ctype} needs a fluid region")
                targets = [(b.where.region, f) for f in b.where.face]
            elif isinstance(b.where, SurfaceFaces):
                if self.blocks:
                    errors.append(f"{key}.where: surfaces are for stl mode; use region")
                    continue
                known = self.geometry.surfaces  # type: ignore[union-attr]
                unknown = [n for n in b.where.surface if n not in known]
                if unknown:
                    errors.append(f"{key}.where.surface: no surface {', '.join(unknown)}")
                    continue
                if ctype in SOLID_ONLY or ctype == "empty" or ctype in INLETS:
                    errors.append(f"{key}.condition: {ctype} can't go on a surface")
                targets = [("surface", n) for n in b.where.surface]
            else:
                if self.blocks:
                    errors.append(f"{key}.where: domain faces are for stl mode; use region")
                    continue
                if ctype in SOLID_ONLY and ctype != "convective":  # convective: 0.22.0
                    errors.append(f"{key}.condition: {ctype} can't go on a domain face")
                if ctype == "empty":
                    for f in b.where.domain:
                        if not self.thin_axis(f[0]):
                            errors.append(
                                f"{key}.condition: empty needs the domain to be exactly one "
                                f"background cell thick in {f[0]} (a 2D case)"
                            )
                targets = [("domain", f) for f in b.where.domain]
            for target in targets:
                if target in neighbours:
                    errors.append(
                        f"{key}: {target[0]} {target[1]} is shared with "
                        f"'{neighbours[target]}', so it's an interface, not a boundary"
                    )
                elif target in covered:
                    errors.append(f"{key}: {target[0]} {target[1]} also set by {covered[target]}")
                else:
                    covered[target] = bname
        owners = self.regions if self.blocks else {"domain": None}
        for owner in owners:
            for face in FACES:
                if (owner, face) not in neighbours and (owner, face) not in covered:
                    errors.append(f"boundaries: {owner} {face} has no condition")
        if not self.blocks:
            for surface in self.geometry.surfaces:  # type: ignore[union-attr]
                if ("surface", surface) not in covered:
                    errors.append(f"boundaries: surface {surface} has no condition")
            for axis in "xyz":
                kinds = {covered.get(("domain", f"{axis}{s}")) for s in "-+"}
                empties = [
                    self.boundaries[n].condition.type == "empty" for n in kinds if n is not None
                ]
                if any(empties) and not all(empties):
                    errors.append(f"boundaries: {axis}- and {axis}+ must both be empty, or neither")
