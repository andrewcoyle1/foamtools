"""foamtools setup/push/run/pull and the host file, without OpenFOAM or a real host.

A fake ``ssh`` (a Python script, given as the host's ssh_command) drops ssh's options
and runs the command with bash and HOME set to a temporary folder, so the real
foam-remote.sh does the work: install, unpack, list, pack. Starting jobs (queue) is
checked on POSIX only, with Allrun scripts that just echo.
"""

from __future__ import annotations

import io
import os
import shutil
import sys
import tarfile
import time
from pathlib import Path

import pytest
from test_settle import BASH
from typer.testing import CliRunner

from foamtools import remote
from foamtools.cli import app
from foamtools.recipes.base import RecipeError

runner = CliRunner()
needs_bash = pytest.mark.skipif(BASH is None, reason="needs bash")

FAKE_SSH = r"""
import os, subprocess, sys
args = sys.argv[1:]
while args[0] in ("-t", "-o"):
    args = args[2:] if args[0] == "-o" else args[1:]
target, command = args[0], args[1]
if target.startswith("down@"):
    sys.exit(255)
env = {"PATH": "/usr/bin:/bin", "HOME": os.environ["FAKE_HOME"]}
sys.exit(subprocess.call([os.environ["FAKE_BASH"], "-c", command], env=env))
"""


def write_hosts(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "hosts.yaml"
    path.write_text(text)
    return path


def test_host_file_rules(tmp_path):
    with pytest.raises(RecipeError, match="doesn't exist. Create it"):
        remote.load_hosts(tmp_path / "none.yaml")
    bad = {
        "hosts: {a: {ssh: x@y, local: true}}": "either ssh",
        "hosts: {a: {}}": "either ssh",
        "hosts: {a: {ssh: 'x@y; rm'}}": "user@host",
        "hosts: {a: {ssh: x@y, cases: '~/my cases'}}": "letters, digits",
        "hosts: {a: {ssh: x@y, port: 22}}": "unknown key",
        "default: b\nhosts: {a: {ssh: x@y}}": "isn't one of the hosts",
        "hosts: {}": "needs a 'hosts:'",
        "default: [a]\nhosts: {a: {ssh: x@y}}": "one host's name",
        "hosts: {a: {ssh: x@y, cases: runs}}": "a full path",
    }
    for text, message in bad.items():
        with pytest.raises(RecipeError, match=message):
            remote.load_hosts(write_hosts(tmp_path, text))
    path = write_hosts(tmp_path, "hosts:\n  a: {ssh: me@10.0.0.1}\n  b: {local: true}\n")
    with pytest.raises(RecipeError, match="no default: pass --host"):
        remote.get_host(path=path)
    assert remote.get_host("b", path=path).local
    one = write_hosts(tmp_path, "hosts: {mac: {ssh: me@10.0.0.1, fallback: me@mac.local}}")
    assert remote.get_host(path=one).fallback == "me@mac.local"


def test_remote_command_quotes_arguments():
    host = remote.Host("h", ssh="me@h", cases="~/runs", env="~/of-env.sh")
    cmd = remote._remote_command(host, ["run", "case_1", "./Allclean && ./Allrun"])
    assert cmd == (
        "FOAM_CASES=$HOME/runs FOAM_ENV=$HOME/of-env.sh ~/foam-remote.sh run case_1 "
        "'./Allclean && ./Allrun'"
    )
    assert '"' not in cmd  # PowerShell-proof as well
    argv = remote._ssh_argv(host, "me@h", cmd, tty=True)
    assert argv[:2] == ["ssh", "-t"] and "BatchMode=yes" in argv


def test_remote_names(tmp_path):
    assert remote.remote_name("study_1/case_2") == "study_1/case_2"
    (tmp_path / "my_case").mkdir()
    assert remote.remote_name(tmp_path / "my_case") == "my_case"
    assert remote.remote_name("../not_here") == "not_here"  # a path: the folder's name
    for bad in ("a b", "a/b/c", "", "no_such/x y"):
        with pytest.raises(RecipeError):
            remote.remote_name(bad)


def make_case(root: Path, name: str = "case_1") -> Path:
    case = root / name
    (case / "system").mkdir(parents=True)
    (case / "system" / "controlDict").write_text("x\n")
    (case / "Allrun").write_text("#!/bin/sh\necho ran\n")
    (case / "processor0").mkdir()
    (case / "processor0" / "big").write_text("data\n")
    return case


def test_pack_sets_modes_and_skips_processor_folders(tmp_path):
    case = make_case(tmp_path)
    buf = io.BytesIO()
    assert remote.pack(case, buf) == 2
    buf.seek(0)
    with tarfile.open(fileobj=buf, mode="r:gz") as tar:
        members = {m.name: m for m in tar.getmembers()}
    assert "case_1/processor0/big" not in members and "case_1/processor0" not in members
    assert members["case_1/Allrun"].mode == 0o755
    assert members["case_1/system/controlDict"].mode == 0o644
    buf2 = io.BytesIO()
    remote.pack(case, buf2)
    assert buf.getvalue() == buf2.getvalue()  # same files, same bytes


def test_pack_leaves_out_pid_files(tmp_path):
    case = make_case(tmp_path)
    for f in (".remote.pid", ".remote.pid.start", ".queue.pid", "log.remote"):
        (case / f).write_text("123\n")
    (case / ".case_1.pulling").mkdir()
    buf = io.BytesIO()
    remote.pack(case, buf)
    buf.seek(0)
    with tarfile.open(fileobj=buf, mode="r:gz") as tar:
        names = set(tar.getnames())
    assert "case_1/log.remote" in names
    assert not {n for n in names if "pid" in n or "pulling" in n}


def test_a_case_path_whose_folder_is_not_here_yet(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "cases").mkdir()
    assert remote.remote_name("cases/not_built") == "not_built"
    assert remote.remote_name("cases\\not_built") == "not_built"
    (tmp_path / "st").mkdir()
    (tmp_path / "st" / "study.json").write_text("{}")
    assert remote.remote_name("st/st_a") == "st/st_a"  # a study's case keeps its study
    assert remote.remote_name("elsewhere/case_2") == "elsewhere/case_2"


def test_hosts_that_ssh_would_read_as_options(tmp_path):
    for text in ("hosts: {a: {ssh: -oProxyCommand}}", "hosts: {a: {ssh: x@y, fallback: -v}}"):
        with pytest.raises(RecipeError, match="user@host"):
            remote.load_hosts(write_hosts(tmp_path, text))
    with pytest.raises(RecipeError, match="ssh_command"):
        remote.load_hosts(write_hosts(tmp_path, "hosts: {a: {ssh: x@y, ssh_command: 5}}"))


def test_pull_refuses_unsafe_archives():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo("case_1/../../evil")
        tar.addfile(info, io.BytesIO(b""))
    buf.seek(0)
    with tarfile.open(fileobj=buf, mode="r:gz") as tar:
        with pytest.raises(RecipeError, match="refusing"):
            remote._members_ok(tar, "case_1")


TWO_WAYS = remote.Host("mac", ssh="me@cable", fallback="me@wifi")


def test_a_retry_at_the_fallback_starts_the_output_again(monkeypatch):
    """A connection that drops part way (ssh exit 255) left half an archive; the
    fallback's must not be written after it."""

    def ssh(argv, stdin=None, stdout=None):
        if "me@cable" in argv:
            stdout.write(b"half an arch")
            return 255
        stdout.write(b"whole")
        return 0

    monkeypatch.setattr(remote.subprocess, "call", ssh)
    code, data = remote.capture(TWO_WAYS, ["list"])
    assert (code, data) == (0, b"whole")


def _pull_receiving(monkeypatch, tmp_path, archive: bytes):
    def helper(host, args, stdout=None, **kw):
        stdout.write(archive)
        return 0

    monkeypatch.setattr(remote, "call", helper)
    local = tmp_path / "pc" / "case_1"
    local.mkdir(parents=True)
    (local / "mine").write_text("keep me")
    with pytest.raises(RecipeError) as err:
        remote.pull(TWO_WAYS, local)
    assert (local / "mine").read_text() == "keep me"  # not moved aside
    assert not (tmp_path / "pc" / "case_1.previous").exists()
    assert not list((tmp_path / "pc").glob(".*pulling"))
    return str(err.value)


def test_a_damaged_archive_leaves_the_local_case_alone(monkeypatch, tmp_path):
    assert "damaged" in _pull_receiving(monkeypatch, tmp_path, b"\x1f\x8b\x08 not a tar")


def test_an_archive_without_the_case_leaves_the_local_case_alone(monkeypatch, tmp_path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz"):
        pass
    assert "held no case_1/" in _pull_receiving(monkeypatch, tmp_path, buf.getvalue())


def _case_archive() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        data = b"new results\n"
        info = tarfile.TarInfo("case_1/out.dat")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _pull_with_renames(monkeypatch, tmp_path, refuse):
    """Pull case_1 over a local one while ``refuse(src, dst)`` says which renames
    Windows refuses (a sync client or a scan holding a file)."""
    pc = tmp_path / "pc"
    seen_inside = []

    def helper(host, args, stdout=None, **kw):
        seen_inside.extend(p.name for p in pc.iterdir())  # mid-pull: what's in pc/
        stdout.write(_case_archive())
        return 0

    real = Path.rename

    def rename(self, target):
        if refuse(Path(self), Path(target)):
            raise PermissionError(13, "Access is denied", str(self))
        return real(self, target)

    monkeypatch.setattr(remote, "call", helper)
    monkeypatch.setattr(remote, "MOVE_WAIT", 0)
    monkeypatch.setattr(Path, "rename", rename)
    local = pc / "case_1"
    local.mkdir(parents=True)
    (local / "mine").write_text("keep me")
    return local, seen_inside


def test_a_rename_refused_for_a_moment_is_tried_again(monkeypatch, tmp_path):
    refused = []

    def refuse(src, dst):
        if dst.name == "case_1" and len(refused) < 3:
            refused.append(src)
            return True
        return False

    local, seen = _pull_with_renames(monkeypatch, tmp_path, refuse)
    remote.pull(TWO_WAYS, local)
    assert len(refused) == 3
    assert (local / "out.dat").read_text() == "new results\n"
    assert (local.parent / "case_1.previous" / "mine").read_text() == "keep me"
    # unpacked outside the case's folder (the temp folder, same volume): a sync client
    # watching pc/ never sees the files until they are in place
    assert seen == ["case_1"]


def test_a_download_that_cannot_be_moved_into_place_is_kept(monkeypatch, tmp_path):
    """9 Dec 2026: OneDrive held the unpacked files, the rename was refused, and the
    clean-up then deleted the 5.9 GB download. Now it stays, and the local case is put
    back as it was."""

    def refuse(src, dst):
        return dst.name == "case_1" and src.name == "case_1" and src.parent.name != "pc"

    local, _ = _pull_with_renames(monkeypatch, tmp_path, refuse)
    with pytest.raises(RecipeError, match="could not move it into") as err:
        remote.pull(TWO_WAYS, local)
    assert (local / "mine").read_text() == "keep me"
    assert not (local.parent / "case_1.previous").exists()
    kept = Path(str(err.value).split("The download is kept in ")[1].split(": move it")[0])
    assert (kept / "out.dat").read_text() == "new results\n"
    shutil.rmtree(kept.parent)


@pytest.fixture
def fake_host(tmp_path, monkeypatch):
    if BASH is None:
        pytest.skip("needs bash")
    script = tmp_path / "fake_ssh.py"
    script.write_text(FAKE_SSH)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("FAKE_HOME", home.as_posix())
    monkeypatch.setenv("FAKE_BASH", BASH)
    cases = (home / "cases").as_posix()
    hosts = write_hosts(
        tmp_path,
        f"default: fake\nhosts:\n  fake:\n    ssh: down@primary\n    fallback: me@backup\n"
        f"    cases: {cases}\n    ssh_command: [{sys.executable.replace(os.sep, '/')}, "
        f"{script.as_posix()}]\n",
    )
    monkeypatch.setenv("FOAMTOOLS_HOSTS", str(hosts))
    return home


@needs_bash
def test_setup_push_list_pull_through_ssh(fake_host, tmp_path):
    home = fake_host
    result = runner.invoke(app, ["setup"])
    assert result.exit_code == 0, result.output
    installed = home / "foam-remote.sh"
    assert b"\r" not in installed.read_bytes()
    assert installed.read_bytes() == remote.HELPER.read_bytes().replace(b"\r\n", b"\n")

    local = tmp_path / "pc"
    case = make_case(local)
    result = runner.invoke(app, ["push", str(case)])
    assert result.exit_code == 0, result.output
    on_host = home / "cases" / "case_1"
    assert (on_host / "Allrun").read_text() == "#!/bin/sh\necho ran\n"
    assert not (on_host / "processor0").exists()

    # results appear on the host; pull brings them back and keeps the old folder
    (on_host / "postProcessing").mkdir()
    (on_host / "postProcessing" / "out.dat").write_text("1 2\n")
    result = runner.invoke(app, ["pull", str(case)])
    assert result.exit_code == 0, result.output
    assert (local / "case_1" / "postProcessing" / "out.dat").read_text() == "1 2\n"
    assert (local / "case_1.previous" / "processor0" / "big").is_file()
    assert not list(local.glob(".*pulling"))

    result = runner.invoke(app, ["pull", "case_1", "--to", str(tmp_path / "elsewhere")])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "elsewhere" / "case_1" / "postProcessing" / "out.dat").is_file()

    # a case path whose local folder isn't there: it goes to that path, not ./
    (tmp_path / "fresh").mkdir()
    result = runner.invoke(app, ["pull", str(tmp_path / "fresh" / "case_1")])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "fresh" / "case_1" / "postProcessing" / "out.dat").is_file()

    # pushing again replaces the host's folder: an earlier run's logs made Allrun skip
    # every step (runApplication). The old folder is kept as case_1.previous.
    (on_host / "log.solver").write_text("old run\n")
    result = runner.invoke(app, ["push", str(case)])
    assert result.exit_code == 0, result.output
    assert not (on_host / "log.solver").exists()
    assert (on_host / "Allrun").is_file()
    assert (home / "cases" / "case_1.previous" / "log.solver").read_text() == "old run\n"
    assert not list((home / "cases").glob(".*pushing"))
    again = runner.invoke(app, ["push", str(case)])  # and again: one .previous
    assert again.exit_code == 0, again.output
    assert not (home / "cases" / "case_1.previous" / "log.solver").exists()


@needs_bash
def test_pull_of_a_missing_case_fails_cleanly(fake_host, tmp_path):
    runner.invoke(app, ["setup"])
    result = runner.invoke(app, ["pull", "nothing_here", "--to", str(tmp_path / "x")])
    assert result.exit_code == 1
    assert not (tmp_path / "x" / "nothing_here").exists()


@needs_bash
@pytest.mark.skipif(os.name == "nt", reason="background jobs: POSIX only")
def test_a_study_runs_its_cases_one_after_another(fake_host, tmp_path, capfd):
    home = fake_host
    runner.invoke(app, ["setup"])
    env = home / "env.sh"
    env.write_text("true\n")
    study = tmp_path / "pc" / "st"
    for name in ("st_a", "st_b"):
        case = study / name
        case.mkdir(parents=True)
        (case / "Allrun").write_text(f"#!/bin/sh\nsleep 1\necho finished {name}\n")
    (study / "study.json").write_text(
        '{"kind": "sweep", "cases": [{"name": "st_b", "settings": {}}, '
        '{"name": "st_a", "settings": {}}]}'
    )
    hosts = Path(os.environ["FOAMTOOLS_HOSTS"])
    hosts.write_text(hosts.read_text() + f"    env: {env.as_posix()}\n")
    assert runner.invoke(app, ["push", str(study)]).exit_code == 0
    result = runner.invoke(app, ["run", str(study)])
    assert result.exit_code == 0, result.output
    log = home / "cases" / "st" / "queue.log"
    for _ in range(100):
        if "queue finished" in log.read_text():
            break
        time.sleep(0.2)
    text = log.read_text()
    assert text.index("start st_b") < text.index("start st_a")  # study.json's order
    assert "done st_a: finished st_a" in text
    capfd.readouterr()
    assert runner.invoke(app, ["status", "st"]).exit_code == 0
    assert "QUEUE NOT RUNNING" in capfd.readouterr().out  # the helper writes to the terminal

    # the cases now hold a run: running them again is refused unless --clean
    for name in ("st_a", "st_b"):
        (home / "cases" / "st" / name / "log.solver").write_text("old\n")
        (home / "cases" / "st" / name / "Allclean").write_text("#!/bin/sh\nrm -f log.solver\n")
    capfd.readouterr()
    assert runner.invoke(app, ["run", str(study)]).exit_code == 1
    assert "holds an earlier run (log.solver)" in capfd.readouterr().out
    assert runner.invoke(app, ["run", str(study), "--clean"]).exit_code == 0
    for _ in range(100):
        if "queue finished" in log.read_text():
            break
        time.sleep(0.2)
    assert "done st_a: finished st_a" in log.read_text()
    assert not (home / "cases" / "st" / "st_a" / "log.solver").exists()


def _wait_for(path: Path, text: str) -> str:
    for _ in range(100):
        if path.is_file() and text in path.read_text():
            break
        time.sleep(0.2)
    return path.read_text()


@needs_bash
def test_running_a_case_that_holds_an_earlier_run_is_refused(fake_host, tmp_path, capfd):
    home = fake_host
    runner.invoke(app, ["setup"])
    case = make_case(tmp_path / "pc")
    (case / "log.blockMesh").write_text("from the run pulled back\n")
    assert runner.invoke(app, ["push", str(case)]).exit_code == 0
    capfd.readouterr()
    result = runner.invoke(app, ["run", str(case)])
    assert result.exit_code == 1
    out = capfd.readouterr().out
    assert "holds an earlier run (log.blockMesh)" in out and "--clean" in out
    assert not (home / "cases" / "case_1" / ".remote.pid").exists()  # nothing started
    result = runner.invoke(app, ["run", str(case), "--clean", "--command", "./Allrun"])
    assert result.exit_code == 1


@needs_bash
@pytest.mark.skipif(os.name == "nt", reason="pids: POSIX only")
def test_a_stale_pid_file_is_not_a_running_job(fake_host, tmp_path, capfd):
    # a pid file from elsewhere (a pulled case, a reboot) can name a live, unrelated
    # process: status must not call it running, stop must not kill it
    home = fake_host
    runner.invoke(app, ["setup"])
    case = make_case(tmp_path / "pc")
    assert runner.invoke(app, ["push", str(case)]).exit_code == 0
    (home / "cases" / "case_1" / ".remote.pid").write_text(f"{os.getpid()}\n")
    capfd.readouterr()
    assert runner.invoke(app, ["status", "case_1"]).exit_code == 0
    assert "NOT RUNNING" in capfd.readouterr().out
    assert runner.invoke(app, ["stop", "case_1"]).exit_code == 0
    assert "Not running." in capfd.readouterr().out  # and this test is still alive
    assert runner.invoke(app, ["push", str(case)]).exit_code == 0  # not "is running"


@needs_bash
@pytest.mark.skipif(os.name == "nt", reason="background jobs: POSIX only")
def test_run_clean_starts_from_scratch(fake_host, tmp_path):
    home = fake_host
    runner.invoke(app, ["setup"])
    env = home / "env.sh"
    env.write_text("true\n")
    hosts = Path(os.environ["FOAMTOOLS_HOSTS"])
    hosts.write_text(hosts.read_text() + f"    env: {env.as_posix()}\n")
    case = make_case(tmp_path / "pc")
    (case / "log.blockMesh").write_text("old\n")
    (case / "Allclean").write_text("#!/bin/sh\nrm -f log.blockMesh\necho cleaned\n")
    assert runner.invoke(app, ["push", str(case)]).exit_code == 0
    result = runner.invoke(app, ["run", str(case), "--clean"])
    assert result.exit_code == 0, result.output
    text = _wait_for(home / "cases" / "case_1" / "log.remote", "ran")
    assert text.splitlines()[:2] == ["cleaned", "ran"]
    assert not (home / "cases" / "case_1" / "log.blockMesh").exists()


def _study_host(fake_host, tmp_path, allruns: dict[str, str]) -> Path:
    """A study pushed to the fake host, whose cases' Allrun scripts are given."""
    runner.invoke(app, ["setup"])
    env = fake_host / "env.sh"
    env.write_text("true\n")
    hosts = Path(os.environ["FOAMTOOLS_HOSTS"])
    hosts.write_text(hosts.read_text() + f"    env: {env.as_posix()}\n")
    study = tmp_path / "pc" / "st"
    for name, script in allruns.items():
        (study / name).mkdir(parents=True)
        (study / name / "Allrun").write_text(f"#!/bin/sh\n{script}\n")
    cases = ", ".join(f'{{"name": "{n}", "settings": {{}}}}' for n in allruns)
    (study / "study.json").write_text(f'{{"kind": "sweep", "cases": [{cases}]}}')
    assert runner.invoke(app, ["push", str(study)]).exit_code == 0
    return study


@needs_bash
@pytest.mark.skipif(os.name == "nt", reason="background jobs: POSIX only")
def test_a_stopped_queue_starts_no_further_case(fake_host, tmp_path, capfd):
    """stop marks the queue stopped before killing anything: a case that ends as its
    solver is killed must not let the queue start the next one (it would run
    untracked). Here the marker is set while case a runs, as stop does first."""
    study = _study_host(fake_host, tmp_path, {"st_a": "sleep 2; echo a", "st_b": "echo b"})
    assert runner.invoke(app, ["run", str(study)]).exit_code == 0
    log = fake_host / "cases" / "st" / "queue.log"
    _wait_for(log, "start st_a")
    capfd.readouterr()
    # meanwhile a case of the running queue can't be started by hand
    assert runner.invoke(app, ["run", "st/st_b"]).exit_code == 1
    assert "queue is running and will run st/st_b" in capfd.readouterr().out
    (fake_host / "cases" / "st" / ".queue.stop").write_text("")
    text = _wait_for(log, "queue finished")
    assert "done st_a" in text and "start st_b" not in text
    assert not (fake_host / "cases" / "st" / "st_b" / "log.remote").exists()


@needs_bash
@pytest.mark.skipif(os.name == "nt", reason="background jobs: POSIX only")
def test_pulling_a_case_whose_files_change_while_packed(fake_host, tmp_path):
    """GNU tar exits 1 when a file grows as it is read (a running solver's log): the
    archive is still good, and a pull of a running case is meant to work."""
    runner.invoke(app, ["setup"])
    env = fake_host / "env.sh"
    env.write_text("true\n")
    hosts = Path(os.environ["FOAMTOOLS_HOSTS"])
    hosts.write_text(hosts.read_text() + f"    env: {env.as_posix()}\n")
    case = make_case(tmp_path / "pc")
    (case / "Allrun").write_text(
        "#!/bin/sh\nhead -c 20000000 /dev/zero > big.bin\n"
        "i=0; while [ $i -lt 400000 ]; do echo $i >> grow.txt; i=$((i+1)); done\n"
    )
    assert runner.invoke(app, ["push", str(case)]).exit_code == 0
    assert runner.invoke(app, ["run", str(case)]).exit_code == 0
    _wait_for(fake_host / "cases" / "case_1" / "grow.txt", "1000")
    result = runner.invoke(app, ["pull", str(case)])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "pc" / "case_1" / "grow.txt").is_file()
    runner.invoke(app, ["stop", "case_1"])


@needs_bash
def test_list_of_an_empty_cases_folder_is_not_an_error(fake_host, capfd):
    runner.invoke(app, ["setup"])
    assert runner.invoke(app, ["list"]).exit_code == 0


@needs_bash
@pytest.mark.skipif(os.name == "nt", reason="background jobs: POSIX only")
def test_the_helper_run_by_a_relative_path(fake_host, tmp_path):
    """Jobs re-run the helper after cd-ing into the case: by its absolute path."""
    import shutil
    import subprocess

    work = tmp_path / "bin"
    work.mkdir()
    shutil.copy(remote.HELPER, work / "foam-remote.sh")
    cases = tmp_path / "rel_cases"
    case = make_case(cases)
    env = tmp_path / "env.sh"
    env.write_text("true\n")
    run_env = {**os.environ, "FOAM_CASES": str(cases), "FOAM_ENV": str(env)}
    subprocess.run([BASH, "foam-remote.sh", "run", "case_1"], cwd=work, env=run_env, check=True)
    assert "ran" in _wait_for(case / "log.remote", "ran")


def test_a_folder_held_for_a_moment_is_removed_once_let_go(tmp_path, monkeypatch):
    """build --overwrite in a OneDrive folder: Windows refuses (WinError 5) while the
    sync client holds the old case's files; removal waits and tries again."""
    from foamtools.recipes import base

    case = tmp_path / "case"
    (case / "0.orig" / "air").mkdir(parents=True)
    real = shutil.rmtree
    refusals = []

    def held(path, *a, **kw):
        if len(refusals) < 2:
            refusals.append(path)
            raise PermissionError(5, "Access is denied", str(path))
        real(path, *a, **kw)

    monkeypatch.setattr(base.shutil, "rmtree", held)
    monkeypatch.setattr(base, "REMOVE_WAIT", 0)
    base.remove_tree(case)
    assert len(refusals) == 2 and not case.exists()
    base.remove_tree(case)  # already gone: nothing to do
    monkeypatch.setattr(base, "REMOVE_TRIES", 2)
    refusals.clear()
    (case / "x").mkdir(parents=True)
    with pytest.raises(PermissionError):
        base.remove_tree(case)  # held for longer than it waits: the error is shown


def test_a_read_only_folder_is_removed(tmp_path):
    """OneDrive marked an emptied case folder read-only, which Windows won't delete:
    remove_tree clears the mark (files and folders alike)."""
    import os
    import stat

    from foamtools.recipes import base

    case = tmp_path / "case"
    air = case / "0.orig" / "air"
    air.mkdir(parents=True)
    (air / "T").write_text("x")
    os.chmod(air / "T", stat.S_IREAD)
    os.chmod(air, stat.S_IREAD | stat.S_IEXEC)
    base.remove_tree(case)
    assert not case.exists()


@needs_bash
def test_watch_once_prints_one_frame(fake_host, tmp_path, capfd):
    # the add-in's Watch window polls this: '@key value' lines, then the frame, then exit
    runner.invoke(app, ["setup"])
    case = make_case(tmp_path / "pc")
    assert runner.invoke(app, ["push", str(case)]).exit_code == 0
    capfd.readouterr()
    assert runner.invoke(app, ["watch", "case_1", "--once"]).exit_code == 0
    out = capfd.readouterr().out
    assert "@state " in out and "@case case_1" in out and "\033" not in out
    result = runner.invoke(app, ["watch", "case_1", "--once", "--log"])
    assert result.exit_code == 1 and "not both" in result.output
