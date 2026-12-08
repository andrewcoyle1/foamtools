"""foamtools cat: case files (local and on the run host), configs resolved and dry-run
files, hosts and materials."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from test_remote import fake_host, make_case  # noqa: F401  (fake_host is a fixture)
from typer.testing import CliRunner

from foamtools import show
from foamtools.cli import app
from foamtools.config.load import load_config
from foamtools.provenance import without_unset
from foamtools.recipes import get_recipe
from foamtools.recipes.base import RecipeError

ROOT = Path(__file__).resolve().parents[1]
WALL = ROOT / "verification" / "composite_wall" / "case.yaml"
RUN = ROOT / "tests" / "data" / "composite_wall_run"
runner = CliRunner()


def cat(*args: str):
    return runner.invoke(app, ["cat", *args])


def test_pick_by_path_name_or_glob():
    files = ["system/controlDict", "system/fvSchemes", "system/air/fvSchemes", "log.solver"]
    assert show.pick(files, "system/controlDict", "c") == "system/controlDict"
    assert show.pick(files, "controlDict", "c") == "system/controlDict"
    assert show.pick(files, "air/fvSchemes", "c") == "system/air/fvSchemes"
    assert show.pick(files, "log.*", "c") == "log.solver"
    with pytest.raises(RecipeError, match="matches 2 files"):
        show.pick(files, "fvSchemes", "c")
    with pytest.raises(RecipeError, match="no file 'nope'"):
        show.pick(files, "nope", "c")
    for bad in ("../secret", "/etc/passwd", "C:/x", "system/../../x", ""):
        with pytest.raises(RecipeError, match="inside the case"):
            show.pick(files, bad, "c")


def test_a_case_listing_and_its_files(tmp_path):
    result = cat(str(RUN))
    assert result.exit_code == 0, result.output
    assert "foamtools.json" in result.output and "wallHeatFlux.dat" in result.output
    result = cat(str(RUN), "Q_spreader/0/wallHeatFlux.dat", "-n", "2")
    assert result.exit_code == 0, result.output
    assert "==> postProcessing/spreader/Q_spreader/0/wallHeatFlux.dat <==" in result.output
    assert len([ln for ln in result.output.splitlines() if not ln.startswith("==>")]) == 2

    case = make_case(tmp_path)  # has processor0/big
    assert "processor folders" in cat(str(case)).output
    assert "processor0/big" not in cat(str(case)).output
    (case / "mesh.bin").write_bytes(b"\0\1\2" * 10)
    result = cat(str(case), "mesh.bin")
    assert result.exit_code == 1 and "binary" in result.output
    result = cat(str(case), "../outside")
    assert result.exit_code == 1 and "inside the case" in result.output


def test_a_large_file_shows_its_tail_unless_all(tmp_path):
    case = tmp_path / "c"
    case.mkdir()
    (case / "log.big").write_text("".join(f"line {i}\n" for i in range(200_000)))
    result = cat(str(case), "log.big")
    assert result.exit_code == 0
    assert "last 200 lines" in result.output and "line 199999" in result.output
    assert "line 199799" not in result.output
    assert "line 0\n" in cat(str(case), "log.big", "--all").output


def test_a_config_resolved_round_trips():
    result = cat(str(WALL))
    assert result.exit_code == 0, result.output
    shown = yaml.safe_load(result.output)
    raw, _ = load_config(WALL)
    recipe = get_recipe("cht-steady")
    want = without_unset(recipe.validate(raw).model_dump(mode="json"))
    assert without_unset(recipe.validate(shown).model_dump(mode="json")) == want
    assert "heater_si" in shown["materials"]  # merged from the library
    assert cat(str(WALL), "--raw").output.startswith(WALL.read_text().splitlines()[0])


def test_a_config_dry_run_lists_and_shows_the_files_build_writes(tmp_path):
    result = cat(str(WALL), "--files")
    assert result.exit_code == 0, result.output
    assert "system/controlDict" in result.output and "Allrun" in result.output
    result = cat(str(WALL), "controlDict")
    assert result.exit_code == 0, result.output
    assert "(dry run)" in result.output and "chtMultiRegionSimpleFoam" in result.output
    built = tmp_path / "built"
    get_recipe("cht-steady").generate(load_config(WALL)[0], built, base_dir=WALL.parent)
    body = result.output.split("<==\n", 1)[1]
    assert body.rstrip("\n") == (built / "system/controlDict").read_text().rstrip("\n")
    result = cat(str(WALL), "fvSchemes")
    assert result.exit_code == 1 and "matches 3 files" in result.output


def test_materials_and_hosts(tmp_path, monkeypatch):
    assert "al_6060" in cat("materials").output
    result = cat("materials", "al_6060")
    assert result.exit_code == 0 and "k_W_per_mK: 200" in result.output
    assert cat("materials", "unobtainium").exit_code == 1
    monkeypatch.setenv("FOAMTOOLS_HOSTS", str(tmp_path / "none.yaml"))
    result = cat("hosts")
    assert result.exit_code == 1 and "An example" in result.output
    (tmp_path / "h.yaml").write_text("hosts: {mac: {ssh: me@10.0.0.1}}\n")
    monkeypatch.setenv("FOAMTOOLS_HOSTS", str(tmp_path / "h.yaml"))
    assert "me@10.0.0.1" in cat("hosts").output
    result = cat("no_such_thing")
    assert result.exit_code == 1 and "--remote" in result.output


def test_files_powershell_wrote_as_utf16_show_as_text(tmp_path, monkeypatch):
    """PowerShell 5.1's `>` writes UTF-16 with a BOM; foamtools reads such configs and
    hosts files, so cat shows them as text, not NULs or 'a binary file'."""
    text = "hosts:\r\n  mac: {ssh: me@10.0.0.1}\r\n"
    (tmp_path / "h.yaml").write_bytes(text.encode("utf-16"))  # with a BOM
    monkeypatch.setenv("FOAMTOOLS_HOSTS", str(tmp_path / "h.yaml"))
    result = cat("hosts")
    assert result.exit_code == 0 and "  mac: {ssh: me@10.0.0.1}" in result.output
    assert "\0" not in result.output and "�" not in result.output
    case = tmp_path / "box"
    case.mkdir()
    (case / "notes.txt").write_bytes("über\r\n".encode("utf-16"))
    (case / "bom.txt").write_bytes("über\r\n".encode("utf-8-sig"))
    for name in ("notes.txt", "bom.txt"):
        result = cat(str(case), name)
        assert result.exit_code == 0, result.output
        assert result.stdout == "über\n"
    (case / "blob.bin").write_bytes(b"\x00\x01\x02")
    assert "a binary file" in cat(str(case), "blob.bin").output


def test_files_on_the_run_host(fake_host, tmp_path):  # noqa: F811
    home = fake_host
    assert runner.invoke(app, ["setup"]).exit_code == 0
    case = make_case(tmp_path / "pc")
    assert runner.invoke(app, ["push", str(case)]).exit_code == 0
    on_host = home / "cases" / "case_1"
    (on_host / "system").mkdir(exist_ok=True)
    (on_host / "processor0").mkdir()  # a parallel run's (push leaves them out)
    (on_host / "processor0" / "big").write_text("x")
    (on_host / "system" / "controlDict").write_text("application solver;\n")
    (on_host / "log.remote").write_text("".join(f"step {i}\n" for i in range(50)))

    result = cat("case_1", "--remote")
    assert result.exit_code == 0, result.output
    assert "system/controlDict" in result.output and "processor folders" in result.output
    result = cat("case_1", "system/controlDict", "--remote")
    assert result.exit_code == 0 and "application solver;" in result.output
    result = cat("case_1", "controlDict", "--remote")  # by name: looked up in the listing
    assert result.exit_code == 0 and "application solver;" in result.output
    result = cat(str(case), "log.remote", "-n", "3", "--remote")
    assert result.exit_code == 0, result.output
    assert "step 49" in result.output and "step 46" not in result.output
    for bad, message in (("../x", "inside the case"), ("nope", "no file 'nope'")):
        result = cat("case_1", bad, "--remote")
        assert result.exit_code == 1 and message in result.output, result.output

    # a host whose helper predates `cat`
    helper = home / "foam-remote.sh"
    text = helper.read_text().replace("    cat)  #", "    cat_removed)  #")
    helper.write_text(text)
    result = cat("case_1", "--remote")
    assert result.exit_code == 1 and "foamtools setup" in result.output

    # none at all (a new host before `foamtools setup`): bash exits 127
    helper.unlink()
    result = cat("case_1", "--remote")
    assert result.exit_code == 1, result.output
    assert "no foam-remote.sh on fake" in result.output and "setup --host fake" in result.output


def test_cat_remote_globs_and_line_endings(fake_host, tmp_path):  # noqa: F811
    home = fake_host
    assert runner.invoke(app, ["setup"]).exit_code == 0
    assert runner.invoke(app, ["push", str(make_case(tmp_path / "pc"))]).exit_code == 0
    on_host = home / "cases" / "case_1"
    (on_host / "log.blockMesh").write_bytes(b"mesh made\r\nok\r\n")
    (on_host / "log.solver").write_text("solved\n")
    result = cat("case_1", "log.block*", "--remote")  # a glob, as for a local case
    assert result.exit_code == 0, result.output
    assert "mesh made\nok" in result.output and "\r" not in result.output
    result = cat("case_1", "log.*", "--remote")
    assert result.exit_code == 1 and "matches 2 files" in result.output, result.output
