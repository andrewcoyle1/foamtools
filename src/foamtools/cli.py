"""Command-line entry point: ``foamtools <command>``.

Commands are added as each layer is built (see CLAUDE.md).
"""

from __future__ import annotations

import sys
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

app = typer.Typer(
    help="Generate, run and verify OpenFOAM cases. Without a command, in a terminal: an "
    "interactive prompt (/help there lists its commands).",
    pretty_exceptions_show_locals=False,
)


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    show_version: Annotated[
        bool, typer.Option("--version", is_eager=True, help="show the version and exit")
    ] = False,
) -> None:
    if show_version:
        typer.echo(f"foamtools {__version__} (targets OpenFOAM {OPENFOAM_TARGET})")
        raise typer.Exit()
    if ctx.invoked_subcommand is not None:
        return
    if sys.stdin.isatty() and sys.stdout.isatty():
        from foamtools.repl import run_shell

        run_shell(app)
    else:
        typer.echo(ctx.get_help())
    raise typer.Exit()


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
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="replace an existing case")
    ] = False,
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
    typer.echo(f"Run it:  foamtools push {case}  then  foamtools run {case} --watch")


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
    except (RecipeError, OSError) as exc:
        typer.echo(_problem_error(problem, exc), err=True)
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


def _problem_error(problem: Path, exc: Exception) -> str:
    """A verification problem's file that is missing, said plainly."""
    if isinstance(exc, RecipeError):
        return str(exc)
    return f"{problem}: {exc.strerror or exc}: {exc.filename}"  # type: ignore[attr-defined]


study_app = typer.Typer(
    no_args_is_help=True,
    help="Studies derived from one config.",
    pretty_exceptions_show_locals=False,
)
app.add_typer(study_app, name="study")


@study_app.command("mesh")
def study_mesh(
    config: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    out: Annotated[Path, typer.Option(help="parent folder for the study")] = Path("cases"),
    ratio: Annotated[float, typer.Option(help="refinement ratio per offset")] = 1.5,
    offsets: Annotated[
        str, typer.Option(help='refinement offsets, e.g. 0,1,2 or "0 1 2"')
    ] = "0,1,2",
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="replace an existing study")
    ] = False,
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
    typer.echo("or on the run host, one after another:")
    typer.echo(f"  foamtools push {folder}; foamtools run {folder}")
    typer.echo(f"then: foamtools pull {folder}; foamtools study results {folder}")


@study_app.command("results")
def study_results(
    folder: Annotated[Path, typer.Argument(exists=True, file_okay=False)],
    csv: Annotated[Path | None, typer.Option(help="also write a tidy CSV here")] = None,
    problem: Annotated[
        Path | None,
        typer.Option(exists=True, file_okay=False, help="verification problem to check"),
    ] = None,
    outputs: Annotated[
        str | None, typer.Option(help="sweeps: outputs to show, globs, e.g. 'T_max_*,Q_*'")
    ] = None,
    celsius: Annotated[
        bool, typer.Option("--celsius", help="sweeps: temperatures in degC")
    ] = False,
) -> None:
    """A finished study's results. Mesh study: the grid-convergence estimate (Celik et
    al. 2008), per output the three values, observed order, extrapolated value and GCI.
    Sweep: every output side by side across the cases."""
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
        if study.get("kind") == "sweep":
            if problem is not None:
                raise RecipeError("--problem: only for mesh studies")
            _sweep_results(folder, study, csv, outputs, celsius)
            return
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
    """Trim a finished study (mesh or sweep) into a test fixture: study.json and each
    case trimmed as `foamtools fixture` does (tests re-check the results from it)."""
    from foamtools.studies.mesh import STUDY_FILE, read_study
    from foamtools.studies.sweep import case_names

    try:
        study = read_study(folder)
        if out.exists():
            raise RecipeError(f"{out} exists; choose a new folder")
        files = []
        for name in case_names(study):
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


@study_app.command("sweep")
def study_sweep(
    sweep: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="sweep file")],
    out: Annotated[Path, typer.Option(help="parent folder for the sweep")] = Path("cases"),
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="replace an existing sweep")
    ] = False,
) -> None:
    """Build a parameter sweep: one base config with named variants and/or a grid of
    values (docs/config-format.md, Sweeps), into OUT/<sweep>/<case>, with study.json."""
    from foamtools.studies.mesh import read_study
    from foamtools.studies.sweep import _describe, build_sweep, read_sweep

    try:
        folder = build_sweep(sweep, out, overwrite=overwrite)
        study = read_study(folder)
        spec = read_sweep(sweep)
    except OSError as exc:
        typer.echo(f"Couldn't write the sweep: {exc}", err=True)
        raise typer.Exit(1) from None
    except RecipeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    typer.echo(
        f"Built {folder}: {len(spec.cases)} cases ({study['recipe']['name']} "
        f"{study['recipe']['version']})"
    )
    for c in spec.cases:
        typer.echo(f"  {c.name:32s} {_describe(c)}")
    typer.echo("Run them one after another on the run host:")
    typer.echo(f"  foamtools push {folder}; foamtools run {folder}")
    typer.echo(f"then: foamtools pull {folder}; foamtools study results {folder}")


def _sweep_results(folder: Path, study: dict, csv: Path | None, outputs, celsius) -> None:
    from foamtools.studies.sweep import SweepRow, format_sweep, select, write_sweep_csv

    rows: list[SweepRow] = []
    names: list[str] = []
    for c in study["cases"]:
        row = SweepRow(c["name"], c.get("variant"), c["settings"], "missing")
        rows.append(row)
        case = folder / c["name"]
        if not case.is_dir():
            continue
        try:
            prov = read_provenance(case)
            recipe = get_recipe(prov["recipe"]["name"])
            cfg = recipe.validate(prov["config"])
            finished, _ = run_state(case, recipe.solver_for(cfg))
            if not finished:
                row.state = "not run" if finished is None else "running"
                continue
            row.values = dict(
                read_outputs(case, recipe.outputs(cfg), cfg.run.window, cfg.run.write_every)
            )
            row.earlier = _earlier(case, recipe, cfg)
            row.units = {o.name: o.unit for o in recipe.outputs(cfg)}
            balance = energy_balance(cfg, row.values)
            row.balance_rel = balance.rel_error
            row.balance_limit = cfg.run.convergence.energy_balance_rel
            row.state = "finished"
        except (RecipeError, OSError) as exc:
            row.state = f"error: {exc}"
            continue
        names += [n for n in row.values if n not in names]
    shown = select(names, outputs)
    made = study.get("recipe") or {}
    typer.echo(f"{folder.name}: sweep of {len(rows)} cases ({made.get('name', '?')} "
               f"{made.get('version', '?')})")  # fmt: skip
    typer.echo(format_sweep(study, rows, shown, celsius=celsius))
    if csv is not None:
        write_sweep_csv(study, rows, shown, csv)
        typer.echo(f"wrote {csv}")
    waiting = [r.name for r in rows if not r.finished]
    if waiting:
        typer.echo(f"not finished: {', '.join(waiting)}", err=True)
        raise typer.Exit(1)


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


geometry_app = typer.Typer(
    no_args_is_help=True, help="CAD bodies as STL files.", pretty_exceptions_show_locals=False
)
app.add_typer(geometry_app, name="geometry")


@geometry_app.command("import")
def geometry_import(
    src: Annotated[Path, typer.Argument(exists=True, file_okay=False, help="exported STLs")],
    out: Annotated[Path, typer.Option(help="folder for the checked STLs (metres)")],
    units: Annotated[
        str | None, typer.Option(help="m, cm, mm, in: only for STLs without a manifest")
    ] = None,
    name: Annotated[
        list[str] | None, typer.Option("--name", help="rename a body: old=new (repeat)")
    ] = None,
    skip: Annotated[list[str] | None, typer.Option(help="leave a body out (repeat)")] = None,
    only: Annotated[
        list[str] | None,
        typer.Option(help="import only these bodies (repeat; globs like 'tie_mount_*')"),
    ] = None,
    config_dir: Annotated[
        Path | None, typer.Option(help="write STL paths relative to this folder")
    ] = None,
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="replace STLs already in OUT")
    ] = False,
) -> None:
    """Check and convert exported bodies (geometry solidworks, the Fusion script, or STLs
    saved by hand with --units): closed, outward, volume as in the CAD; written to OUT
    as <name>.stl in metres, with a regions: snippet to paste into the config."""
    from foamtools.geometry.importer import import_bodies, parse_renames, summary

    try:
        bodies = import_bodies(
            src, out, units=units, renames=parse_renames(name or []), skip=tuple(skip or ()),
            only=tuple(only or ()), overwrite=overwrite,
        )  # fmt: skip
    except (RecipeError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    typer.echo(f"Wrote {len(bodies)} STL files to {out}")
    typer.echo(summary(bodies, out, config_dir))


@geometry_app.command("solidworks")
def geometry_solidworks(
    out: Annotated[Path, typer.Argument(help="an empty folder for the STLs and cad_export.json")],
    only: Annotated[
        list[str] | None,
        typer.Option(help="export only these bodies (repeat; globs like 'heatsink*')"),
    ] = None,
    tolerance_mm: Annotated[
        float | None,
        typer.Option(help="facet tolerance in mm (default: SOLIDWORKS' improved quality)"),
    ] = None,
    configuration: Annotated[
        str | None,
        typer.Option(
            help="export this configuration (default: the active one); the active "
            "one is shown again afterwards"
        ),
    ] = None,
) -> None:
    """Export the part or assembly open in SOLIDWORKS: one STL per visible solid body,
    in metres and the assembly's coordinates; then run geometry import on OUT. Needs
    pywin32 (pip install -e .[solidworks]) and SOLIDWORKS running."""
    from foamtools.geometry.solidworks import export

    def progress(k: int, n: int, name: str) -> None:
        typer.echo(f"  [{k}/{n}] {name}", err=True)

    try:
        exp = export(out, only=tuple(only or ()), tolerance_mm=tolerance_mm,
                     configuration=configuration, progress=progress)  # fmt: skip
    except (RecipeError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    conf = f" ({exp.configuration})" if exp.configuration else ""
    typer.echo(f"Exported {len(exp.bodies)} bodies of {exp.document}{conf} to {out}")
    for b in exp.bodies:
        typer.echo(f"  {b['file']:40s} {b['triangles']:7d} triangles  {b['placement']}")
    if exp.skipped:
        typer.echo(f"Left out {len(exp.skipped)}: " + "; ".join(exp.skipped[:10])
                   + (" ..." if len(exp.skipped) > 10 else ""))  # fmt: skip
    typer.echo(f"Next: foamtools geometry import {out} --out <geometry folder>")


@geometry_app.command("check")
def geometry_check(
    stl: Annotated[list[Path], typer.Argument(exists=True, dir_okay=False)],
    units: Annotated[str, typer.Option(help="the files' units: m, cm, mm, in")] = "m",
) -> None:
    """Triangles, closed or not, volume and bounds of STL files."""
    from foamtools.geometry.importer import check_stl

    failed = False
    for path in stl:
        try:
            line = check_stl(path, units)
        except RecipeError as exc:
            line, failed = f"{path.name}: {exc}", True
        failed = failed or "NOT CLOSED" in line
        typer.echo(line)
    if failed:
        raise typer.Exit(1)


# -- running on a host (layer 0: foam-remote.sh on the host) ----------------------------

HostOpt = Annotated[
    str | None, typer.Option("--host", help="run host in ~/.foamtools.yaml (default: its default)")
]
Target = Annotated[str, typer.Argument(help="case or study: a local folder, or its name")]


def _host(name: str | None):
    from foamtools.remote import get_host

    try:
        return get_host(name)
    except RecipeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None


def _helper(host, args: list[str], tty: bool = False) -> None:
    from foamtools.remote import call

    try:
        code = call(host, args, tty=tty)
    except KeyboardInterrupt:
        code = 0
    except (RecipeError, OSError) as exc:
        typer.echo(str(exc), err=True)
        code = 1
    if code:
        raise typer.Exit(code)


def _name(target: str) -> str:
    from foamtools.remote import remote_name

    try:
        return remote_name(target)
    except RecipeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None


@app.command()
def hosts() -> None:
    """List the run hosts in ~/.foamtools.yaml (or FOAMTOOLS_HOSTS)."""
    from foamtools.remote import hosts_file, load_hosts

    try:
        found, default = load_hosts()
    except RecipeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    typer.echo(f"{hosts_file()}:")
    for name, h in found.items():
        where = "local" if h.local else h.ssh + (f" (or {h.fallback})" if h.fallback else "")
        mark = "*" if name == default else " "
        typer.echo(f" {mark} {name:12s} {where}  cases {h.cases or '~/cases'}")


@app.command()
def setup(host: HostOpt = None) -> None:
    """Install foam-remote.sh on the run host (do it again after it changes)."""
    from foamtools.remote import setup as install

    try:
        code = install(_host(host))
    except (RecipeError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    if code:
        raise typer.Exit(code)


@app.command()
def push(
    folder: Annotated[Path, typer.Argument(exists=True, file_okay=False, help="case or study")],
    host: HostOpt = None,
) -> None:
    """Send a case (or a whole study) to the run host, into <cases>/<folder name>.
    The host's folder is replaced; the one it held is kept as <name>.previous."""
    from foamtools.remote import push as send

    try:
        code = send(_host(host), folder)
    except (RecipeError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    if code:
        raise typer.Exit(code)


@app.command()
def run(
    target: Target,
    host: HostOpt = None,
    command: Annotated[
        str | None, typer.Option(help="instead of ./Allrun, e.g. './Allclean && ./Allrun'")
    ] = None,
    clean: Annotated[
        bool,
        typer.Option(
            "--clean", help="start from scratch: ./Allclean first (old mesh, results, logs)"
        ),
    ] = False,
    watch: Annotated[
        bool, typer.Option("--watch", help="then follow it (Ctrl+C stops watching)")
    ] = False,
) -> None:
    """Start a pushed case on the run host (it survives disconnecting), or a study's
    cases one after another. Cases built with stop_when_settled stop once settled. A
    case that still holds an earlier run (e.g. pushed after a pull) is refused unless
    --clean (or --command): Allrun would skip every step and keep the old results."""
    from foamtools.remote import study_cases

    h = _host(host)
    name = _name(target)
    if clean and command is not None:
        typer.echo("--clean or --command, not both", err=True)
        raise typer.Exit(1)
    try:
        cases = study_cases(Path(target)) if Path(target).is_dir() else None
    except RecipeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    if cases is not None:
        if command is not None:
            typer.echo("--command: not for a study (each case runs ./Allrun)", err=True)
            raise typer.Exit(1)
        _helper(h, ["queue", name, *(["--clean"] if clean else []), *cases])
    else:
        if clean:
            command = "./Allclean && ./Allrun"
        _helper(h, ["run", name] + ([command] if command else []))
    if watch:
        _helper(h, ["watch", name], tty=True)


@app.command()
def status(target: Target, host: HostOpt = None) -> None:
    """Running or not, the tail of the newest log, the host's memory."""
    _helper(_host(host), ["status", _name(target)])


@app.command()
def watch(
    target: Target,
    host: HostOpt = None,
    log: Annotated[
        bool, typer.Option("--log", help="the raw log instead of the dashboard")
    ] = False,
) -> None:
    """Follow a running case (or a study's queue) until it ends; Ctrl+C stops watching,
    not the run."""
    _helper(_host(host), ["watch", _name(target)] + (["log"] if log else []), tty=True)


@app.command()
def settled(target: Target, host: HostOpt = None) -> None:
    """Has every watched output settled? (cases built with stop_when_settled)"""
    _helper(_host(host), ["settled", _name(target)])


@app.command()
def stop(target: Target, host: HostOpt = None) -> None:
    """Stop a case's job (or a study's queue) and everything it started."""
    _helper(_host(host), ["stop", _name(target)])


@app.command()
def pull(
    target: Target,
    host: HostOpt = None,
    to: Annotated[
        Path | None, typer.Option(help="parent folder (default: where the local one is)")
    ] = None,
) -> None:
    """Fetch a case or study back (parallel runs reconstructed first). The local folder
    it replaces is kept as <name>.previous."""
    from foamtools.remote import pull as fetch

    try:
        fetch(_host(host), target, to)
    except KeyboardInterrupt:
        raise typer.Exit(130) from None
    except (RecipeError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None


@app.command("list")
def list_cases(host: HostOpt = None) -> None:
    """List the cases on the run host."""
    _helper(_host(host), ["list"])


@app.command("cat")
def cat_command(
    target: Annotated[
        str,
        typer.Argument(
            help="a case or study folder, a config .yaml, hosts, or materials "
            "(with --remote: a case's name on the run host)",
            show_default=False,
        ),
    ],
    file: Annotated[
        str | None,
        typer.Argument(help="a file in it: its path (system/controlDict) or name (controlDict)"),
    ] = None,
    remote: Annotated[
        bool, typer.Option("--remote", help="the case's copy on the run host")
    ] = False,
    host: HostOpt = None,
    tail: Annotated[
        int | None, typer.Option("--tail", "-n", min=0, help="only the last N lines")
    ] = None,
    everything: Annotated[
        bool, typer.Option("--all", help="all of a large file (else its last 200 lines)")
    ] = False,
    files: Annotated[
        bool, typer.Option("--files", help="a config: the files the recipe would write")
    ] = False,
    raw: Annotated[bool, typer.Option("--raw", help="a config: as written, not resolved")] = False,
) -> None:
    """Show a case's files, or one of them; a config resolved, or a file the recipe
    would write for it (a dry run); the hosts file; the materials library.

    \b
    foamtools cat cases\\box                      the case's files
    foamtools cat cases\\box controlDict          one of them, by name or path
    foamtools cat cases\\box log.remote -n 40     the last 40 lines
    foamtools cat box settle.log --remote        the copy on the run host
    foamtools cat box.yaml                       the config, resolved
    foamtools cat box.yaml --files               what `build` would write
    foamtools cat box.yaml system/air/fvSchemes  one of those files (dry run)
    foamtools cat hosts | materials [name]
    """
    from foamtools import show

    try:
        shown = _cat(show, target, file, remote or host is not None, host, tail, everything,
                     files, raw)  # fmt: skip
    except (RecipeError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    if shown.note:
        typer.echo(shown.note, err=True)
    if shown.text:
        typer.echo(shown.text)


def _cat(show, target, file, remote, host, tail, everything, files, raw):
    path = Path(target)
    if remote:
        h = _host(host)
        name = _name(target)
        if file is None:
            return show.Shown(show.remote_listing(h, name))
        return show.remote_file(h, name, file, tail, everything)
    if target in show.KEYWORDS and not path.exists():
        if target == "hosts":
            return show.hosts_text()
        return show.materials_text(file)
    if show.is_config(path):
        if files:
            return show.Shown(show.config_files(path))
        if file is None:
            return show.Shown(show.resolved_config(path, raw_only=raw))
        return show.config_file(path, file, tail, everything)
    if path.is_dir():
        if file is None:
            return show.Shown(show.listing(path))
        return show.local_file(path, file, tail, everything)
    if path.is_file():
        rel = path.name
        return show._with_name(show.text_of(path.read_bytes(), rel, tail, everything), rel)
    raise RecipeError(
        f"'{target}': no such folder or file here. A case on the run host: "
        f"foamtools cat {target} --remote"
    )


@app.command()
def shell(host: HostOpt = None) -> None:
    """An interactive bash on the run host with OpenFOAM loaded, in its case folder."""
    _helper(_host(host), ["shell"], tty=True)


@app.command()
def mpitest(target: Target, host: HostOpt = None) -> None:
    """Which Open MPI settings let a parallel run start (a decomposed case)."""
    _helper(_host(host), ["mpitest", _name(target)])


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
