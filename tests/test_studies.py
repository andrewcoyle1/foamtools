"""foamtools study mesh / study results, without OpenFOAM.

Most tests build a real study and then give each case SYNTHETIC results (outputs that
follow an exact power law in h, and a solver log ending in End): they check the
plumbing (reading, ordering, cell sizes, acceptance), not OpenFOAM. Recorded real
study runs, when present in tests/data/<problem>_study, are re-checked at the end.
"""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from foamtools.cli import app
from foamtools.config.load import load_config
from foamtools.provenance import read_provenance
from foamtools.recipes import get_recipe
from foamtools.studies.mesh import mesh_size, read_study

ROOT = Path(__file__).resolve().parents[1]
CAVITY = ROOT / "verification" / "heated_cavity_gci"
runner = CliRunner()


def build(tmp_path: Path, *extra: str) -> Path:
    result = runner.invoke(
        app, ["study", "mesh", str(CAVITY / "case.yaml"), "--out", str(tmp_path), *extra]
    )
    assert result.exit_code == 0, result.output
    return tmp_path / "heated_cavity_gci_mesh"


def nusselt_factor() -> float:
    measure = (CAVITY / "measure.yaml").read_text()
    return float(measure.split("Q_hot * ")[1].split()[0])


def fake_run(case: Path, nu: float, *, drift: float = 0.0, finished: bool = True) -> None:
    """Write the postProcessing files and solver log a finished cavity run would have,
    with Nu (hot wall) = ``nu`` at the end and ``nu - drift`` 1000 iterations earlier."""
    q = nu / nusselt_factor()
    q_before = (nu - drift) / nusselt_factor()
    pp = case / "postProcessing" / "cavity"
    tables = {
        "T_max_cavity/0/volFieldValue.dat": ("max(T)", None, 300.41),
        "T_mean_cavity/0/volFieldValue.dat": ("volAverage(T)", None, 300.0),
        "T_hot/0/surfaceFieldValue.dat": ("areaAverage(T)", None, 300.414),
        "T_cold/0/surfaceFieldValue.dat": ("areaAverage(T)", None, 299.586),
        "T_insulated/0/surfaceFieldValue.dat": ("areaAverage(T)", None, 300.0 + q * 1e3),
    }
    for rel, (col, _, value) in tables.items():
        path = pp / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# Time\t{col}\n9000\t{value}\n10000\t{value}\n")
    flux = pp / "Q_cavity/0/wallHeatFlux.dat"
    flux.parent.mkdir(parents=True, exist_ok=True)
    rows = ["# Wall heat-flux", "# Time\tpatch\tmin\tmax\tintegral"]
    for t, qq in ((9000, q_before), (10000, q)):
        rows += [f"{t}\thot\t0\t0\t{qq!r}", f"{t}\tcold\t0\t0\t{-qq!r}", f"{t}\tinsulated\t0\t0\t0"]
    flux.write_text("\n".join(rows) + "\n")
    (case / "log.chtMultiRegionSimpleFoam").write_text(
        "Time = 10000\n\n" + ("End\n" if finished else "")
    )


def nu_of(cells: int, c: float = 0.9, p: float = 2.0) -> float:
    """Exact power law around Hortmann's 2.2448, h = L / cells."""
    return 2.2448 + c * (0.05 / cells) ** p


def fake_study(folder: Path, **kw) -> None:
    study = read_study(folder)
    for k, cells in zip(study["offsets"], (40, 60, 90), strict=True):
        fake_run(folder / study["cases"][str(k)], nu_of(cells, **kw))


# -- study mesh -------------------------------------------------------------------------


def test_study_mesh_builds_three_cases_and_study_json(tmp_path):
    folder = build(tmp_path)
    study = read_study(folder)
    assert study["ratio"] == 1.5 and study["offsets"] == [0, 1, 2]
    assert study["recipe"] == {"name": "cht-steady", "version": get_recipe("cht-steady").version}
    assert study["config"].endswith("heated_cavity_gci/case.yaml")
    for k, cells in zip((0, 1, 2), (40, 60, 90), strict=True):
        case = folder / f"heated_cavity_gci_m{k}"
        mesh = read_provenance(case)["config"]["mesh"]
        assert mesh["refinement_offset"] == k and mesh["refinement_ratio"] == 1.5
        assert (case / "Allrun").exists()
        assert f"({cells} {cells} 1)" in (case / "system/cavity/blockMeshDict").read_text()


def test_study_mesh_options_and_overwrite(tmp_path):
    folder = build(tmp_path, "--ratio", "2", "--offsets", "-1,0,1")
    study = read_study(folder)
    assert study["ratio"] == 2.0 and study["offsets"] == [-1, 0, 1]
    assert set(study["cases"].values()) == {
        "heated_cavity_gci_mn1", "heated_cavity_gci_m0", "heated_cavity_gci_m1"
    }  # fmt: skip
    again = runner.invoke(app, ["study", "mesh", str(CAVITY / "case.yaml"), "--out", str(tmp_path)])
    assert again.exit_code == 1 and "already exists" in again.output
    bad = runner.invoke(
        app, ["study", "mesh", str(CAVITY / "case.yaml"), "--out", str(tmp_path / "b"),
              "--offsets", "0,1"],
    )  # fmt: skip
    assert bad.exit_code == 1 and "three" in bad.output
    rebuilt = runner.invoke(
        app, ["study", "mesh", str(CAVITY / "case.yaml"), "--out", str(tmp_path),
              "--offsets", "0,1,2", "--overwrite"],
    )  # fmt: skip
    assert rebuilt.exit_code == 0, rebuilt.output
    assert sorted(p.name for p in folder.iterdir()) == [
        "heated_cavity_gci_m0",
        "heated_cavity_gci_m1",
        "heated_cavity_gci_m2",
        "study.json",
    ]  # fmt: skip  (the offset -1 case isn't left behind to be pushed)


def test_mesh_size_blocks_is_exact(tmp_path):
    folder = build(tmp_path)
    raw, _ = load_config(CAVITY / "case.yaml")
    for k, cells in zip((0, 1, 2), (40, 60, 90), strict=True):
        case = folder / f"heated_cavity_gci_m{k}"
        cfg = get_recipe("cht-steady").validate(read_provenance(case)["config"])
        size = mesh_size(case, cfg)
        assert size.dims == 2 and size.cells == cells * cells
        assert size.h == pytest.approx(0.05 / cells, rel=1e-12)


def test_mesh_size_stl_reads_check_mesh_logs(tmp_path):
    run = ROOT / "tests" / "data" / "annulus_conduction_run"  # a real stl-mode run
    cfg = get_recipe("cht-steady").validate(read_provenance(run)["config"])
    size = mesh_size(run, cfg)
    assert size.cells == 7228 and size.dims == 2
    # meshed area = volume / slab depth (0.5 mm): the annulus, pi (26^2 - 10^2) mm^2
    assert size.measure == pytest.approx(9.0460524e-07 / 0.0005)
    assert size.measure == pytest.approx(3.14159265 * (0.026**2 - 0.010**2), rel=2e-3)


# -- study results ----------------------------------------------------------------------


def test_study_results_recovers_the_power_law_and_accepts(tmp_path):
    folder = build(tmp_path)
    fake_study(folder)
    out = tmp_path / "gci.csv"
    result = runner.invoke(
        app, ["study", "results", str(folder), "--problem", str(CAVITY), "--csv", str(out)]
    )
    assert result.exit_code == 0, result.output
    assert "ACCEPTED" in result.output and "NOT ACCEPTED" not in result.output
    rows = list(csv.DictReader(out.open(encoding="utf-8-sig")))
    nu = [r for r in rows if r["quantity"] == "Nu_hot"]
    assert [int(r["cells"]) for r in nu] == [8100, 3600, 1600]  # mesh 1 is the finest
    # Nu goes through Q = Nu / factor and back, so round-off amplified by the small
    # mesh differences limits this end-to-end check (test_gci.py holds 1e-9 on p)
    assert float(nu[0]["p"]) == pytest.approx(2.0, abs=1e-6)
    assert float(nu[0]["phi_ext"]) == pytest.approx(2.2448, abs=1e-9)
    # every output gets an estimate too (Q_hot follows the same law)
    assert {r["quantity"] for r in rows} >= {"Nu_hot", "Q_hot", "T_mean_cavity"}


def test_study_results_without_problem(tmp_path):
    folder = build(tmp_path)
    fake_study(folder)
    result = runner.invoke(app, ["study", "results", str(folder)])
    assert result.exit_code == 0, result.output
    assert "Q_hot" in result.output and "ACCEPTED" not in result.output
    # constant outputs have no observed order: said so, not a number
    assert "round-off" in result.output


def test_study_results_fails_criteria_it_should(tmp_path):
    folder = build(tmp_path)
    fake_study(folder, c=-0.9)  # converging from below: fine, still accepted
    ok = runner.invoke(app, ["study", "results", str(folder), "--problem", str(CAVITY)])
    assert ok.exit_code == 0, ok.output
    fake_study(folder, p=0.6)  # order outside 1..3, and the band misses
    bad = runner.invoke(app, ["study", "results", str(folder), "--problem", str(CAVITY)])
    assert bad.exit_code == 1
    assert "3 observed order" in bad.output and "NOT ACCEPTED" in bad.output


def test_study_results_flags_oscillation(tmp_path):
    folder = build(tmp_path)
    study = read_study(folder)
    for k, nu in zip(study["offsets"], (2.2600, 2.2400, 2.2500), strict=True):
        fake_run(folder / study["cases"][str(k)], nu)
    result = runner.invoke(app, ["study", "results", str(folder), "--problem", str(CAVITY)])
    assert result.exit_code == 1
    assert "oscillatory" in result.output and "2 monotonic convergence (s = -1)" in result.output


def test_study_results_flags_moving_cases(tmp_path):
    folder = build(tmp_path)
    fake_study(folder)
    study = read_study(folder)
    fake_run(folder / study["cases"]["2"], nu_of(90), drift=0.01)  # > 0.1 x 0.0225
    result = runner.invoke(app, ["study", "results", str(folder), "--problem", str(CAVITY)])
    assert result.exit_code == 1
    assert "1 finished, settled, energy balance" in result.output and "FAIL" in result.output
    assert "iteration noise" in result.output


def test_study_results_refuses_unfinished_or_missing_cases(tmp_path):
    folder = build(tmp_path)
    fake_study(folder)
    study = read_study(folder)
    fake_run(folder / study["cases"]["1"], nu_of(60), finished=False)
    result = runner.invoke(app, ["study", "results", str(folder)])
    assert result.exit_code == 1 and "hasn't finished" in result.output
    shutil.rmtree(folder / study["cases"]["1"])
    result = runner.invoke(app, ["study", "results", str(folder)])
    assert result.exit_code == 1 and "missing" in result.output


def test_study_results_refuses_cases_from_another_config(tmp_path):
    folder = build(tmp_path)
    fake_study(folder)
    prov = folder / "heated_cavity_gci_m1" / "foamtools.json"
    data = json.loads(prov.read_text())
    data["config"]["boundaries"]["hot"]["condition"]["T_K"] = 301.0
    prov.write_text(json.dumps(data))
    result = runner.invoke(app, ["study", "results", str(folder), "--problem", str(CAVITY)])
    assert result.exit_code == 1 and "rebuild the study" in result.output


def test_study_fixture_trims_and_still_passes(tmp_path):
    folder = build(tmp_path)
    fake_study(folder)
    out = tmp_path / "heated_cavity_gci_study"
    result = runner.invoke(app, ["study", "fixture", str(folder), str(out)])
    assert result.exit_code == 0, result.output
    assert (out / "study.json").is_file()
    assert not (out / "heated_cavity_gci_m0" / "Allrun").exists()  # trimmed: results only
    again = runner.invoke(app, ["study", "results", str(out), "--problem", str(CAVITY)])
    assert again.exit_code == 0, again.output
    assert "ACCEPTED" in again.output and "NOT ACCEPTED" not in again.output


# -- recorded real studies --------------------------------------------------------------

STUDIES = sorted((ROOT / "tests" / "data").glob("*_study"))
GCI_PROBLEMS = ("annulus_conduction_gci", "heated_cavity_gci")

# What each recorded study gave (cht-steady 0.8.0, local OpenFOAM v2412, 7 Dec 2026),
# as stated in its README: the primary quantity's p, extrapolated value, GCI_fine and
# the five acceptance criteria (finished/settled/balanced, monotonic, 1 <= p <= 3,
# reference in band, extrapolation helps). A recorded FAIL stays a FAIL here: the test
# pins the finding, it doesn't hide it.
RECORDED = {
    "heated_cavity_gci": ("Nu_hot", 1.981, 2.245168, 0.00136, (True,) * 5),
    "annulus_conduction_gci": (
        "Q_in", 2.931, 0.0018656174, 0.000134, (True, True, True, True, False)
    ),
}  # fmt: skip


@pytest.mark.parametrize("study", STUDIES, ids=lambda p: p.name)
def test_every_recorded_study_still_gives_its_result(study):
    """Each recorded study (trimmed real runs, tests/data/<problem>_study) is re-read:
    the GCI is recomputed from the recorded numbers and must give the recorded result,
    criterion by criterion."""
    from foamtools.cli import _add_measured, _study_cases
    from foamtools.config.load import read_yaml
    from foamtools.studies.mesh import accept, estimate

    name = study.name.removesuffix("_study")
    problem = ROOT / "verification" / name
    quantity, p, ext, gci, criteria = RECORDED[name]
    cases = _study_cases(study, read_study(study))
    expected = read_yaml(problem / "expected.yaml")
    settled = _add_measured(cases, expected, read_yaml(problem / "measure.yaml"))
    g = estimate(cases, [quantity]).estimates[quantity]
    assert g.p == pytest.approx(p, abs=0.0005)
    assert g.phi_ext == pytest.approx(ext, rel=1e-6)
    assert g.gci_fine == pytest.approx(gci, rel=0.01)
    balanced = all(c.balance_rel <= c.balance_limit for c in cases)
    ref = float(expected["quantities"][quantity]["value"])
    a = accept(quantity, g, ref, balanced and settled[quantity])
    found = (a.finished, a.monotonic, a.order_ok, a.in_band, a.extrapolation_helps)
    assert found == criteria
    # and the CLI agrees (exit 0 only when every criterion passes)
    result = runner.invoke(app, ["study", "results", str(study), "--problem", str(problem)])
    assert result.exit_code == (0 if all(criteria) else 1), result.output


def test_studies_recorded_for_all_gci_problems():
    assert {s.name.removesuffix("_study") for s in STUDIES} == set(GCI_PROBLEMS) == set(RECORDED)
