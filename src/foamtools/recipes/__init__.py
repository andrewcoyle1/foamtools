"""Recipes: one per kind of case. See docs/adding-a-recipe.md."""

# Built-in recipes register themselves on import.
from foamtools.recipes import cht_steady  # noqa: E402, F401
from foamtools.recipes.base import (
    Output,
    Recipe,
    RecipeError,
    available_recipes,
    get_recipe,
    register,
)

__all__ = ["Output", "Recipe", "RecipeError", "available_recipes", "get_recipe", "register"]
