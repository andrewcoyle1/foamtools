"""Open a case in ParaView (``foamtools paraview <case>``).

A pulled case holds its whole mesh and every written time, so ParaView's own OpenFOAM
reader opens it as it is: it needs only an empty ``<case>.foam`` in the case folder
(cht-steady writes one from 0.20.0; older cases get one here). ParaView starts with a
script that loads every region's cells at the last time and colours them by
temperature in °C (a Calculator, ``T_degC``); everything else (slices, contours,
streamlines, patches) is ParaView's.

``--state <file.pvsm>``: a state saved in ParaView (File > Save State: slices, names,
colours, camera) is loaded instead, its OpenFOAM reader pointed at this case's
``.foam`` (ParaView's own "Choose File Names", ``LoadState(filenames=...)``), then moved
to the case's last time. For cases of the same geometry: slices sit at fixed coordinates
and regions are found by name.

Where ParaView is: ``--paraview``, else ``FOAMTOOLS_PARAVIEW``, else ``paraview`` on
the PATH, else the newest ``C:\\Program Files\\ParaView *\\bin\\paraview.exe`` (the
.msi's place) or ``/Applications/ParaView-*.app`` on a Mac.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from foamtools.recipes.base import RecipeError

# Run by ParaView at start (paraview.simple). {foam} and {name} are filled in. Tried in
# ParaView 6.2.1's pvpython on a pulled two-region case (9 Dec 2026):
# - MeshRegions lists the regions as "/<region>/internalMesh"; a plain "internalMesh" is
#   the unsplit mesh, without T (selected, it stops the calculator: "Undefined symbol T");
# - Createcelltopointfiltereddata is 0 by default: without it no point data, so no T to
#   colour smoothly (1: point T from 50.00 to 62.65 degC, the case's exact end values);
# - GoToLast left the scene at the first of two times: the time is set as well.
STARTUP = """\
# Written by foamtools paraview: open an OpenFOAM case, every region, the last time.
from paraview.simple import *

reader = OpenFOAMReader(registrationName={name!r}, FileName={foam!r})
regions = [m for m in reader.MeshRegions.Available
           if m.startswith("/") and m.endswith("/internalMesh")]
reader.MeshRegions = regions or ["internalMesh"]
reader.Createcelltopointfiltereddata = 1
reader.CellArrays = [a for a in ("T", "U", "p", "p_rgh") if a in reader.CellArrays.Available]
scene = GetAnimationScene()
scene.UpdateAnimationUsingDataTimeSteps()
scene.GoToLast()
try:
    last = reader.TimestepValues[-1]  # a ParaView property: indexable, not a list
except (TypeError, IndexError):
    last = None  # one time (a number) or none: GoToLast is enough
if last is not None:
    scene.AnimationTime = last
    GetTimeKeeper().Time = last
view = GetActiveViewOrCreate("RenderView")
shown = reader
if "T" in reader.CellArrays.Available:
    shown = Calculator(registrationName="T in degC", Input=reader)
    shown.ResultArrayName = "T_degC"
    shown.Function = "T-273.15"
display = Show(shown, view)
if shown is not reader:
    ColorBy(display, ("POINTS", "T_degC"))
    display.RescaleTransferFunctionToDataRange(True, False)
    display.SetScalarBarVisibility(view, True)
view.ResetCamera(False)
Render()
"""

# --state: the saved state on this case. {state}, {reader_name}, {reader_id}, {foam}
# filled in. LoadState(filenames=[{"name", "id", "FileName"}]) as in ParaView 6.2.1's
# paraview/simple/io.py (both keys needed: it refuses an entry without "name"). Tried
# with pvpython 6.2.1 (9 Dec 2026): the reader comes back renamed after the new file
# ("<case>.foam"), so it is found by type, not by its old name.
FROM_STATE = """\
# Written by foamtools paraview --state: a saved ParaView state on this case, last time.
from paraview.simple import *

LoadState({state!r}, filenames=[
    {{"name": {reader_name!r}, "id": {reader_id!r}, "FileName": {foam!r}}}])
readers = [s for s in GetSources().values() if type(s).__name__ == "OpenFOAMReader"]
reader = readers[0] if readers else None  # renamed by ParaView after its new file
scene = GetAnimationScene()
scene.UpdateAnimationUsingDataTimeSteps()
scene.GoToLast()
try:
    last = reader.TimestepValues[-1]
except (AttributeError, TypeError, IndexError):
    last = None
if last is not None:
    scene.AnimationTime = last
    GetTimeKeeper().Time = last
Render()
"""


def state_reader(state: Path) -> tuple[str, str]:
    """(id, name) of the OpenFOAM reader in a ParaView state file. Refuses a state with
    none or several (which case would go where?)."""
    try:
        root = ET.parse(state).getroot()
    except FileNotFoundError:
        raise RecipeError(f"{state}: no such state file") from None
    except (ET.ParseError, OSError) as exc:
        raise RecipeError(f"{state}: not a ParaView state file ({exc})") from None
    ids = [
        p.get("id", "")
        for p in root.iter("Proxy")
        if p.get("group") == "sources" and p.get("type") == "OpenFOAMReader"
    ]
    names = {
        item.get("id"): item.get("name", "")
        for coll in root.iter("ProxyCollection")
        if coll.get("name") == "sources"
        for item in coll.iter("Item")
    }
    if len(ids) != 1:
        raise RecipeError(
            f"{state}: --state takes a state with one OpenFOAM case in it; this one has {len(ids)}"
        )
    if not names.get(ids[0]):
        raise RecipeError(f"{state}: its OpenFOAM reader (id {ids[0]}) has no name")
    return ids[0], names[ids[0]]


def find_paraview(given: str | None = None) -> Path:
    """The ParaView program (see the module docstring for where it's looked for)."""
    for candidate in (given, os.environ.get("FOAMTOOLS_PARAVIEW")):
        if candidate:
            path = Path(candidate)
            if path.is_file():
                return path
            raise RecipeError(f"ParaView not found at {path}")
    on_path = shutil.which("paraview")
    if on_path:
        return Path(on_path)
    found: list[Path] = []
    if sys.platform == "win32":
        for root in {os.environ.get("ProgramFiles", r"C:\Program Files"), r"C:\Program Files"}:
            found += Path(root).glob("ParaView*/bin/paraview.exe")
    elif sys.platform == "darwin":
        found += Path("/Applications").glob("ParaView*.app/Contents/MacOS/paraview")
    if not found:
        raise RecipeError(
            "ParaView not found: install it (paraview.org; on Windows the .msi, not MPI), "
            "or give --paraview <path to paraview> or set FOAMTOOLS_PARAVIEW"
        )
    return max(found, key=lambda p: _version(p))


def _version(path: Path) -> tuple[int, ...]:
    m = re.search(r"ParaView[- ]?(\d+(?:\.\d+)*)", str(path))
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def case_file(case: Path) -> Path:
    """The case's ``.foam`` file, made if it has none. Refuses a folder that isn't an
    OpenFOAM case."""
    case = Path(case)
    if not (case / "constant").is_dir() or not (case / "system").is_dir():
        raise RecipeError(f"{case}: not an OpenFOAM case (no constant/ and system/)")
    existing = sorted(case.glob("*.foam"), key=lambda p: p.name)
    if existing:
        return existing[0]
    foam = case / f"{case.resolve().name}.foam"
    foam.write_bytes(b"")
    return foam


def solved_times(case: Path) -> list[str]:
    """Time folders other than 0 (what there is to see beyond the initial fields)."""
    times = []
    for d in Path(case).iterdir():
        try:
            t = float(d.name)
        except ValueError:
            continue
        if d.is_dir() and t > 0:
            times.append(d.name)
    return sorted(times, key=float)


def startup_script(foam: Path, state: Path | None = None) -> Path:
    """The script ParaView runs at start, written outside the case (a temp folder):
    foamtools' own view, or with ``state`` that saved state on this case."""
    folder = Path(tempfile.gettempdir()) / "foamtools"
    folder.mkdir(parents=True, exist_ok=True)
    name = foam.parent.resolve().name
    script = folder / f"paraview_{re.sub(r'[^A-Za-z0-9_.-]', '_', name)}.py"
    if state is None:
        text = STARTUP.format(foam=str(foam.resolve()), name=name)
    else:
        reader_id, reader_name = state_reader(state)
        text = FROM_STATE.format(
            state=str(Path(state).resolve()),
            reader_name=reader_name,
            reader_id=reader_id,
            foam=str(foam.resolve()),
        )
    script.write_text(text, encoding="utf-8", newline="\n")
    return script


def open_case(
    case: Path, paraview: str | None = None, plain: bool = False, state: Path | None = None
) -> tuple[Path, Path]:
    """Start ParaView on the case (not waiting for it). Returns (program, .foam file)."""
    if plain and state is not None:
        raise RecipeError("--plain and --state don't go together: --plain opens no script")
    if state is not None:
        state_reader(state)  # refuse a bad state before anything is made or started
    program = find_paraview(paraview)
    foam = case_file(case)
    args = [str(program)]
    args += [f"--data={foam}"] if plain else [f"--script={startup_script(foam, state)}"]
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(args, cwd=str(foam.parent), creationflags=flags, close_fds=True)  # noqa: S603
    return program, foam
