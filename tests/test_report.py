"""The HTML report (Flow Simulation's Report) and equation goals in Python. No solver: a
recorded run's files, re-built with stop_when_settled for settle criteria."""

from __future__ import annotations

import copy
import json
import re
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from foamtools.cli import app
from foamtools.config.load import load_config
from foamtools.recipes import get_recipe
from foamtools.results.equation import EquationError, evaluate

ROOT = Path(__file__).resolve().parents[1]
PROBLEM = ROOT / "verification" / "convective_faces"
RUN = ROOT / "tests" / "data" / "convective_faces_run"
GIT = {"commit": "0" * 40, "dirty": False}
runner = CliRunner()

VALUES = {"T_max_a": 350.0, "T_max_b": 340.0, "Q_x_to_y": 2.0, "Q_x_to_z": 3.0}


@pytest.mark.parametrize(
    ("expr", "want"),
    [
        ("T_max_a - T_max_b", 10.0),
        ("sum(Q_x_to_*)", 5.0),
        ("max(T_max_a, T_max_b) - 273.15", 76.85),
        ("max(sum(T_max_*), 1)", 690.0),
        ("-2^2", -4.0),
        ("2^3^2", 512.0),
        ("2^-1", 0.5),
        ("abs(Q_x_to_y - Q_x_to_z) * 1e3", 1000.0),
        ("{Q_x_to_y} / (1 + 1)", 1.0),
        ("min(1, 2, sum(Q_x_to_y, 4))", 1.0),
    ],
)
def test_equations_as_the_add_in(expr, want):
    assert evaluate(expr, VALUES) == pytest.approx(want)


@pytest.mark.parametrize(
    ("expr", "why"),
    [
        ("T_max_*", "matches 2 outputs"),
        ("nope + 1", "no output nope"),
        ("1 / 0", "not a finite number"),
        ("(1 + 2", "')' missing"),
        ("foo(1)", "no function foo"),
        ("1 +", "something missing"),
        ("abs(1, 2)", "abs() takes one value"),
    ],
)
def test_equation_errors(expr, why):
    with pytest.raises(EquationError, match=re.escape(why)):
        evaluate(expr, VALUES)


@pytest.fixture
def case(tmp_path):
    cfg, base = load_config(PROBLEM / "case.yaml")
    cfg = copy.deepcopy(cfg)
    cfg["run"]["convergence"]["stop_when_settled"] = {"T_K": 0.001, "Q_W": 1e-7}
    built = get_recipe("cht-steady").generate(cfg, tmp_path / "c", git=GIT, base_dir=base)
    shutil.copytree(RUN / "postProcessing", built / "postProcessing")
    for log in RUN.glob("log.*"):
        shutil.copy(log, built / log.name)
    return built


def test_report_with_choices(case, tmp_path):
    choices = tmp_path / "s.choices.json"
    choices.write_text(json.dumps({
        "foamtools_choices": 1, "title": "Cooled slab <study>",
        "description": "a test study", "goals": ["T_max_*", "Q_slab_cooled"],
        "equation_goals": [
            {"name": "Rise", "expression": "T_max_slab - 300", "unit": "K"},
            {"name": "Twice", "expression": "2 * {Rise}", "unit": "K"},
            {"name": "Broken", "expression": "T_max_ + 1"},
        ],
    }), encoding="utf-8")  # fmt: skip
    out = tmp_path / "r" / "report.html"
    result = runner.invoke(app, ["report", str(case), "--choices", str(choices), "--out", str(out)])
    assert result.exit_code == 0, result.output
    page = out.read_text(encoding="utf-8")
    assert page.startswith("<!DOCTYPE html>") and "\r" not in page
    assert "Cooled slab &lt;study&gt;" in page and "a test study" in page  # escaped
    for heading in ("Goals", "Energy balance", "Goal plots", "Cut plots", "Setup", "All outputs"):
        assert f"<h2>{heading}</h2>" in page
    # equation goals worked out in order, the error said; T_max_slab 321.265 K
    assert re.search(r"<b>Rise</b></td><td>21\.27</td>|<b>Rise</b></td><td>-251\.\d\d</td>", page)
    assert "no output T_max_" in page
    # goals: three T_max_ and Q_slab_cooled, each plotted with its criterion
    assert page.count('<figure class="plot">') == 4
    assert "vs criterion 0.001 K" in page and "100 % settled" in page
    # self-contained: no links to other files or the web
    assert not re.search(r'(src|href)="(?!data:)', page)
    assert "mismatch" in page and "OK" in page


def test_report_without_choices_defaults(case):
    result = runner.invoke(app, ["report", str(case)])
    assert result.exit_code == 0, result.output
    page = (case / "report.html").read_text(encoding="utf-8")
    assert page.count('<figure class="plot">') == 3  # the T_max_ outputs
    assert "slab.stl" in page and "geometry/slab.stl" not in page  # an STL by its file name
