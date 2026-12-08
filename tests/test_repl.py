"""The interactive prompt: commands, the current case and host, completion, and a
typed session through prompt_toolkit's pipe input."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document

from foamtools.cli import app
from foamtools.repl import Completer, Session, split

ROOT = Path(__file__).resolve().parents[1]
WALL = ROOT / "verification" / "composite_wall" / "case.yaml"
RUN = ROOT / "tests" / "data" / "composite_wall_run"


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    hosts = tmp_path / "hosts.yaml"
    hosts.write_text("default: mac\nhosts:\n  mac: {ssh: me@10.0.0.1}\n  pi: {ssh: me@10.0.0.2}\n")
    monkeypatch.setenv("FOAMTOOLS_HOSTS", str(hosts))
    return Session(app)


def test_split_keeps_windows_paths_and_quotes():
    assert split(r"/cat cases\box 'system/a b'") == ["/cat", r"cases\box", "system/a b"]
    assert split('/build "C:\\My Configs\\x.yaml"') == ["/build", r"C:\My Configs\x.yaml"]


def test_commands_with_and_without_a_slash(session, capsys):
    assert session.run_line("/version") is True
    assert "foamtools 0.2.0" in capsys.readouterr().out
    session.run_line("recipes")
    assert "cht-steady" in capsys.readouterr().out
    session.run_line("/nonsense")
    assert "no command 'nonsense'" in capsys.readouterr().err
    session.run_line("/build")  # click's usage error, shown, not raised
    assert "Missing argument" in capsys.readouterr().err
    session.run_line("/cat 'unclosed")
    assert "can't read that line" in capsys.readouterr().err
    assert session.run_line("/exit") is False and session.run_line("quit") is False


def test_build_makes_the_case_current_and_case_commands_use_it(session, capsys):
    session.run_line(f"/build {WALL.as_posix()}")
    assert session.case == str(Path("cases") / "composite_wall")
    capsys.readouterr()
    session.run_line("/cat controlDict")  # a file of the current case
    out = capsys.readouterr()
    assert "chtMultiRegionSimpleFoam" in out.out and "system/controlDict" in out.err
    session.run_line("/cat")  # its listing
    assert "Allrun" in capsys.readouterr().out
    session.run_line("/cat materials al_6060")  # names itself: not the case's
    assert "k_W_per_mK: 200" in capsys.readouterr().out
    assert "(built, not run here)" in session.status()


def test_results_sets_the_case_and_verify_uses_it(session, tmp_path, capsys):
    shutil.copytree(RUN, tmp_path / "run")
    session.run_line("/results run")
    assert session.case == "run"
    assert "energy balance" in capsys.readouterr().out
    session.run_line(f"/verify {(ROOT / 'verification' / 'composite_wall').as_posix()}")
    assert "VERIFIED" in capsys.readouterr().out


def test_host_and_case_commands(session, capsys):
    assert "host mac" in session.status() and "no case" in session.status()
    session.run_line("/host pi")
    assert session.host == "pi" and "host pi" in session.status()
    cmd, path, _ = session.command(["status"])
    assert session.prepare(cmd, path, ["box"]) == ["box", "--host", "pi"]
    assert session.prepare(cmd, path, ["box", "--host", "mac"]) == ["box", "--host", "mac"]
    session.run_line("/host nowhere")
    assert "no host 'nowhere'" in capsys.readouterr().err and session.host == "pi"
    session.run_line("/host -")
    assert session.host is None
    session.run_line("/case box")
    assert session.case == "box"
    capsys.readouterr()
    cmd, path, _ = session.command(["run"])
    assert session.prepare(cmd, path, ["--watch"]) == ["box", "--watch"]
    assert session.prepare(cmd, path, ["other"]) == ["other"]
    cmd, path, _ = session.command(["cat"])
    assert session.prepare(cmd, path, ["settle.log", "--remote", "-n", "5"])[:2] == [
        "box", "settle.log"
    ]  # fmt: skip
    session.run_line("/case -")
    assert session.case is None


def test_the_status_bar_reads_a_log_again_only_when_it_changes(session, tmp_path, monkeypatch):
    """The bar is redrawn at every key; a solver log can be tens of MB."""
    from foamtools.results import read

    shutil.copytree(RUN, tmp_path / "run")
    log = tmp_path / "run" / "log.chtMultiRegionSimpleFoam"  # the trimmed run has none
    log.write_text("Time = 1\nEnd\n")
    session.run_line("/case run")
    first = session.status()
    assert "(finished)" in first
    calls = []
    real = read.run_state
    monkeypatch.setattr(read, "run_state", lambda *a: calls.append(a) or real(*a))
    for _ in range(5):
        assert session.status() == first
    assert calls == []
    with log.open("a") as f:
        f.write("Time = 9999\n")
    assert "(stopped at 9999)" in session.status() and len(calls) == 1


def test_a_failing_command_does_not_end_the_session(session, capsys, monkeypatch):
    from foamtools import remote

    def broken(*a, **k):
        raise TypeError("a bug")

    monkeypatch.setattr(remote, "load_hosts", broken)
    assert session.run_line("/hosts") is True
    assert "unexpected TypeError: a bug" in capsys.readouterr().err
    assert session.run_line("/version") is True


def test_fixture_takes_the_current_case_before_its_folder(session, tmp_path):
    shutil.copytree(RUN, tmp_path / "run")
    session.run_line("/case run")
    cmd, path, _ = session.command(["fixture"])
    assert session.prepare(cmd, path, ["fx"]) == ["run", "fx"]
    assert session.prepare(cmd, path, ["run", "fx"]) == ["run", "fx"]
    session.run_line("/fixture fx")
    assert (tmp_path / "fx" / "foamtools.json").is_file()


def test_help_lists_commands_and_shows_one(session, capsys):
    session.run_line("/help")
    out = capsys.readouterr().out
    assert "/cat" in out and "/run" in out and "/case" in out and "!<command>" in out
    session.run_line("/help run")
    assert "--clean" in capsys.readouterr().out
    session.run_line("/help study mesh")
    assert "--offsets" in capsys.readouterr().out


def completions(session, text):
    return [c.text for c in Completer(session).get_completions(Document(text), CompleteEvent())]


def test_completion(session, tmp_path):
    assert "/run" in completions(session, "/ru") and "/results" in completions(session, "/r")
    assert "/case" in completions(session, "/ca")
    assert completions(session, "/run x --cl") == ["--clean"]
    assert set(completions(session, "/study ")) >= {"mesh", "sweep", "results"}
    assert completions(session, "/host ") == ["mac", "pi", "-"]
    shutil.copytree(RUN, tmp_path / "run")
    files = completions(session, "/cat run wallHeat")
    assert files and all("wallHeatFlux.dat" in f for f in files)
    assert "n" in completions(session, "/push ru")  # paths: the rest of the word


def test_a_typed_session(session, capsys, tmp_path):
    from prompt_toolkit.application import create_app_session
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    from foamtools import repl

    with create_pipe_input() as inp, create_app_session(input=inp, output=DummyOutput()):
        inp.send_text("/version\r/case nowhere\r/exit\r")
        repl.HISTORY = tmp_path / "history"
        repl.run_shell(app)
    out = capsys.readouterr().out
    assert "foamtools 0.2.0" in out and "isn't a local case" in out
    assert (tmp_path / "history").read_text().count("/version") == 1
