"""Goal histories (Flow Simulation's goal plot): each output's series from postProcessing,
its settle limit from system/settle, the JSON the add-in reads. No solver: a recorded run's
files in a case built with stop_when_settled."""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from foamtools.cli import app
from foamtools.config.load import load_config
from foamtools.recipes import get_recipe
from foamtools.results.history import _thin, read_histories, read_settle

ROOT = Path(__file__).resolve().parents[1]
PROBLEM = ROOT / "verification" / "convective_faces"
RUN = ROOT / "tests" / "data" / "convective_faces_run"
GIT = {"commit": "0" * 40, "dirty": False}
runner = CliRunner()


@pytest.fixture
def case(tmp_path):
    cfg, base = load_config(PROBLEM / "case.yaml")
    cfg = copy.deepcopy(cfg)
    cfg["run"]["convergence"]["stop_when_settled"] = {"T_K": 0.001, "Q_W": 1e-7}
    built = get_recipe("cht-steady").generate(cfg, tmp_path / "c", git=GIT, base_dir=base)
    shutil.copytree(RUN / "postProcessing", built / "postProcessing")
    return built


def _outputs(case):
    recipe = get_recipe("cht-steady")
    prov = json.loads((case / "foamtools.json").read_text(encoding="utf-8"))
    return recipe.outputs(recipe.validate(prov["config"]))


def test_series_and_limits(case):
    found, settle = read_histories(case, _outputs(case))
    assert settle.window == 1000
    t = found["T_max_slab"]
    assert t.limit == 0.001 and t.unit == "K" and len(t.times) == len(t.values) > 2
    assert t.times == sorted(t.times)
    assert found["Q_slab_cooled"].limit == 1e-7  # watched patch by patch (0.22.0)
    assert found["Q_slab_cooled"].values[-1] == pytest.approx(-6.37342237e-4, rel=1e-6)
    assert found["Q_slab_to_air"].limit is None  # an interface: not watched
    # a domain face's sum over regions: the parts that exist (the others carry 0 W)
    assert found["Q_bottom"].values[-1] == pytest.approx(found["Q_bottom_air"].values[-1])
    assert found["Q_bottom"].limit == pytest.approx(1e-7)
    assert "T_top_cap" not in found or found["T_top_cap"].limit is not None


def test_only_globs(case):
    found, _ = read_histories(case, _outputs(case), only=["T_max_*"])
    assert set(found) == {"T_max_air", "T_max_cap", "T_max_slab"}


def test_no_settle_file_means_no_limits(tmp_path):
    shutil.copytree(RUN, tmp_path / "run")
    assert read_settle(tmp_path / "run").window is None
    found, _ = read_histories(tmp_path / "run", _outputs(tmp_path / "run"))
    assert all(h.limit is None for h in found.values())


def test_delta_as_the_watcher_judges():
    from foamtools.results.history import History

    h = History("Q_x", "W", "heat_flow", [float(i) for i in range(1, 11)],
                [0, 0, 0, 0, 0, 1, -1, 1, -1, 1.0])  # fmt: skip
    assert h.delta(4) == 2.0  # range over iterations 7-10
    h.mean = True
    assert h.delta(4) == pytest.approx(0.0)  # halves (7, 8] and (9, 10]: 0 and 0
    assert h.delta(20) is None  # the run is shorter than a window
    assert h.averaged(4) == 0.0


def test_thinning_keeps_the_last_window_whole():
    times = [float(i) for i in range(1, 10001)]
    t, v, n = _thin(times, times, 500, 2000)
    assert n == 5 and t[-1] == 10000.0
    assert [x for x in t if x > 9500] == [float(i) for i in range(9501, 10001)]
    assert len(t) < 2600


def test_cli_json_and_csv(case, tmp_path):
    out = tmp_path / "h.json"
    csv = tmp_path / "h.csv"
    result = runner.invoke(app, ["history", str(case), "--outputs", "T_max_*", "--json", str(out),
                                 "--csv", str(csv)])  # fmt: skip
    assert result.exit_code == 0, result.output
    assert "delta, last 1000" in result.output and "T_max_slab" in result.output
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["foamtools_history"] == 1 and doc["window"] == 1000
    slab = next(o for o in doc["outputs"] if o["name"] == "T_max_slab")
    assert slab["limit"] == 0.001 and len(slab["iterations"]) == len(slab["values"])
    assert slab["last_window"][0] <= slab["values"][-1] <= slab["last_window"][1]
    assert slab["delta"] == pytest.approx(slab["last_window"][1] - slab["last_window"][0])
    assert slab["last_window"][0] <= slab["averaged"] <= slab["last_window"][1]
    head = csv.read_text(encoding="utf-8").splitlines()[0]
    assert head.startswith("iteration,T_max_air [K]")


def test_results_json_writes_histories_beside(case, tmp_path):
    out = tmp_path / "r" / "results.json"
    result = runner.invoke(app, ["results", str(case), "--json", str(out)])
    assert result.exit_code == 0, result.output
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["history"] == "results_history.json"
    hist = json.loads((out.parent / "results_history.json").read_text(encoding="utf-8"))
    assert {o["name"] for o in hist["outputs"]} >= {"T_max_slab", "Q_slab_cooled", "Q_bottom"}
