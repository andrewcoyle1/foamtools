"""Command-line entry point: ``foamtools <command>``.

Commands are added as each layer is built (see CLAUDE.md).
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from pydantic import BaseModel

from foamtools import OPENFOAM_TARGET, __version__
from foamtools.config.load import load_config, read_yaml
from foamtools.config.schema import CaseConfig
from foamtools.provenance import read_provenance, without_unset
from foamtools.recipes import RecipeError, available_recipes, get_recipe
from foamtools.recipes.base import validate_model
from foamtools.results.compare import (
    SETTLED_FRACTION,
    compare,
    energy_balance,
    format_checks,
)
from foamtools.results.fixture import trim_case
from foamtools.results.read import read_earlier, read_outputs, run_state

app = typer.Typer(no_args_is_help=True, help="Generate, run and verify OpenFOAM cases.")


def _schema_for(recipe: object) -> type[BaseModel]:
    return get_recipe(str(recipe)).Config


@app.command()
def version() -> None:
    """Show the foamtools version and the OpenFOAM release it targets."""
    typer.echo(f"foamtools {__version__} (targets OpenFOAM {OPENFOAM_TARGET})")


@app.command()
def recipes() -> None:
    """List the recipes that are available."""
    found = available_recipes()
    if not found:
        typer.echo("No recipes yet.")
        return
    for name, cls in found.items():
        typer.echo(f"{name:20s} v{cls.version:8s} {cls.solver}")


@app.command()
def check(config: Annotated[Path, typer.Argument(exists=True, dir_okay=False)]) -> None:
    """Validate a config file and print a summary of the case it describes."""
    try:
        raw, _ = load_config(config)
        cfg = validate_model(_schema_for(raw.get("recipe")), raw, str(config))
    except RecipeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    typer.echo(summary(cfg))  # type: ignore[arg-type]


@app.command()
def build(
    config: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    out: Annotated[Path, typer.Option(help="parent folder for the case")] = Path("cases"),
    overwrite: Annotated[bool, typer.Option(help="replace an existing case")] = False,
) -> None:
    """Generate the OpenFOAM case a config describes, into OUT/<name>."""
    try:
        raw, base_dir = load_config(config)
        recipe = get_recipe(str(raw.get("recipe")))
        case = recipe.generate(
            raw, out / str(raw.get("name")), overwrite=overwrite, base_dir=base_dir
        )
    except OSError as exc:  # e.g. no permission to replace an old case
        typer.echo(f"Couldn't write the case: {exc}", err=True)
        raise typer.Exit(1) from None
    except RecipeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    solver = recipe.solver_for(recipe.validate(raw))
    typer.echo(f"Built {case}  ({recipe.name} {recipe.version}, {solver})")
    typer.echo(f"Run it on the Mac:  .\\foam.ps1 push {case}  then  .\\foam.ps1 run {case.name}")


def _load_case(case: Path, require_finished: bool = False):
    """(recipe, validated config, output values) for a finished case."""
    prov = read_provenance(case)
    recipe = get_recipe(prov["recipe"]["name"])
    cfg = recipe.validate(prov["config"])
    solver = recipe.solver_for(cfg)
    finished, last_time = run_state(case, solver)
    if finished is None:
        typer.echo(f"note: no log.{solver}; can't confirm the run finished", err=True)
    elif not finished:
        msg = (
            f"{case}: the run hasn't finished (log.{solver} has no 'End'; "
            f"last time step {last_time}). It may still be running or have stopped: "
            "pull again when it ends, or read the log."
        )
        if require_finished:
            raise RecipeError(msg)
        typer.echo(f"warning: {msg}", err=True)
    if prov["recipe"]["version"] != recipe.version:
        typer.echo(
            f"note: case built with {recipe.name} {prov['recipe']['version']}, "
            f"installed version is {recipe.version}",
            err=True,
        )
    values = read_outputs(case, recipe.outputs(cfg), cfg.run.window, cfg.run.write_every)
    return recipe, cfg, values, prov


def _earlier(case: Path, recipe, cfg) -> dict[str, float]:
    """Output values to measure drift against: one write interval before the end
    (steady), or means over the first half of the averaging window (transient)."""
    return read_earlier(case, recipe.outputs(cfg), cfg.run.write_every, cfg.run.window)


def _mean_files(recipe, cfg) -> list[str]:
    """Files of ``steady_mean`` outputs: a fixture keeps their last write interval of
    rows, so its means and drifts come out as the full run's."""
    return sorted({o.file for o in recipe.outputs(cfg) if o.steady_mean})


def _drift_span(cfg) -> str:
    """What the drift is measured over, for messages."""
    if cfg.run.window is not None:
        return "the averaging window (mean of the whole window vs its first half)"
    return f"the last {cfg.run.write_every} iterations"


@app.command()
def results(case: Annotated[Path, typer.Argument(exists=True, file_okay=False)]) -> None:
    """Print a finished case's outputs, how much each changed over the last write
    interval, and the energy balance."""
    try:
        recipe, cfg, values, _ = _load_case(case)
        balance = energy_balance(cfg, values)
        every = cfg.run.write_every
        earlier = _earlier(case, recipe, cfg)
    except RecipeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    window = cfg.run.window
    if window is None:
        heads = ("final", f"change, last {every} its")
        before_text = f"{every} iterations before the end"
    else:
        typer.echo(f"means over {window[0]:g}-{window[1]:g} s; change: window minus first half")
        heads, before_text = ("mean", "change"), "over the window's first half"
    typer.echo(f"{'output':32s} {heads[0]:>16s} {heads[1]:>22s}")
    for name, value in values.items():
        change = f"{value - earlier[name]:+22.3e}" if name in earlier else f"{'?':>22s}"
        typer.echo(f"{name:32s} {value:16.6f} {change}")
    if earlier.keys() >= values.keys():
        before = energy_balance(cfg, earlier)
        typer.echo(f"energy balance mismatch {before_text}: {before.rel_error:.2e}")
    limit = cfg.run.convergence.energy_balance_rel
    ok = "OK" if balance.rel_error <= limit else "NOT CLOSED"
    stored = f", stored {balance.stored_W:.6g} W" if window is not None else ""
    typer.echo(
        f"energy balance: in {balance.in_W:.6g} W, out {balance.out_W:.6g} W{stored}, "
        f"mismatch {balance.rel_error:.2e} (limit {limit:g})  {ok}"
    )


@app.command()
def fixture(
    case: Annotated[Path, typer.Argument(exists=True, file_okay=False)],
    out: Annotated[Path, typer.Argument(help="new folder, e.g. tests/data/<problem>_run")],
) -> None:
    """Trim a finished case into a small test fixture (rows at write times only)."""
    try:
        recipe, cfg, _, _ = _load_case(case, require_finished=True)
        files = trim_case(case, out, cfg.run.write_every, cfg.run.window, _mean_files(recipe, cfg))
    except RecipeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    size = sum(f.stat().st_size for f in files)
    typer.echo(f"wrote {len(files)} files to {out} ({size / 1024:.0f} KB)")


@app.command()
def verify(
    problem: Annotated[Path, typer.Argument(exists=True, file_okay=False)],
    case: Annotated[Path, typer.Option(exists=True, file_okay=False, help="finished case")],
) -> None:
    """Compare a finished verification case with its problem's expected values."""
    try:
        recipe, cfg, values, prov = _load_case(case, require_finished=True)
        raw, _ = load_config(problem / "case.yaml")
        built_from = recipe.validate(raw).model_dump(mode="json")
        if without_unset(built_from) != without_unset(prov["config"]):
            raise RecipeError(
                f"{case} wasn't built from {problem / 'case.yaml'} as it is now; rebuild it"
            )
        earlier = _earlier(case, recipe, cfg)
        checks = compare(
            read_yaml(problem / "expected.yaml"),
            read_yaml(problem / "measure.yaml"),
            values,
            earlier,
        )
        balance = energy_balance(cfg, values)
    except RecipeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    typer.echo(f"{problem.name}: {recipe.name} {prov['recipe']['version']}, case {case}")
    typer.echo(format_checks(checks))
    limit = cfg.run.convergence.energy_balance_rel
    balance_ok = balance.rel_error <= limit
    typer.echo(
        f"energy balance mismatch {balance.rel_error:.2e} (limit {limit:g})  "
        f"{'PASS' if balance_ok else 'FAIL'}"
    )
    moving = [c.name for c in checks if c.settled is False]
    unknown = [c.name for c in checks if c.settled is None]
    span = _drift_span(cfg)
    if unknown:
        typer.echo(
            f"drift unknown for {len(unknown)} of {len(checks)} quantities: no earlier "
            f"value over {span} (written once, trimmed data, a mesh value such as a "
            "volume, which has no history, or a quantity marked stationary: false)"
        )
    if moving:
        typer.echo(
            f"still moving: {', '.join(moving)} changed by more than "
            f"{SETTLED_FRACTION:g} x tolerance over {span}; run longer"
        )
    passed = all(c.passed for c in checks) and balance_ok and not moving
    typer.echo("VERIFIED" if passed else "NOT VERIFIED")
    if not passed:
        raise typer.Exit(1)


study_app = typer.Typer(no_args_is_help=True, help="Studies derived from one config.")
app.add_typer(study_app, name="study")


@study_app.command("mesh")
def study_mesh(
    config: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    out: Annotated[Path, typer.Option(help="parent folder for the study")] = Path("cases"),
    ratio: Annotated[float, typer.Option(help="refinement ratio per offset")] = 1.5,
    offsets: Annotated[
        str, typer.Option(help='refinement offsets, e.g. 0,1,2 or "0 1 2"')
    ] = "0,1,2",
    overwrite: Annotated[bool, typer.Option(help="replace an existing study")] = False,
) -> None:
    """Build a mesh-refinement study: the config at several refinement offsets, into
    OUT/<name>_mesh/<name>_m<offset>, with study.json."""
    from foamtools.studies.mesh import build_study, read_study

    try:
        try:
            ks = tuple(int(k) for k in offsets.replace(",", " ").split())
        except ValueError:
            raise RecipeError(f"--offsets: whole numbers, e.g. 0,1,2 (got {offsets!r})") from None
        raw, base_dir = load_config(config)
        folder = build_study(
            raw, config, base_dir, out, ratio=ratio, offsets=ks, overwrite=overwrite
        )
        study = read_study(folder)
    except OSError as exc:
        typer.echo(f"Couldn't write the study: {exc}", err=True)
        raise typer.Exit(1) from None
    except RecipeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    names = [study["cases"][str(k)] for k in study["offsets"]]
    typer.echo(
        f"Built {folder}: {len(names)} cases, ratio {study['ratio']:g}, offsets "
        f"{' '.join(str(k) for k in study['offsets'])} ({study['recipe']['name']} "
        f"{study['recipe']['version']})"
    )
    typer.echo("Run each case locally (Linux shell with OpenFOAM loaded):")
    for n in names:
        typer.echo(f"  cd {(folder / n).as_posix()} && ./Allrun")
    typer.echo("or on the Mac (PowerShell):")
    for n in names:
        typer.echo(f"  .\\foam.ps1 push {folder / n}; .\\foam.ps1 run {n}")
    typer.echo(f"then pull each case back and run: foamtools study results {folder}")


@study_app.command("results")
def study_results(
    folder: Annotated[Path, typer.Argument(exists=True, file_okay=False)],
    csv: Annotated[Path | None, typer.Option(help="also write a tidy CSV here")] = None,
    problem: Annotated[
        Path | None,
        typer.Option(exists=True, file_okay=False, help="verification problem to check"),
    ] = None,
) -> None:
    """Grid-convergence estimate (Celik et al. 2008) from a finished mesh study: per
    output the three values, observed order, extrapolated value and GCI."""
    from foamtools.studies.mesh import (
        accept,
        estimate,
        format_acceptance,
        format_result,
        read_study,
        write_csv,
    )

    try:
        study = read_study(folder)
        cases = _study_cases(folder, study)
        names = list(cases[0].values)
        units: dict[str, str] = {}
        expected = measure = None
        settled: dict[str, bool] = {}
        if problem is not None:
            expected = read_yaml(problem / "expected.yaml")
            measure = read_yaml(problem / "measure.yaml")
            _check_study_problem(folder, study, problem)
            settled = _add_measured(cases, expected, measure)
            names = list(expected["quantities"]) + names
            units = {q: e["unit"] for q, e in expected["quantities"].items()}
        result = estimate(cases, names)
        result.units = units
    except RecipeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    typer.echo(f"{folder.name}: ratio {study['ratio']:g}, mesh 1 is the finest")
    typer.echo(format_result(result))
    if csv is not None:
        write_csv(result, csv)
        typer.echo(f"wrote {csv}")
    if expected is None:
        return
    all_ok = True
    balanced = all(c.balance_rel <= c.balance_limit for c in cases)
    for q, entry in expected["quantities"].items():
        g = result.estimates.get(q)
        if g is None:
            typer.echo(f"{q}: not on three meshes", err=True)
            all_ok = False
            continue
        a = accept(q, g, float(entry["value"]), balanced and settled[q])
        typer.echo("")
        typer.echo(format_acceptance(a, g))
        all_ok = all_ok and a.passed
    if not all_ok:
        raise typer.Exit(1)


@study_app.command("fixture")
def study_fixture(
    folder: Annotated[Path, typer.Argument(exists=True, file_okay=False)],
    out: Annotated[Path, typer.Argument(help="new folder, e.g. tests/data/<problem>_study")],
) -> None:
    """Trim a finished study into a test fixture: study.json and each case trimmed as
    `foamtools fixture` does (tests re-check the GCI from it)."""
    from foamtools.studies.mesh import STUDY_FILE, read_study

    try:
        study = read_study(folder)
        if out.exists():
            raise RecipeError(f"{out} exists; choose a new folder")
        files = []
        for k in study["offsets"]:
            name = study["cases"][str(k)]
            recipe, cfg, _, _ = _load_case(folder / name, require_finished=True)
            files += trim_case(
                folder / name,
                out / name,
                cfg.run.write_every,
                cfg.run.window,
                _mean_files(recipe, cfg),
            )
        (out / STUDY_FILE).write_bytes((folder / STUDY_FILE).read_bytes())
    except RecipeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    size = sum(f.stat().st_size for f in files)
    typer.echo(f"wrote {len(files) + 1} files to {out} ({size / 1024:.0f} KB)")


def _study_cases(folder: Path, study: dict):
    """Load every case of a study (finished ones only, as verify)."""
    from foamtools.studies.mesh import StudyCase, mesh_size

    cases = []
    for k in study["offsets"]:
        case = folder / study["cases"][str(k)]
        if not case.is_dir():
            raise RecipeError(f"{case}: missing (pull it back from where it ran)")
        recipe, cfg, values, _ = _load_case(case, require_finished=True)
        earlier = _earlier(case, recipe, cfg)
        balance = energy_balance(cfg, values)
        cases.append(
            StudyCase(
                offset=k, folder=case, mesh=mesh_size(case, cfg), values=dict(values),
                earlier=earlier, balance_rel=balance.rel_error,
                balance_limit=cfg.run.convergence.energy_balance_rel,
                finished=run_state(case, recipe.solver_for(cfg))[0],
            )
        )  # fmt: skip
    return cases


def _check_study_problem(folder: Path, study: dict, problem: Path) -> None:
    """Each case must be the problem's config at its offset (as verify checks)."""
    raw, _ = load_config(problem / "case.yaml")
    recipe = get_recipe(str(raw.get("recipe")))
    for k in study["offsets"]:
        case = folder / study["cases"][str(k)]
        mesh = {**raw.get("mesh", {}), "refinement_offset": k, "refinement_ratio": study["ratio"]}
        want = recipe.validate({**raw, "mesh": mesh}).model_dump(mode="json")
        if without_unset(want) != without_unset(read_provenance(case)["config"]):
            raise RecipeError(
                f"{case} wasn't built from {problem / 'case.yaml'} at offset {k} as it is "
                "now; rebuild the study"
            )


def _add_measured(cases, expected: dict, measure: dict) -> dict[str, bool]:
    """Add each expected quantity, measured as measure.yaml says, to every case's
    values; return whether it settled on every case (verify's drift rule)."""
    settled = {q: True for q in expected["quantities"]}
    for c in cases:
        for check in compare(expected, measure, c.values, c.earlier):
            if check.name in c.values:
                raise RecipeError(f"measure.yaml: {check.name} is also an output name")
            c.values[check.name] = check.measured
            if check.earlier is not None:
                c.earlier[check.name] = check.earlier
            settled[check.name] = settled[check.name] and check.settled is True
    return settled


def summary(cfg: CaseConfig) -> str:
    """A short human-readable description of a validated config."""
    lines = [f"OK  {cfg.name}  (recipe {cfg.recipe}, geometry {cfg.geometry.mode})", "regions:"]
    for name, r in cfg.regions.items():
        power = f"  {r.power_W:g} W" if r.heat_sources else ""
        lines.append(f"  {name:16s} {r.type:6s} {r.material}{power}")
    if cfg.interfaces:
        lines.append("interfaces:")
        for itf in cfg.interfaces:
            lines.append(f"  {itf.between[0]} - {itf.between[1]}: R = {itf.contact.R:.3g} m2K/W")
    lines.append("boundaries:")
    for name, b in cfg.boundaries.items():
        lines.append(f"  {name:16s} {b.condition.type}")
    lines.append(f"total heat input: {cfg.total_power_W:g} W")
    if cfg.run.transient is not None:
        t = cfg.run.transient
        lines.append(
            f"transient: to {t.end_time_s:g} s, outputs averaged from {t.average_from_s:g} s"
            + (f", starting from ../{t.start_from}" if t.start_from else "")
        )
    elif cfg.run.write_interval is None:
        lines.append(
            "note: run.write_interval isn't set, so results are written once and "
            "`verify`/`results` can't tell whether they had settled. "
            f"Set it to about {max(cfg.run.iterations // 4, 1)}."
        )
    return "\n".join(lines)


if __name__ == "__main__":
    app()
