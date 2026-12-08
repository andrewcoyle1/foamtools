# Adding a recipe

A **recipe** turns a validated config into a complete, runnable OpenFOAM case for one
kind of problem: for example steady conjugate heat transfer (`cht-steady`), steady
external aerodynamics (`external-steady`) or single-region buoyant flow. This guide
is the contract every recipe follows. A recipe that skips a step here isn't finished.

Read `CLAUDE.md` first: it covers the two-machine setup, the v2512-only rule and the
decisions every recipe inherits.

---

## 1. What a recipe is and isn't

A recipe **is**:
- a recipe-specific config schema (what the user must and may specify),
- a template derived from an official OpenFOAM v2512 tutorial,
- a `build()` function that writes the case with foamlib,
- a declared set of standard outputs (what `results/` will contain),
- at least one verification problem with a known answer, and its tolerance,
- a README that states the physics, assumptions and limits.

A recipe **is not**:
- a place for project-specific values (geometry, materials of one product, names),
- a general OpenFOAM wrapper. If two case types need different solvers or region
  structures, they're two recipes.

Name recipes `<physics>-<time>`: `cht-steady`, `cht-transient`, `external-steady`.

## 2. Folder layout

```
src/foamtools/recipes/<recipe_name>/
  recipe.py        # the Recipe subclass
  schema.py        # recipe-specific pydantic models
  template.py      # dictionaries transcribed from the base tutorial(s), each
                   # with its source; or template/ holding copied files
  README.md        # physics, assumptions, limits, base tutorial, version
verification/<problem>/
  case.yaml        # config that exercises the recipe
  expected.yaml    # reference values + tolerances + source of each value
  measure.yaml     # how each quantity is measured from the outputs
  analytic.py      # computes the reference where it is analytic; writes
                   # expected.yaml via foamtools.verification.expected_yaml
  README.md        # what the problem tests and why the answer is known
tests/recipes/test_<recipe_name>.py
```

## 3. The interface

Every recipe subclasses `foamtools.recipes.base.Recipe` (sketch; `base.py` is
authoritative once written):

```python
class Recipe(ABC):
    name: ClassVar[str]  # "cht-steady"
    version: ClassVar[str]  # bump when generated output changes
    solver: ClassVar[str]  # "chtMultiRegionSimpleFoam"
    base_tutorial: ClassVar[str]  # path under $FOAM_TUTORIALS, v2512
    Config: ClassVar[type[BaseModel]]

    @abstractmethod
    def build(self, cfg: Config, case_dir: Path) -> None:
        """Write a complete case into case_dir (which must not exist)."""

    @abstractmethod
    def outputs(self, cfg: Config) -> list[Output]:
        """Quantities this case will report, with units and file locations."""
```

Rules for `build()`:
- **Start from the template, then write with foamlib.** Don't assemble dictionaries
  from strings. Don't add keywords the template doesn't have unless you've checked
  them against a v2512 tutorial or `foamDictionary` on the Mac.
- **Deterministic.** Sorted region and patch order, no timestamps, no randomness.
  Same config + recipe version → byte-identical files.
- **Write `Allrun` and `Allclean`** with `#!/bin/sh` (as the tutorials do), LF
  endings and OpenFOAM's `RunFunctions`, so each step logs to `log.<app>`. Follow
  every essential `runApplication` with `|| exit 1` so a failed step stops the run.
  `Allrun` must run unattended and finish by writing the standard outputs.
- **Write `foamtools.json`** (provenance: resolved config, hash, git commit, recipe
  name and version, OpenFOAM target).
- **Honour `mesh.refinement_offset` (and `refinement_ratio`), or reject it.** Mesh
  studies (`foamtools study mesh`) build the same config at several offsets and
  compare the results; a recipe that ignored the offset would hand back the same mesh
  three times and a meaningless grid-convergence estimate. Refine by
  `cfg.mesh.refinement_factor` (ratio ** offset), keep axes that are one cell thick
  (`cfg.thin_axes()`) at one cell, and build offset 0 exactly as before. Until a
  recipe can, it must raise a RecipeError naming `mesh.refinement_offset` for any
  value but 0. (`cht-steady` honours it from 0.7.0: `CaseConfig.refined_cells()` in
  blocks mode, `CaseConfig.background_cell_size()` in stl mode.)
- **Fail at build time, not on the Mac.** If the config is inconsistent (a region
  with no material, an interface naming a missing region, a heat source on a fluid),
  raise a clear error naming the YAML key.

## 4. Building a new recipe, step by step

1. **Pick the base tutorial.** Find the closest v2512 tutorial for the physics. Note
   its exact path and confirm it runs unmodified on the Mac (`foamtools push` and `run` it as is). If
   the tutorial doesn't run, choose another; never debug a template you haven't seen
   work.
2. **Transcribe it into `template.py`** (or copy files into `template/`) and strip
   only what's project-specific (its mesh,
   geometry, case-specific values). Keep the numerics as the tutorial has them until a
   verification case gives a reason to change them, and record every change and its
   reason in the recipe README.
3. **Write the schema.** Start from the shared models in `config/schema.py` (regions,
   materials, boundaries, mesh, run settings) and add only what this physics needs.
   Every field gets a unit in its name or docstring, a type, and a default only when
   a default is genuinely safe.
4. **Write `build()`** following the rules above.
5. **Declare standard outputs** (section 5) and generate the function objects that
   produce them.
6. **Add the verification problem(s)** (section 6). Pick these *before* tuning
   anything, so that agreement isn't the product of tuning.
7. **Write the tests** (section 7).
8. **Run verification on the Mac** (`foamtools verify <problem> --case <case>`).
   Set `run.write_interval` (about a quarter of the iterations) so `verify` can see
   whether each quantity has settled: one that moved by more than 0.1 x its tolerance
   over the last write interval is MOVING and fails. `verify` also refuses a run
   whose solver log has no `End`. Small residuals are not proof of convergence; the
   energy balance and the drift are. Then save a trimmed copy with
   `foamtools fixture <case> tests/data/<problem>_run` so pytest keeps checking it,
   record the results in the verification README
   (numbers, tolerance, mesh, date, recipe version), and only then mark the recipe
   usable in the recipe README.
9. **Update `CLAUDE.md`** "Current state" and the command list.

## 5. Standard outputs

Every recipe reports through OpenFOAM function objects, so results arrive in
`postProcessing/` and a results-only pull is enough. Each declared `Output` names:
- the quantity and unit (`T_max`, K; `Q`, W; `Q_rad`, W; `p_drop`, Pa),
- the region and/or patch it belongs to,
- the function object type that produces it and the file it lands in.

Minimum set for each family:

| Family | Required outputs |
|---|---|
| Heat transfer (any `cht-*`) | max and volume-average T per solid region; heat flow per external patch group (total and radiative, where radiation is on); global energy balance (sources vs. heat leaving) |
| Flow (any) | residual history; forces/coefficients or pressure drop as relevant; mass-flow balance |
| All | residuals; the quantities named as convergence goals in the config |

The energy or mass balance is not optional: a case whose balance doesn't close
within the stated tolerance is reported as not converged, whatever the residuals say.

Use function-object names that are stable across configs, e.g. `T_<region>`,
`Q_<patchGroup>`, so `results/read.py` doesn't need per-case code.

## 6. Verification problems

Each recipe needs at least one problem with an answer known **independently** of
OpenFOAM. In order of preference:

1. **Analytic:** an exact solution (e.g. 1D conduction through layers with a contact
   resistance; two-surface radiation exchange between grey plates).
2. **Published benchmark:** a standard reference with tabulated values (e.g. the de
   Vahl Davis natural-convection square cavity). Cite the source and the table.
3. **Cross-code:** agreement with another solver on the same problem. This is the
   weakest kind; use it only alongside 1 or 2.

Each verification problem tests one thing on purpose, so a failure points at one
cause. For a new recipe, cover every physics feature it switches on: if a recipe has
radiation, contact resistance and buoyancy, it needs a check for each.

`expected.yaml` holds, per quantity: the reference value, the tolerance and where
both come from. Tolerances are justified (mesh study, discretisation order, benchmark
uncertainty), never chosen after seeing the result.

## 7. Tests

| Test | Where | What it checks |
|---|---|---|
| Unit | PC, `pytest`, every change | `build()` succeeds on each verification config; every file re-reads with foamlib; required files exist; `Allrun` is LF and executable-ready; output is deterministic (build twice, compare bytes); bad configs raise errors naming the key |
| Smoke | Mac, before merging a recipe change | a verification case meshes and runs a few iterations without error |
| Verify | Mac, before first project use and after any change to numerics or BCs | full verification runs meet their tolerances |

Unit tests must not need OpenFOAM, the Mac or the network.

## 8. Versioning

Bump a recipe's `version` whenever its generated output changes. Results are only
comparable across runs with the same recipe version, and `foamtools.json` records it.
`tests/test_build_fingerprints.py` enforces this: it rebuilds every verification case
and fails if the generated files changed while the version didn't. After a deliberate
bump, add a changelog entry to the recipe README and run
`python tests/build_fingerprints.py --write`. A refactor must leave every fingerprint
unchanged; if one moves, the refactor changed behaviour.
Note the change and the reason in the recipe README's changelog.

## 9. Checklist

- [ ] Base tutorial named, confirmed running unmodified on v2512
- [ ] Template copied; every deviation from the tutorial listed with its reason
- [ ] Schema: units, types, safe defaults only, clear errors
- [ ] `build()`: foamlib only, deterministic, `Allrun`/`Allclean`, `foamtools.json`
- [ ] Standard outputs declared and produced, including the balance check
- [ ] Verification problem per physics feature, with justified tolerances
- [ ] Unit tests pass without OpenFOAM; smoke run passes on the Mac
- [ ] Verification results recorded with numbers, mesh and recipe version
- [ ] Recipe README: physics, assumptions, limits, changelog
- [ ] `CLAUDE.md` current state updated
