# foamtools

Generate, run and verify OpenFOAM cases (ESI **v2512**) from a YAML description.
Cases are generated on a Windows PC and meshed and solved on a Mac over SSH.

Status: early. The recipe framework and the first verification problem exist; no
recipe is usable yet. See `CLAUDE.md` for how the codebase is organised and the rules
it follows, and `docs/adding-a-recipe.md` for how recipes are built.

## Install (PC)

```powershell
cd $HOME\Documents\foam
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .[dev]
pytest
```

## Run cases on the Mac (today)

`foam.ps1` sends a case to the Mac, runs it and copies results back:

```powershell
.\foam.ps1 push   C:\path\to\case
.\foam.ps1 run    case
.\foam.ps1 status case
.\foam.ps1 pull   case C:\path\to
```

## Layout

```
src/foamtools/      the package (recipes, provenance, CLI)
verification/       problems with known answers that recipes must reproduce
docs/               guides, starting with adding-a-recipe.md
tests/              pytest, runs without OpenFOAM
foam.ps1, foam-remote.sh   remote running (to be absorbed by the CLI)
```
