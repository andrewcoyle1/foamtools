# foamtools

Generate, run and verify OpenFOAM cases (ESI **v2512**) from a YAML description.
Cases are generated on a PC and meshed and solved on a run host (a Mac, or any Linux
machine or WSL with OpenFOAM) over SSH.

One recipe, `cht-steady` (conjugate heat transfer: solids, buoyant laminar air,
radiation, contact resistance; blocks or STL geometry), verified against 21 problems
with known answers (`verification/`). See `CLAUDE.md` for how the codebase is organised
and the rules it follows, `docs/config-format.md` for the config, and
`docs/adding-a-recipe.md` for how recipes are built.

## Install (PC)

```powershell
cd $HOME\Documents\foam
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .[dev]
pytest
```

## From CAD to results

```powershell
# 1. CAD: with the assembly open in SOLIDWORKS (pip install -e .[solidworks] once) ...
foamtools geometry solidworks C:\export --only 'lid*' --only 'tray*'   # globs; omit for all
#    (read-only; about 1 ms a triangle, so name the CFD bodies in a big assembly;
#    --configuration 'Rev B' exports that configuration, then shows the active one again)
#    ... or run tools/fusion/FoamtoolsExport in Fusion (one STL per body, metres)
foamtools geometry import C:\export --out project\geometry --only lid_v3 --name lid_v3=lid `
  --config project\case.yaml --gravity -y --ambient-degc 25
# 2. Config: --config drafts it from the bodies: CAD materials and their properties
#    (SOLIDWORKS), a mesh level per body from its thickness, a domain, the outside air,
#    every space the bodies enclose as sealed air, flat contacts with their areas (for
#    resistances), overlapping bodies. Fill in its TODOs (heat sources, missing
#    properties) and check the guesses. Without --config: paste the printed regions.
foamtools check project\case.yaml
foamtools build project\case.yaml              # -> cases\<name>
# 3. Run on the host (once: write ~/.foamtools.yaml, then foamtools setup)
foamtools push cases\<name>
foamtools run  cases\<name> --watch            # Ctrl+C stops watching, not the run
foamtools pull cases\<name>
foamtools results cases\<name>
foamtools history cases\<name> --outputs 'T_max_*'   # each output per iteration vs its settle limit
foamtools report cases\<name> [--choices f.choices.json]   # one self-contained HTML page
```

## The interactive prompt

`foamtools` on its own, in a terminal, opens a prompt. Every command works there as
`/command` with the same options; Tab completes commands, options, paths, host names
and a case's files; Up/Down and Ctrl+R search the history (`~/.foamtools_history`). A
status bar shows the run host and the current case, which the case commands use when
none is given:

```text
foamtools> /build project\case.yaml           (the built case becomes the current one)
foamtools> /cat controlDict                   (a file of it)
foamtools> /push
foamtools> /run --watch
foamtools> /cat log.remote -n 40 --remote     (the copy on the run host)
foamtools> /host wsl                          (this session's run host)
foamtools> !dir cases                         (a command in the system shell)
```

`/help` lists everything, `/help <command>` gives its options; Ctrl+D leaves.

## Looking at files: `foamtools cat`

```powershell
foamtools cat cases\box                       # the case's files, with sizes
foamtools cat cases\box controlDict           # one, by its name or path
foamtools cat cases\box log.remote -n 40      # the last 40 lines (large files: the last 200)
foamtools cat box settle.log --remote         # the case's copy on the run host
foamtools cat project\case.yaml               # the config resolved: materials merged, defaults
foamtools cat project\case.yaml --files       # the files build would write ...
foamtools cat project\case.yaml fvSchemes     # ... and one of them (a dry run, nothing kept)
foamtools cat hosts                           # ~/.foamtools.yaml
foamtools cat materials al_6060               # the shared materials library
```

## Run hosts

`~/.foamtools.yaml` names the machines that run cases (SSH must work without a
password; nothing in foamtools ever asks for one):

```yaml
default: mac
hosts:
  mac:
    ssh: me@192.168.1.10
    fallback: me@my-mac.local       # optional: tried when the first can't connect
  wsl:
    local: true                     # run here (Linux, macOS, WSL)
    cases: ~/runs
    env: ~/of-env.sh                # the script that loads OpenFOAM
```

`foamtools setup [--host H]` installs the helper (`foam-remote.sh`) on the host; run it
again after the helper changes. Then `push`, `run` (`--clean`, `--command`, `--watch`), `status`,
`watch` (`--log`; `--once`: one plain frame, for programs), `settled`, `stop`, `pull` (`--to`), `list`, `cat --remote`, `shell`
and `mpitest` all take `--host`. A case keeps its folder name on the host; `push` and `pull` replace
the folder at the other end and keep the old one as `<name>.previous`. A case that
still holds a run (pushed again after a pull) needs `run --clean` to start from scratch:
a plain `run` is refused, since Allrun would skip every step that has a log.

## Studies

- **Parameter sweeps**: one base config, named variants and/or a grid of values
  (`docs/config-format.md`, Sweeps):

  ```powershell
  foamtools study sweep project\tray_emissivity.yaml   # -> cases\tray_emissivity\
  foamtools push cases\tray_emissivity
  foamtools run  cases\tray_emissivity               # its cases one after another
  foamtools pull cases\tray_emissivity
  foamtools study results cases\tray_emissivity --outputs "T_max_*" --celsius --csv s.csv
  ```

- **Mesh studies** with a grid-convergence index: `foamtools study mesh` and
  `foamtools study results` (Celik et al. 2008).

## Layout

```
src/foamtools/      the package (config, recipes, results, studies, remote, CLI)
verification/       problems with known answers that recipes must reproduce
tools/fusion/       the Fusion export script (SOLIDWORKS: foamtools geometry solidworks)
docs/               the config format, adding a recipe, plans
tests/              pytest, runs without OpenFOAM
foam-remote.sh      the helper on the run host (installed by foamtools setup)
```
