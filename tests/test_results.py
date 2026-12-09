"""Reading outputs, measure expressions, comparison and the verify command.

tests/data/composite_wall_run holds the postProcessing files of the first real run
of composite_wall on the Mac (Dec 2026, cht-steady 0.1.0), trimmed to a few rows.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from foamtools.cli import app
from foamtools.config.load import read_yaml
from foamtools.recipes import RecipeError, get_recipe
from foamtools.results.compare import compare, energy_balance, evaluate
from foamtools.results.read import read_dat, read_outputs

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "tests" / "data" / "composite_wall_run"
PROBLEM = ROOT / "verification" / "composite_wall"
runner = CliRunner()


@pytest.fixture
def values():
    from foamtools.provenance import read_provenance

    recipe = get_recipe("cht-steady")
    cfg = recipe.validate(read_provenance(RUN)["config"])
    return cfg, read_outputs(RUN, recipe.outputs(cfg))


def test_read_dat_parses_header_and_rows():
    t = read_dat(RUN / "postProcessing/spreader/Q_spreader/0/wallHeatFlux.dat")
    assert t.columns == ["Time", "patch", "min", "max", "integral"]
    assert t.rows[-1][1] == "spreader_to_heater"


def test_outputs_from_real_run(values):
    _, v = values
    assert v["T_hot_end"] == pytest.approx(335.804691)
    assert v["Q_cold_end"] == pytest.approx(-5.0, abs=1e-6)  # leaving the spreader
    assert v["Q_spreader_to_heater"] == pytest.approx(5.0)  # entering the spreader
    assert v["Q_hot_end"] == 0.0


def test_energy_balance_closes(values):
    cfg, v = values
    b = energy_balance(cfg, v)
    assert b.in_W == pytest.approx(5.0)  # the source; hot_end is adiabatic
    assert b.out_W == pytest.approx(5.0, abs=1e-6)
    assert b.rel_error < 1e-6


def test_composite_wall_verifies(values):
    _, v = values
    checks = compare(read_yaml(PROBLEM / "expected.yaml"), read_yaml(PROBLEM / "measure.yaml"), v)
    assert len(checks) == 9
    assert all(c.passed for c in checks), [c for c in checks if not c.passed]
    jump = next(c for c in checks if c.name == "contact_jump")
    assert jump.measured == pytest.approx(5.0, abs=1e-6)


@pytest.mark.parametrize("expr", ["__import__('os')", "a.b", "f(1)", "a if b else c", "[1]"])
def test_measure_expressions_are_restricted(expr):
    with pytest.raises(RecipeError):
        evaluate(expr, {"a": 1.0, "b": 2.0, "c": 3.0})


def test_measure_arithmetic():
    assert evaluate("-(a + b) * 2 / c", {"a": 1.0, "b": 2.0, "c": 3.0}) == pytest.approx(-2.0)


def test_unknown_output_in_measure():
    with pytest.raises(RecipeError, match="unknown output 'nope'"):
        evaluate("nope", {})


def test_cli_verify_passes_on_real_run():
    result = runner.invoke(app, ["verify", str(PROBLEM), "--case", str(RUN)])
    assert result.exit_code == 0, result.output
    assert "VERIFIED" in result.output and "NOT VERIFIED" not in result.output


def test_cli_verify_fails_when_out_of_tolerance(tmp_path):
    case = tmp_path / "run"
    shutil.copytree(RUN, case)
    dat = case / "postProcessing/heater/T_hot_end/0/surfaceFieldValue.dat"
    dat.write_text(dat.read_text().replace("3.35804691e+02", "3.35904691e+02"))  # +0.1 K
    result = runner.invoke(app, ["verify", str(PROBLEM), "--case", str(case)])
    assert result.exit_code == 1
    assert "FAIL" in result.output and "NOT VERIFIED" in result.output


def test_cli_verify_refuses_case_from_other_config(tmp_path):
    case = tmp_path / "run"
    shutil.copytree(RUN, case)
    prov = case / "foamtools.json"
    data = json.loads(prov.read_text())
    data["config"]["boundaries"]["cold_end"]["condition"]["T_K"] = 300.0
    prov.write_text(json.dumps(data))
    result = runner.invoke(app, ["verify", str(PROBLEM), "--case", str(case)])
    assert result.exit_code == 1
    assert "rebuild it" in result.output


def test_cli_verify_ignores_settings_added_since(tmp_path):
    """A case built before the schema gained an optional setting still matches."""
    case = tmp_path / "run"
    shutil.copytree(RUN, case)
    prov = case / "foamtools.json"
    data = json.loads(prov.read_text())
    assert "stop_when_settled" not in data["config"]["run"]["convergence"]  # built at 0.1.0
    result = runner.invoke(app, ["verify", str(PROBLEM), "--case", str(case)])
    assert result.exit_code == 0, result.output


def test_cli_results_prints_balance():
    result = runner.invoke(app, ["results", str(RUN)])
    assert result.exit_code == 0, result.output
    assert "energy balance" in result.output and "OK" in result.output


def test_cli_results_json_for_the_addin(tmp_path):
    """--json: every printed output with its unit and change, and the balance."""
    out = tmp_path / "sub" / "results.json"
    result = runner.invoke(app, ["results", str(RUN), "--json", str(out)])
    assert result.exit_code == 0, result.output
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["foamtools_results"] == 1 and doc["case"] == RUN.name
    rows = {r["name"]: r for r in doc["outputs"]}
    for line in result.output.splitlines():
        name = line.split(" ")[0]
        if name.startswith(("T_", "Q_")):
            assert name in rows, name
            assert abs(rows[name]["value"] - float(line.split()[1])) < 1e-6
    assert rows["T_max_heater"]["unit"] == "K" and rows["T_max_heater"]["region"] == "heater"
    b = doc["balance"]
    assert b["in_W"] == pytest.approx(b["out_W"], rel=1e-6) and b["rel_error"] <= b["limit"]
    assert b"\r" not in out.read_bytes()


def test_outputs_of_boundaries_the_mesh_lacks_are_hidden(tmp_path):
    """A boundary snappy left without faces (here each solid's piece of the other's end
    face; on the enclosure, 151 contacts between bodies that don't touch) has no file:
    its 0 W stand-in is kept for the balance but not printed, and marked `absent` in
    the JSON so the add-in hides it too (9 Dec 2026)."""
    fixture = ROOT / "tests" / "data" / "composite_wall_stl_run"
    before = sorted(p.relative_to(fixture).as_posix() for p in fixture.rglob("*"))
    # --json draws the cut plots into <case>/plots: on a copy, so the recorded run stays
    # as recorded (it ran on the fixture itself until 10 Dec 2026, rewriting plots/ each run)
    run = tmp_path / "composite_wall_stl_run"
    shutil.copytree(fixture, run)
    out = tmp_path / "results.json"
    result = runner.invoke(app, ["results", str(run), "--json", str(out)])
    assert result.exit_code == 0, result.output
    assert sorted(p.relative_to(fixture).as_posix() for p in fixture.rglob("*")) == before
    assert sorted(p.name for p in (run / "plots").glob("*.png")) == ["across.png", "along.png"]
    printed = {line.split(" ")[0] for line in result.output.splitlines()}
    assert "Q_cold_end_heater" not in printed and "Q_hot_end_spreader" not in printed
    assert "Q_cold_end_spreader" in printed and "Q_hot_end_heater" in printed
    assert "(2 outputs not shown: boundaries the mesh doesn't have" in result.output
    rows = {r["name"]: r for r in json.loads(out.read_text(encoding="utf-8"))["outputs"]}
    assert rows["Q_cold_end_heater"]["absent"] and rows["Q_cold_end_heater"]["value"] == 0
    assert not rows["Q_cold_end_spreader"]["absent"]
    assert sum(r["absent"] for r in rows.values()) == 2


RUNS = sorted((ROOT / "tests" / "data").glob("*_run"))


@pytest.mark.parametrize("run", RUNS, ids=lambda p: p.name)
def test_every_recorded_run_still_verifies(run):
    """Each saved run passes `foamtools verify` against its problem."""
    problem = ROOT / "verification" / run.name.removesuffix("_run")
    result = runner.invoke(app, ["verify", str(problem), "--case", str(run)])
    assert result.exit_code == 0, result.output
    assert "VERIFIED" in result.output and "NOT VERIFIED" not in result.output


def test_runs_recorded_for_all_problems():
    assert {r.name for r in RUNS} >= {
        "composite_wall_run",
        "convective_slab_run",
        "radiating_slab_run",
        "heated_cavity_run",
        "air_gap_run",
        "conjugate_cavity_run",
        "annulus_conduction_run",
        "heated_rod_run",
        "conjugate_cavity_stl_run",
        "heated_cube_run",
        "buoyant_annulus_run",
        "composite_wall_stl_run",
        "orthotropic_wall_stl_run",
        "orthotropic_radiating_gap_run",
        "whitebody_gap_run",
        "face_emissivity_gap_run",
    }


def test_run_state(tmp_path):
    from foamtools.results.read import run_state

    assert run_state(tmp_path, "solverFoam") == (None, None)
    log = tmp_path / "log.solverFoam"
    log.write_text("Time = 1\n\nTime = 2\nsolving\n", encoding="utf-8")
    assert run_state(tmp_path, "solverFoam") == (False, "2")
    log.write_text("Time = 1\n\nTime = 2\nsolving\n\nEnd\n\n", encoding="utf-8")
    assert run_state(tmp_path, "solverFoam") == (True, "2")
    parallel = "Time = 2\nsolving\nEnd\n\nFinalising parallel run\n"
    log.write_text(parallel, encoding="utf-8")
    assert run_state(tmp_path, "solverFoam") == (True, "2")
    log.write_text("Time = 2\nsolving\n\nFinalising parallel run\n", encoding="utf-8")
    assert run_state(tmp_path, "solverFoam") == (False, "2")  # a crash, no End


# -- drift: has the run settled? ------------------------------------------------------

UNSETTLED = ROOT / "tests" / "data" / "unsettled" / "air_gap_3000it"


def test_check_drift_and_settled():
    from foamtools.results.compare import Check

    c = Check("x", "K", expected=1.0, measured=1.0, tolerance=0.01, earlier=1.0005)
    assert c.drift == pytest.approx(-0.0005) and c.settled is True
    moving = Check("x", "K", expected=1.0, measured=1.0, tolerance=0.01, earlier=1.002)
    assert moving.passed and moving.settled is False  # passes now, but still moving
    assert Check("x", "K", 1.0, 1.0, 0.01).settled is None  # unknown


def test_read_earlier_picks_one_write_interval_back(tmp_path):
    from foamtools.recipes.base import Output
    from foamtools.results.read import read_earlier

    d = tmp_path / "postProcessing" / "r" / "T" / "0"
    d.mkdir(parents=True)
    rows = "\n".join(f"{t}\t{300 + t / 1000}" for t in range(1, 3001))
    (d / "volFieldValue.dat").write_text(f"# Time\tmax(T)\n{rows}\n", encoding="utf-8")
    out = Output("T", "temperature", "K", "T", "**/T/**/volFieldValue.dat", "max(T)")
    assert read_earlier(tmp_path, [out], 500) == {"T": pytest.approx(302.5)}
    assert read_earlier(tmp_path, [out], 3000) == {}  # nothing that far back


def _swinging_flow(tmp_path):
    """A flow through an open face swinging +-1 about 2 every other iteration."""
    from foamtools.recipes.base import Output

    d = tmp_path / "postProcessing" / "air" / "H_top" / "0"
    d.mkdir(parents=True)
    rows = "\n".join(f"{t}\t{2 + (1 if t % 2 else -1) + t / 1e4}" for t in range(1, 2001))
    (d / "surfaceFieldValue.dat").write_text(
        f"# Time\tweightedSum(h)\n{rows}\n", encoding="utf-8", newline="\n"
    )
    file = "**/H_top/**/surfaceFieldValue.dat"
    plain = Output("H", "heat_flow", "W", "H_top", file, "weightedSum(h)", scale=-1.0)
    mean = Output("Hm", "heat_flow", "W", "H_top", file, "weightedSum(h)", scale=-1.0,
                  steady_mean=True)  # fmt: skip
    return plain, mean


def test_steady_mean_outputs_average_the_last_write_interval(tmp_path):
    from foamtools.results.read import read_earlier, read_outputs

    plain, mean = _swinging_flow(tmp_path)
    values = read_outputs(tmp_path, [plain, mean], mean_over=500)
    assert values["H"] == pytest.approx(-(2 - 1 + 0.2))  # the last row, iteration 2000
    # mean over iterations 1501-2000: the swing averages out, the trend t/1e4 doesn't
    assert values["Hm"] == pytest.approx(-(2 + 1750.5 / 1e4))
    earlier = read_earlier(tmp_path, [plain, mean], 500)
    assert earlier["Hm"] == pytest.approx(-(2 + 1625.5 / 1e4))  # iterations 1501-1750
    assert read_outputs(tmp_path, [mean])["Hm"] == values["H"]  # no mean_over: last row


def test_fixture_keeps_the_rows_steady_means_need(tmp_path):
    from foamtools.results.fixture import trim_case
    from foamtools.results.read import read_earlier, read_outputs

    case = tmp_path / "case"
    plain, mean = _swinging_flow(case)
    (case / "foamtools.json").write_text("{}", encoding="utf-8")
    trim_case(case, tmp_path / "fx", 500, None, [mean.file])
    full = (read_outputs(case, [mean], mean_over=500), read_earlier(case, [mean], 500))
    fx = tmp_path / "fx"
    assert read_outputs(fx, [mean], mean_over=500) == pytest.approx(full[0])
    assert read_earlier(fx, [mean], 500) == pytest.approx(full[1])
    trim_case(case, tmp_path / "fx2", 500)  # not named: write times only, as before
    text = next((tmp_path / "fx2").rglob("*.dat")).read_text(encoding="utf-8")
    assert len(text.splitlines()) == 1 + 4  # header, 500 1000 1500 2000


def test_unfinished_air_gap_run_is_flagged_as_moving():
    # The real 3000-iteration air_gap run (5 Dec 2026), stopped before it converged.
    from foamtools.provenance import read_provenance
    from foamtools.results.compare import compare
    from foamtools.results.read import read_earlier

    recipe = get_recipe("cht-steady")
    cfg = recipe.validate(read_provenance(UNSETTLED)["config"])
    outs = recipe.outputs(cfg)
    problem = ROOT / "verification" / "air_gap"
    checks = compare(
        read_yaml(problem / "expected.yaml"),
        read_yaml(problem / "measure.yaml"),
        read_outputs(UNSETTLED, outs),
        read_earlier(UNSETTLED, outs, cfg.run.write_every),
    )
    assert all(c.settled is False for c in checks)
    assert checks[[c.name for c in checks].index("T_cooled_face")].passed  # luck


@pytest.mark.parametrize("problem", ["heated_cavity", "air_gap", "conjugate_cavity"])
def test_recorded_runs_have_settled(problem):
    from foamtools.provenance import read_provenance
    from foamtools.results.compare import compare
    from foamtools.results.read import read_earlier

    run = ROOT / "tests" / "data" / f"{problem}_run"
    recipe = get_recipe("cht-steady")
    cfg = recipe.validate(read_provenance(run)["config"])
    outs = recipe.outputs(cfg)
    p = ROOT / "verification" / problem
    checks = compare(
        read_yaml(p / "expected.yaml"),
        read_yaml(p / "measure.yaml"),
        read_outputs(run, outs),
        read_earlier(run, outs, cfg.run.write_every),
    )
    assert all(c.settled is True for c in checks)


def test_fixture_keeps_write_times_and_final_rows(tmp_path):
    from foamtools.results.fixture import trim_case

    out = tmp_path / "fx"
    trim_case(ROOT / "tests" / "data" / "conjugate_cavity_run", out, 500)
    dat = next(out.rglob("T_mean_cavity/**/volFieldValue.dat"))
    times = [ln.split()[0] for ln in dat.read_text().splitlines() if not ln.startswith("#")]
    assert times[-1] == "8000" and "7500" in times and len(times) == 16


def test_fixture_of_a_settled_run_keeps_the_drift_reference(tmp_path):
    # a run the settle watcher stopped at 1990: verify compares with 1490, one write
    # interval back, so the fixture must keep that row too (it compared with 1000)
    from foamtools.results.fixture import trim_case

    case = tmp_path / "case"
    dat = case / "postProcessing/r/m/0/surfaceFieldValue.dat"
    dat.parent.mkdir(parents=True)
    (case / "foamtools.json").write_text("{}", encoding="utf-8")
    rows = "".join(f"{t}\t{t * 1e-3}\n" for t in range(1, 1991))
    dat.write_text("# Time\tsum(phi)\n" + rows, encoding="utf-8", newline="\n")
    out = tmp_path / "fx"
    trim_case(case, out, 500)
    text = (out / dat.relative_to(case)).read_text(encoding="utf-8")
    times = [ln.split()[0] for ln in text.splitlines() if not ln.startswith("#")]
    assert times == ["500", "1000", "1490", "1500", "1990"]


def test_a_half_written_last_row_is_dropped_and_a_bad_row_is_an_error(tmp_path, values):
    case = tmp_path / "case"
    shutil.copytree(RUN, case)
    dat = case / "postProcessing/spreader/Q_spreader/0/wallHeatFlux.dat"
    whole = dat.read_text()
    recipe = get_recipe("cht-steady")
    cfg, before = values
    dat.write_text(whole + "2001\tspreader_to_hea")  # the pull caught it mid-line
    assert read_outputs(case, recipe.outputs(cfg)) == before
    lines = whole.splitlines()
    lines.insert(-2, "1999\tspreader_to_heater\tN/A\tN/A\tN/A")
    dat.write_text("\n".join(lines) + "\n")
    with pytest.raises(RecipeError, match="a row that isn't numbers"):
        read_outputs(case, recipe.outputs(cfg))


def test_division_by_zero_in_a_measure_is_nan_not_a_crash():
    import math

    assert math.isnan(evaluate("a / b", {"a": 1.0, "b": 0.0}))
    with pytest.raises(RecipeError, match="unsupported"):
        evaluate("True + 1", {})


def test_results_and_verify_on_folders_that_arent_cases(tmp_path):
    (tmp_path / "empty").mkdir()
    result = runner.invoke(app, ["results", str(tmp_path / "empty")])
    assert result.exit_code == 1 and "not a case foamtools built" in result.output
    case = tmp_path / "case"
    shutil.copytree(RUN, case)
    (case / "foamtools.json").write_text("{half")
    result = runner.invoke(app, ["results", str(case)])
    assert result.exit_code == 1 and "foamtools.json: not readable" in result.output
    problem = tmp_path / "problem"
    shutil.copytree(PROBLEM, problem)
    (problem / "measure.yaml").unlink()
    result = runner.invoke(app, ["verify", str(problem), "--case", str(RUN)])
    assert result.exit_code == 1 and "measure.yaml" in result.output
    assert "Traceback" not in result.output
    shutil.copy(PROBLEM / "measure.yaml", problem / "measure.yaml")
    (problem / "expected.yaml").write_text("problem: x\n")
    result = runner.invoke(app, ["verify", str(problem), "--case", str(RUN)])
    assert result.exit_code == 1 and "no quantities" in result.output
