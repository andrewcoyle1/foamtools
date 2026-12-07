"""Steady conjugate heat transfer (chtMultiRegionSimpleFoam). See README.md."""

from foamtools.recipes.cht_steady.recipe import ChtSteady
from foamtools.recipes.cht_steady.schema import ChtSteadyConfig

__all__ = ["ChtSteady", "ChtSteadyConfig"]
