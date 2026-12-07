"""The Allrun's region mesh check in stl mode with solids (cht-steady 0.10.1): a region
passes if checkMesh says "Mesh OK", or if its only failure is skewness up to 20 (an
interface face rated from one side once split; the unsplit mesh was checked first)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from foamtools.config.load import load_config
from foamtools.recipes import get_recipe

ROOT = Path(__file__).resolve().parents[1]
GIT = {"commit": "0" * 40, "dirty": False}


def _find_bash() -> str | None:
    """A working bash: on Windows the one on PATH may be WSL's launcher, which fails
    under a bare environment, so Git for Windows' bash is tried too (as test_settle)."""
    candidates = [shutil.which("bash")]
    git = shutil.which("git")
    if git:
        candidates.append(str(Path(git).resolve().parents[1] / "bin" / "bash.exe"))
    for bash in candidates:
        if not bash or not Path(bash).exists():
            continue
        try:
            r = subprocess.run(
                [bash, "-c", "echo ok"], env={"PATH": "/usr/bin:/bin"}, capture_output=True,
                timeout=60,
            )  # fmt: skip
        except (OSError, subprocess.TimeoutExpired):
            continue
        if r.returncode == 0:
            return bash
    return None


BASH = _find_bash()

OK = "    Max skewness = 0.97 OK.\n\nMesh OK.\n"
SKEW = (
    "    Mesh non-orthogonality Max: 60.1 average: 9.4\n"
    " ***Max skewness = {s}, 1 highly skew faces detected which may impair the quality"
    " of the results\n  <<Writing 1 skew faces to set skewFaces\n\nFailed 1 mesh checks.\n"
)
OTHER = " ***Zero or negative cell volume detected.  Minimum negative volume: -1e-12\n"


@pytest.fixture(scope="module")
def mesh_ok(tmp_path_factory) -> str:
    raw, base = load_config(ROOT / "verification/composite_wall_fill/case.yaml")
    case = get_recipe("cht-steady").generate(
        raw, tmp_path_factory.mktemp("c") / "case", git=GIT, base_dir=base
    )
    allrun = (case / "Allrun").read_text()
    start = allrun.index("mesh_ok() {")
    return allrun[start : allrun.index("\n}\n", start) + 3]


@pytest.mark.skipif(BASH is None, reason="needs bash")
@pytest.mark.parametrize(
    ("log", "passes"),
    [
        (OK, True),
        (SKEW.format(s="4.0233585"), True),
        (SKEW.format(s="19.9"), True),
        (SKEW.format(s="25.2"), False),  # beyond snappy's boundary limit
        (OTHER + "\nFailed 1 mesh checks.\n", False),  # not skewness
        (OTHER + SKEW.format(s="4.1").replace("Failed 1", "Failed 2"), False),
    ],
)
def test_region_check(mesh_ok, tmp_path, log, passes):
    (tmp_path / "log.checkMesh.r").write_bytes(log.encode())
    script = mesh_ok + "mesh_ok log.checkMesh.r\n"
    r = subprocess.run(
        [BASH, "-c", script], cwd=tmp_path, env={"PATH": "/usr/bin:/bin"},
        capture_output=True, text=True,
    )  # fmt: skip
    assert (r.returncode == 0) == passes, r.stdout + r.stderr
    if passes and "Failed" in log:
        assert "interface skewness" in r.stdout
