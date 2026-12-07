"""Results: read a case's outputs, compare them with references, check balances."""

from foamtools.results.compare import compare, energy_balance, evaluate
from foamtools.results.read import read_outputs

__all__ = ["compare", "energy_balance", "evaluate", "read_outputs"]
