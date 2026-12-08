"""The interactive prompt: ``foamtools`` with no command, in a terminal.

Every command works here as ``/command`` (or without the slash), with the same options
as on the command line. The session remembers a current case and a run host, shown in
the status bar: commands that take a case use the current one when none is given
(``/run --watch``, ``/cat controlDict``), and run-host commands use the session's host.
Tab completes commands, options, paths, host names and a case's files; history is kept
in ~/.foamtools_history. ``!command`` runs a command in the system shell.
"""

from __future__ import annotations

import functools
import os
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import typer

HISTORY = Path.home() / ".foamtools_history"

#: the shell's own commands, with their help
SESSION = {
    "help": "these commands; /help <command> for its options",
    "case": "the current case: /case cases\\box (/case - forgets it)",
    "host": "the run host for this session: /host mac (/host - for the default)",
    "clear": "clear the screen",
    "exit": "leave (also /quit, Ctrl+D)",
}
#: commands whose first argument is a case (or study): the current case if left out
CASE_FIRST = {"push", "run", "status", "watch", "settled", "stop", "pull", "results",
              "fixture", "mpitest", "cat"}  # fmt: skip
#: successful commands after which their case becomes the current one
SETS_CASE = {"push", "run", "pull", "results", "verify", "fixture", "watch", "status"}


def split(line: str) -> list[str]:
    """Words of a command line: quotes group, backslashes stay (Windows paths)."""
    lex = shlex.shlex(line, posix=True)
    lex.whitespace_split = True
    lex.escape = ""
    lex.commenters = ""
    return list(lex)


@dataclass
class Session:
    app: typer.Typer
    case: str | None = None
    host: str | None = None
    root: Any = field(init=False)

    def __post_init__(self) -> None:
        self.root = typer.main.get_command(self.app)

    # -- the command tree -------------------------------------------------------

    def commands(self) -> dict[str, Any]:
        return dict(sorted(self.root.commands.items()))

    def command(self, words: list[str]) -> tuple[Any, list[str], int]:
        """(the click command the words name, its path, how many words it took)."""
        cmd = self.root
        path: list[str] = []
        for w in words:
            if not _is_group(cmd) or w not in cmd.commands:
                break
            cmd = cmd.commands[w]
            path.append(w)
        return (cmd if path else None), path, len(path)

    # -- running a line ---------------------------------------------------------

    def run_line(self, line: str) -> bool:
        """Run one line; False to leave the shell."""
        line = line.strip()
        if not line or line.startswith("#"):
            return True
        if line.startswith("!"):
            self.system(line[1:].strip())
            return True
        try:
            words = split(line)
        except ValueError as exc:  # an unclosed quote
            echo_error(f"can't read that line: {exc}")
            return True
        words[0] = words[0].removeprefix("/")
        name = words[0]
        if name in ("exit", "quit", "q"):
            return False
        if name in SESSION or name == "?":
            getattr(self, f"do_{'help' if name == '?' else name}")(words[1:])
            return True
        cmd, path, used = self.command(words)
        if cmd is None:
            echo_error(f"no command '{name}': /help lists them")
            return True
        args = self.prepare(cmd, path, words[used:])
        code = invoke(self.root, path + args)
        if code == 0:
            self.remember(cmd, path, args)
        return True

    def prepare(self, cmd: Any, path: list[str], rest: list[str]) -> list[str]:
        """``rest`` with the current case put in where the command needs a case and
        none was given, and the session's host where it takes --host."""
        rest = list(rest)
        if "--help" in rest:
            return rest
        positionals = _positionals(cmd, rest)
        name = path[-1]
        if self.case and name in CASE_FIRST:
            if len(positionals) < max(_required_arguments(cmd), 1):
                rest.insert(0, self.case)  # /fixture <out>: the case is the first of two
            elif name == "cat" and len(positionals) == 1 and not _cat_target(positionals[0]):
                rest.insert(0, self.case)  # /cat controlDict: a file of the current case
        if name == "verify" and self.case and "--case" not in rest:
            rest += ["--case", self.case]
        if self.host and _takes(cmd, "--host") and "--host" not in rest:
            rest += ["--host", self.host]
        return rest

    def remember(self, cmd: Any, path: list[str], args: list[str]) -> None:
        """Make the case a command just worked on the current one."""
        name = path[-1]
        if name == "build":
            case = _built_case(cmd, args)
            if case is not None:
                self.case = case
            return
        if name not in SETS_CASE:
            return
        if name == "verify":
            if "--case" in args and args.index("--case") + 1 < len(args):
                self.set_case(args[args.index("--case") + 1], quiet=True)
            return
        positionals = _positionals(cmd, args)
        if positionals and _is_case(Path(positionals[0])):
            self.set_case(positionals[0], quiet=True)

    def set_case(self, text: str, quiet: bool = False) -> None:
        p = Path(text)
        if not quiet and not _is_case(p):
            typer.echo(f"note: {text} isn't a local case or study folder; using the name")
        self.case = text.rstrip("/\\") or None

    # -- the shell's own commands -----------------------------------------------

    def do_help(self, words: list[str]) -> None:
        if words:
            cmd, path, _ = self.command([words[0].removeprefix("/"), *words[1:]])
            if cmd is None:
                echo_error(f"no command '{words[0]}'")
                return
            invoke(self.root, [*path, "--help"])
            return
        typer.echo("Commands (the same options as on the command line; /help <command>):")
        for name, cmd in self.commands().items():
            typer.echo(f"  /{name:12s} {cmd.get_short_help_str(limit=64)}")
        typer.echo("This prompt:")
        for name, text in SESSION.items():
            typer.echo(f"  /{name:12s} {text}")
        typer.echo("  !<command>     run a command in the system shell")
        typer.echo("Tab completes; Up/Down and Ctrl+R search history; Ctrl+C cancels a line.")

    def do_case(self, words: list[str]) -> None:
        if not words:
            typer.echo(f"current case: {self.case or '(none)'}")
        elif words[0] == "-":
            self.case = None
        else:
            self.set_case(words[0])

    def do_host(self, words: list[str]) -> None:
        from foamtools.recipes.base import RecipeError
        from foamtools.remote import load_hosts

        if not words:
            typer.echo(f"run host: {self.host or '(the default in the hosts file)'}")
            return
        if words[0] == "-":
            self.host = None
            return
        try:
            found, _ = load_hosts()
        except RecipeError as exc:
            echo_error(str(exc))
            return
        if words[0] not in found:
            echo_error(f"no host '{words[0]}' (have {', '.join(found)})")
            return
        self.host = words[0]

    def do_clear(self, words: list[str]) -> None:
        from prompt_toolkit.shortcuts import clear

        clear()

    def do_exit(self, words: list[str]) -> None:  # handled in run_line
        pass

    def system(self, command: str) -> None:
        if not command:
            return
        if os.name == "nt":
            argv = ["powershell", "-NoProfile", "-Command", command]
        else:
            argv = [os.environ.get("SHELL", "/bin/sh"), "-c", command]
        try:
            subprocess.call(argv)
        except KeyboardInterrupt:
            pass
        except OSError as exc:
            echo_error(str(exc))

    # -- the status bar ---------------------------------------------------------

    def status(self) -> str:
        host = self.host or _default_host() or "no run host"
        case = self.case or "no case: /case <folder>"
        state = _case_state(Path(self.case)) if self.case else ""
        return f" host {host} | case {case}{state} | /help | Tab completes | Ctrl+D exits "


def invoke(root: Any, args: list[str]) -> int:
    """Run a command in this process, as on the command line; its exit code. (Typer
    returns the code of a typer.Exit, 130 after Ctrl+C, and raises usage errors.)"""
    try:
        rv = root.main(args=args, prog_name="foamtools", standalone_mode=False)
    except typer.TyperException as exc:  # a usage error: missing argument, bad option
        try:
            from typer import rich_utils

            rich_utils.rich_format_error(exc)  # type: ignore[arg-type]
        except Exception:  # noqa: BLE001  (fall back to the plain message)
            echo_error(f"Error: {exc.format_message()}")
        return exc.exit_code
    except typer.Exit as exc:
        return exc.exit_code
    except typer.Abort:
        return 130
    except KeyboardInterrupt:
        typer.echo("")
        return 130
    except SystemExit as exc:  # a command that calls sys.exit
        return exc.code if isinstance(exc.code, int) else 1
    except Exception as exc:  # noqa: BLE001  (a bug in a command: say so, keep the session)
        echo_error(f"{' '.join(args[:2])}: unexpected {type(exc).__name__}: {exc}")
        return 1
    return rv if isinstance(rv, int) else 0


def echo_error(text: str) -> None:
    typer.secho(text, err=True, fg="red")


def _is_group(cmd: Any) -> bool:
    return hasattr(cmd, "commands")


def _takes(cmd: Any, opt: str) -> bool:
    return any(opt in getattr(p, "opts", ()) for p in cmd.params)


def _required_arguments(cmd: Any) -> int:
    return sum(
        1 for p in cmd.params if getattr(p, "param_type_name", "") == "argument" and p.required
    )


def _value_options(cmd: Any) -> set[str]:
    """Options that take a value (the word after them isn't a positional)."""
    out: set[str] = set()
    for p in cmd.params:
        if getattr(p, "param_type_name", "") == "option" and not p.is_flag and not p.count:
            out.update(p.opts)
    return out


def _positionals(cmd: Any, words: list[str]) -> list[str]:
    takes_value = _value_options(cmd)
    out, skip = [], False
    for w in words:
        if skip:
            skip = False
        elif w == "--":
            continue
        elif w.startswith("-") and len(w) > 1 and not _is_number(w):
            skip = w in takes_value
        else:
            out.append(w)
    return out


def _is_number(w: str) -> bool:
    try:
        float(w)
    except ValueError:
        return False
    return True


def _cat_target(word: str) -> bool:
    """Whether ``cat``'s first word names something itself (not a file of a case)."""
    from foamtools.show import KEYWORDS

    return word in KEYWORDS or Path(word).exists()


def _is_case(p: Path) -> bool:
    return p.is_dir() and ((p / "foamtools.json").is_file() or (p / "study.json").is_file())


def _built_case(cmd: Any, args: list[str]) -> str | None:
    """The folder ``build`` just wrote: <out>/<config's name>."""
    from foamtools.config.load import read_yaml

    try:
        ctx = cmd.make_context("build", list(args), resilient_parsing=True)
        raw = read_yaml(Path(ctx.params["config"]))
        case = Path(ctx.params.get("out") or "cases") / str(raw["name"])
    except Exception:  # noqa: BLE001  (only for the status bar)
        return None
    return str(case) if _is_case(case) else None


def _default_host() -> str | None:
    try:
        from foamtools.remote import load_hosts

        return load_hosts()[1]
    except Exception:  # noqa: BLE001  (no hosts file: the bar says so)
        return None


def _case_state(case: Path) -> str:
    """A word about a local case for the status bar: built, finished, stopped. The bar
    is redrawn at every key, so files are read again only when they change (a solver
    log can be tens of MB)."""
    try:
        if (case / "study.json").is_file():
            return " (study)"
        solver = _solver_of(*_stamp(case / "foamtools.json"))
        log = case / f"log.{solver}"
        finished, last = _run_state_of(*_stamp(log)) if log.is_file() else (None, None)
    except Exception:  # noqa: BLE001  (a name on the run host, or not a case)
        return ""
    if finished is None:
        return " (built, not run here)"
    return " (finished)" if finished else f" (stopped at {last})"


def _stamp(path: Path) -> tuple[str, int, int]:
    st = path.stat()
    return str(path), st.st_mtime_ns, st.st_size


@functools.lru_cache(maxsize=16)
def _solver_of(path: str, _mtime_ns: int, _size: int) -> str:
    from foamtools.provenance import read_provenance

    return read_provenance(Path(path).parent)["recipe"]["solver"]


@functools.lru_cache(maxsize=16)
def _run_state_of(path: str, _mtime_ns: int, _size: int) -> tuple[bool | None, str | None]:
    from foamtools.results.read import run_state

    log = Path(path)
    return run_state(log.parent, log.name.removeprefix("log."))


# -- the prompt -------------------------------------------------------------------------


def run_shell(app: typer.Typer) -> None:
    """Read and run commands until exit."""
    from prompt_toolkit import PromptSession
    from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
    from prompt_toolkit.history import FileHistory, InMemoryHistory

    from foamtools import OPENFOAM_TARGET, __version__

    session = Session(app)
    try:
        history: Any = FileHistory(str(HISTORY))
    except OSError:
        history = InMemoryHistory()
    prompt = PromptSession(
        history=history,
        completer=Completer(session),
        complete_while_typing=False,
        auto_suggest=AutoSuggestFromHistory(),
        bottom_toolbar=session.status,
    )
    typer.echo(
        f"foamtools {__version__} (OpenFOAM {OPENFOAM_TARGET}). /help for commands, "
        "Tab completes, Ctrl+D leaves."
    )
    while True:
        try:
            line = prompt.prompt("foamtools> ")
        except KeyboardInterrupt:
            continue  # Ctrl+C clears the line
        except EOFError:
            break
        if not session.run_line(line):
            break


def _completer_base():
    from prompt_toolkit.completion import Completer as Base

    return Base


class Completer(_completer_base()):  # type: ignore[misc]
    """Commands, sub-commands, options, host names, paths, and a case's files."""

    def __init__(self, session: Session) -> None:
        from prompt_toolkit.completion import PathCompleter

        self.session = session
        self.paths = PathCompleter(expanduser=True)

    def get_completions(self, document, complete_event):
        from prompt_toolkit.completion import Completion
        from prompt_toolkit.document import Document

        text = document.text_before_cursor
        if text.startswith("!"):
            return
        try:
            words = split(text)
        except ValueError:
            return
        current = "" if not words or text[-1:].isspace() else words[-1]
        done = words if current == "" else words[:-1]
        if not done:  # the command itself
            slash = current.startswith("/")
            stem = current.removeprefix("/")
            names = {n: c.get_short_help_str(limit=50) for n, c in self.session.commands().items()}
            names.update({n: t[:50] for n, t in SESSION.items()})
            for n, meta in sorted(names.items()):
                if n.startswith(stem):
                    yield Completion(("/" if slash or not stem else "") + n,
                                     start_position=-len(current), display_meta=meta)  # fmt: skip
            return
        first = done[0].removeprefix("/")
        if first == "host":
            yield from self._words(_host_names(), current)
            return
        if first == "help":
            yield from self._words(list(self.session.commands()), current)
            return
        cmd, path, used = self.session.command([first, *done[1:]])
        if cmd is None:
            if first == "case":
                yield from self._paths(current)
            return
        if _is_group(cmd):
            yield from self._words(list(cmd.commands), current)
            return
        if current.startswith("-"):
            opts = sorted(
                {o for p in cmd.params for o in getattr(p, "opts", ()) if o.startswith("--")}
            )
            yield from self._words(opts + ["--help"], current)
            return
        rest = done[used:]
        positionals = _positionals(cmd, rest)
        if path[-1] == "cat" and positionals and Path(positionals[0]).is_dir():
            yield from self._case_files(Path(positionals[0]), current)
            return
        yield from (c for c in self.paths.get_completions(Document(current), complete_event))

    def _words(self, words, current):
        from prompt_toolkit.completion import Completion

        for w in words:
            if w.startswith(current):
                yield Completion(w, start_position=-len(current))

    def _paths(self, current):
        from prompt_toolkit.document import Document

        yield from self.paths.get_completions(Document(current), None)

    def _case_files(self, case: Path, current: str):
        from prompt_toolkit.completion import Completion

        from foamtools.show import case_files

        try:
            files = case_files(case)
        except OSError:
            return
        for f in files:
            if f.startswith(current) or Path(f).name.startswith(current):
                yield Completion(f, start_position=-len(current))


def _host_names() -> list[str]:
    try:
        from foamtools.remote import load_hosts

        return list(load_hosts()[0]) + ["-"]
    except Exception:  # noqa: BLE001
        return ["-"]
