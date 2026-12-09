"""foamtools study sweep / study results for sweeps, without OpenFOAM.

Cases are built for real; their results are copied from a recorded run
(tests/data/composite_wall_run), so the table and CSV plumbing is checked, not physics.
"""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from foamtools.cli import app
from foamtools.provenance import read_provenance
from foamtools.recipes.base import RecipeError
from foamtools.studies.sweep import apply, read_sweep

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "verification" / "composite_wall" / "case.yaml"
RUN = ROOT / "tests" / "data" / "composite_wall_run"
runner = CliRunner()


def sweep_file(tmp_path: Path, body: str, name: str = "cw") -> Path:
    path = tmp_path / "sweep.yaml"
    path.write_text(f"foamtools: 1\nsweep: {name}\nbase: {BASE.as_posix()}\n{body}")
    return path


VARIANTS_AND_GRID = """variants:
  a: {}
  b: { interfaces.0.contact.R_m2K_per_W: 2.0e-4 }
parameters:
  regions.heater.heat_sources.0.power_W: [5.0, 10.0]
"""


def test_case_names_variants_grid_and_both(tmp_path):
    s = read_sweep(sweep_file(tmp_path, VARIANTS_AND_GRID))
    assert [c.name for c in s.cases] == ["cw_a_0", "cw_a_1", "cw_b_0", "cw_b_1"]
    assert s.cases[3].settings == {
        "interfaces.0.contact.R_m2K_per_W": 2.0e-4,
        "regions.heater.heat_sources.0.power_W": 10.0,
    }
    s = read_sweep(sweep_file(tmp_path, "variants: { x: {}, y: {run.iterations: 10} }\n"))
    assert [c.name for c in s.cases] == ["cw_x", "cw_y"]
    grid = "parameters:\n  run.iterations: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]\n"
    s = read_sweep(sweep_file(tmp_path, grid))
    assert [c.name for c in s.cases][:2] == ["cw_00", "cw_01"]  # padded: sorts in order
    assert s.cases[-1].name == "cw_10"
    two = (
        "parameters:\n  run.iterations: [1, 2]\n  regions.heater.cells: [[10, 1, 1], [20, 1, 1]]\n"
    )
    s = read_sweep(sweep_file(tmp_path, two))
    assert len(s.cases) == 4 and s.cases[1].settings == {
        "run.iterations": 1,
        "regions.heater.cells": [20, 1, 1],
    }


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("", "give variants, parameters or both"),
        ("colour: red\nvariants: {a: {}}\n", "unknown key"),
        ("variants: {A: {}}\n", "lower-case"),
        ("parameters: {run.iterations: []}\n", "non-empty list"),
        ("parameters: {run.iterations: 5}\n", "non-empty list"),
        ("parameters: {name: [a, b]}\n", "can't change the case's name"),
        ("parameters: {'run..x': [1]}\n", "not a dotted key"),
        ("variants: {a: {run.iterations: 2}}\nparameters: {run.iterations: [1]}\n", "also a"),
        ("parameters: {run: [{}], run.iterations: [1]}\n", "inside another"),
    ],
)
def test_bad_sweep_files_name_the_key(tmp_path, body, message):
    with pytest.raises(RecipeError, match=message):
        read_sweep(sweep_file(tmp_path, body))


def test_bad_sweep_name_and_missing_base(tmp_path):
    with pytest.raises(RecipeError, match="sweep:"):
        read_sweep(sweep_file(tmp_path, "variants: {a: {}}\n", name="Bad-Name"))
    path = tmp_path / "s.yaml"
    path.write_text("foamtools: 1\nsweep: s\nbase: nowhere.yaml\nvariants: {a: {}}\n")
    with pytest.raises(RecipeError, match="base: .*not found"):
        read_sweep(path)


def test_apply_needs_the_parent_to_exist():
    raw = {"regions": {"tray": {"material": "al"}}, "items": [{"x": 1}]}
    apply(raw, "regions.tray.emissivity", 0.9, "here")
    apply(raw, "items.0.x", 2, "here")
    assert raw == {"regions": {"tray": {"material": "al", "emissivity": 0.9}}, "items": [{"x": 2}]}
    with pytest.raises(RecipeError, match="no regions.tary .*it has tray"):
        apply(raw, "regions.tary.emissivity", 0.9, "here")
    with pytest.raises(RecipeError, match="item number 0-0"):
        apply(raw, "items.3.x", 1, "here")
    with pytest.raises(RecipeError, match="is a value"):
        apply(raw, "regions.tray.material.k", 1, "here")


def build(tmp_path: Path, body: str = VARIANTS_AND_GRID) -> Path:
    result = runner.invoke(
        app, ["study", "sweep", str(sweep_file(tmp_path, body)), "--out", str(tmp_path / "out")]
    )
    assert result.exit_code == 0, result.output
    return tmp_path / "out" / "cw"


def test_sweep_builds_each_case_with_its_changes(tmp_path):
    folder = build(tmp_path)
    study = json.loads((folder / "study.json").read_text())
    assert study["kind"] == "sweep" and study["sweep"] == "cw"
    assert [c["name"] for c in study["cases"]] == ["cw_a_0", "cw_a_1", "cw_b_0", "cw_b_1"]
    assert study["keys"] == [
        "interfaces.0.contact.R_m2K_per_W",
        "regions.heater.heat_sources.0.power_W",
    ]
    cfg = read_provenance(folder / "cw_b_1")["config"]
    assert cfg["name"] == "cw_b_1"
    assert cfg["regions"]["heater"]["heat_sources"][0]["power_W"] == 10.0
    assert cfg["interfaces"][0]["contact"]["R_m2K_per_W"] == 2.0e-4
    base = read_provenance(folder / "cw_a_0")["config"]
    assert base["interfaces"][0]["contact"]["R_m2K_per_W"] == 1.0e-4
    again = runner.invoke(
        app, ["study", "sweep", str(tmp_path / "sweep.yaml"), "--out", str(tmp_path / "out")]
    )
    assert again.exit_code == 1 and "--overwrite" in again.output


def test_a_variant_can_start_from_its_own_base(tmp_path):
    """A variant's `base` (another geometry rendered from the same choices, as the
    add-in's What If dimension parameters make): its changes apply to that config."""
    other = tmp_path / "geom_b" / "other.yaml"
    other.parent.mkdir()
    text = BASE.read_text(encoding="utf-8")
    assert "description:" in text
    other.write_text(text.replace("description:", "description: other geometry. ", 1))
    body = (
        "variants:\n  a: {}\n"
        "  b: { base: geom_b/other.yaml, interfaces.0.contact.R_m2K_per_W: 3.0e-4 }\n"
    )
    s = read_sweep(sweep_file(tmp_path, body))
    assert s.cases[0].base is None and s.cases[1].base == other.resolve()
    assert s.cases[1].settings == {"interfaces.0.contact.R_m2K_per_W": 3.0e-4}
    assert s.keys == ["interfaces.0.contact.R_m2K_per_W"]
    folder = build(tmp_path, body)
    study = json.loads((folder / "study.json").read_text())
    assert "base" not in study["cases"][0]
    assert study["cases"][1]["base"] == other.resolve().as_posix()
    b = read_provenance(folder / "cw_b")["config"]
    assert b["description"].startswith("other geometry.") and b["name"] == "cw_b"
    assert b["interfaces"][0]["contact"]["R_m2K_per_W"] == 3.0e-4
    a = read_provenance(folder / "cw_a")["config"]
    assert not a["description"].startswith("other geometry.")


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("variants: { a: { base: nowhere.yaml } }\n", "variants.a.base: .*not found"),
        ("variants: { a: { base: 3 } }\n", "variants.a.base: the config"),
    ],
)
def test_a_variant_base_that_isnt_there_is_named(tmp_path, body, message):
    with pytest.raises(RecipeError, match=message):
        read_sweep(sweep_file(tmp_path, body))


def test_a_variant_base_of_another_recipe_is_refused(tmp_path):
    other = tmp_path / "other.yaml"
    other.write_text(BASE.read_text(encoding="utf-8").replace("recipe: cht-steady", "recipe: x"))
    body = "variants:\n  a: {}\n  b: { base: other.yaml }\n"
    result = runner.invoke(
        app, ["study", "sweep", str(sweep_file(tmp_path, body)), "--out", str(tmp_path / "out")]
    )
    assert result.exit_code == 1 and "case cw_b: its base" in result.output


def test_sweep_refuses_a_case_the_recipe_rejects_before_writing_any(tmp_path):
    body = "parameters:\n  regions.heater.heat_sources.0.power_W: [5.0, -1.0]\n"
    result = runner.invoke(
        app, ["study", "sweep", str(sweep_file(tmp_path, body)), "--out", str(tmp_path / "out")]
    )
    assert result.exit_code == 1
    assert "case cw_1 (regions.heater.heat_sources.0.power_W = -1)" in result.output
    assert not (tmp_path / "out" / "cw").exists()


def fake_finished(case: Path) -> None:
    shutil.copytree(RUN / "postProcessing", case / "postProcessing")
    (case / "log.chtMultiRegionSimpleFoam").write_text("Time = 2000\n\nEnd\n")


def test_sweep_results_table_and_csv(tmp_path):
    folder = build(tmp_path)
    for name in ("cw_a_0", "cw_a_1", "cw_b_0"):
        fake_finished(folder / name)
    out = tmp_path / "sweep.csv"
    result = runner.invoke(
        app,
        ["study", "results", str(folder), "--outputs", "T_max_*", "--csv", str(out), "--celsius"],
    )
    assert result.exit_code == 1  # cw_b_1 hasn't run
    text = result.output
    assert "not finished: cw_b_1" in text
    assert "not run" in text and "finished" in text
    assert "T_max_heater" in text and "T_mean_heater" not in text
    assert "degC" in text
    rows = list(csv.DictReader(out.open(encoding="utf-8-sig")))
    assert {r["case"] for r in rows} == {"cw_a_0", "cw_a_1", "cw_b_0"}
    assert set(rows[0]) >= {"interfaces.0.contact.R_m2K_per_W", "quantity", "value", "drift"}
    assert {r["quantity"] for r in rows} == {"T_max_heater", "T_max_spreader"}


def test_two_case_sweep_shows_the_difference(tmp_path):
    folder = build(tmp_path, "variants: {a: {}, b: {run.iterations: 3000}}\n")
    for name in ("cw_a", "cw_b"):
        fake_finished(folder / name)
    result = runner.invoke(app, ["study", "results", str(folder)])
    assert result.exit_code == 0, result.output
    assert "difference" in result.output
    line = next(ln for ln in result.output.splitlines() if ln.startswith("T_max_heater"))
    assert line.split()[-1] == "+0"


def test_sweep_fixture(tmp_path):
    folder = build(tmp_path, "variants: {a: {}, b: {run.iterations: 3000}}\n")
    for name in ("cw_a", "cw_b"):
        fake_finished(folder / name)
    result = runner.invoke(app, ["study", "fixture", str(folder), str(tmp_path / "fx")])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "fx" / "study.json").is_file()
    assert (tmp_path / "fx" / "cw_b" / "foamtools.json").is_file()


def test_the_sweep_example_in_the_docs_reads(tmp_path):
    import re

    text = (ROOT / "docs" / "config-format.md").read_text(encoding="utf-8")
    block = next(b for b in re.findall(r"```yaml\n(.*?)```", text, re.S) if "\nsweep: " in b)
    (tmp_path / "enclosure.yaml").write_text("name: x\n")
    (tmp_path / "tray_emissivity.yaml").write_text(block)
    s = read_sweep(tmp_path / "tray_emissivity.yaml")
    assert [c.name for c in s.cases][:2] == ["tray_emissivity_a_0", "tray_emissivity_a_1"]
    assert len(s.cases) == 6


def test_overwrite_drops_cases_the_new_sweep_no_longer_has(tmp_path):
    folder = build(tmp_path)
    (folder / "notes.txt").write_text("mine")
    sweep_file(tmp_path, "variants:\n  a: {}\n")
    result = runner.invoke(
        app,
        ["study", "sweep", str(tmp_path / "sweep.yaml"), "--out", str(tmp_path / "out"),
         "--overwrite"],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    left = sorted(p.name for p in folder.iterdir())
    assert left == ["cw_a", "notes.txt", "study.json"]  # old cases gone, the user's file kept


def test_a_damaged_study_json_is_an_error_not_a_traceback(tmp_path, monkeypatch):
    hosts = tmp_path / "hosts.yaml"  # run reads the study before reaching any host
    hosts.write_text("hosts: {mac: {ssh: me@10.0.0.1}}\n")
    monkeypatch.setenv("FOAMTOOLS_HOSTS", str(hosts))
    folder = build(tmp_path)
    (folder / "study.json").write_text("{not json")
    for args in (["study", "results", str(folder)], ["run", str(folder)]):
        result = runner.invoke(app, args)
        assert result.exit_code == 1
        assert "study.json" in result.output and "Traceback" not in result.output
    (folder / "study.json").write_text("[1, 2]")
    result = runner.invoke(app, ["study", "results", str(folder)])
    assert result.exit_code == 1 and "not a foamtools study file" in result.output
    (folder / "study.json").write_text('{"kind": "sweep", "cases": [{"name": "cw_a"}]}')
    result = runner.invoke(app, ["study", "results", str(folder)])  # no settings
    assert result.exit_code == 1 and "without a name or settings" in result.output
