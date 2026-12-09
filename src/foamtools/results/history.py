"""Goal histories: each output's value at every iteration (or time) its function object
wrote, as Flow Simulation's Goal Plot shows its goals while a run converges.

A history is the output's column read row by row from its postProcessing/ file, with the
output's scale, pieces summed per row (an interface and its face groups' shares) and
sums (``parts``) added where every part has a row. Heat flows are written every
iteration only when the run stops itself (``stop_when_settled``: wallHeatFlux runs every
step); otherwise only at write times.

The settle limit of an output is what the settle watcher (``system/settle``) holds it
to: its range over the last ``window`` iterations below the limit. An output the watcher
doesn't follow (fixed by its condition, an interface, a run that doesn't stop itself)
has none.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

from foamtools.recipes.base import Output, RecipeError
from foamtools.results.read import _rows, dat_files

MAX_POINTS = 2000  # a series longer than this is thinned, its last window kept whole


@dataclass
class History:
    name: str
    unit: str
    quantity: str
    times: list[float]
    values: list[float]
    limit: float | None = None  # the settle watcher's, or None
    mean: bool = False  # settled on its half-window means, not its range
    thinned: int = 1  # every n-th row kept before the last window

    def _picked(self, window: int | None) -> list[tuple[float, float]]:
        if not window or not self.times:
            return []
        start = self.times[-1] - window
        return [(t, v) for t, v in zip(self.times, self.values, strict=True) if t > start]

    def last_window(self, window: int | None) -> tuple[float, float] | None:
        """(min, max) over the last ``window`` iterations, None without a window."""
        picked = [v for _, v in self._picked(window)]
        return (min(picked), max(picked)) if picked else None

    def averaged(self, window: int | None) -> float | None:
        """The mean over the last ``window`` iterations (Flow Simulation's Averaged Value)."""
        picked = [v for _, v in self._picked(window)]
        return sum(picked) / len(picked) if picked else None

    def delta(self, window: int | None) -> float | None:
        """What the settle watcher compares with the limit (foam-remote.sh settle_check):
        the range over the last ``window`` iterations, or with ``mean`` the difference
        between the means of its two halves. None when the run is shorter than a window.
        On a thinned series, from the rows kept."""
        picked = self._picked(window)
        if not picked or self.times[0] > self.times[-1] - window:  # type: ignore[operator]
            return None
        values = [v for _, v in picked]
        if not self.mean:
            return max(values) - min(values)
        half = self.times[-1] - window / 2  # type: ignore[operator]
        first = [v for t, v in picked if t <= half]
        second = [v for t, v in picked if t > half]
        if not first or not second:
            return max(values) - min(values)
        return abs(sum(second) / len(second) - sum(first) / len(first))


@dataclass
class Settle:
    window: int | None = None
    lines: list[tuple[str, str, float, bool]] = field(
        default_factory=list
    )  # file, patch, limit, mean


def read_settle(case: Path) -> Settle:
    """system/settle as the watcher reads it (empty if the case doesn't stop itself)."""
    path = Path(case) / "system" / "settle"
    found = Settle()
    if not path.is_file():
        return found
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        words = line.split()
        if not words or words[0].startswith("#"):
            continue
        if words[0] == "window" and len(words) > 1:
            found.window = int(float(words[1]))
        elif len(words) >= 4:
            try:
                limit = float(words[3])
            except ValueError:
                continue
            found.lines.append((words[0], words[1], limit, "mean" in words[4:]))
    return found


def _limit(o: Output, settle: Settle) -> tuple[float | None, bool]:
    if not o.function_object or o.region is None:
        return None, False
    folder = f"postProcessing/{o.region}/{o.function_object}/0/"
    patches = {"-"} if o.quantity != "heat_flow" else {o.patch, *o.pieces}
    for file, patch, limit, mean in settle.lines:
        if file.startswith(folder) and patch in patches:
            return limit, mean
    return None, False


def _thin(times: list[float], values: list[float], window: int | None, most: int):
    """Every n-th point (and the last window whole) when there are more than ``most``."""
    if len(times) <= most:
        return times, values, 1
    keep_from = times[-1] - (window or 0)
    n = math.ceil(len(times) / most)
    picked = [i for i, t in enumerate(times) if i % n == 0 or t > keep_from or i == len(times) - 1]
    return [times[i] for i in picked], [values[i] for i in picked], n


def read_histories(
    case: Path,
    outputs: list[Output],
    only: list[str] | None = None,
    most: int = MAX_POINTS,
) -> tuple[dict[str, History], Settle]:
    """({output: History}, the case's settle settings) for every output with a file
    (``only``: names or globs). Optional outputs with no file are left out; a required
    one with none stops with the reason, as read_outputs does."""
    settle = read_settle(case)
    files = dat_files(case)
    found: dict[str, History] = {}
    for o in outputs:
        if o.parts or o.file.startswith("log.") or not o.function_object:
            continue
        try:
            _, rows, col = _rows(case, o, files)
        except RecipeError:
            if o.optional:
                continue
            raise
        times = [float(r[0]) for r in rows]
        values = [o.scale * float(r[col]) for r in rows]
        limit, mean = _limit(o, settle)
        found[o.name] = History(o.name, o.unit, o.quantity, times, values, limit, mean)
    by_name = {o.name: o for o in outputs}
    for o in outputs:  # sums: where every part present has a row (absent parts: 0 W)
        if not o.parts:
            continue
        present = [p for p in o.parts if p in found]
        lost = [p for p in o.parts if p not in found]
        if not present or any(by_name[p].missing_value is None for p in lost if p in by_name):
            continue
        series = [dict(zip(found[p].times, found[p].values, strict=True)) for p in present]
        common = sorted(set.intersection(*(set(s) for s in series)))
        if not common:
            continue
        first = found[present[0]]
        limits = [found[p].limit for p in present]
        found[o.name] = History(
            o.name, o.unit, o.quantity, common, [sum(s[t] for s in series) for t in common],
            # the watcher holds each part to its limit: the sum moves by at most their sum
            limit=sum(limits) if all(x is not None for x in limits) else None,  # type: ignore[arg-type]
            mean=first.mean,
        )  # fmt: skip
    if only:
        found = {n: h for n, h in found.items() if any(fnmatchcase(n, g) for g in only)}
    for h in found.values():
        h.times, h.values, h.thinned = _thin(h.times, h.values, settle.window, most)
    return found, settle


def histories_json(case: Path, histories: dict[str, History], settle: Settle) -> dict:
    """The histories as the SOLIDWORKS add-in's Goal plots read them."""
    rows = []
    for h in histories.values():
        span = h.last_window(settle.window)
        rows.append({
            "name": h.name, "unit": h.unit, "quantity": h.quantity,
            "limit": h.limit, "mean": h.mean, "thinned": h.thinned,
            "last_window": list(span) if span else None,
            "averaged": h.averaged(settle.window), "delta": h.delta(settle.window),
            "iterations": h.times, "values": h.values,
        })  # fmt: skip
    return {
        "foamtools_history": 1,
        "case": Path(case).resolve().name,
        "window": settle.window,
        "outputs": rows,
    }
