"""What the user chose for a case drawn from CAD bodies: the choices file.

``foamtools geometry import <export> --out <geometry> --config <case.yaml> --choices
<choices.json>`` renders the config from what the bodies show (the survey in
:mod:`foamtools.geometry.draft`: contacts and their areas, enclosed spaces, wall
thicknesses) and what this file says. The SOLIDWORKS add-in writes it; it is JSON so
that the add-in needs no YAML library. Bodies are named as the import names them (the
CAD body's name, cleaned: ``cad_export.json`` maps each ``body`` to its ``name``).

Every key is optional. What is neither chosen nor known from the CAD is written as
``TODO`` in the config (``foamtools check`` lists them).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from foamtools.recipes.base import RecipeError

Positive = Annotated[float, Field(gt=0)]
Fraction = Annotated[float, Field(ge=0, le=1)]
Name = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]*$")]
# a radiative surface's name: one line, no '#' (the config names it in a comment)
SurfaceName = Annotated[str, Field(pattern=r"^[^\s#](?:[^\n\r\t#]*[^\s#])?$")]
FACES = ("x-", "x+", "y-", "y+", "z-", "z+")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class MaterialChoice(_Strict):
    """A material of the user's own: k one value, or three along x, y, z (orthotropic,
    e.g. a circuit board 55, 55, 2 with its thickness along z)."""

    k_W_per_mK: Positive | tuple[Positive, Positive, Positive]
    rho_kg_per_m3: Positive = 1000.0  # unused by steady runs
    cp_J_per_kgK: Positive = 1000.0
    note: str = ""


class BodyChoice(_Strict):
    region: Name | None = None  # the region's name in the config (default: the body's)
    material: str | None = None  # a choices material, a library one, or None: the CAD's
    power_W: Annotated[float, Field(ge=0)] | None = None
    emissivity: Fraction | None = None
    surface: str | None = None  # one of `surfaces` (instead of an emissivity of its own)
    level: Annotated[int, Field(ge=0, le=7)] | None = None  # snappyHexMesh surface level
    note: str = ""

    @model_validator(mode="after")
    def _one_emissivity(self):
        if self.emissivity is not None and self.surface is not None:
            raise ValueError("give emissivity or surface, not both")
        return self


Vec3 = tuple[float, float, float]


class FaceChoice(_Strict):
    """One CAD face with an emissivity of its own (Flow Simulation applies radiative
    surfaces to faces): its body, its area and a point on it, as the add-in read them
    from the face picked in SOLIDWORKS (metres; ``point_alt_m`` the point moved by its
    component's transform, in an assembly, where it isn't known which space SOLIDWORKS
    gave it in). ``geometry import`` finds it among the export's faces of that body: the
    face nearest the point, of the same area to 1 %; one it can't find is TODO."""

    body: str
    area_m2: Positive
    point_m: Vec3
    point_alt_m: Vec3 | None = None
    emissivity: Fraction | None = None
    surface: str | None = None  # one of `surfaces`
    note: str = ""

    @model_validator(mode="after")
    def _one_emissivity(self):
        if (self.emissivity is None) == (self.surface is None):
            raise ValueError("give emissivity or surface (one of them)")
        return self


class FaceRef(_Strict):
    """A CAD face, as FaceChoice finds it (body, area, a point), with no setting."""

    body: str
    area_m2: Positive
    point_m: Vec3
    point_alt_m: Vec3 | None = None


class SourceChoice(_Strict):
    """A surface heat source (Flow Simulation's): ``power_W`` generated over CAD faces,
    shared out by area. Rendered as the ``power_W`` of face groups (cht-steady 0.17.0),
    put into the solid's cells beside the faces."""

    power_W: Positive
    faces: Annotated[list[FaceRef], Field(min_length=1)]
    note: str = ""


class SurfaceGoalChoice(_Strict):
    """A goal on CAD faces (Flow Simulation's surface goal): their mean and maximum
    temperature and the heat through them into the body. Rendered as the ``goal`` of
    face groups (cht-steady 0.18.0); its outputs are T_mean_/T_max_/Q_<name in lower
    case>. The faces are on one body (one solid in the case)."""

    faces: Annotated[list[FaceRef], Field(min_length=1)]
    note: str = ""

    @model_validator(mode="after")
    def _one_body(self):
        bodies = sorted({f.body for f in self.faces})
        if len(bodies) > 1:
            raise ValueError(
                f"its faces are on {', '.join(bodies)}: a surface goal's faces are on one "
                "body (make one goal per body)"
            )
        return self


class OuterWallChoice(_Strict):
    """Flow Simulation's outer wall with a heat transfer coefficient, on CAD faces: they
    lose q = h (T - T_f) to an outside fluid at ``T_degC`` (a cold plate, a liquid loop,
    a chassis) and touch nothing in the model. Rendered as the ``h_W_per_m2K`` and
    ``T_ambient_degC`` of face groups (cht-steady 0.22.0)."""

    h_W_per_m2K: Positive
    T_degC: float
    faces: Annotated[list[FaceRef], Field(min_length=1)]
    note: str = ""

    @model_validator(mode="after")
    def _above_zero(self):
        if self.T_degC <= -273.15:
            raise ValueError("T_degC must be above absolute zero")
        return self


class ComponentChoice(_Strict):
    """A two-resistor component (Flow Simulation's compact model for a chip): the body is
    the junction, a high-conductivity plate generating ``power_W``, reaching its
    surroundings through its ``top`` faces (theta_jc, junction to case) and its
    ``bottom`` faces (theta_jb, junction to board); its other faces are adiabatic.
    Rendered as the region's ``two_resistor`` (cht-steady 0.21.0)."""

    body: str
    theta_jc_K_per_W: Positive
    theta_jb_K_per_W: Positive
    power_W: Annotated[float, Field(ge=0)] = 0.0
    top: Annotated[list[FaceRef], Field(min_length=1)]
    bottom: Annotated[list[FaceRef], Field(min_length=1)]
    note: str = ""

    @model_validator(mode="after")
    def _on_its_body(self):
        others = sorted({f.body for f in [*self.top, *self.bottom]} - {self.body})
        if others:
            raise ValueError(
                f"its top and bottom faces are on {self.body}, not {', '.join(others)}"
            )
        return self


HEAT_PIPE_K = 50000.0  # W/(m K): Flow Simulation's heat pipe (its help, t/5x.html)


class HeatPipeChoice(_Strict):
    """A heat pipe (Flow Simulation's, its help "Heat Pipes", t/5x.html, and "Create a Heat
    Pipe", t/9c.html): "a solid component of highly conductive material", k 50000 W/(m K),
    with an Effective Thermal Resistance "applied to the heat in surface". Rendered as the
    body's material at ``k_W_per_mK`` and a contact resistance between it and the bodies
    at its heat-in faces (``heat_in``), R'' = R x their contact area in all; its other
    contacts (the heat-out faces) are perfect."""

    body: str
    heat_in: Annotated[list[str], Field(min_length=1)]
    R_K_per_W: Annotated[float, Field(ge=0)] = 0.0
    k_W_per_mK: Positive = HEAT_PIPE_K
    note: str = ""

    @model_validator(mode="after")
    def _not_itself(self):
        if self.body in self.heat_in:
            raise ValueError(f"heat_in: {self.body} is the heat pipe itself")
        if len(set(self.heat_in)) != len(self.heat_in):
            raise ValueError("heat_in: a body twice")
        return self


class EquationGoal(_Strict):
    """A goal worked out from outputs (Flow Simulation's equation goal): the add-in
    evaluates it from the results; not in the config."""

    name: Annotated[str, Field(min_length=1)]
    expression: Annotated[str, Field(min_length=1)]
    unit: str = ""  # K, W, ... (K: shown in degC)


class ContactChoice(_Strict):
    """A thermal resistance between two touching bodies: R in K/W across the contact
    (as Flow Simulation takes it; the config gets R x the contact area found on the
    bodies), or R'' in m2K/W."""

    between: tuple[str, str]
    R_K_per_W: Positive | None = None
    R_m2K_per_W: Positive | None = None
    note: str = ""

    @model_validator(mode="after")
    def _one(self):
        if (self.R_K_per_W is None) == (self.R_m2K_per_W is None):
            raise ValueError("give R_K_per_W or R_m2K_per_W (one of them)")
        return self


DomainFace = Literal["x-", "x+", "y-", "y+", "z-", "z+"]
DOMAIN_FACES: tuple[str, ...] = ("x-", "x+", "y-", "y+", "z-", "z+")


class MountingChoice(_Strict):
    """A domain face the bodies stand on: a still, adiabatic wall at the bodies' extent
    on that side (Flow Simulation: an insulating solid there)."""

    face: DomainFace
    emissivity: Fraction | None = None


class BoundaryChoice(_Strict):
    """A domain face's condition where the domain is (not moved to the bodies, unlike
    `mounting`): open to the ambient air (the default for a face not listed; Flow
    Simulation's Environment Pressure), a still wall, adiabatic or at a temperature, or
    (cht-steady 0.23.0) an inlet blowing air in at a speed or a mass flow (Flow
    Simulation's Inlet Velocity / Inlet Mass Flow) and T_degC (None: ambient), or (0.24.0)
    an external inlet fan drawing ambient air in along a fan curve (Flow Simulation's
    External Inlet Fan). An open face or a fan may carry a perforated plate (0.25.0; Flow
    Simulation's Perforated Plate with Complex holes): its loss coefficient."""

    type: Literal["open", "wall", "inlet", "fan"]
    T_degC: float | None = None  # wall: None is adiabatic; inlet: None is ambient
    velocity_m_per_s: Positive | None = None  # inlet: normal to the face, into the domain
    mass_flow_kg_per_s: Positive | None = None  # inlet: through the whole face
    # fan: (volume flow m3/s, total pressure rise Pa) points, from no flow, flows rising
    curve_m3_per_s_Pa: list[tuple[float, float]] | None = None
    emissivity: Fraction | None = None  # wall, with radiation (None: the default)
    # wall: a heat transfer coefficient to an outside fluid at T_degC (Flow Simulation's
    # outer wall; cht-steady 0.22.0's convective domain face)
    h_W_per_m2K: Positive | None = None
    # open or fan: a perforated plate's loss coefficient, dp = K rho U^2 / 2 (0.25.0)
    perforated_loss_coefficient: Positive | None = None
    note: str = ""

    @model_validator(mode="after")
    def _open_takes_nothing(self):
        if self.type == "open" and (
            self.T_degC is not None or self.emissivity is not None or self.h_W_per_m2K is not None
        ):
            raise ValueError(
                "an open face takes no T_degC, emissivity or h_W_per_m2K (still ambient air)"
            )
        inlet = (self.velocity_m_per_s, self.mass_flow_kg_per_s)
        if self.type == "inlet":
            if sum(x is not None for x in inlet) != 1:
                raise ValueError("an inlet takes one of velocity_m_per_s and mass_flow_kg_per_s")
            if self.emissivity is not None or self.h_W_per_m2K is not None:
                raise ValueError("an inlet takes no emissivity or h_W_per_m2K")
        elif any(x is not None for x in inlet):
            raise ValueError("velocity_m_per_s and mass_flow_kg_per_s are for an inlet")
        if self.type == "fan":
            if self.curve_m3_per_s_Pa is None:
                raise ValueError("a fan takes curve_m3_per_s_Pa, its fan curve")
            if self.T_degC is not None or self.emissivity is not None:
                raise ValueError("a fan takes no T_degC or emissivity (it draws ambient air in)")
        elif self.curve_m3_per_s_Pa is not None:
            raise ValueError("curve_m3_per_s_Pa is for a fan")
        if self.perforated_loss_coefficient is not None and self.type not in ("open", "fan"):
            raise ValueError("perforated_loss_coefficient is for an open face or a fan")
        if self.h_W_per_m2K is not None and self.T_degC is None:
            raise ValueError("h_W_per_m2K needs T_degC, the outside fluid's temperature")
        if self.T_degC is not None and self.T_degC <= -273.15:
            raise ValueError("T_degC must be above absolute zero")
        return self


class DomainChoice(_Strict):
    """The box the air fills, instead of one model length around and two above."""

    min_m: tuple[float, float, float]
    max_m: tuple[float, float, float]

    @model_validator(mode="after")
    def _ordered(self):
        if not all(a < b for a, b in zip(self.min_m, self.max_m, strict=True)):
            raise ValueError("min_m must be below max_m on every axis")
        return self


class Choices(_Strict):
    foamtools_choices: Literal[1] = 1
    title: str | None = None  # the study's name in the add-in (several per configuration)
    description: str | None = None
    exclude: list[str] = []
    gravity: str = "-y"  # the way down
    ambient_degC: float = 25.0
    radiation: bool = False  # fvDOM: every solid needs an emissivity
    default_emissivity: Fraction | None = None  # for bodies with none of their own
    internal_air: Literal["fluid", "solid", "void"] = "fluid"
    mounting: MountingChoice | None = None
    boundaries: dict[DomainFace, BoundaryChoice] = {}  # domain faces not listed: open
    domain: DomainChoice | None = None
    materials: dict[Name, MaterialChoice] = {}
    surfaces: dict[SurfaceName, Fraction] = {}  # named emissivities
    bodies: dict[str, BodyChoice] = {}
    faces: list[FaceChoice] = []  # faces with their own emissivity, over their body's
    sources: dict[Name, SourceChoice] = {}  # surface heat sources, by name
    surface_goals: dict[Name, SurfaceGoalChoice] = {}  # goals on faces, by name
    components: dict[Name, ComponentChoice] = {}  # two-resistor components, by name
    outer_walls: dict[Name, OuterWallChoice] = {}  # faces cooled from outside, by name
    heat_pipes: dict[Name, HeatPipeChoice] = {}  # heat pipes, by name
    plots: bool = True  # three planes through the body with the most heat (foamtools plot)
    contacts: list[ContactChoice] = []
    background_cell_size_m: Positive | None = None
    max_cells: Annotated[int, Field(gt=0)] = 5_000_000
    iterations: Annotated[int, Field(gt=0)] = 4000
    processes: Annotated[int, Field(gt=1)] | None = None  # None: serial
    goals: list[str] = []  # outputs to show first (names or globs); not in the config
    equation_goals: list[EquationGoal] = []  # not in the config

    @model_validator(mode="after")
    def _inlets_without_radiation(self):
        inlets = [f for f, b in self.boundaries.items() if b.type in ("inlet", "fan")]
        if self.radiation and inlets:
            raise ValueError(f"boundaries.{inlets[0]}: inlets aren't supported with radiation yet")
        return self

    @model_validator(mode="after")
    def _convective_without_radiation(self):
        cooled = [f for f, b in self.boundaries.items() if b.h_W_per_m2K is not None]
        if self.radiation and cooled:
            raise ValueError(
                f"boundaries.{cooled[0]}.h_W_per_m2K: a domain face with a heat transfer "
                "coefficient isn't supported with radiation yet"
            )
        return self

    def domain_condition(self, face: str) -> str:
        """'mounting', 'open', 'wall', 'inlet' or 'fan': what a domain face is."""
        if self.mounting is not None and self.mounting.face == face:
            return "mounting"
        b = self.boundaries.get(face)  # type: ignore[call-overload]
        return "open" if b is None else b.type

    @model_validator(mode="after")
    def _surface_goal_names(self):
        seen: dict[str, str] = {}
        for name in self.surface_goals:
            other = seen.setdefault(name.lower(), name)
            if other != name:
                raise ValueError(
                    f"surface_goals.{name}: named like {other} (outputs are in lower case)"
                )
        return self

    @model_validator(mode="after")
    def _heat_pipes(self):
        seen: dict[str, str] = {}
        comps = {comp.body: name for name, comp in self.components.items()}
        for name, hp in self.heat_pipes.items():
            other = seen.setdefault(hp.body, name)
            if other != name:
                raise ValueError(f"heat_pipes.{name}: {hp.body} is already the heat pipe {other}")
            if hp.body in comps:
                raise ValueError(
                    f"heat_pipes.{name}: {hp.body} is the two-resistor component {comps[hp.body]}"
                )
            bc = self.bodies.get(hp.body)
            if bc is not None and bc.material:
                raise ValueError(
                    f"heat_pipes.{name}: bodies.{hp.body}.material: a heat pipe's material is "
                    "its own (k_W_per_mK)"
                )
            for cc in self.contacts:
                if hp.body in cc.between and set(cc.between) & set(hp.heat_in):
                    raise ValueError(
                        f"contacts {cc.between[0]}-{cc.between[1]}: the heat pipe {name}'s "
                        "heat-in contact: its R_K_per_W is the Effective Thermal Resistance"
                    )
        return self

    @model_validator(mode="after")
    def _one_component_per_body(self):
        seen: dict[str, str] = {}
        lower: dict[str, str] = {}
        for name, comp in self.components.items():
            other = seen.setdefault(comp.body, name)
            if other != name:
                raise ValueError(f"components.{name}: {comp.body} is already {other}")
            other = lower.setdefault(name.lower(), name)
            if other != name:
                raise ValueError(
                    f"components.{name}: named like {other} (groups are in lower case)"
                )
            for cc in self.contacts:
                if comp.body in cc.between:
                    raise ValueError(
                        f"contacts {cc.between[0]}-{cc.between[1]}: {comp.body} is the "
                        f"component {name}; its theta_jc/theta_jb are its resistances"
                    )
        return self

    @model_validator(mode="after")
    def _boundaries(self):
        if self.mounting is not None and self.mounting.face in self.boundaries:
            raise ValueError(
                f"boundaries.{self.mounting.face}: it is the mounting face (a wall at the "
                "bodies): give its emissivity under mounting"
            )
        if all(self.domain_condition(f) != "open" for f in DOMAIN_FACES):
            raise ValueError(
                "boundaries: no domain face is open; the air around the bodies needs one "
                "(still ambient air) for its pressure"
            )
        return self

    @model_validator(mode="after")
    def _surfaces_named(self):
        for key, b in self.bodies.items():
            if b.surface is not None and b.surface not in self.surfaces:
                raise ValueError(f"bodies.{key}.surface {b.surface!r}: not one of surfaces")
        for i, f in enumerate(self.faces):
            if f.surface is not None and f.surface not in self.surfaces:
                raise ValueError(f"faces.{i}.surface {f.surface!r}: not one of surfaces")
        return self

    @field_validator("gravity")
    @classmethod
    def _gravity(cls, v: str) -> str:
        from foamtools.geometry.draft import gravity_vector

        gravity_vector(v)  # raises with the message
        return v.strip().lower()


def read_choices(path: Path) -> Choices:
    """The choices file, or a RecipeError naming the key that's wrong."""
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError) as exc:
        raise RecipeError(f"{path}: can't read it ({exc})") from None
    except json.JSONDecodeError as exc:
        raise RecipeError(f"{path}: not JSON ({exc})") from None
    try:
        return Choices.model_validate(doc)
    except ValidationError as exc:
        lines = []
        for e in exc.errors():
            where = ".".join(str(x) for x in e["loc"] if not str(x).startswith("function-"))
            lines.append(f"{path}: {where or '(top)'}: {e['msg']}")
        raise RecipeError("\n".join(lines)) from None
