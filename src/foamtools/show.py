"""``foamtools cat``: look at the files a case is made of, without leaving the CLI.

What can be shown:

- a local case or study folder: its files (a listing), or one file;
- a case's copy on the run host (``--remote``): the same, read by foam-remote.sh;
- a config file: the config fully resolved (materials merged, defaults filled in), the
  files the recipe would write for it (``--files``), or one of them (a dry run: built
  into a temporary folder, nothing is kept);
- ``hosts``: the hosts file; ``materials``: the shared materials library (or one).

A file can be given by its path in the case (``system/controlDict``) or, when only
one file has it, by its name or the end of its path (``controlDict``, ``air/fvSchemes``).
"""

from __future__ import annotations

import codecs
import fnmatch
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import yaml

from foamtools.provenance import without_unset
from foamtools.recipes.base import RecipeError

#: files bigger than this are shown by their last LARGE_TAIL lines unless --all
LARGE_BYTES = 1 << 20
LARGE_TAIL = 200
KEYWORDS = ("hosts", "materials")


@dataclass
class Shown:
    """What to print: the text, and a note for stderr (e.g. that it was cut)."""

    text: str
    note: str = ""


# -- choosing a file ------------------------------------------------------------------


def check_relative(wanted: str) -> str:
    """A file named inside a case: relative, no '..', forward slashes."""
    w = wanted.replace("\\", "/").strip()
    parts = PurePosixPath(w).parts
    if not w or w.startswith("/") or (len(w) > 1 and w[1] == ":") or ".." in parts:
        raise RecipeError(f"'{wanted}': give a file inside the case, e.g. system/controlDict")
    return str(PurePosixPath(*parts))


def pick(files: list[str], wanted: str, where: str) -> str:
    """The one file of ``files`` (case-relative posix paths) that ``wanted`` names: the
    exact path, else the only one ending in /<wanted>, else the only glob match."""
    w = check_relative(wanted)
    if w in files:
        return w
    ends = [f for f in files if f.endswith("/" + w)]
    if len(ends) == 1:
        return ends[0]
    globbed = [f for f in files if fnmatch.fnmatchcase(f, w) or fnmatch.fnmatchcase(f, "*/" + w)]
    found = ends or globbed
    if len(found) == 1:
        return found[0]
    if found:
        shown = "\n  ".join(found[:30]) + ("\n  ..." if len(found) > 30 else "")
        raise RecipeError(f"'{wanted}' matches {len(found)} files in {where}; give one:\n  {shown}")
    raise RecipeError(f"no file '{wanted}' in {where} (`foamtools cat {where}` lists them)")


def decode(data: bytes) -> str:
    """Text as foamtools reads it (config.load.read_yaml): UTF-8, or the UTF-16 that
    PowerShell 5.1's `>` writes; a BOM dropped, CRLF as LF."""
    if data[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):
        text = data.decode("utf-16", errors="replace")
    else:
        text = data.decode("utf-8-sig", errors="replace")
    return text.replace("\r\n", "\n")


def text_of(data: bytes, name: str, tail: int | None, everything: bool) -> Shown:
    """A file's bytes as text to show: refused if binary, cut to the last lines if
    asked for (``tail``) or if large (unless ``everything``)."""
    utf16 = data[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)
    if not utf16 and b"\0" in data[:8192]:
        raise RecipeError(f"{name}: a binary file ({len(data)} bytes)")
    text = decode(data)
    note = ""
    if tail is None and not everything and len(data) > LARGE_BYTES:
        tail = LARGE_TAIL
        note = (
            f"{name} is {len(data) / LARGE_BYTES:.1f} MB: its last {LARGE_TAIL} lines "
            "(--tail N for more, --all for the whole file)"
        )
    if tail is not None:
        lines = text.splitlines()
        text = "\n".join(lines[-tail:] if tail > 0 else [])
    return Shown(text.rstrip("\n"), note)


# -- local cases ----------------------------------------------------------------------


def case_files(folder: Path) -> list[str]:
    """Every file under ``folder`` (case-relative, posix), processor* folders left out."""
    folder = Path(folder)
    out = []
    for p in folder.rglob("*"):
        rel = p.relative_to(folder)
        if any(part.startswith("processor") for part in rel.parts[:-1]) or (
            p.is_dir() and rel.name.startswith("processor")
        ):
            continue
        if p.is_file():
            out.append(rel.as_posix())
    return sorted(out)


def listing(folder: Path, files: list[str] | None = None, sizes: bool = True) -> str:
    """The files of a case or study, one per line with sizes, grouped by top folder."""
    folder = Path(folder)
    files = case_files(folder) if files is None else files
    lines = []
    for f in files:
        size = _size((folder / f).stat().st_size) if sizes else ""
        lines.append(f"  {f:60s} {size:>8s}" if sizes else f"  {f}")
    procs = sorted(p.name for p in folder.glob("processor*") if p.is_dir())
    if procs:
        lines.append(f"  ({len(procs)} processor folders: {procs[0]} .. {procs[-1]}, not listed)")
    head = f"{folder}: {len(files)} files"
    return "\n".join([head, *lines])


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024  # type: ignore[assignment]
    return ""


def local_file(folder: Path, wanted: str, tail: int | None, everything: bool) -> Shown:
    folder = Path(folder)
    rel = pick(case_files(folder), wanted, str(folder))
    path = folder / rel
    return _with_name(text_of(path.read_bytes(), rel, tail, everything), rel)


def _with_name(shown: Shown, rel: str) -> Shown:
    shown.note = "\n".join(n for n in (f"==> {rel} <==", shown.note) if n)
    return shown


# -- cases on the run host ------------------------------------------------------------


def _remote_files(host, name: str) -> tuple[list[str], list[str]]:
    """(files, other lines) of the host's listing of a case."""
    from foamtools import remote

    code, data = remote.cat(host, name)
    text = data.decode("utf-8", errors="replace")
    if code:
        raise RecipeError(text.strip() or f"couldn't list {name} on {host.name}")
    lines = text.splitlines()
    return [ln for ln in lines if not ln.startswith("(")], [
        ln for ln in lines if ln.startswith("(")
    ]


def remote_listing(host, name: str) -> str:
    files, notes = _remote_files(host, name)
    where = f"{name} on {host.name}"
    return "\n".join([f"{where}: {len(files)} files", *(f"  {f}" for f in files + notes)])


def remote_file(host, name: str, wanted: str, tail: int | None, everything: bool) -> Shown:
    """A file of a case on the run host, by path or (one more round trip) by name."""
    from foamtools import remote

    rel = check_relative(wanted)
    lines = str(tail) if tail is not None else ("all" if everything else None)
    if any(c in rel for c in "*?["):  # a glob, as for local cases: matched in the listing
        code = 2
    else:
        code, data = remote.cat(host, name, rel, lines)
    if code == 2:  # not that path: look it up by name in the listing
        files, _ = _remote_files(host, name)
        rel = pick(files, wanted, f"{name} on {host.name}")
        code, data = remote.cat(host, name, rel, lines)
    text = decode(data)  # as local files
    if code:
        raise RecipeError(text.strip() or f"couldn't read {rel} of {name} on {host.name}")
    return Shown(text.rstrip("\n"), f"==> {rel} ({name} on {host.name}) <==")


# -- configs --------------------------------------------------------------------------


def is_config(path: Path) -> bool:
    return Path(path).is_file() and Path(path).suffix.lower() in (".yaml", ".yml")


def resolved_config(path: Path, raw_only: bool = False) -> str:
    """A config as foamtools reads it: materials merged and filtered, defaults filled
    in, degC turned into K (``raw_only``: the file as written)."""
    from foamtools.config.load import load_config, read_yaml
    from foamtools.recipes import get_recipe

    path = Path(path)
    if raw_only:
        return decode(path.read_bytes()).rstrip("\n")
    doc = read_yaml(path)
    if isinstance(doc, dict) and "sweep" in doc and "base" in doc:
        return _sweep_text(path)
    raw, _ = load_config(path)
    cfg = get_recipe(str(raw.get("recipe"))).validate(raw)
    dumped = without_unset(cfg.model_dump(mode="json"))
    head = (
        f"# {path}, resolved: materials merged from the library, defaults filled in\n"
        "# (unset options left out), temperatures in kelvin, as a built case stores it\n"
    )
    return head + _yaml(dumped)


def _sweep_text(path: Path) -> str:
    from foamtools.studies.sweep import _describe, read_sweep

    sweep = read_sweep(path)
    lines = [f"# {path}: sweep {sweep.name} of {sweep.base}, {len(sweep.cases)} cases"]
    lines += [f"{c.name:32s} {_describe(c)}" for c in sweep.cases]
    return "\n".join(lines)


class _Dumper(yaml.SafeDumper):
    """Mappings as blocks, lists of plain values on one line ([0.0, 0.01, 0.0])."""


def _list(dumper: yaml.SafeDumper, data: list) -> yaml.Node:
    flat = all(not isinstance(x, (dict, list)) for x in data) or all(
        isinstance(x, list) and all(not isinstance(y, (dict, list)) for y in x) for x in data
    )
    return dumper.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=flat and bool(data))


def _str(dumper: yaml.SafeDumper, data: str) -> yaml.Node:
    style = "|" if "\n" in data.strip("\n") or data.endswith("\n") else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_Dumper.add_representer(list, _list)
_Dumper.add_representer(str, _str)


def _yaml(data: object) -> str:
    text = yaml.dump(data, Dumper=_Dumper, sort_keys=False, default_flow_style=False, width=4096)
    return text.rstrip("\n")


def dry_run(path: Path) -> dict[str, bytes]:
    """The files the recipe would write for a config: built into a temporary folder
    and read back (case-relative posix path -> bytes); nothing is kept."""
    from foamtools.config.load import load_config
    from foamtools.recipes import get_recipe

    raw, base_dir = load_config(path)
    recipe = get_recipe(str(raw.get("recipe")))
    with tempfile.TemporaryDirectory(prefix="foamtools-cat-") as tmp:
        case = Path(tmp) / "case"
        recipe.generate(raw, case, git={"commit": None, "dirty": None}, base_dir=base_dir)
        return {f: (case / f).read_bytes() for f in case_files(case)}


def config_files(path: Path) -> str:
    built = dry_run(path)
    lines = [f"{path}: the recipe would write {len(built)} files"]
    lines += [f"  {f:60s} {_size(len(b)):>8s}" for f, b in built.items()]
    return "\n".join(lines)


def config_file(path: Path, wanted: str, tail: int | None, everything: bool) -> Shown:
    built = dry_run(path)
    rel = pick(sorted(built), wanted, f"{path} (dry run)")
    return _with_name(text_of(built[rel], rel, tail, everything), f"{rel} (dry run)")


# -- hosts and materials --------------------------------------------------------------


def hosts_text() -> Shown:
    from foamtools.remote import EXAMPLE, hosts_file

    path = hosts_file()
    if not path.is_file():
        raise RecipeError(f"{path} doesn't exist. An example:\n\n{EXAMPLE}")
    return Shown(decode(path.read_bytes()).rstrip("\n"), f"==> {path} <==")


def materials_text(name: str | None) -> Shown:
    from foamtools.config.load import material_library

    lib = material_library()
    if name is None:
        return Shown(_yaml(lib), "==> the shared materials library (foamtools/data) <==")
    if name not in lib:
        raise RecipeError(f"no material '{name}' in the library (have {', '.join(lib)})")
    return Shown(_yaml({name: lib[name]}))
