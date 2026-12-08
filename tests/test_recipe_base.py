"""The Recipe contract: generate(), validation errors, registry, provenance."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import BaseModel, Field

from foamtools.provenance import PROVENANCE_FILE, config_hash, read_provenance
from foamtools.recipes import base
from foamtools.recipes.base import Output, Recipe, RecipeError

FIXED_GIT = {"commit": "0" * 40, "dirty": False}


class DummyConfig(BaseModel):
    name: str
    power_W: float = Field(gt=0)


class DummyRecipe(Recipe):
    name = "dummy"
    version = "1"
    solver = "noSolver"
    base_tutorial = "none"
    Config = DummyConfig

    def build(self, cfg: DummyConfig, case_dir: Path) -> None:
        (case_dir / "system").mkdir()
        (case_dir / "system" / "controlDict").write_bytes(f"power {cfg.power_W};\n".encode())

    def outputs(self, cfg: DummyConfig) -> list[Output]:
        return [Output("T_max", "temperature", "K", "T", "T/0/volFieldValue.dat", "max(T)")]


class FailingRecipe(DummyRecipe):
    name = "failing"

    def build(self, cfg: DummyConfig, case_dir: Path) -> None:
        (case_dir / "partial").write_text("half written")
        raise RuntimeError("boom")


@pytest.fixture
def registry(monkeypatch):
    """An isolated registry, so tests don't leak recipes into each other."""
    monkeypatch.setattr(base, "_REGISTRY", {})
    return base._REGISTRY


def test_generate_writes_case_and_provenance(tmp_path):
    case = DummyRecipe().generate({"name": "a", "power_W": 25}, tmp_path / "c", git=FIXED_GIT)
    assert (case / "system" / "controlDict").read_text() == "power 25.0;\n"
    prov = read_provenance(case)
    assert prov["recipe"] == {
        "name": "dummy",
        "version": "1",
        "solver": "noSolver",
        "base_tutorial": "none",
    }
    assert prov["config"] == {"name": "a", "power_W": 25.0}
    assert prov["config_hash"] == config_hash({"name": "a", "power_W": 25.0})
    assert prov["openfoam_target"] == "ESI v2512"
    assert prov["git"] == FIXED_GIT


def test_generate_is_deterministic(tmp_path):
    raw = {"name": "a", "power_W": 25}
    a = DummyRecipe().generate(raw, tmp_path / "a", git=FIXED_GIT)
    b = DummyRecipe().generate(raw, tmp_path / "b", git=FIXED_GIT)
    files_a = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
    files_b = sorted(p.relative_to(b) for p in b.rglob("*") if p.is_file())
    assert files_a == files_b
    for rel in files_a:
        assert (a / rel).read_bytes() == (b / rel).read_bytes(), rel


def test_provenance_hash_ignores_key_order():
    assert config_hash({"a": 1, "b": {"c": 2, "d": 3}}) == config_hash(
        {"b": {"d": 3, "c": 2}, "a": 1}
    )


def test_provenance_file_uses_lf(tmp_path):
    case = DummyRecipe().generate({"name": "a", "power_W": 1}, tmp_path / "c", git=FIXED_GIT)
    raw = (case / PROVENANCE_FILE).read_bytes()
    assert b"\r\n" not in raw
    json.loads(raw)


def test_existing_directory_is_refused_without_overwrite(tmp_path):
    target = tmp_path / "c"
    target.mkdir()
    (target / "keep").write_text("x")
    with pytest.raises(RecipeError, match="already exists"):
        DummyRecipe().generate({"name": "a", "power_W": 1}, target, git=FIXED_GIT)
    assert (target / "keep").exists()


def test_overwrite_replaces_old_case(tmp_path):
    target = tmp_path / "c"
    DummyRecipe().generate({"name": "a", "power_W": 1}, target, git=FIXED_GIT)
    (target / "stale").write_text("x")
    DummyRecipe().generate({"name": "a", "power_W": 1}, target, overwrite=True, git=FIXED_GIT)
    assert not (target / "stale").exists()
    assert (target / PROVENANCE_FILE).exists()


def test_overwrite_wont_delete_a_folder_foamtools_didnt_build(tmp_path):
    target = tmp_path / "c"
    target.mkdir()
    (target / "thesis.docx").write_text("x")
    with pytest.raises(RecipeError, match="isn't a case foamtools built"):
        DummyRecipe().generate({"name": "a", "power_W": 1}, target, overwrite=True, git=FIXED_GIT)
    assert (target / "thesis.docx").exists()
    (target / "thesis.docx").unlink()  # an empty folder is fine
    DummyRecipe().generate({"name": "a", "power_W": 1}, target, overwrite=True, git=FIXED_GIT)


def test_failed_build_leaves_nothing_behind(tmp_path):
    with pytest.raises(RuntimeError, match="boom"):
        FailingRecipe().generate({"name": "a", "power_W": 1}, tmp_path / "c", git=FIXED_GIT)
    assert not (tmp_path / "c").exists()


def test_validation_error_names_the_key(tmp_path):
    with pytest.raises(RecipeError) as exc:
        DummyRecipe().generate({"name": "a", "power_W": -5}, tmp_path / "c", git=FIXED_GIT)
    assert "power_W" in str(exc.value)
    assert not (tmp_path / "c").exists()


def test_missing_required_key_is_reported():
    with pytest.raises(RecipeError, match="power_W"):
        DummyRecipe().validate({"name": "a"})


def test_registry_round_trip(registry):
    base.register(DummyRecipe)
    assert isinstance(base.get_recipe("dummy"), DummyRecipe)
    assert list(base.available_recipes()) == ["dummy"]


def test_unknown_recipe_lists_available(registry):
    base.register(DummyRecipe)
    with pytest.raises(RecipeError, match="Available: dummy"):
        base.get_recipe("nope")


def test_duplicate_recipe_name_is_rejected(registry):
    base.register(DummyRecipe)

    class Other(DummyRecipe):
        pass

    with pytest.raises(TypeError, match="already used"):
        base.register(Other)


def test_concrete_recipe_must_set_class_attributes():
    with pytest.raises(TypeError, match="missing class attributes"):

        class Incomplete(Recipe):
            name = "incomplete"

            def build(self, cfg, case_dir):
                pass

            def outputs(self, cfg):
                return []


def test_abstract_intermediate_class_is_allowed():
    class Intermediate(Recipe):  # no attributes, still abstract: fine
        pass

    with pytest.raises(TypeError):
        Intermediate()
