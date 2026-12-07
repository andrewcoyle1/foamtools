"""The recipe version must change whenever generated output changes."""

from __future__ import annotations

import json

from build_fingerprints import RECORD, current


def test_generated_output_changes_only_with_a_version_bump():
    recorded = json.loads(RECORD.read_text(encoding="utf-8"))
    for recipe, now in current().items():
        before = recorded.get(recipe)
        hint = "run python tests/build_fingerprints.py --write"
        assert before is not None, f"{recipe}: no fingerprints recorded; {hint}"
        if now["version"] == before["version"]:
            changed = sorted(
                name
                for name in set(now["cases"]) | set(before["cases"])
                if now["cases"].get(name) != before["cases"].get(name)
            )
            assert not changed, (
                f"{recipe} {now['version']}: generated files changed for {changed} but the "
                "version didn't. Bump the recipe's version (and its changelog), then run "
                "python tests/build_fingerprints.py --write"
            )
        else:
            raise AssertionError(
                f"{recipe}: version is {now['version']}, fingerprints are for "
                f"{before['version']}; run python tests/build_fingerprints.py --write"
            )
