"""foamtools paraview: the case's .foam file, finding ParaView, the start-up script.
ParaView itself is never started here (subprocess.Popen is replaced)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from typer.testing import CliRunner

from foamtools import paraview as pv
from foamtools.cli import app
from foamtools.recipes import RecipeError

ROOT = Path(__file__).resolve().parents[1]
runner = CliRunner()


def _case(tmp_path, name="box", times=("0", "250")):
    case = tmp_path / name
    for d in ("constant", "system", *times):
        (case / d).mkdir(parents=True)
    return case


def test_build_writes_the_foam_file(tmp_path):
    from foamtools.config.load import load_config
    from foamtools.recipes import get_recipe

    raw, base = load_config(ROOT / "verification" / "composite_wall" / "case.yaml")
    case = get_recipe("cht-steady").generate(
        raw, tmp_path / "cw", git={"commit": "0" * 40, "dirty": False}, base_dir=base
    )
    foam = case / "cw.foam"
    assert foam.is_file() and foam.stat().st_size == 0
    assert pv.case_file(case) == foam  # found, not made again


def test_a_foam_file_is_made_for_older_cases(tmp_path):
    case = _case(tmp_path)
    foam = pv.case_file(case)
    assert foam == case / "box.foam" and foam.read_bytes() == b""
    with pytest.raises(RecipeError, match="not an OpenFOAM case"):
        pv.case_file(tmp_path)


def test_solved_times(tmp_path):
    assert pv.solved_times(_case(tmp_path, times=("0", "0.orig", "250", "1000"))) == ["250", "1000"]


def test_find_paraview(tmp_path, monkeypatch):
    monkeypatch.delenv("FOAMTOOLS_PARAVIEW", raising=False)
    exe = tmp_path / "pv" / "paraview.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    assert pv.find_paraview(str(exe)) == exe
    with pytest.raises(RecipeError, match="ParaView not found at"):
        pv.find_paraview(str(tmp_path / "nothing.exe"))
    monkeypatch.setenv("FOAMTOOLS_PARAVIEW", str(exe))
    assert pv.find_paraview() == exe
    monkeypatch.delenv("FOAMTOOLS_PARAVIEW")
    monkeypatch.setattr(pv.shutil, "which", lambda name: None)
    monkeypatch.setattr(pv.sys, "platform", "win32")
    for version in ("5.13.3", "6.2.1", "6.10.0"):
        b = tmp_path / "pf" / f"ParaView {version}" / "bin"
        b.mkdir(parents=True)
        (b / "paraview.exe").write_bytes(b"")
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "pf"))
    monkeypatch.setattr(pv, "Path", _OnlyTmp(tmp_path / "pf"))
    assert pv.find_paraview().parent.parent.name == "ParaView 6.10.0"  # newest, not last by name


class _OnlyTmp:
    """Path, with C:\\Program Files redirected so a real install doesn't count."""

    def __init__(self, root):
        self.root = root

    def __call__(self, p):
        return Path(self.root) if str(p) in (r"C:\Program Files",) else Path(p)


def test_startup_script_is_python_and_names_the_case(tmp_path):
    foam = pv.case_file(_case(tmp_path, "it's a case"))
    script = pv.startup_script(foam)
    text = script.read_text(encoding="utf-8")
    ast.parse(text)
    assert repr(str(foam.resolve())) in text and "OpenFOAMReader(" in text
    assert '"T-273.15"' in text


def test_the_command(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(pv.subprocess, "Popen", lambda args, **kw: started.append((args, kw)))
    exe = tmp_path / "paraview.exe"
    exe.write_bytes(b"")
    case = _case(tmp_path)
    result = runner.invoke(app, ["paraview", str(case), "--paraview", str(exe)])
    assert result.exit_code == 0, result.output
    ((args, kw),) = started
    assert args[0] == str(exe) and args[1].startswith("--script=") and kw["cwd"] == str(case)
    started.clear()
    result = runner.invoke(app, ["paraview", str(case), "--paraview", str(exe), "--plain"])
    assert started[0][0][1] == f"--data={case / 'box.foam'}"
    bare = _case(tmp_path, "fresh", times=("0",))
    result = runner.invoke(app, ["paraview", str(bare), "--paraview", str(exe)])
    assert "no solved time folders yet" in result.output
    result = runner.invoke(app, ["paraview", str(case), "--paraview", str(tmp_path / "no.exe")])
    assert result.exit_code == 1 and "ParaView not found" in result.output


# A ParaView 6.2.1 state cut down to what foamtools reads: the reader's proxy (group,
# type, id) and the "sources" collection naming it (as File > Save State writes them).
STATE = """<?xml version="1.0"?>
<ParaView>
  <ServerManagerState version="6.2.1">
    <Proxy group="sources" type="OpenFOAMReader" id="289" servers="1">
      <Property name="FileName" id="289.FileName" number_of_elements="1">
        <Element index="0" value="C:\\old\\case_a\\case_a.foam"/>
      </Property>
    </Proxy>
    <Proxy group="filters" type="Cut" id="336" servers="1"/>
    {extra}
    <ProxyCollection name="sources">
      <Item id="336" name="SoC section (x 44)" logname="SoC section (x 44)"/>
      <Item id="289" name="case_a" logname="case_a"/>
      {extra_item}
    </ProxyCollection>
  </ServerManagerState>
</ParaView>
"""


def _state(tmp_path, extra="", extra_item="", name="slices.pvsm"):
    path = tmp_path / name
    path.write_text(STATE.format(extra=extra, extra_item=extra_item), encoding="utf-8")
    return path


def test_a_saved_state_names_its_reader(tmp_path):
    assert pv.state_reader(_state(tmp_path)) == ("289", "case_a")
    two = _state(
        tmp_path,
        extra='<Proxy group="sources" type="OpenFOAMReader" id="400" servers="1"/>',
        extra_item='<Item id="400" name="case_b"/>',
        name="two.pvsm",
    )
    with pytest.raises(RecipeError, match="one OpenFOAM case in it; this one has 2"):
        pv.state_reader(two)
    with pytest.raises(RecipeError, match="no such state file"):
        pv.state_reader(tmp_path / "missing.pvsm")
    junk = tmp_path / "junk.pvsm"
    junk.write_text("not xml <", encoding="utf-8")
    with pytest.raises(RecipeError, match="not a ParaView state file"):
        pv.state_reader(junk)


def test_the_state_script_loads_it_on_this_case(tmp_path):
    """LoadState with the reader's file replaced (ParaView's "Choose File Names"), then
    the case's last time; the reader is found by type (ParaView renames it after its
    new file). Tried in pvpython 6.2.1 on a renamed copy of a case, 9 Dec 2026."""
    foam = pv.case_file(_case(tmp_path, "case_b"))
    state = _state(tmp_path)
    text = pv.startup_script(foam, state).read_text(encoding="utf-8")
    ast.parse(text)
    assert f"LoadState({str(state.resolve())!r}" in text
    assert f'"FileName": {str(foam.resolve())!r}' in text
    assert "\"name\": 'case_a', \"id\": '289'" in text
    assert 'type(s).__name__ == "OpenFOAMReader"' in text and "GoToLast()" in text
    assert "OpenFOAMReader(registrationName" not in text  # not foamtools' own view


def test_the_command_with_a_state(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(pv.subprocess, "Popen", lambda args, **kw: started.append((args, kw)))
    exe = tmp_path / "paraview.exe"
    exe.write_bytes(b"")
    case = _case(tmp_path, "case_b")
    state = _state(tmp_path)
    result = runner.invoke(
        app, ["paraview", str(case), "--paraview", str(exe), "--state", str(state)]
    )
    assert result.exit_code == 0, result.output
    assert "with the state" in result.output
    script = Path(started[0][0][1].removeprefix("--script="))
    assert "LoadState(" in script.read_text(encoding="utf-8")
    started.clear()
    for bad in (["--plain", "--state", str(state)], ["--state", str(tmp_path / "none.pvsm")]):
        fresh = _case(tmp_path / "x" / str(len(bad)), "case_c")
        result = runner.invoke(app, ["paraview", str(fresh), "--paraview", str(exe), *bad])
        assert result.exit_code == 1 and not started
        assert not list(fresh.glob("*.foam"))  # refused before anything was made
