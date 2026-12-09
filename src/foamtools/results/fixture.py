"""Trim a finished case into a small test fixture.

Keeps ``foamtools.json`` and, from every postProcessing .dat file, the header lines,
the rows at write times (multiples of the write interval), all rows at the final
time and the row one write interval before it (a run the settle watcher stopped ends
between write times; verify measures drift against that row). That is enough for
``verify`` to re-check the result and its drift over the last write interval, at a
few kilobytes per case. Files read as steady means (``mean_files``: flows through open
faces) also keep every row of their last write interval, so their means over it and
over its first half come out as from the full run.

Cut plots (``postProcessing/plots_<region>/<time>/*.vtk``, cht-steady 0.19.0) are kept
as they are, the last time only: a few kilobytes on a small case.

Transient runs (``window`` given) keep the row at or before the window's start and
replace the rows inside the window by at most about MAX_WINDOW_TIMES rows, each the
time-step-weighted mean of the rows it replaces, written at the last of their times.
Window means then come out as from the full run, and the rows at the window's start,
midpoint (verify's first half) and end are kept as they were, so rates do too.
"""

from __future__ import annotations

import shutil
from fnmatch import fnmatchcase
from pathlib import Path

from foamtools.recipes.base import RecipeError

MAX_WINDOW_TIMES = 400


def trim_case(
    case: Path,
    out: Path,
    write_every: float,
    window: tuple[float, float] | None = None,
    mean_files: list[str] | tuple[str, ...] = (),
) -> list[Path]:
    """Write the fixture to ``out`` (must not exist). Returns the files written."""
    case, out = Path(case), Path(out)
    if out.exists():
        raise RecipeError(f"{out} exists; choose a new folder")
    dats = sorted((case / "postProcessing").rglob("*.dat"))
    if not dats:
        raise RecipeError(f"{case}: no postProcessing .dat files")
    out.mkdir(parents=True)
    written = [out / "foamtools.json"]
    shutil.copyfile(case / "foamtools.json", written[0])
    for log in sorted(case.glob("log.checkMesh*")):  # meshed volumes (stl mode)
        shutil.copyfile(log, out / log.name)
        written.append(out / log.name)
    for dat in dats:
        lines = dat.read_text(encoding="utf-8").splitlines()
        data = [ln for ln in lines if ln.strip() and not ln.startswith("#")]
        final = data[-1].split()[0] if data else None
        if window is not None:
            kept = [ln for ln in lines if ln.startswith("#")] + _window_rows(data, window)
        else:
            extra = _drift_reference([ln.split()[0] for ln in data], write_every)
            rel = "/" + dat.relative_to(case / "postProcessing").as_posix()
            tail = final is not None and any(
                fnmatchcase(rel, "/" + f.removeprefix("/")) for f in mean_files
            )
            since = float(final) - write_every if tail and final is not None else None
            kept = [
                ln
                for ln in lines
                if ln.startswith("#")
                or (
                    ln.strip()
                    and (
                        ln.split()[0] == extra
                        or _keep(ln.split()[0], final, write_every)
                        or (since is not None and float(ln.split()[0]) > since + 1e-9)
                    )
                )
            ]
        target = out / dat.relative_to(case)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")  # LF on Windows
        written.append(target)
    for folder in sorted((case / "postProcessing").glob("plots_*"), key=lambda p: p.name):
        times = [t for t in folder.iterdir() if t.is_dir() and _is_number(t.name)]
        if not times:
            continue
        last = max(times, key=lambda t: float(t.name))
        for vtk in sorted(last.glob("*.vtk"), key=lambda p: p.name):
            target = out / vtk.relative_to(case)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(vtk, target)
            written.append(target)
    return written


def _is_number(name: str) -> bool:
    try:
        float(name)
    except ValueError:
        return False
    return True


def _window_rows(data: list[str], window: tuple[float, float]) -> list[str]:
    """The data rows a transient fixture keeps (see the module docstring). Rows sharing
    a time (wallHeatFlux: one per patch) are averaged position by position."""
    start, end = window
    eps = 1e-9 * max(abs(end), 1.0)
    times: list[float] = []
    groups: dict[float, list[list[str]]] = {}
    for ln in data:
        t = float(ln.split()[0])
        if t > end + eps:
            break
        if t not in groups:
            times.append(t)
            groups[t] = []
        groups[t].append(ln.split())
    before = [t for t in times if t <= start + eps]
    inside = [t for t in times if t > start + eps]
    if not inside:
        return [_line(groups[before[-1]])] if before else []
    out = [_line(groups[before[-1]])] if before else []
    prev = before[-1] if before else inside[0]
    mid = prev + 0.5 * (inside[-1] - prev)
    at_mid = [t for t in inside if t <= mid + eps]
    exact = {inside[-1], *at_mid[-1:]}  # kept raw: rates need their values
    size = max(1, -(-len(inside) // MAX_WINDOW_TIMES))
    block: list[float] = []
    for t in inside:
        if t in exact:
            if block:
                out.append(_mean_row(block, groups, prev))
                prev = block[-1]
                block = []
            out.append(_line(groups[t]))
            prev = t
            continue
        block.append(t)
        if len(block) == size:
            out.append(_mean_row(block, groups, prev))
            prev = block[-1]
            block = []
    return out


def _line(rows: list[list[str]]) -> str:
    return "\n".join("\t".join(r) for r in rows)


def _mean_row(block: list[float], groups: dict[float, list[list[str]]], prev: float) -> str:
    """One row at the block's last time holding each value's step-weighted mean."""
    last = groups[block[-1]]
    total = block[-1] - prev
    out = []
    for k, template in enumerate(last):
        row = [template[0]]
        for c, token in enumerate(template[1:], start=1):
            try:
                float(token)
            except ValueError:
                row.append(token)  # a patch name
                continue
            acc, tp = 0.0, prev
            for t in block:
                acc += (t - tp) * float(groups[t][k][c])
                tp = t
            row.append(repr(acc / total))
        out.append(row)
    return _line(out)


def _keep(time: str, final: str | None, every: float) -> bool:
    if time == final:
        return True
    t = float(time)
    return t > 0 and abs(t / every - round(t / every)) < 1e-9


def _drift_reference(times: list[str], every: float) -> str | None:
    """The time verify compares the final row with: the last row at or before
    (final - every), as read.read_earlier picks it."""
    if not times:
        return None
    target = float(times[-1]) - every
    earlier = [t for t in times if float(t) <= target + 1e-9]
    return earlier[-1] if earlier and target > 0 else None
