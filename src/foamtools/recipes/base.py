"""The contract every recipe follows. The rules are in docs/adding-a-recipe.md.

A recipe subclasses :class:`Recipe`, sets the class attributes, implements
:meth:`Recipe.build` and :meth:`Recipe.outputs`, and registers itself with
:func:`register`. Callers use :meth:`Recipe.generate`, which validates the config,
creates the case directory, calls ``build`` and writes ``foamtools.json``.
"""

from __future__ import annotations

import shutil
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

from pydantic import BaseModel, ValidationError

from foamtools.provenance import build_provenance, write_provenance


class RecipeError(Exception):
    """A config or case problem the user can fix. Messages name the YAML key."""


def validate_model(model: type[BaseModel], raw: dict[str, Any], what: str) -> BaseModel:
    """Validate ``raw`` against ``model``; on failure, list every problem by YAML key."""
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        lines = [f"Invalid config for {what}:"]
        for err in exc.errors():
            key = ".".join(str(p) for p in err["loc"])
            msg = str(err["msg"]).removeprefix("Value error, ")
            for line in msg.splitlines():
                lines.append(f"  {key}: {line}" if key else f"  {line}")
        raise RecipeError("\n".join(lines)) from None


@dataclass(frozen=True)
class Output:
    """One quantity a recipe guarantees its cases will report.

    ``file`` is relative to the case's ``postProcessing/`` directory and ``column`` is
    the column to read in it, so results can be read without per-case code.
    """

    name: str  # stable id, e.g. "T_max_heater"
    quantity: str  # "temperature", "heat_flow", ...
    unit: str  # SI: "K", "W", "Pa", ...
    function_object: str  # function-object name in controlDict
    file: str  # e.g. "heater/T_heater/0/volFieldValue.dat"
    column: str  # e.g. "max(T)"
    region: str | None = None
    patch: str | None = None
    # A patch that may have no faces after meshing (an stl-mode domain face lying
    # entirely outside the fluid): its output may be missing. ``missing_value`` is then
    # used if given (a patch with no faces carries no heat), else the output is omitted.
    optional: bool = False
    missing_value: float | None = None
    # A sum of other outputs (by name) instead of a file: a domain boundary's heat flow
    # when several regions touch it. ``file`` and ``column`` are then unused.
    parts: tuple[str, ...] = ()
    # Multiplies the value read from the file: -1 turns an outward flow into the
    # inward convention of Q outputs.
    scale: float = 1.0
    # Transient runs: report the column's mean rate of change over the averaging
    # window (unit per second) instead of its mean (dTdt_<region>, for heat stored).
    rate: bool = False
    # Steady runs: report the mean of the rows over the last write interval instead of
    # the last row (flows through open faces, which swing with a buoyant plume from one
    # iteration to the next). Its drift is that mean against its first half's.
    steady_mean: bool = False


class Recipe(ABC):
    """Base class for recipes. Subclasses set every ``ClassVar`` below."""

    name: ClassVar[str]  # "cht-steady"
    version: ClassVar[str]  # bump whenever generated output changes
    solver: ClassVar[str]  # "chtMultiRegionSimpleFoam"
    base_tutorial: ClassVar[str]  # path under $FOAM_TUTORIALS (v2512)
    Config: ClassVar[type[BaseModel]]

    _REQUIRED: ClassVar[tuple[str, ...]] = (
        "name",
        "version",
        "solver",
        "base_tutorial",
        "Config",
    )

    # -- to implement -------------------------------------------------------------

    @abstractmethod
    def build(self, cfg: BaseModel, case_dir: Path) -> None:
        """Write a complete case into ``case_dir`` (which exists and is empty).

        Must be deterministic: same ``cfg`` and recipe version, identical files.
        """

    @abstractmethod
    def outputs(self, cfg: BaseModel) -> list[Output]:
        """Quantities the case will report, with units and where to find them."""

    def solver_for(self, cfg: BaseModel) -> str:
        """The solver a case built from ``cfg`` runs (its log is log.<solver>).
        ``solver`` unless the recipe has several modes."""
        return self.solver

    def input_files(self, cfg: BaseModel) -> list[str]:
        """Files the config names, relative to the config file (STL surfaces).
        ``build`` finds them under ``self.source_dir``; provenance records their hashes."""
        return []

    source_dir: Path | None = None  # set by generate(): the config file's folder

    def source(self, relative: str) -> Path:
        """An input file named in the config, resolved against the config's folder."""
        if self.source_dir is None:
            raise RecipeError(
                f"{self.name}: this config names files ({relative}); "
                "build it from a config file so they can be found"
            )
        return self.source_dir / relative

    # -- provided -----------------------------------------------------------------

    def validate(self, raw: dict[str, Any]) -> BaseModel:
        """Turn raw YAML data into the recipe's config, or raise RecipeError."""
        return validate_model(self.Config, raw, f"recipe '{self.name}'")

    def generate(
        self,
        raw: dict[str, Any],
        case_dir: Path,
        *,
        overwrite: bool = False,
        git: dict[str, Any] | None = None,
        base_dir: Path | None = None,
    ) -> Path:
        """Validate ``raw``, build the case into ``case_dir`` and write provenance.

        Refuses to touch an existing directory unless ``overwrite`` is set, in which
        case the old directory is removed first (generated cases are disposable).
        A failed build leaves no partial case behind.
        """
        cfg = self.validate(raw)
        case_dir = Path(case_dir)
        if case_dir.exists():
            if not overwrite:
                raise RecipeError(
                    f"{case_dir} already exists. Generated cases are disposable: "
                    "pass overwrite=True (or --overwrite) to regenerate it."
                )
            if not case_dir.is_dir() or (
                any(case_dir.iterdir()) and not (case_dir / "foamtools.json").is_file()
            ):
                raise RecipeError(
                    f"{case_dir} isn't a case foamtools built (no foamtools.json), so "
                    "--overwrite won't delete it: move it or build under another name"
                )
            shutil.rmtree(case_dir)
        case_dir.mkdir(parents=True)
        self.source_dir = Path(base_dir) if base_dir is not None else None
        try:
            self.build(cfg, case_dir)
            inputs = {rel: _sha256(self.source(rel)) for rel in self.input_files(cfg)}
            record = build_provenance(
                recipe_name=self.name,
                recipe_version=self.version,
                solver=self.solver_for(cfg),
                base_tutorial=self.base_tutorial,
                config=cfg.model_dump(mode="json"),
                git=git,
                inputs=inputs,
            )
            write_provenance(case_dir, record)
        except Exception:
            shutil.rmtree(case_dir, ignore_errors=True)
            raise
        return case_dir

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        # ABCMeta sets __abstractmethods__ only after __init_subclass__ runs, so work
        # out here whether this class still has abstract methods.
        if any(getattr(getattr(cls, n, None), "__isabstractmethod__", False) for n in dir(cls)):
            return  # still abstract: an intermediate base class
        missing = [a for a in cls._REQUIRED if not hasattr(cls, a)]
        if missing:
            raise TypeError(f"Recipe {cls.__name__} is missing class attributes: {missing}")


_REGISTRY: dict[str, type[Recipe]] = {}


def register(cls: type[Recipe]) -> type[Recipe]:
    """Class decorator: make a recipe available by its ``name``."""
    existing = _REGISTRY.get(cls.name)
    if existing is not None and existing is not cls:
        raise TypeError(f"Recipe name '{cls.name}' is already used by {existing.__name__}")
    _REGISTRY[cls.name] = cls
    return cls


def get_recipe(name: str) -> Recipe:
    """An instance of the recipe registered under ``name``."""
    try:
        return _REGISTRY[name]()
    except KeyError:
        known = ", ".join(sorted(_REGISTRY)) or "none yet"
        raise RecipeError(f"Unknown recipe '{name}'. Available: {known}") from None


def available_recipes() -> dict[str, type[Recipe]]:
    """All registered recipes, by name."""
    return dict(sorted(_REGISTRY.items()))


def _sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
