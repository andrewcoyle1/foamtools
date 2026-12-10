"""stop_when_settled: what cht-steady builds, and foam-remote.sh's settle check."""

from __future__ import annotations

import copy
import shutil
import subprocess
from pathlib import Path

import pytest
from foamlib import FoamFile

from foamtools.config.load import load_config
from foamtools.recipes import RecipeError, get_recipe

ROOT = Path(__file__).resolve().parents[1]
CAVITY = ROOT / "verification" / "heated_cavity" / "case.yaml"
GIT = {"commit": "0" * 40, "dirty": False}
HELPER = ROOT / "foam-remote.sh"


@pytest.fixture(scope="module")
def raw():
    return load_config(CAVITY)[0]


def build(raw, tmp_path, name="c"):
    return get_recipe("cht-steady").generate(copy.deepcopy(raw), tmp_path / name, git=GIT)


def test_settle_file_lists_what_can_change(raw, tmp_path):
    case = build(raw, tmp_path)
    lines = [
        line.split()
        for line in (case / "system/settle").read_text().splitlines()
        if line and not line.startswith("#")
    ]
    assert lines[0] == ["window", "500"]  # one write interval
    watched = {(f.split("/")[2], p) for f, p, _, _ in lines[1:]}
    # T_hot and T_cold are fixed temperatures and the insulated wall carries no heat
    assert watched == {
        ("T_max_cavity", "-"),
        ("T_mean_cavity", "-"),
        ("T_insulated", "-"),
        ("Q_cavity", "hot"),
        ("Q_cavity", "cold"),
    }
    limits = {(f.split("/")[2], p): float(lim) for f, p, _, lim in lines[1:]}
    assert limits[("Q_cavity", "hot")] == 5.9e-8 and limits[("T_max_cavity", "-")] == 1e-4
    for f, _, _, _ in lines[1:]:
        assert f.startswith("postProcessing/cavity/") and f.endswith(".dat")


def test_settle_case_computes_heat_flow_every_step(raw, tmp_path):
    case = build(raw, tmp_path)
    q = FoamFile(case / "system/controlDict")["functions", "Q_cavity"]
    assert q["executeControl"] == "timeStep" and q["writeControl"] == "writeTime"
    allrun = (case / "Allrun").read_text().splitlines()
    solver = next(i for i, line in enumerate(allrun) if "getApplication" in line)
    assert allrun[solver - 1].startswith("perl -pi -e") and "endTime" in allrun[solver - 1]


def test_without_settle_nothing_changes(raw, tmp_path):
    plain = copy.deepcopy(raw)
    del plain["run"]["convergence"]["stop_when_settled"]
    case = build(plain, tmp_path)
    assert not (case / "system/settle").exists()
    q = FoamFile(case / "system/controlDict")["functions", "Q_cavity"]
    assert q["executeControl"] == "writeTime"
    assert "perl" not in (case / "Allrun").read_text()


def test_settle_needs_room_to_stop_early(raw, tmp_path):
    bad = copy.deepcopy(raw)
    bad["run"]["write_interval"] = 3000  # of 5000 iterations
    with pytest.raises(RecipeError, match="at most half of iterations"):
        build(bad, tmp_path)


@pytest.mark.skipif(shutil.which("perl") is None, reason="needs perl")
def test_allrun_puts_stop_back(raw, tmp_path):
    case = build(raw, tmp_path)
    control = case / "system/controlDict"
    control.write_text(control.read_text().replace("stopAt endTime;", "stopAt writeNow;"))
    reset = next(line for line in (case / "Allrun").read_text().splitlines() if "perl" in line)
    subprocess.run(["sh", "-c", reset], cwd=case, check=True)
    assert FoamFile(control)["stopAt"] == "endTime"


# -- foam-remote.sh settled ------------------------------------------------------------


def fake_case(tmp_path: Path, series: dict[str, list[tuple[int, float]]]) -> Path:
    """A case folder with system/settle (window 100) and output files: a volFieldValue
    file per name, except 'Q', a wallHeatFlux file with patches 'hot' and 'cold'
    (cold's values are hot's negated)."""
    case = tmp_path / "cases" / "c"
    (case / "system").mkdir(parents=True)
    spec = ["# test", "window 100"]
    for name, rows in series.items():
        folder = case / f"postProcessing/r/{name}/0"
        folder.mkdir(parents=True)
        if name == "Q":
            text = "# Time patch min max integral\n" + "".join(
                f"{t}\thot\t0\t0\t{v}\n{t}\tcold\t0\t0\t{-v}\n" for t, v in rows
            )
            (folder / "wallHeatFlux.dat").write_text(text, newline="\n")
            spec += [f"postProcessing/r/Q/0/wallHeatFlux.dat {p} 5 0.01" for p in ("hot", "cold")]
        else:
            text = "# Time max(T)\n" + "".join(f"{t}\t{v}\n" for t, v in rows)
            (folder / "volFieldValue.dat").write_text(text, newline="\n")
            spec.append(f"postProcessing/r/{name}/0/volFieldValue.dat - 2 0.01")
    (case / "system/settle").write_text("\n".join(spec) + "\n", newline="\n")  # as built
    return case


def settled(tmp_path: Path) -> subprocess.CompletedProcess[str]:
    assert BASH is not None
    return subprocess.run(
        [BASH, str(HELPER), "settled", "c"],
        env={"FOAM_CASES": str(tmp_path / "cases"), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )


def flat_after(n: int, end: int = 300, start: float = 1.0) -> list[tuple[int, float]]:
    """Falls by 0.01 an iteration until n, then holds."""
    return [(t, start - 0.01 * min(t, n)) for t in range(1, end + 1)]


def _find_bash() -> str | None:
    """A bash that reads foam-remote.sh by this path with the bare environment settled()
    gives it. On Windows the `bash` on PATH may be WSL's launcher, which fails without
    the Windows environment, so Git for Windows' bash is tried too."""
    candidates = [shutil.which("bash")]
    git = shutil.which("git")
    if git:  # <Git>/cmd/git.exe -> <Git>/bin/bash.exe
        candidates.append(str(Path(git).resolve().parents[1] / "bin" / "bash.exe"))
    for bash in candidates:
        if not bash or not Path(bash).exists():
            continue
        try:
            probe = subprocess.run(
                [bash, "-c", 'test -r "$0"', str(HELPER)],
                env={"PATH": "/usr/bin:/bin"},  # as settled() runs it
                capture_output=True,
                timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if probe.returncode == 0:
            return bash
    return None


BASH = _find_bash()
pytestmark_bash = pytest.mark.skipif(BASH is None, reason="needs bash")


@pytestmark_bash
def test_settled_when_every_series_held_for_a_window(tmp_path):
    fake_case(tmp_path, {"T_a": flat_after(150), "Q": flat_after(180)})
    r = settled(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip() == "iteration 300: all 3 watched outputs settled"


@pytestmark_bash
def test_moving_series_named(tmp_path):
    # T_a still falling 0.01 per iteration: 0.99 over the last 100
    fake_case(tmp_path, {"T_a": flat_after(150), "T_b": flat_after(300)})
    r = settled(tmp_path)
    assert r.returncode == 1
    assert "1 of 2 still moving, e.g. T_b varied 0.99 (limit 0.01)" in r.stdout


@pytestmark_bash
def test_range_not_endpoints(tmp_path):
    # back where it was 100 iterations ago, but it swung in between: not settled
    swing = [(t, 1.0 if t <= 200 else (1.5 if t < 300 else 1.0)) for t in range(1, 301)]
    fake_case(tmp_path, {"T_a": swing})
    assert settled(tmp_path).returncode == 1


@pytestmark_bash
def test_patch_rows_kept_apart(tmp_path):
    # hot is flat, cold = -hot: also flat. Mixed together they'd span 2.0
    fake_case(tmp_path, {"Q": [(t, 1.0) for t in range(1, 301)]})
    assert settled(tmp_path).returncode == 0


@pytestmark_bash
def test_needs_a_window_of_history(tmp_path):
    fake_case(tmp_path, {"T_a": [(t, 1.0) for t in range(1, 80)]})
    r = settled(tmp_path)
    assert r.returncode == 1 and "varied short" in r.stdout


@pytestmark_bash
def test_missing_file_is_moving(tmp_path):
    case = fake_case(tmp_path, {"T_a": flat_after(10)})
    with (case / "system/settle").open("a") as f:
        f.write("postProcessing/r/T_gone/0/volFieldValue.dat - 2 0.01\n")
    r = settled(tmp_path)
    assert r.returncode == 1 and "1 of 2 still moving" in r.stdout


def _spec_with(case: Path, *lines: str) -> None:
    with open(case / "system/settle", "a", newline="\n") as f:
        f.write("".join(line + "\n" for line in lines))


@pytestmark_bash
def test_mean_series_judged_on_its_halves(tmp_path):
    # 0.13.3: an open-face flow swinging 0.9 every iteration (a plume) around a steady
    # mean has settled; one whose mean moves hasn't
    swing = [(t, 1.0 + 0.45 * (-1) ** t) for t in range(1, 301)]
    case = fake_case(tmp_path, {"T_a": flat_after(150), "H": swing})
    spec = (
        (case / "system/settle")
        .read_text()
        .replace("H/0/volFieldValue.dat - 2 0.01", "H/0/volFieldValue.dat - 2 0.01 mean")
    )
    (case / "system/settle").write_text(spec, newline="\n")
    r = settled(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    rising = [(t, v + 0.001 * t) for t, v in swing]  # halves 0.05 apart
    (case / "postProcessing/r/H/0/volFieldValue.dat").write_text(
        "# Time sum\n" + "".join(f"{t}\t{v}\n" for t, v in rising), newline="\n"
    )
    r = settled(tmp_path)
    assert r.returncode == 1 and "H (mean) varied 0.05 (limit 0.01)" in r.stdout


@pytestmark_bash
def test_optional_series_absent_counts_as_settled(tmp_path):
    case = fake_case(tmp_path, {"T_a": flat_after(150), "Q": flat_after(150)})
    _spec_with(
        case,
        "postProcessing/r/T_gone/0/surfaceFieldValue.dat - 2 0.01 optional",  # no file
        "postProcessing/r/Q/0/wallHeatFlux.dat gone 5 0.01 optional",  # no rows
    )
    r = settled(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    status = (case / ".settle.status").read_text()
    assert "T_gone" in status and status.count("absent") == 2
    # not optional: a missing file is still moving
    _spec_with(case, "postProcessing/r/T_gone/0/surfaceFieldValue.dat - 2 0.01")
    assert settled(tmp_path).returncode == 1


@pytestmark_bash
def test_optional_series_present_is_judged(tmp_path):
    case = fake_case(tmp_path, {"T_a": flat_after(150), "T_b": flat_after(300)})
    spec = (
        (case / "system/settle")
        .read_text()
        .replace("T_b/0/volFieldValue.dat - 2 0.01", "T_b/0/volFieldValue.dat - 2 0.01 optional")
    )
    (case / "system/settle").write_text(spec, newline="\n")
    r = settled(tmp_path)
    assert r.returncode == 1 and "T_b varied 0.99" in r.stdout


@pytestmark_bash
def test_watch_lists_moving_rows_first(tmp_path):
    # 0.14.1: an enclosure watches ~60 series and the dashboard is cut to the window;
    # one run went on to endTime held by a row below its edge. Moving rows come first,
    # absent optional ones fold into one line.
    case = tmp_path / "cases" / "c"
    (case / "system").mkdir(parents=True)
    (case / "system/controlDict").write_text("application chtMultiRegionSimpleFoam;\n")
    (case / "log.chtMultiRegionSimpleFoam").write_text("Time = 1\n", newline="\n")
    rows = [
        ("T_max_air", "settled", "0.002"),
        ("T_mounting_lid", "absent", "-"),
        ("T_open_faces_soc", "absent", "-"),
        ("Q_air mounting", "settled", "0.0077"),
        ("Q_air open_faces", "moving", "0.0721"),
        ("H_open_faces (mean)", "moving", "0.0254"),
    ]
    (case / ".settle.status").write_text(
        "16:54:47 iteration 5854, window 250 iterations\n"
        + "".join(f"{label:<28} {state:<8} {v:>10} {'0.02':>10}\n" for label, state, v in rows),
        newline="\n",
    )
    r = subprocess.run(
        [BASH, str(HELPER), "watch", "c"],
        env={"FOAM_CASES": str(tmp_path / "cases"), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    out = r.stdout
    labels = ("Q_air open_faces", "H_open_faces", "T_max_air", "Q_air mounting")
    order = [out.index(s) for s in labels]
    assert order == sorted(order), out
    assert "T_mounting_lid" not in out and "(2 absent: optional outputs" in out


def _frame_case(case, settle_rows=()):
    (case / "system").mkdir(parents=True)
    (case / "system/controlDict").write_text(
        "application chtMultiRegionSimpleFoam;\nendTime 100;\n", newline="\n"
    )
    (case / "log.chtMultiRegionSimpleFoam").write_text(
        "Time = 5\n\nSolving for fluid region air\n"
        "DILUPBiCGStab:  Solving for h, Initial residual = 0.001, Final residual = 1e-06, "
        "No Iterations 3\nMin/max T:300 310\nExecutionTime = 2.5 s  ClockTime = 3 s\n",
        newline="\n",
    )
    (case / "log.remote").write_text("End\n", newline="\n")
    if settle_rows:
        (case / ".settle.status").write_text(
            "16:54:47 iteration 5, window 250 iterations\n"
            + "".join(
                f"{label:<28} {state:<8} {'0.1':>10} {'0.02':>10}\n" for label, state in settle_rows
            ),
            newline="\n",
        )


def _frame(cases, name):
    return subprocess.run(
        [BASH, str(HELPER), "frame", name],
        env={"FOAM_CASES": str(cases), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )


@pytestmark_bash
def test_frame_is_one_plain_frame_with_key_lines_first(tmp_path):
    # The add-in's Watch window: '@key value' lines, a blank line, then the dashboard,
    # once, with no escape codes.
    cases = tmp_path / "cases"
    _frame_case(
        cases / "c", [("T_max_air", "settled"), ("Q_air open_faces", "moving"), ("T_x", "absent")]
    )
    r = _frame(cases, "c")
    assert r.returncode == 0, r.stdout + r.stderr
    keys, _, body = r.stdout.partition("\n\n")
    assert keys.splitlines() == ["@state ended", "@case c", "@iteration 5 100", "@settle 1 3"]
    assert "Iteration 5 / 100" in body and "air" in body and "\033" not in r.stdout
    assert "--- log.remote, last 3 lines ---" in body


@pytestmark_bash
def test_frame_of_a_study_follows_its_queue(tmp_path):
    cases = tmp_path / "cases"
    _frame_case(cases / "s" / "s_dp1")
    (cases / "s" / "queue.log").write_text("12:00:00 start s_dp1\n", newline="\n")
    r = _frame(cases, "s")
    assert r.returncode == 0, r.stdout + r.stderr
    keys = r.stdout.partition("\n\n")[0].splitlines()
    assert keys[:3] == ["@queue 1 ended", "@state ended", "@case s_dp1"]
    # a queue that hasn't started a case yet
    (cases / "s" / "queue.log").write_text("", newline="\n")
    r = _frame(cases, "s")
    assert r.stdout.splitlines()[:2] == ["@queue 0 ended", "@state none"]


@pytestmark_bash
def test_watch_rate_is_by_wall_clock(tmp_path):
    # ExecutionTime is CPU time: it stops while the host sleeps, so the rate and the time
    # left came out 2x too good on a Mac that slept mid-run (10 Dec 2026).
    case = tmp_path / "cases" / "c"
    (case / "system").mkdir(parents=True)
    (case / "system/controlDict").write_text(
        "application chtMultiRegionSimpleFoam;\nendTime 1000;\n", newline="\n"
    )
    log = "".join(
        f"Time = {i}\n\nExecutionTime = {10.0 * i} s  ClockTime = {20 * i} s\n\n"
        for i in range(1, 101)
    )
    (case / "log.chtMultiRegionSimpleFoam").write_text(log, newline="\n")
    (case / "log.remote").write_text("", newline="\n")
    r = _frame(tmp_path / "cases", "c")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "0.05 it/s" in r.stdout and "to endTime 5:00:00" in r.stdout, r.stdout


@pytestmark_bash
def test_watch_folds_radiation_rays_into_one_column(tmp_path):
    # fvDOM solves one field per ray (ILambda_<ray>_<band>, 60 in a 3D enclosure): one
    # column each made the table hundreds of characters wide (10 Dec 2026). One column,
    # the largest residual of the last sweep (ray 0 starts a sweep).
    case = tmp_path / "cases" / "c"
    (case / "system").mkdir(parents=True)
    (case / "system/controlDict").write_text(
        "application chtMultiRegionSimpleFoam;\nendTime 100;\n", newline="\n"
    )

    def ray(i, r, n=5):
        return (
            f"GAMG:  Solving for ILambda_{i}_0, Initial residual = {r}, "
            f"Final residual = 1e-10, No Iterations {n}\n"
        )

    log = (
        "Time = 10\n\nSolving for fluid region air\n"
        "DILUPBiCGStab:  Solving for h, Initial residual = 0.001, Final residual = 1e-06, "
        "No Iterations 3\n"
        + ray(0, 0.5)
        + ray(1, 0.9)
        + ray(2, 0.7)  # an older sweep: not shown
        + ray(0, 0.002)
        + ray(1, 0.004)
        + ray(2, 0.003, n=0)  # the last sweep: largest 4e-3, a ray that did 0 iterations
        + "Min/max T:300 310\nExecutionTime = 2.5 s  ClockTime = 3 s\n"
    )
    (case / "log.chtMultiRegionSimpleFoam").write_text(log, newline="\n")
    (case / "log.remote").write_text("", newline="\n")
    r = _frame(tmp_path / "cases", "c")
    assert r.returncode == 0, r.stdout + r.stderr
    out = r.stdout
    header = next(line for line in out.splitlines() if line.startswith("region"))
    assert "ILambda*" in header, header
    assert "ILambda_" not in out, out
    row = next(line for line in out.splitlines() if line.startswith("air"))
    assert "4.00e-03*" in row and "9.00e-01" not in row, row
    assert "ILambda* = the largest over the radiation rays (3 in air)" in out, out
