"""Fingerprints of the files each verification case generates, per recipe version.

A recipe's version must change whenever its generated output changes (results are only
comparable at the same version; foamtools.json records it). test_build_fingerprints
rebuilds every verification case and compares with tests/data/build_fingerprints.json:
same version but different files means the version wasn't bumped.

After bumping a recipe's version on purpose, record the new fingerprints:

    python tests/build_fingerprints.py --write
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECORD = ROOT / "tests" / "data" / "build_fingerprints.json"


def fingerprint(case: Path) -> str:
    """SHA-256 over every generated file's path and bytes, except foamtools.json
    (which holds the git state and build-time details)."""
    h = hashlib.sha256()
    # order by the POSIX path string: sorting WindowsPath objects ignores case, which
    # would give a different hash on Windows than on Linux for the same files
    files = (p for p in case.rglob("*") if p.is_file())
    for f in sorted(files, key=lambda p: p.relative_to(case).as_posix()):
        rel = f.relative_to(case).as_posix()
        if rel == "foamtools.json":
            continue
        h.update(rel.encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def current() -> dict:
    from foamtools.config.load import load_config
    from foamtools.recipes import get_recipe

    found: dict = {}
    with tempfile.TemporaryDirectory() as tmp:
        for problem in sorted((ROOT / "verification").iterdir()):
            if not (problem / "case.yaml").is_file():
                continue
            raw, base = load_config(problem / "case.yaml")
            recipe = get_recipe(raw["recipe"])
            case = recipe.generate(
                raw, Path(tmp) / problem.name, git={"commit": None, "dirty": None}, base_dir=base
            )
            entry = found.setdefault(recipe.name, {"version": recipe.version, "cases": {}})
            entry["cases"][problem.name] = fingerprint(case)
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="record the current fingerprints")
    data = current()
    if parser.parse_args().write:
        text = json.dumps(data, indent=2, sort_keys=True) + "\n"
        RECORD.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {RECORD}")
    else:
        json.dump(data, sys.stdout, indent=2, sort_keys=True)


if __name__ == "__main__":
    main()
