"""One self-contained HTML report per study (Flow Simulation's Report: "analysis report in
... HTML file formats"): the setup, the goals table, the energy balance, the goal plots
and the cut plots, from a finished case and (optionally) its study's choices.

Self-contained: styles inline, cut plots embedded as PNG data, goal plots drawn as inline
SVG with a few lines of script for the hover read-out; no files beside it, no network.
Temperatures are shown in degC (differences in K), the rest in SI.
"""

from __future__ import annotations

import base64
import html
import json
import math
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

from foamtools.results.equation import EquationError, evaluate
from foamtools.results.history import History, Settle, _thin

MAX_PLOTS = 24  # goal plots drawn (small multiples); the rest are in the table
PLOT_POINTS = 500  # per goal plot (340 px wide), the last settle window kept whole


@dataclass
class EquationRow:
    name: str
    expression: str
    unit: str
    value: float | None
    error: str | None


@dataclass
class ReportData:
    case: Path
    prov: dict
    title: str
    description: str
    finished: bool | None
    last_time: str | None
    outputs: list  # recipe Output objects
    values: dict[str, float]
    earlier: dict[str, float]
    absent: set[str]
    balance: object  # results.compare.EnergyBalance
    limit: float
    histories: dict[str, History]
    settle: Settle
    goals: list[str] = field(default_factory=list)  # names or globs (the choices')
    equations: list[EquationRow] = field(default_factory=list)
    planes: list[dict] = field(default_factory=list)  # as results --json's "plots"
    notes: dict[str, str] = field(default_factory=dict)  # choices notes by setting


def equation_rows(goals: list, values: dict[str, float]) -> list[EquationRow]:
    """The choices' equation goals in order (each may use the ones before it)."""
    pool = dict(values)
    rows = []
    for g in goals:
        try:
            v = evaluate(g.expression, pool)
            rows.append(EquationRow(g.name, g.expression, g.unit, v, None))
            pool[g.name] = v
        except EquationError as exc:
            rows.append(EquationRow(g.name, g.expression, g.unit, None, str(exc)))
    return rows


def _is_goal(name: str, goals: list[str]) -> bool:
    return any(fnmatchcase(name, g) for g in goals)


def _esc(x: object) -> str:
    return html.escape(str(x), quote=True)


def _num(v: float | None, unit: str = "", difference: bool = False) -> str:
    """A value as shown: K as degC (a difference stays K), the rest to 6 figures."""
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return ""
    if unit == "K" and not difference:
        return f"{v - 273.15:.2f}"
    if v == 0:
        return "0"
    if 1e-3 <= abs(v) < 1e5:
        return f"{v:.6g}"
    return f"{v:.4e}"


def _unit(unit: str, difference: bool = False) -> str:
    return "°C" if unit == "K" and not difference else unit


def _flat(d: object, prefix: str = "") -> list[tuple[str, str]]:
    """A config entry as key/value pairs: nested keys dotted, unset ones left out."""
    out: list[tuple[str, str]] = []
    if isinstance(d, dict):
        for k, v in d.items():
            out += _flat(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(d, list):
        if not d:
            return []
        if all(not isinstance(x, (dict, list)) for x in d):
            out.append((prefix, ", ".join(_short(x) for x in d)))
        else:
            for i, x in enumerate(d):
                out += _flat(x, f"{prefix}[{i}]")
    elif d is not None and d != "":
        out.append((prefix, _short(d)))
    return out


def _short(x: object) -> str:
    if isinstance(x, float):
        return f"{x:.6g}"
    if isinstance(x, str) and ("/" in x or "\\" in x) and x.lower().endswith(".stl"):
        return Path(x.replace("\\", "/")).name  # an STL's file, not where it lived
    return str(x)


def _table(head: list[str], rows: list[list[str]], cls: str = "") -> str:
    """Cells are HTML already (escaped by the caller)."""
    h = "".join(f"<th>{c}</th>" for c in head)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<table class="{cls}"><thead><tr>{h}</tr></thead><tbody>{body}</tbody></table>'


def _settings(entries: dict | list, name_head: str, notes: dict[str, str] | None = None) -> str:
    """A table of named entries (a list's are named by their ``between`` or number)."""
    if isinstance(entries, list):
        named = {}
        for i, e in enumerate(entries):
            pair = e.get("between") if isinstance(e, dict) else None
            key = " – ".join(pair) if isinstance(pair, list) else str(i + 1)
            named[key] = (
                {k: v for k, v in e.items() if k != "between"} if isinstance(e, dict) else e
            )
        entries = named
    rows = []
    for name, entry in entries.items():
        pairs = _flat(entry)
        text = "; ".join(f"{_esc(k)}: <b>{_esc(v)}</b>" for k, v in pairs) or "–"
        note = (notes or {}).get(name)
        if note:
            text += f'<div class="note">{_esc(note)}</div>'
        rows.append([f"<code>{_esc(name)}</code>", text])
    return _table([name_head, "settings"], rows, "setup")


def _setup(d: ReportData) -> str:
    cfg = d.prov["config"]
    parts = []
    general = []
    for key in ("physics", "mesh", "run"):
        general += [(f"{key}.{k}", v) for k, v in _flat(cfg.get(key) or {})]
    general += [(f"geometry.{k}", v) for k, v in _flat(cfg.get("geometry") or {})
                if not k.startswith("surfaces")]  # fmt: skip
    parts.append("<h3>General</h3>" + _table(
        ["setting", "value"], [[f"<code>{_esc(k)}</code>", _esc(v)] for k, v in general], "setup"
    ))  # fmt: skip
    if cfg.get("materials"):
        parts.append("<h3>Materials</h3>" + _settings(cfg["materials"], "material"))
    parts.append(
        "<h3>Regions (bodies)</h3>" + _settings(cfg.get("regions") or {}, "region", d.notes)
    )
    if cfg.get("boundaries"):
        parts.append("<h3>Boundaries</h3>" + _settings(cfg["boundaries"], "boundary", d.notes))
    if cfg.get("interfaces"):
        parts.append("<h3>Contacts</h3>" + _settings(cfg["interfaces"], "contact", d.notes))
    return "\n".join(parts)


def _goal_rows(d: ReportData) -> list[str]:
    """Goals in the goals' order (globs expanded); without goals, every T_max_ output."""
    names = [n for n in d.values if n not in d.absent]
    if not d.goals:
        return [n for n in names if n.startswith("T_max_")]
    picked: list[str] = []
    for g in d.goals:
        picked += [n for n in names if fnmatchcase(n, g) and n not in picked]
    return picked


def _goals_table(d: ReportData) -> str:
    units = {o.name: o.unit for o in d.outputs}
    window = d.settle.window
    rows = []
    for e in d.equations:
        value = (f"{_esc(_num(e.value, e.unit))}" if e.error is None
                 else f'<span class="bad">{_esc(e.error)}</span>')  # fmt: skip
        rows.append([f"<b>{_esc(e.name)}</b>", value, _esc(_unit(e.unit)), "", "", "",
                     f"= <code>{_esc(e.expression)}</code>"])  # fmt: skip
    for n in _goal_rows(d):
        u = units.get(n, "")
        h = d.histories.get(n)
        delta = h.delta(window) if h is not None else None
        lim = h.limit if h is not None else None
        progress = (f"{min(100.0, 100.0 * lim / delta if delta > 0 else 100.0):.0f} %"
                    if lim is not None and delta is not None else "")  # fmt: skip
        change = d.values[n] - d.earlier[n] if n in d.earlier else None
        state = ""
        if lim is not None and delta is not None:
            state = "settled" if delta < lim else '<span class="bad">moving</span>'
        rows.append([
            f"<b>{_esc(n)}</b>", _esc(_num(d.values[n], u)), _esc(_unit(u)),
            _esc(_num(change, u, True)), _esc(_num(delta, u, True)), _esc(_num(lim, u, True)),
            f"{progress} {state}".strip(),
        ])  # fmt: skip
    every = d.prov["config"]["run"].get("write_interval")
    span = f"delta, last {window} its" if window else "delta"
    head = ["goal", "value", "unit", f"change, last {every} its", span, "criterion", "progress"]
    note = ("" if window else
            '<p class="note">The run didn\'t stop itself (no <code>stop_when_settled</code>): '
            "no settle criteria.</p>")  # fmt: skip
    return _table(head, rows, "goals") + note


def _all_outputs(d: ReportData) -> str:
    units = {o.name: o.unit for o in d.outputs}
    where = {o.name: " / ".join(x for x in (o.region, o.patch) if x) for o in d.outputs}
    rows = []
    for n, v in d.values.items():
        if n in d.absent:
            continue
        u = units.get(n, "")
        change = v - d.earlier[n] if n in d.earlier else None
        rows.append([_esc(n), _esc(_num(v, u)), _esc(_unit(u)), _esc(_num(change, u, True)),
                     _esc(where.get(n, ""))])  # fmt: skip
    hidden = len([n for n in d.values if n in d.absent])
    more = (f'<p class="note">{hidden} outputs not shown: boundaries the mesh doesn\'t have '
            "(bodies that don't touch); counted as 0.</p>" if hidden else "")  # fmt: skip
    return _table(["output", "value", "unit", "change", "where"], rows, "outputs") + more


def _balance(d: ReportData) -> str:
    b = d.balance
    ok = b.rel_error <= d.limit  # type: ignore[attr-defined]
    stored = f", stored {b.stored_W:.6g} W" if b.stored_W else ""  # type: ignore[attr-defined]
    word = "OK" if ok else '<span class="bad">NOT CLOSED</span>'
    return (
        f"<p>Heat in <b>{b.in_W:.6g} W</b>, out <b>{b.out_W:.6g} W</b>{stored}; "  # type: ignore[attr-defined]
        f"mismatch <b>{b.rel_error:.2e}</b> (limit {d.limit:g}) {word}</p>"
    )  # type: ignore[attr-defined]


def _svg(h: History, window: int | None, w: int = 340, hgt: int = 190) -> str:
    """One goal's history: one series, one axis, the last settle window shaded and the
    criterion band (the limit, centred on the window's mean) on it."""
    temp = h.unit == "K"
    xs, vs, _ = _thin(h.times, h.values, window, PLOT_POINTS)
    ys = [v - 273.15 if temp else v for v in vs]
    avg = h.averaged(window)
    band = None
    if avg is not None and h.limit is not None:
        a = avg - 273.15 if temp else avg
        band = (a - h.limit / 2, a + h.limit / 2)
    lo, hi = min(ys + ([band[0]] if band else [])), max(ys + ([band[1]] if band else []))
    if hi - lo < 1e-12 * max(1.0, abs(hi)):
        lo, hi = lo - 0.5, hi + 0.5
    ticks = _ticks(lo, hi, 4)
    lo, hi = min(lo, ticks[0]), max(hi, ticks[-1])
    x0, x1 = xs[0], xs[-1] if xs[-1] > xs[0] else xs[0] + 1
    left, right, top, bottom = 46, w - 10, 10, hgt - 24

    def px(x: float) -> float:
        return left + (x - x0) / (x1 - x0) * (right - left)

    def py(y: float) -> float:
        return bottom - (y - lo) / (hi - lo) * (bottom - top)

    out = [f'<svg viewBox="0 0 {w} {hgt}" width="{w}" height="{hgt}" role="img" '
           f'aria-label="{_esc(h.name)} against iteration">']  # fmt: skip
    if window:
        wx = max(left, px(xs[-1] - window))
        out.append(f'<rect class="win" x="{wx:.1f}" y="{top}" width="{right - wx:.1f}" '
                   f'height="{bottom - top}"/>')  # fmt: skip
        if band:
            y1, y2 = py(band[1]), py(band[0])
            out.append(f'<rect class="band" x="{wx:.1f}" y="{y1:.1f}" width="{right - wx:.1f}" '
                       f'height="{max(1.0, y2 - y1):.1f}"/>')  # fmt: skip
    fmt = "{:.0f}" if hi - lo >= 10 else "{:.2f}" if hi - lo >= 0.1 else "{:.3g}"
    for t in ticks:
        y = py(t)
        out.append(f'<line class="grid" x1="{left}" x2="{right}" y1="{y:.1f}" y2="{y:.1f}"/>'
                   f'<text class="tick" x="{left - 4}" y="{y + 3.5:.1f}" text-anchor="end">'
                   f"{fmt.format(t)}</text>")  # fmt: skip
    for t in _ticks(x0, x1, 4):
        if x0 <= t <= x1:
            out.append(f'<text class="tick" x="{px(t):.1f}" y="{bottom + 14}" '
                       f'text-anchor="middle">{t:.0f}</text>')  # fmt: skip
    out.append(f'<line class="axis" x1="{left}" x2="{right}" y1="{bottom}" y2="{bottom}"/>')
    pts = " ".join(f"{px(x):.1f},{py(y):.2f}" for x, y in zip(xs, ys, strict=True))
    out.append(f'<polyline class="line" points="{pts}"/>')
    out.append('<line class="cross" x1="0" x2="0" y1="0" y2="0" visibility="hidden"/>'
               '<circle class="dot" r="4" visibility="hidden"/>')  # fmt: skip
    data = json.dumps({"it": xs, "v": [float(f"{y:.7g}") for y in ys], "x0": x0, "x1": x1,
                       "lo": lo, "hi": hi, "left": left, "right": right, "top": top,
                       "bottom": bottom, "unit": _unit(h.unit)})  # fmt: skip
    out.append(f'<script type="application/json">{data}</script></svg>')
    return "".join(out)


def _ticks(lo: float, hi: float, n: int) -> list[float]:
    span = hi - lo
    if not span > 0:
        return [lo]
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    f = raw / mag
    step = (1 if f < 1.5 else 2 if f < 3 else 5 if f < 7 else 10) * mag
    out = []
    k = 0
    while k < 1000:
        t = (math.floor(lo / step) + k) * step
        out.append(0.0 if abs(t) < step * 1e-9 else t)
        if t >= hi - span * 1e-9:
            break
        k += 1
    return out


def _goal_plots(d: ReportData) -> str:
    names = [n for n in _goal_rows(d) if n in d.histories]
    if not names:
        return '<p class="note">No histories for the goals (the run wrote none yet).</p>'
    cards = []
    for n in names[:MAX_PLOTS]:
        h = d.histories[n]
        delta = h.delta(d.settle.window)
        crit = (f"delta {_num(delta, h.unit, True)} vs criterion {_num(h.limit, h.unit, True)} "
                f"{_unit(h.unit, True)}"
                if h.limit is not None and delta is not None else "")  # fmt: skip
        cards.append(
            f'<figure class="plot"><figcaption><b>{_esc(n)}</b> '
            f'<span class="unit">{_esc(_unit(h.unit))}</span>'
            f'<span class="read"></span><br><span class="note">{_esc(crit)}</span></figcaption>'
            f"{_svg(h, d.settle.window)}</figure>"
        )
    more = len(names) - MAX_PLOTS
    tail = f'<p class="note">{more} more goals not drawn (in the table).</p>' if more > 0 else ""
    shade = (f"Shaded: the last settle window ({d.settle.window} iterations) and the band "
             "the goal must stay within (its criterion, centred on its mean there). "
             if d.settle.window else "")  # fmt: skip
    return (
        f'<p class="note">{shade}Hover a plot to read a value.</p>'
        f'<div class="plots">{"".join(cards)}</div>{tail}'
    )


def _cut_plots(d: ReportData) -> str:
    if not d.planes:
        return '<p class="note">No cut plots in this study (choices <code>plots</code>).</p>'
    cards = []
    for p in d.planes:
        title = f"{p['name']} ({p['normal']} = {1e3 * p['at_m']:.3g} mm)"
        png = p.get("png")
        if png and Path(png).is_file():
            data = base64.b64encode(Path(png).read_bytes()).decode("ascii")
            rng = (f": {p['T_min_K'] - 273.15:.2f} to {p['T_max_K'] - 273.15:.2f} °C"
                   if p.get("T_min_K") is not None else "")  # fmt: skip
            cards.append(f'<figure class="cut"><figcaption>{_esc(title + rng)}</figcaption>'
                         f'<img alt="{_esc(title)}" '
                         f'src="data:image/png;base64,{data}"></figure>')  # fmt: skip
        else:
            cards.append(f'<figure class="cut"><figcaption>{_esc(title)}: not written by the run'
                         "</figcaption></figure>")  # fmt: skip
    return f'<div class="cuts">{"".join(cards)}</div>'


_CSS = """
:root { color-scheme: light; }
body { font: 14px/1.45 "Segoe UI", system-ui, sans-serif; color: #1f1f1f; background: #fff;
  margin: 0 auto; max-width: 1100px; padding: 24px; }
h1 { font-size: 22px; margin: 0 0 4px; } h2 { font-size: 17px; margin: 28px 0 8px;
  border-bottom: 1px solid #e7e7e7; padding-bottom: 4px; }
h3 { font-size: 14px; margin: 16px 0 6px; }
.meta, .note { color: #5f5f5f; font-size: 12.5px; }
table { border-collapse: collapse; width: 100%; margin: 4px 0 8px; font-size: 13px; }
th, td { text-align: left; padding: 4px 8px; border-bottom: 1px solid #ececec;
  vertical-align: top; }
th { font-weight: 600; color: #3d3d3d; background: #fafafa; }
table.goals td:nth-child(2), table.goals td:nth-child(4), table.goals td:nth-child(5),
table.goals td:nth-child(6), table.outputs td:nth-child(2), table.outputs td:nth-child(4)
  { text-align: right; font-variant-numeric: tabular-nums; }
code { font: 12.5px Consolas, monospace; }
.bad { color: #b3261e; font-weight: 600; }
.plots { display: grid; grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); gap: 12px; }
.plot, .cut { margin: 0; border: 1px solid #ececec; border-radius: 6px; padding: 8px; }
.plot figcaption { font-size: 13px; min-height: 36px; } .unit { color: #5f5f5f; margin-left: 4px; }
.read { float: right; font-variant-numeric: tabular-nums; }
.cuts { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 12px; }
.cut img { width: 100%; height: auto; }
svg { display: block; overflow: visible; }
svg .grid { stroke: #e7e7e7; } svg .axis { stroke: #c2c2c2; }
svg .tick { fill: #6b6b6b; font-size: 10.5px; }
svg .win { fill: #f1f1f1; } svg .band { fill: #257de0; fill-opacity: 0.22; }
svg .line { fill: none; stroke: #257de0; stroke-width: 2; stroke-linejoin: round; }
svg .cross { stroke: #9c9c9c; stroke-width: 1; }
svg .dot { fill: #257de0; stroke: #fff; stroke-width: 2; }
details summary { cursor: pointer; color: #3d3d3d; margin: 6px 0; }
@media print { .plots, .cuts { break-inside: avoid; } }
"""

_JS = """
document.querySelectorAll('figure.plot').forEach(function (fig) {
  var svg = fig.querySelector('svg'), d = JSON.parse(svg.querySelector('script').textContent);
  var cross = svg.querySelector('.cross'), dot = svg.querySelector('.dot');
  var read = fig.querySelector('.read');
  d.x = d.it.map(function (t) { return d.left + (t - d.x0) / (d.x1 - d.x0) * (d.right - d.left); });
  d.y = d.v.map(function (v) {
    return d.bottom - (v - d.lo) / (d.hi - d.lo) * (d.bottom - d.top);
  });
  function at(e) {
    var r = svg.getBoundingClientRect(), vb = svg.viewBox.baseVal;
    var x = (e.clientX - r.left) * vb.width / r.width, best = 0;
    for (var i = 1; i < d.x.length; i++)
      if (Math.abs(d.x[i] - x) < Math.abs(d.x[best] - x)) best = i;
    return best;
  }
  svg.addEventListener('pointermove', function (e) {
    var i = at(e);
    cross.setAttribute('x1', d.x[i]); cross.setAttribute('x2', d.x[i]);
    cross.setAttribute('y1', d.top); cross.setAttribute('y2', d.bottom);
    dot.setAttribute('cx', d.x[i]); dot.setAttribute('cy', d.y[i]);
    cross.setAttribute('visibility', 'visible'); dot.setAttribute('visibility', 'visible');
    read.textContent = 'iteration ' + d.it[i] + ': ' + d.v[i].toPrecision(6) + ' ' + d.unit;
  });
  svg.addEventListener('pointerleave', function () {
    cross.setAttribute('visibility', 'hidden'); dot.setAttribute('visibility', 'hidden');
    read.textContent = '';
  });
});
"""


def report_html(d: ReportData) -> str:
    """The whole report as one HTML document."""
    p = d.prov
    recipe = p.get("recipe", {})
    git = p.get("git") or {}
    state = ("finished" if d.finished else "NOT FINISHED" if d.finished is False
             else "no solver log")  # fmt: skip
    meta = (f"Case <code>{_esc(d.case.name)}</code>; {_esc(recipe.get('name'))} "
            f"{_esc(recipe.get('version'))} for OpenFOAM {_esc(p.get('openfoam_target', ''))}; "
            f"foamtools {_esc(p.get('foamtools_version', ''))} "
            f"(commit {_esc(str(git.get('commit', ''))[:10])}); run {state}"
            + (f" at {_esc(d.last_time)}" if d.last_time else "") + ".")  # fmt: skip
    desc = f"<p>{_esc(d.description)}</p>" if d.description else ""
    sections = [
        ("Goals", _goals_table(d)),
        ("Energy balance", _balance(d)),
        ("Goal plots", _goal_plots(d)),
        ("Cut plots", _cut_plots(d)),
        ("Setup", _setup(d)),
        (
            "All outputs",
            f"<details><summary>{len(d.values)} outputs</summary>{_all_outputs(d)}</details>",
        ),
    ]
    body = "".join(f"<h2>{_esc(t)}</h2>{s}" for t, s in sections)
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        f"<title>{_esc(d.title)}: foamtools report</title>"
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<style>{_CSS}</style></head><body>"
        f'<h1>{_esc(d.title)}</h1><p class="meta">{meta}</p>{desc}{body}'
        f"<script>{_JS}</script></body></html>\n"
    )
