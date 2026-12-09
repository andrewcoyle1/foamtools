"""Read a finished case's declared outputs from its postProcessing/ files.

Function-object .dat files are whitespace-separated tables whose last comment line
names the columns. A value is the last row's entry in the output's column; for
outputs with a ``patch`` in a file that has a ``patch`` column (wallHeatFlux), the
last row for that patch.

Transient runs pass a ``window`` (start, end) in seconds: a value is then its mean
over the window, each row weighted by its time step (the row at time t_i holds the
value over the step (t_i-1, t_i], as implicit Euler integrates it), so the mean heat
flows and the change in stored heat balance exactly as the solver's own budget does.
A ``rate`` output is (last value - value at the window start) / elapsed time.

Steady runs pass ``mean_over`` (the write interval): a ``steady_mean`` output is then
the plain mean of its rows over the last ``mean_over`` iterations, (last - mean_over,
last], and its earlier value the mean over that interval's first half, so measured -
earlier is half the change between the halves, as for transient windows. Both halves
lie in the interval the settle watcher found settled.
"""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
from functools import lru_cache
from pathlib import Path

from foamtools.recipes.base import Output, RecipeError


@dataclass(frozen=True)
class Table:
    columns: list[str]
    rows: list[list[str]]


def read_dat(path: Path) -> Table:
    """Parse an OpenFOAM function-object .dat file (tab or space separated)."""
    st = Path(path).stat()
    return _read_dat(str(path), st.st_mtime_ns, st.st_size)


@lru_cache(maxsize=256)
def _read_dat(path_str: str, _mtime_ns: int, _size: int) -> Table:
    path = Path(path_str)
    header: list[str] = []
    rows: list[list[str]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("#"):
            fields = line[1:].split("\t") if "\t" in line else line[1:].split()
            fields = [f.strip() for f in fields if f.strip()]
            if fields and fields[0] == "Time":
                header = fields
        elif line.strip():
            rows.append(line.split())
    if not header:
        raise RecipeError(f"{path}: no column header ('# Time ...') found")
    return Table(header, rows)


def dat_files(case_dir: Path) -> list[tuple[str, Path]]:
    """Every .dat file under postProcessing/, as ("/relative/posix/path", path)."""
    root = Path(case_dir) / "postProcessing"
    return [("/" + p.relative_to(root).as_posix(), p) for p in root.rglob("*.dat")]


def find_file(case_dir: Path, pattern: str, files: list[tuple[str, Path]] | None = None) -> Path:
    """The single file matching ``pattern`` under postProcessing/ (newest if several).

    ``files`` is a listing from dat_files(), so one search serves many outputs."""
    files = dat_files(case_dir) if files is None else files
    glob = "/" + pattern.removeprefix("/")
    matches = sorted(
        (p for rel, p in files if fnmatchcase(rel, glob)), key=lambda p: p.stat().st_mtime
    )
    if not matches:
        raise RecipeError(f"no postProcessing file matches {pattern} in {case_dir}")
    return matches[-1]


def _rows(
    case_dir: Path, output: Output, files: list[tuple[str, Path]] | None = None
) -> tuple[Path, list[list[str]], int]:
    """(file, data rows for this output, value column index)."""
    path = find_file(case_dir, output.file, files)
    table = read_dat(path)
    if output.column not in table.columns:
        raise RecipeError(f"{path}: no column {output.column!r} (has {table.columns})")
    col = table.columns.index(output.column)
    rows = table.rows
    if output.patch is not None and "patch" in table.columns:
        pcol = table.columns.index("patch")
        if output.pieces:
            rows = _summed(rows, pcol, col, {output.patch, *output.pieces})
        else:
            rows = [r for r in rows if r[pcol] == output.patch]
        if not rows:
            raise RecipeError(f"{path}: no rows for patch {output.patch!r}")
    if rows and not _numeric(rows[-1], col):
        rows = rows[:-1]  # a line still being written (pulled while the run went on)
    if not rows:
        raise RecipeError(f"{path}: no data rows")
    bad = next((r for r in rows if not _numeric(r, col)), None)
    if bad is not None:
        raise RecipeError(f"{path}: a row that isn't numbers: {' '.join(bad)!r}")
    return path, rows, col


def _summed(rows: list[list[str]], pcol: int, col: int, patches: set[str]) -> list[list[str]]:
    """One row per time: the rows of ``patches`` at that time with their ``col`` values
    added (a surface split over several patches: an interface and its face groups'
    shares of it). A time whose rows aren't all numbers keeps a non-numeric value, so a
    half-written last time is dropped as any other."""
    by_time: dict[str, list[str]] = {}
    for r in rows:
        if len(r) <= max(pcol, col) or r[pcol] not in patches:
            continue
        if r[0] not in by_time:
            by_time[r[0]] = list(r)
        else:
            row = by_time[r[0]]
            try:
                row[col] = repr(float(row[col]) + float(r[col]))
            except ValueError:
                row[col] = "-"
    return list(by_time.values())


def _numeric(row: list[str], col: int) -> bool:
    try:
        float(row[0]), float(row[col])
    except (ValueError, IndexError):
        return False
    return True


def read_output(
    case_dir: Path,
    output: Output,
    files: list[tuple[str, Path]] | None = None,
    window: tuple[float, float] | None = None,
    mean_over: float | None = None,
) -> float:
    """Final value of one output, or with ``window`` its mean (or rate) over it."""
    if output.file.startswith("log."):
        return read_log_value(case_dir, output)
    path, rows, col = _rows(case_dir, output, files)
    if window is None and output.steady_mean and mean_over is not None:
        last = float(rows[-1][0])
        return output.scale * _mean_between(rows, col, last - mean_over, last)
    if window is None:
        return output.scale * float(rows[-1][col])
    return output.scale * window_value(path, rows, col, window, output.rate)


def _mean_between(rows: list[list[str]], col: int, start: float, end: float) -> float:
    """Plain mean of the column over the rows with start < time <= end (steady
    iterations count equally). NaN if there are none."""
    eps = 1e-9 * max(abs(end), 1.0)
    picked = [float(r[col]) for r in rows if start + eps < float(r[0]) <= end + eps]
    return sum(picked) / len(picked) if picked else float("nan")


def window_value(
    path: Path, rows: list[list[str]], col: int, window: tuple[float, float], rate: bool
) -> float:
    """Time-step-weighted mean of a column over ``window``, or its mean rate of change
    (see the module docstring). Rows up to the window's end are used; a run stopped
    early is averaged up to where it stopped."""
    start, end = window
    eps = 1e-9 * max(abs(end), 1.0)
    series: list[tuple[float, float]] = []
    for r in rows:
        t = float(r[0])
        if t > end + eps:
            break
        if series and t <= series[-1][0]:  # a restart repeating times: keep the newer
            while series and series[-1][0] >= t:
                series.pop()
        series.append((t, float(r[col])))
    before = [i for i, (t, _) in enumerate(series) if t <= start + eps]
    if not before:
        raise RecipeError(f"{path}: no row at or before the window start {start:g} s")
    i0 = before[-1]
    inside = series[i0:]
    if len(inside) < 2:
        raise RecipeError(f"{path}: no rows inside the window [{start:g}, {end:g}] s")
    t0, v0 = inside[0]
    t1, v1 = inside[-1]
    if rate:
        return (v1 - v0) / (t1 - t0)
    total = sum((t - tp) * v for (tp, _), (t, v) in zip(inside, inside[1:], strict=False))
    return total / (t1 - t0)


def read_log_value(case_dir: Path, output: Output) -> float:
    """A value from an application log, e.g. checkMesh's "Total volume = 8e-06."."""
    path = Path(case_dir) / output.file
    if not path.is_file():
        raise RecipeError(f"{path} not found")
    key = output.column + " = "
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if key in line:
            text = (line.split(key, 1)[1].split() or [""])[0].rstrip(".")
            try:
                return float(text)
            except ValueError:
                raise RecipeError(f"{path}: '{line.strip()}' has no number") from None
    raise RecipeError(f"{path}: no '{output.column}'")


def read_outputs(
    case_dir: Path,
    outputs: list[Output],
    window: tuple[float, float] | None = None,
    mean_over: float | None = None,
) -> dict[str, float]:
    """Final values of all outputs (with ``window``: means over it; with ``mean_over``,
    steady runs: ``steady_mean`` outputs as means over the last ``mean_over``
    iterations), by output name. Optional outputs that are missing take their
    ``missing_value``, or are left out when it's None."""
    files = dat_files(case_dir)
    values: dict[str, float] = {}
    for o in outputs:
        if o.parts:
            continue
        try:
            values[o.name] = read_output(case_dir, o, files, window, mean_over)
        except RecipeError:
            if not o.optional:
                raise
            if o.missing_value is not None:
                values[o.name] = o.missing_value
    return _add_sums(outputs, values)


def absent_outputs(
    case_dir: Path,
    outputs: list[Output],
    window: tuple[float, float] | None = None,
    mean_over: float | None = None,
) -> set[str]:
    """Names of optional outputs the run wrote nothing for: a patch the mesh doesn't
    have (two bodies that don't touch, a domain face outside a region). read_outputs
    gives them their ``missing_value`` (0 W) or leaves them out; tables hide them. A sum
    is absent when all its parts are."""
    files = dat_files(case_dir)
    gone: set[str] = set()
    for o in outputs:
        if o.parts or not o.optional:
            continue
        try:
            read_output(case_dir, o, files, window, mean_over)
        except RecipeError:
            gone.add(o.name)
    for o in outputs:
        if o.parts and all(p in gone for p in o.parts):
            gone.add(o.name)
    return gone


def _add_sums(outputs: list[Output], values: dict[str, float]) -> dict[str, float]:
    for o in outputs:
        if o.parts and all(p in values for p in o.parts):
            values[o.name] = sum(values[p] for p in o.parts)
    return values


def read_earlier(
    case_dir: Path,
    outputs: list[Output],
    back: float,
    window: tuple[float, float] | None = None,
) -> dict[str, float]:
    """Each output's value ``back`` iterations before its last row: the last row at or
    before (last time - back). Outputs with no such row (only one write, or trimmed
    data) are left out.

    With ``window`` (transient): each output's mean over the first half of the window
    instead, so measured - earlier is half the change between the window's halves."""
    files = dat_files(case_dir)
    if window is not None:
        return read_outputs(case_dir, outputs, first_half(case_dir, outputs, window, files))
    found: dict[str, float] = {}
    for o in outputs:
        if o.parts or o.file.startswith("log."):
            continue  # sums are added below; log values have no history
        try:
            _, rows, col = _rows(case_dir, o, files)
        except RecipeError:
            if not o.optional:
                raise
            if o.missing_value is not None:
                found[o.name] = o.missing_value
            continue
        target = float(rows[-1][0]) - back
        if o.steady_mean:  # the mean over the first half of the last write interval
            mean = _mean_between(rows, col, target, target + 0.5 * back)
            if mean == mean and target > 0:  # not NaN: rows there
                found[o.name] = o.scale * mean
            continue
        earlier = [r for r in rows if float(r[0]) <= target + 1e-9]
        if earlier and target > 0:
            found[o.name] = o.scale * float(earlier[-1][col])
    return _add_sums(outputs, found)


def first_half(
    case_dir: Path,
    outputs: list[Output],
    window: tuple[float, float],
    files: list[tuple[str, Path]] | None = None,
) -> tuple[float, float]:
    """The first half of ``window`` as the run covered it (it may have stopped early):
    from the start to midway to the last time the first temperature output reached."""
    first = next(o for o in outputs if o.function_object and not o.file.startswith("log."))
    _, rows, _ = _rows(case_dir, first, files)
    last = min(float(rows[-1][0]), window[1])
    return window[0], window[0] + 0.5 * (last - window[0])


def run_state(case: Path, solver: str) -> tuple[bool | None, str | None]:
    """Whether the solver finished: (True/False, last time step), or (None, None) when
    there's no log (trimmed test data). OpenFOAM ends a completed log with 'End';
    a parallel run adds 'Finalising parallel run' after it."""
    log = Path(case) / f"log.{solver}"
    if not log.is_file():
        return None, None
    last_time = None
    lines: list[str] = []
    with log.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            s = line.strip()
            if s.startswith("Time = "):
                last_time = s.split("=", 1)[1].strip()
            if s:
                lines = [*lines[-1:], s]
    finished = lines[-1:] == ["End"] or lines == ["End", "Finalising parallel run"]
    return finished, last_time
