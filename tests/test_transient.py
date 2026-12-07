"""run.transient (cht-steady 0.11.0): chtMultiRegionFoam cases, warm starts, and
results as means over an averaging window with the heat stored."""

from __future__ import annotations

import copy
import fnmatch
from pathlib import Path

import pytest
from foamlib import FoamFile

from foamtools.config.load import load_config
from foamtools.provenance import read_provenance
from foamtools.recipes import RecipeError, get_recipe
from foamtools.recipes.base import Output
from foamtools.results.compare import energy_balance
from foamtools.results.fixture import MAX_WINDOW_TIMES, trim_case
from foamtools.results.read import read_earlier, read_outputs

ROOT = Path(__file__).resolve().parents[1]
WALL = ROOT / "verification" / "composite_wall" / "case.yaml"
CHANNEL = ROOT / "verification" / "buoyant_channel" / "case.yaml"
GIT = {"commit": "0" * 40, "dirty": False}
TRANSIENT = {"end_time_s": 100.0, "write_interval_s": 25.0, "average_from_s": 50.0}


def transient(path: Path, **extra) -> dict:
    raw = copy.deepcopy(load_config(path)[0])
    raw["run"] = {
        "transient": {**TRANSIENT, **extra},
        "convergence": {"residual": 1e-6, "energy_balance_rel": 0.005},
    }
    return raw


def build(raw: dict, tmp_path: Path) -> Path:
    return get_recipe("cht-steady").generate(raw, tmp_path / raw["name"], git=GIT)


# -- config ---------------------------------------------------------------------------


def test_exactly_one_of_iterations_and_transient():
    recipe = get_recipe("cht-steady")
    raw = transient(WALL)
    raw["run"]["iterations"] = 100
    with pytest.raises(RecipeError, match="exactly one of run.iterations"):
        recipe.validate(raw)
    del raw["run"]["iterations"], raw["run"]["transient"]
    with pytest.raises(RecipeError, match="exactly one of run.iterations"):
        recipe.validate(raw)


@pytest.mark.parametrize(
    "change, message",
    [
        ({"average_from_s": 100.0}, "average_from_s must be before end_time_s"),
        ({"write_interval_s": 200.0}, "write_interval_s must be at most end_time_s"),
        ({"start_from": "../elsewhere"}, "start_from"),
    ],
)
def test_transient_block_is_checked(change, message):
    with pytest.raises(RecipeError, match=message):
        get_recipe("cht-steady").validate(transient(WALL, **change))


def test_settling_and_iteration_writes_are_for_steady_runs():
    recipe = get_recipe("cht-steady")
    raw = transient(WALL)
    raw["run"]["convergence"]["stop_when_settled"] = {"T_K": 0.01, "Q_W": 0.01}
    with pytest.raises(RecipeError, match="stop_when_settled is for steady runs"):
        recipe.validate(raw)
    raw = transient(WALL)
    raw["run"]["write_interval"] = 10
    with pytest.raises(RecipeError, match="write_interval_s"):
        recipe.validate(raw)


# -- build ----------------------------------------------------------------------------


def test_solid_case_runs_chtMultiRegionFoam(tmp_path):
    case = build(transient(WALL), tmp_path)
    control = FoamFile(case / "system/controlDict")
    assert control["application"] == "chtMultiRegionFoam"
    assert control["endTime"] == 100.0
    assert control["writeControl"] == "adjustable"
    assert control["writeInterval"] == 25.0
    assert control["maxCo"] == 0.6 and control["maxDi"] == 10.0
    assert control["adjustTimeStep"] is True
    assert control["deltaT"] == 1e-3
    # heat flows every step, for the window means
    for fo in control["functions"].values():
        if fo["type"] == "wallHeatFlux":
            assert fo["executeControl"] == "timeStep"
    assert FoamFile(case / "system/fvSolution")["PIMPLE"]["nOuterCorrectors"] == 1
    schemes = FoamFile(case / "system/heater/fvSchemes")
    assert schemes["ddtSchemes"]["default"] == "Euler"
    solution = FoamFile(case / "system/heater/fvSolution")
    assert set(solution["solvers"]) == {"h", "hFinal"}
    assert solution["solvers"]["hFinal"]["relTol"] == 0
    assert solution["solvers"]["h"]["tolerance"] == pytest.approx(1e-8)
    assert "SIMPLE" not in solution and "PIMPLE" in solution
    prov = read_provenance(case)
    assert prov["recipe"]["solver"] == "chtMultiRegionFoam"
    assert "mapFields" not in (case / "Allrun").read_text()


def test_fluids_are_rejected_for_now(tmp_path):
    with pytest.raises(RecipeError, match="transient runs support solid regions only"):
        build(transient(CHANNEL), tmp_path)


def test_parked_fluid_dictionaries_drop_bounded_and_have_final_solvers():
    from foamtools.recipes.cht_steady import template

    schemes = template.transient_schemes(template.fluid_fv_schemes(False))
    assert schemes["ddtSchemes"]["default"] == "Euler"
    div = schemes["divSchemes"]
    assert div["div(phi,U)"] == ("Gauss", "linearUpwind", "grad(U)")
    assert div["div(phi,K)"] == ("Gauss", "linear")
    solution = template.fluid_fv_solution_transient(1e-6, 0.0)
    assert set(solution["solvers"]) == {
        "rho", "rhoFinal", "p_rgh", "p_rghFinal", "U", "UFinal", "h", "hFinal"
    }  # fmt: skip
    assert solution["PIMPLE"]["nCorrectors"] == 2


def test_steady_cases_are_unchanged_by_the_mode(tmp_path):
    raw = load_config(WALL)[0]
    case = build(raw, tmp_path)
    assert FoamFile(case / "system/controlDict")["application"] == "chtMultiRegionSimpleFoam"
    assert FoamFile(case / "system/heater/fvSchemes")["ddtSchemes"]["default"] == "steadyState"


def test_start_from_maps_every_region_after_the_split(tmp_path):
    case = build(transient(WALL, start_from="composite_wall"), tmp_path)
    text = (case / "Allrun").read_text()
    assert '[ -d ../composite_wall ] || { echo "start_from: ../composite_wall not found"' in text
    mapping = (
        "runApplication -s heater mapFields ../composite_wall -consistent "
        "-sourceTime latestTime -sourceRegion heater -targetRegion heater || exit 1"
    )
    assert mapping in text
    assert text.index("splitMeshRegions") < text.index(mapping)
    assert "-sourceRegion spreader -targetRegion spreader" in text


def test_allclean_removes_fractional_times_but_not_the_initial_fields(tmp_path):
    # 0.11.0 to 0.12.1 removed "0.*", which is also 0.orig: './Allclean && ./Allrun'
    # then ran with no fields (an enclosure run on the Mac, 7 Dec 2026)
    case = build(transient(WALL), tmp_path)
    lines = (case / "Allclean").read_text().splitlines()
    patterns = [w for line in lines if line.startswith("rm -rf ") for w in line.split()[2:]]

    def removed(name: str) -> bool:
        return any(fnmatch.fnmatchcase(name, p) for p in patterns)

    assert all(removed(t) for t in ("0", "0.1", "0.005", "12", "200.5", "processor3"))
    assert not removed("0.orig")
    assert not any(removed(n) for n in ("system", "constant", "Allrun", "foamtools.json"))


def test_transient_outputs_include_temperature_rates(tmp_path):
    recipe = get_recipe("cht-steady")
    cfg = recipe.validate(transient(WALL))
    rates = [o for o in recipe.outputs(cfg) if o.rate]
    assert [o.name for o in rates] == ["dTdt_heater", "dTdt_spreader"]
    assert all(o.function_object == f"T_mean_{o.region}" for o in rates)
    steady = recipe.validate(load_config(WALL)[0])
    assert not any(o.rate for o in recipe.outputs(steady))


# -- results --------------------------------------------------------------------------


def write_dat(path: Path, column: str, rows: list[tuple[float, float]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# Time\t{column}"] + [f"{t:g}\t{v!r}" for t, v in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


MEAN = Output("T_mean_a", "temperature", "K", "T_mean_a",
              "**/T_mean_a/**/volFieldValue.dat", "volAverage(T)", region="a")  # fmt: skip
RATE = Output("dTdt_a", "temperature_rate", "K/s", "T_mean_a",
              "**/T_mean_a/**/volFieldValue.dat", "volAverage(T)",
              region="a", rate=True)  # fmt: skip


def test_window_mean_weights_each_row_by_its_time_step(tmp_path):
    # steps of 1 s then 2 s; the row at time t holds over the step ending at t
    rows = [(0.5, 99.0), (1.0, 100.0), (2.0, 102.0), (4.0, 106.0), (6.0, 110.0), (7.0, 50.0)]
    write_dat(tmp_path / "postProcessing/a/T_mean_a/0/volFieldValue.dat", "volAverage(T)", rows)
    values = read_outputs(tmp_path, [MEAN, RATE], window=(1.0, 6.0))
    assert values["T_mean_a"] == pytest.approx((1 * 102 + 2 * 106 + 2 * 110) / 5)
    assert values["dTdt_a"] == pytest.approx((110 - 100) / 5)
    # verify's earlier value: the first half of the window, 1 to 3.5 s -> rows up to 2.0
    earlier = read_earlier(tmp_path, [MEAN, RATE], 25.0, window=(1.0, 6.0))
    assert earlier["T_mean_a"] == pytest.approx(102.0)
    assert earlier["dTdt_a"] == pytest.approx(2.0)


def test_window_needs_a_row_at_its_start(tmp_path):
    write_dat(
        tmp_path / "postProcessing/a/T_mean_a/0/volFieldValue.dat",
        "volAverage(T)",
        [(2.0, 1.0), (3.0, 2.0)],
    )
    with pytest.raises(RecipeError, match="no row at or before the window start"):
        read_outputs(tmp_path, [MEAN], window=(1.0, 3.0))


def test_energy_balance_counts_heat_stored(tmp_path):
    cfg = get_recipe("cht-steady").validate(transient(WALL))
    values = {f"Q_{b}": 0.0 for b in cfg.boundaries}
    cold = next(b for b, v in cfg.boundaries.items() if v.condition.type == "fixed_temperature")
    values[f"Q_{cold}"] = -0.6 * cfg.total_power_W
    # the remaining 40 % of the power goes into the heater as a temperature rise
    heater = cfg.regions["heater"]
    mat = cfg.materials[heater.material]
    lo, hi = heater.box_m
    volume = (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2])
    rho_cp_v = mat.rho_kg_per_m3 * mat.cp_J_per_kgK * volume
    values["dTdt_heater"] = 0.4 * cfg.total_power_W / rho_cp_v
    values["dTdt_spreader"] = 0.0
    balance = energy_balance(cfg, values)
    assert balance.stored_W == pytest.approx(0.4 * cfg.total_power_W)
    assert balance.rel_error == pytest.approx(0.0, abs=1e-12)


def test_transient_fixture_thins_the_window_and_keeps_its_ends(tmp_path):
    case = tmp_path / "case"
    case.mkdir()
    (case / "foamtools.json").write_text("{}", encoding="utf-8")
    n = 3 * MAX_WINDOW_TIMES + 7
    rows = [(0.1 * i, 300.0 + 0.001 * i) for i in range(1, n + 1)]
    write_dat(case / "postProcessing/a/T_mean_a/0/volFieldValue.dat", "volAverage(T)", rows)
    end = rows[-1][0]
    window = (10.0, end)
    trim_case(case, tmp_path / "fixture", 1.0, window)
    kept = [
        float(ln.split()[0])
        for ln in (tmp_path / "fixture/postProcessing/a/T_mean_a/0/volFieldValue.dat")
        .read_text()
        .splitlines()
        if not ln.startswith("#")
    ]
    assert len(kept) <= MAX_WINDOW_TIMES + 3
    assert kept[0] == pytest.approx(10.0) and kept[-1] == pytest.approx(end)
    full = read_outputs(case, [MEAN, RATE], window)
    trimmed = read_outputs(tmp_path / "fixture", [MEAN, RATE], window)
    assert trimmed["dTdt_a"] == pytest.approx(full["dTdt_a"])
    assert trimmed["T_mean_a"] == pytest.approx(full["T_mean_a"], rel=1e-12)
    early = read_earlier(case, [MEAN, RATE], 1.0, window)
    assert read_earlier(tmp_path / "fixture", [MEAN, RATE], 1.0, window) == pytest.approx(early)
