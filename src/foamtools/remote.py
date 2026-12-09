"""Running cases on a run host: push a case (or a study), run it, watch it, pull it back.

The work on the host is done by ``foam-remote.sh`` (repo root), installed there as
``~/foam-remote.sh`` by ``foamtools setup``. This module only moves files and calls it:

- over SSH (``ssh: user@host``): key-only, ``BatchMode=yes`` so nothing ever prompts
  for a password. Archives go through ssh's stdin/stdout (no scp, no paths to quote).
- locally (``local: true``): on a Linux or macOS machine with OpenFOAM (e.g. WSL), the
  helper runs straight from this repo.

Hosts are described in a small YAML file, ``~/.foamtools.yaml`` (or the file named by
``FOAMTOOLS_HOSTS``)::

    default: mac
    hosts:
      mac:
        ssh: me@192.168.100.1                 # key-only SSH
        fallback: me@my-mac.local             # optional: tried when the first can't connect
      wsl:
        local: true
        cases: ~/runs                         # optional (default ~/cases)
        env: ~/of-env.sh                      # optional: script that loads OpenFOAM

A case keeps its folder name on the host (``<cases>/<name>``); a study folder (with
study.json) goes as one folder and ``run`` queues its cases one after another.
"""

from __future__ import annotations

import gzip
import io
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from foamtools.config.load import read_yaml
from foamtools.provenance import _REPO_ROOT
from foamtools.recipes.base import RecipeError, remove_tree

HELPER = _REPO_ROOT / "foam-remote.sh"
REMOTE_HELPER = "~/foam-remote.sh"
_SAFE = re.compile(r"^[A-Za-z0-9_./~:-]+$")  # values put into a remote command unquoted
# [user@]host; never starting with '-', which ssh would read as an option
_TARGET = re.compile(
    r"^[A-Za-z0-9_.][A-Za-z0-9_.-]*@[A-Za-z0-9_.:-]+$|^[A-Za-z0-9_.:][A-Za-z0-9_.:-]*$"
)
_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_][A-Za-z0-9_.-]*)?$")
SSH_FAILED = 255  # ssh's own exit code: couldn't connect (the command didn't run)
NO_HELPER = 127  # bash: no such file (the helper isn't installed)


def hosts_file() -> Path:
    return Path(os.environ.get("FOAMTOOLS_HOSTS", Path.home() / ".foamtools.yaml"))


EXAMPLE = """default: mac
hosts:
  mac:
    ssh: user@192.168.1.10          # key-only SSH to the run host
  wsl:
    local: true                      # run here (Linux, macOS, WSL)
    cases: ~/runs
    env: ~/of-env.sh"""


@dataclass(frozen=True)
class Host:
    name: str
    ssh: str | None = None  # user@host; None: local
    fallback: str | None = None
    cases: str | None = None  # the host's case folder (default ~/cases)
    env: str | None = None  # the host's OpenFOAM environment script (FOAM_ENV)
    ssh_command: tuple[str, ...] = ("ssh",)  # tests put a fake ssh here

    @property
    def local(self) -> bool:
        return self.ssh is None

    def env_vars(self) -> dict[str, str]:
        out = {}
        if self.cases:
            out["FOAM_CASES"] = self.cases
        if self.env:
            out["FOAM_ENV"] = self.env
        return out


def load_hosts(path: Path | None = None) -> tuple[dict[str, Host], str | None]:
    """(hosts by name, default name) from the hosts file."""
    path = Path(path) if path is not None else hosts_file()
    if not path.is_file():
        raise RecipeError(
            f"No run hosts: {path} doesn't exist. Create it, for example:\n\n{EXAMPLE}\n\n"
            "(SSH must work without a password: ssh-copy-id or an authorized_keys entry.)"
        )
    doc = read_yaml(path) or {}
    if not isinstance(doc, dict) or not isinstance(doc.get("hosts"), dict) or not doc["hosts"]:
        raise RecipeError(f"{path}: needs a 'hosts:' mapping of name -> host")
    unknown = sorted(set(doc) - {"default", "hosts"})
    if unknown:
        raise RecipeError(f"{path}: unknown key(s) {', '.join(unknown)}")
    hosts = {}
    for name, spec in doc["hosts"].items():
        where = f"{path}: hosts.{name}"
        if not isinstance(spec, dict):
            raise RecipeError(f"{where}: a mapping (ssh: user@host, or local: true)")
        bad = sorted(set(spec) - {"ssh", "fallback", "local", "cases", "env", "ssh_command"})
        if bad:
            raise RecipeError(f"{where}: unknown key(s) {', '.join(bad)}")
        local = spec.get("local", False) is True
        if local == ("ssh" in spec):
            raise RecipeError(f"{where}: give either ssh: user@host or local: true")
        for key in ("ssh", "fallback"):
            value = spec.get(key)
            if value is not None and (not isinstance(value, str) or not _TARGET.match(value)):
                raise RecipeError(f"{where}.{key}: user@host, e.g. me@192.168.1.10")
        for key in ("cases", "env"):
            value = spec.get(key)
            if value is not None and (not isinstance(value, str) or not _SAFE.match(value)):
                raise RecipeError(f"{where}.{key}: letters, digits and _ . / ~ - only")
            if isinstance(value, str) and not re.match(r"^(/|~/|[A-Za-z]:/)", value):
                # jobs read it from inside a case folder: a relative path would move
                raise RecipeError(f"{where}.{key}: a full path, /... or ~/..., not {value}")
        command = spec.get("ssh_command", ["ssh"])
        if isinstance(command, str):
            command = [command]
        if not (isinstance(command, list) and command and all(isinstance(c, str) for c in command)):
            raise RecipeError(f"{where}.ssh_command: a program and its arguments, e.g. [ssh]")
        hosts[str(name)] = Host(
            name=str(name), ssh=spec.get("ssh"), fallback=spec.get("fallback"),
            cases=spec.get("cases"), env=spec.get("env"), ssh_command=tuple(command),
        )  # fmt: skip
    default = doc.get("default")
    if default is not None and not isinstance(default, str):
        raise RecipeError(f"{path}: default: one host's name, e.g. default: mac")
    if default is not None and default not in hosts:
        raise RecipeError(f"{path}: default: {default} isn't one of the hosts")
    return hosts, default


def get_host(name: str | None = None, path: Path | None = None) -> Host:
    hosts, default = load_hosts(path)
    if name is None:
        name = default if default is not None else (next(iter(hosts)) if len(hosts) == 1 else None)
        if name is None:
            raise RecipeError(f"Several hosts and no default: pass --host ({', '.join(hosts)})")
    if name not in hosts:
        raise RecipeError(f"No host '{name}' in {hosts_file()} (have {', '.join(hosts)})")
    return hosts[name]


def remote_name(target: str | Path) -> str:
    """The name a case or study has on the host: its folder name. ``study/case`` names
    one case of a pushed study."""
    text = str(target).replace("\\", "/").rstrip("/")
    p = Path(target)
    if text and p.is_dir():  # a local folder: its name
        text = p.resolve().name
    elif "/" in text:
        q = Path(text)  # separators as / on every platform
        if q.parent.is_dir() and not (q.parent / "study.json").is_file():
            text = q.name  # a case's local path, its folder not here (yet): pull cases\x
    if not _NAME.match(text):
        raise RecipeError(f"'{target}': not a case name (letters, digits, _ . -; study/case)")
    return text


# -- calling the helper -----------------------------------------------------------------


def _remote_command(host: Host, args: list[str]) -> str:
    """The command line run by the host's login shell."""
    env = " ".join(f"{k}={v.replace('~/', '$HOME/', 1)}" for k, v in host.env_vars().items())
    words = [REMOTE_HELPER] + [shlex.quote(a) for a in args]
    return (env + " " if env else "") + " ".join(words)


def _ssh_argv(host: Host, target: str, command: str, tty: bool) -> list[str]:
    opts = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=8"]
    return [*host.ssh_command, *(["-t"] if tty else []), *opts, target, command]


def _local_argv(args: list[str]) -> list[str]:
    if os.name == "nt":
        raise RecipeError(
            "A local host runs foam-remote.sh with bash and OpenFOAM: use it from Linux, "
            "macOS or WSL, not Windows (use an ssh: host from Windows)."
        )
    if not HELPER.is_file():
        raise RecipeError(f"{HELPER} not found (foamtools must be installed from its repo)")
    return ["bash", str(HELPER), *args]


def _local_env(host: Host) -> dict[str, str]:
    env = dict(os.environ)
    for k, v in host.env_vars().items():
        env[k] = os.path.expanduser(v)
    return env


def call(
    host: Host,
    args: list[str],
    *,
    tty: bool = False,
    stdin: Any = None,
    stdout: Any = None,
) -> int:
    """Run ``foam-remote.sh <args>`` on the host; output goes to the terminal unless
    ``stdout`` is given. Returns its exit code. Over SSH, a failed connection to
    ``ssh`` is retried at ``fallback`` (the command never ran)."""
    if host.local:
        return subprocess.call(_local_argv(args), env=_local_env(host), stdin=stdin, stdout=stdout)
    command = _remote_command(host, args)
    code = SSH_FAILED
    start = stdout.tell() if hasattr(stdout, "tell") else None
    for target in [host.ssh] + ([host.fallback] if host.fallback else []):
        if hasattr(stdin, "seek"):
            stdin.seek(0)
        if start is not None:  # a connection that dropped part way left half an output
            stdout.seek(start)
            stdout.truncate()
        code = subprocess.call(
            _ssh_argv(host, str(target), command, tty), stdin=stdin, stdout=stdout
        )
        if code == NO_HELPER and stdout is None:
            print(f"({_no_helper(host)})", file=sys.stderr, flush=True)
        if code != SSH_FAILED:
            return code
        print(f"(couldn't reach {target})", file=sys.stderr, flush=True)
    return code


def _no_helper(host: Host) -> str:
    return (
        f"no foam-remote.sh on {host.name}, or bash couldn't start it: "
        f"run `foamtools setup --host {host.name}`"
    )


OLD_HELPER = "foamtools setup"  # what to do when the host's helper lacks an action


def capture(host: Host, args: list[str]) -> tuple[int, bytes]:
    """``call`` with the helper's output captured, not shown: (exit code, stdout)."""
    import tempfile

    with tempfile.TemporaryFile() as out:
        code = call(host, args, stdout=out)
        out.seek(0)
        data = out.read()
    if code == NO_HELPER and not host.local:
        raise RecipeError(_no_helper(host))
    if code == 1 and b"foam-remote.sh run " in data and b"foam-remote.sh pack " in data:
        raise RecipeError(
            f"the run host's foam-remote.sh is older than this foamtools (no '{args[0]}'): "
            f"run `{OLD_HELPER}` to update it"
        )
    return code, data


def cat(host: Host, name: str, file: str | None = None, lines: str | None = None):
    """(exit code, output) of ``foam-remote.sh cat``: the case's files, or one file.
    Exit code 2: no such file."""
    for value in (file, lines):
        if value is not None and not _SAFE.match(value):
            raise RecipeError(f"'{value}': letters, digits and _ . / - only")
    args = ["cat", name] + ([file] if file else []) + ([lines] if file and lines else [])
    return capture(host, args)


def setup(host: Host) -> int:
    """Install the helper on the host (``~/foam-remote.sh``, LF, executable) and make
    the case folder. A local host uses the repo's copy and only needs the folder."""
    if host.local:
        _local_argv([])  # refuses on Windows, as every other command does there
        cases = Path(os.path.expanduser(host.cases or "~/cases"))
        cases.mkdir(parents=True, exist_ok=True)
        print(f"local host: helper {HELPER}, cases in {cases}", flush=True)
        return 0
    text = HELPER.read_bytes().replace(b"\r\n", b"\n")
    cases = (host.cases or "~/cases").replace("~/", "$HOME/", 1)
    command = (
        f"cat > {REMOTE_HELPER}.new && chmod +x {REMOTE_HELPER}.new && "
        f"mv {REMOTE_HELPER}.new {REMOTE_HELPER} && mkdir -p {cases} && "
        f"echo installed {REMOTE_HELPER} on $(hostname)"
    )
    with tempfile.TemporaryFile() as f:
        f.write(text)
        code = SSH_FAILED
        for target in [host.ssh] + ([host.fallback] if host.fallback else []):
            f.seek(0)
            code = subprocess.call(_ssh_argv(host, str(target), command, False), stdin=f)
            if code != SSH_FAILED:
                break
            print(f"(couldn't reach {target})", file=sys.stderr, flush=True)
    return code


# -- push and pull ----------------------------------------------------------------------


# A job's pid files name processes on the host they ran on; sent back, a reused pid
# could make the helper think an unrelated process is the job (and 'stop' kill it).
_PID_FILES = {".remote.pid", ".remote.pid.start", ".queue.pid", ".queue.pid.start",
              ".settle.pid", ".settle.pid.start"}  # fmt: skip


def _skip(rel: str) -> bool:
    """Files never sent: decomposed data, old and half-done pulls, Python caches, pid
    files."""
    parts = rel.split("/")
    return parts[-1] in _PID_FILES or any(
        p.startswith("processor") or p.endswith((".previous", ".pulling")) or p == "__pycache__"
        for p in parts
    )


def pack(folder: Path, out: io.BufferedIOBase) -> int:
    """Write ``folder`` as a tar.gz to ``out`` with the folder's name as the top level.
    Scripts (All*) and files that were executable get mode 755, the rest 644, so
    nothing depends on the PC's file system. Returns the number of files."""
    folder = Path(folder)
    top = folder.resolve().name
    n = 0
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as gz:  # type: ignore[arg-type]
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
            for path in sorted(folder.rglob("*"), key=lambda p: p.as_posix()):
                rel = path.relative_to(folder).as_posix()
                if _skip(rel) or path.is_symlink():
                    continue
                info = tar.gettarinfo(str(path), arcname=f"{top}/{rel}")
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                if path.is_dir():
                    info.mode = 0o755
                    tar.addfile(info)
                    continue
                executable = os.name != "nt" and os.access(path, os.X_OK)
                execute = path.name.startswith("All") or executable
                info.mode = 0o755 if execute else 0o644
                with path.open("rb") as f:
                    tar.addfile(info, f)
                n += 1
    return n


def push(host: Host, folder: Path) -> int:
    folder = Path(folder)
    if not folder.is_dir():
        raise RecipeError(f"{folder}: no such case folder")
    name = remote_name(folder)
    if "/" in name:
        raise RecipeError(f"{folder}: push a case or a study folder")
    with tempfile.TemporaryFile() as f:
        n = pack(folder, f)
        size = f.tell()
        print(
            f"Packed {n} files from {folder} ({size / 1e6:.1f} MB); sending to {host.name}",
            flush=True,
        )
        f.seek(0)
        return call(host, ["unpack", name], stdin=f)


def _members_ok(tar: tarfile.TarFile, top: str) -> list[tarfile.TarInfo]:
    """Every member under ``top/``, no links, no absolute or .. paths."""
    members = []
    for m in tar.getmembers():
        parts = m.name.split("/")
        if parts[0] != top or ".." in parts or m.name.startswith("/") or m.issym() or m.islnk():
            raise RecipeError(f"refusing archive member {m.name!r}")
        if m.isfile() or m.isdir():
            members.append(m)
    return members


def pull(host: Host, target: str | Path, dest: Path | None = None) -> Path:
    """Fetch a case or study's results into ``dest`` (default: the local folder of the
    same name, if ``target`` is a path, else ./<name>). An existing local folder is
    kept as ``<name>.previous`` (replacing an older one), so time folders from an
    earlier run never mix with this one."""
    name = remote_name(target)
    if "/" in name:
        raise RecipeError(f"{target}: pull a case or a whole study")
    where = Path(str(target).replace("\\", "/").rstrip("/"))
    if not where.is_dir() and not where.parent.is_dir():
        where = Path.cwd() / name  # only a name: into the current folder
    parent = Path(dest) if dest is not None else where.parent
    final = parent / name
    parent.mkdir(parents=True, exist_ok=True)
    staging = _staging(parent, name)
    keep = False  # a whole download that couldn't be moved into place stays
    try:
        with tempfile.TemporaryFile(dir=staging.parent) as f:
            code = call(host, ["pack", name, "-"], stdout=f)
            if code != 0:
                raise RecipeError(f"pack on {host.name} failed (exit {code})")
            size = f.tell()
            f.seek(0)
            try:
                with tarfile.open(fileobj=f, mode="r:gz") as tar:
                    members = _members_ok(tar, name)
                    if hasattr(tarfile, "data_filter"):
                        tar.extractall(staging, members=members, filter="data")
                    else:  # Python < 3.10.12 / 3.11.4: members checked above
                        tar.extractall(staging, members=members)  # noqa: S202
            except (tarfile.TarError, EOFError, zlib.error) as exc:
                raise RecipeError(
                    f"the archive from {host.name} is damaged ({exc}); pull again"
                ) from None
        if not (staging / name).is_dir():  # before the local folder is moved aside
            raise RecipeError(f"{name} on {host.name}: the archive held no {name}/ folder")
        previous = parent / f"{name}.previous"
        moved_aside = False
        try:
            if final.exists():
                if previous.exists():
                    remove_tree(previous)
                _move(final, previous)
                moved_aside = True
                print(f"kept the old {final} as {previous}", flush=True)
            _move(staging / name, final)
        except OSError as exc:
            if moved_aside:  # put the local case back as it was
                try:
                    _move(previous, final)
                except OSError:
                    pass
            keep = True
            raise RecipeError(
                f"pulled {name} ({size / 1e6:.1f} MB) but could not move it into {final}: "
                f"{exc}. The download is kept in {staging / name}: move it there by hand "
                f"(nothing open in that folder, no sync client busy with it), or pull again"
            ) from None
    finally:
        if staging.exists() and not keep:
            shutil.rmtree(staging, ignore_errors=True)  # never hides the real error
    print(f"Pulled {name} from {host.name} ({size / 1e6:.1f} MB) into {final}", flush=True)
    return final


# A rename Windows refuses while another program holds a file in the folder (an
# antivirus scan, a sync client uploading it) is tried again for MOVE_TRIES x MOVE_WAIT s.
MOVE_TRIES = 30
MOVE_WAIT = 1.0


def _move(src: Path, dst: Path) -> None:
    for attempt in range(MOVE_TRIES):
        try:
            src.rename(dst)
            return
        except PermissionError:
            if attempt == MOVE_TRIES - 1:
                raise
            time.sleep(MOVE_WAIT)


def _staging(parent: Path, name: str) -> Path:
    """Where a pull unpacks before the case is moved into place: the system's temp
    folder when it is on the same volume as ``parent`` (the move is then a rename, no
    copy), else ``parent/.<name>.pulling``. Unpacking inside a folder that OneDrive syncs
    let OneDrive start uploading the new files, and Windows then refused to rename the
    folder (WinError 5; 9 Dec 2026, a 5.9 GB pull of the enclosure case)."""
    tmp = Path(tempfile.gettempdir())
    try:
        same_volume = os.stat(tmp).st_dev == os.stat(parent).st_dev
    except OSError:
        same_volume = False
    if same_volume:
        return Path(tempfile.mkdtemp(prefix=f"foamtools-pull-{name}-", dir=tmp))
    staging = parent / f".{name}.pulling"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir()
    return staging


def study_cases(folder: Path) -> list[str] | None:
    """A study folder's case names in build order, or None if it isn't a study."""
    from foamtools.studies.mesh import STUDY_FILE, read_study
    from foamtools.studies.sweep import case_names

    if not (Path(folder) / STUDY_FILE).is_file():
        return None
    return case_names(read_study(folder))
