from typer.testing import CliRunner

from foamtools.cli import app

runner = CliRunner()


def test_version_names_the_target_release():
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert "ESI v2512" in result.stdout


def test_recipes_runs_with_none_registered():
    result = runner.invoke(app, ["recipes"])
    assert result.exit_code == 0
