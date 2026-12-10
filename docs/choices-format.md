# The choices file (`geometry import --choices`)

A config can be written by hand (`docs/config-format.md`) or rendered from CAD bodies
and a short list of choices: what the bodies can't say (which ones to leave out, power,
emissivities, contact resistances, gravity ...). The SOLIDWORKS add-in keeps the choices
as `<study>.choices.json` and renders the config again after every change; the same file
works from the command line:

```powershell
foamtools geometry import <export> --out <geometry dir> --config <case.yaml> --choices <name.choices.json>
```

The import surveys the bodies first (contacts and their areas, enclosed spaces, wall
thicknesses: `foamtools.geometry.draft`), writes `facts.json` beside the STLs, and
renders the config from the facts and the choices. The config is replaced each time
(the old one kept as `.yaml.previous` when it changes): change the choices, not the
config. Anything neither chosen nor known from the CAD is written as `TODO`, and
`foamtools check` lists what's left. `--gravity` and `--ambient-degc` are refused with
`--choices` (they are in the file).

JSON, so that the add-in needs no YAML library. Bodies are named as the import names
them (the CAD body's name, cleaned; `cad_export.json` maps each `body` to its `name`).
Every key is optional; an unknown key is an error (naming it).

| Key | Default | Meaning |
|---|---|---|
| `foamtools_choices` | 1 | format version |
| `title` | none | the study's name in the add-in's tree (a configuration can hold several studies); not in the config |
| `description` | none | one line: what the case is |
| `exclude` | `[]` | bodies not to model (e.g. a wall only Flow Simulation needed) |
| `gravity` | `-y` | the way down: `-y`, `+z`, ... |
| `ambient_degC` | 25 | air far away and the surroundings |
| `radiation` | false | fvDOM between surfaces; every solid then needs an emissivity |
| `default_emissivity` | none | for bodies with none of their own |
| `internal_air` | `fluid` | spaces the bodies enclose: `fluid` (sealed air, convection and radiation), `solid` (still air conducting, emissivity 1 with radiation), `void` (left out: adiabatic walls) |
| `mounting` | none | `{face: z-, emissivity: 0.9}`: the domain face the bodies stand on, a still adiabatic wall placed at the bodies (also with a chosen `domain`) |
| `boundaries` | every domain face open | `{"x+": {"type": "wall", "T_degC": 30, "emissivity": 0.9, "note": ""}}`: a domain face as a still wall where the domain is (adiabatic without `T_degC`; `emissivity` with radiation, else the default), rendered as `wall_x_plus` etc.; with `h_W_per_m2K` (and `T_degC`, the external fluid's temperature) Flow Simulation's outer wall with a heat transfer coefficient, rendered as a `convective` condition (cht-steady 0.22.0; not with radiation yet); `{"type": "inlet", "velocity_m_per_s": 0.5, "T_degC": 20}` or `{"type": "inlet", "mass_flow_kg_per_s": 0.002}` (one of the two; `T_degC` defaults to the ambient): air blown in (Flow Simulation's Inlet Velocity / Inlet Mass Flow), rendered as `inlet_x_plus` etc., a `velocity_inlet` or `mass_flow_inlet` condition (cht-steady 0.23.0; not with radiation yet); `{"type": "fan", "curve_m3_per_s_Pa": [[0, 30], [0.01, 20], [0.02, 0]]}`: an external inlet fan drawing ambient air in along its fan curve (volume flow, total pressure rise; Flow Simulation's External Inlet Fan), rendered as `fan_x_plus` etc., a `fan_inlet` condition (cht-steady 0.24.0; no `T_degC` or emissivity; not with radiation yet); `{"type": "open"}` or no entry: still ambient air (`open_faces`, Flow Simulation's Environment Pressure). An open face or a fan takes `"perforated_loss_coefficient": 3.2`, a perforated plate on it (Flow Simulation's Perforated Plate, Complex holes; cht-steady 0.25.0): an open face with one is rendered on its own as `open_x_plus` etc., `perforated_plate: { loss_coefficient: 3.2 }` on its condition. Not the mounting face; at least one face stays open |
| `domain` | one model length around, two above | `{min_m: [x, y, z], max_m: [x, y, z]}`: the box the air fills |
| `materials` | `{}` | name: `{k_W_per_mK: k or [kx, ky, kz], rho_kg_per_m3, cp_J_per_kgK, note}`; three values: orthotropic along the global axes (a circuit board: 55, 55, 2 with its thickness along z) |
| `surfaces` | `{}` | named radiative surfaces, name: emissivity (`"Black anodised": 0.85`), for bodies' and faces' `surface` |
| `bodies` | `{}` | body: `{region, material, power_W, emissivity or surface, level, note}`. `region` renames it in the config; `material` is one of `materials`, a library material, or (absent) the CAD's; `surface` one of `surfaces` (the config gets its emissivity, named in a comment); `level` the snappyHexMesh surface level 0–7 (absent: from the wall thickness) |
| `faces` | `[]` | single CAD faces with an emissivity of their own, over their body's (Flow Simulation puts radiative surfaces on faces): `{body, area_m2, point_m, point_alt_m, emissivity or surface, note}`; see Faces below |
| `surface_goals` | `{}` | goals on faces (Flow Simulation's surface goals), name: `{faces: [{body, area_m2, point_m, point_alt_m}], note}`, faces of one body: their mean and maximum temperature and the heat into the body, outputs `T_mean_`, `T_max_`, `Q_<name in lower case>` (shown as goals); rendered as face groups' `goal` (cht-steady 0.18.0); see Faces below |
| `plots` | `true` | cut plots (cht-steady 0.19.0): three planes, one per axis, through the centre of the box of the body with the most heat (its `power_W` and the `sources` on its faces, a source counting for its first face's body), named `<region>_x/_y/_z`, nudged 1 µm off the centre; `false`: none |
| `sources` | `{}` | surface heat sources (Flow Simulation's), name: `{power_W, faces: [{body, area_m2, point_m, point_alt_m}], note}`: W generated on those faces, shared among them by area; rendered as face groups' `power_W` (cht-steady 0.17.0); see Faces below |
| `outer_walls` | `{}` | Flow Simulation's outer wall with a heat transfer coefficient on CAD faces, name: `{h_W_per_m2K, T_degC, faces: [...], note}`, faces as in `sources`: they lose h (T − T_f) to an external fluid at `T_degC` and touch nothing in the model (adiabatic on their other side); rendered as face groups' `h_W_per_m2K`/`T_ambient_degC` (cht-steady 0.22.0), groups `..._<name in lower case>`; the heat lost is the output `Q_<region>_<group>`. A face not found is TODO; on a component's top or bottom, dropped with a warning |
| `heat_pipes` | `{}` | heat pipes (Flow Simulation's Heat Pipe, its help `t/5x.html`, `t/9c.html`), name: `{body, heat_in: [bodies], R_K_per_W, k_W_per_mK, note}`: the body becomes a solid of `k_W_per_mK` (default 50000 W/(m K), Flow Simulation's; material `heat_pipe_<name>`), its Effective Thermal Resistance `R_K_per_W` (default 0) going on its contacts with the `heat_in` bodies (those at its heat-in faces) as one R'' = R x their contact area in all; its other contacts (the heat-out faces) perfect. One per body; no `material` for the body, no `contacts` entry on a heat-in pair. Verified by `heat_pipe_bar` |
| `components` | `{}` | two-resistor components (Flow Simulation's compact chip model), name: `{body, theta_jc_K_per_W, theta_jb_K_per_W, power_W, top: [faces], bottom: [faces], note}`, faces as in `sources`, all on the body: the body becomes the junction (material `two_resistor_junction`, k 1000 W/(m K): Flow Simulation's "high conductivity body", no value given), generating `power_W` (over the body's own), reaching out only through its top faces (theta_jc) and bottom faces (theta_jb); rendered as its `two_resistor` (cht-steady 0.21.0), groups `<name>_top` and `<name>_bottom`. One per body; no `contacts` on it |
| `contacts` | `[]` | `{between: [a, b], R_K_per_W: R}` (Flow Simulation's form: the config gets R × the contact area found) or `R_m2K_per_W`; the bodies must touch. Touching bodies without an entry are in perfect contact |
| `background_cell_size_m` | model size / 15 | snappyHexMesh's background cell |
| `max_cells` | 5000000 | snappyHexMesh's cell limit |
| `iterations` | 4000 | at most (runs stop once settled) |
| `processes` | serial | solve in parallel on the run host (2 or more) |
| `goals` | `[]` | outputs to show first in results (names or globs, `T_max_*`); not in the config |
| `equation_goals` | `[]` | `{name, expression, unit}`: a goal worked out from outputs (Flow Simulation's equation goal), e.g. `{"name": "Tj", "expression": "T_max_chip + 0.343 * 20.2", "unit": "K"}`; the add-in evaluates it from the results (`+ - * / ^`, parentheses, `min`, `max`, `abs`, `sum(Q_lid_to_*)` over a glob); not in the config |

Example (a heat sink lid over a board; names are the export's):

```json
{
  "foamtools_choices": 1,
  "exclude": ["mounting_wall"],
  "gravity": "-y",
  "ambient_degC": 50,
  "radiation": true,
  "default_emissivity": 0.85,
  "mounting": { "face": "z-", "emissivity": 0.9 },
  "materials": {
    "board": { "k_W_per_mK": [55, 55, 2], "rho_kg_per_m3": 1900, "cp_J_per_kgK": 1100 }
  },
  "bodies": {
    "lid": { "material": "al_6060" },
    "chip": { "power_W": 20, "level": 5 },
    "pcb": { "material": "board", "power_W": 3.3, "emissivity": 0.9 }
  },
  "contacts": [ { "between": ["chip", "lid"], "R_K_per_W": 0.3, "note": "TIM" } ],
  "goals": ["T_max_chip", "T_max_pcb"]
}
```

## Faces

A face is known by its body (the export's name), its area (SOLIDWORKS' `IFace2.GetArea`,
m²) and a point inside it (m): the add-in reads them from the face picked on the
Radiative surface page. In an assembly it also writes `point_alt_m`, the point moved by
the component's transform (it isn't relied on which space SOLIDWORKS reports a face in).

`geometry solidworks` records every body's faces in `cad_export.json` as runs of its
triangles, in order (`faces: [{area_m2, triangles}]`). `geometry import --choices` finds a
chosen face among them: the face of that body nearest either point (within a thousandth
of the body's size), of the same area to 1 %; a point on an edge goes to the face of the
right area. Bodies with chosen faces are written as ASCII STLs with a named solid per
setting (the surface's name as a key, `solder_mask`, or `emissivity_0_12`) and `rest`; the
config gets `regions.<body>.faces` (cht-steady 0.16.0 face groups) with each group's
emissivity, the body's own emissivity staying on the rest. A face not found (the body
changed or was left out, or an export from before 9 Dec 2026 without faces) is
`unmatched_<n>: { emissivity: TODO }` with the reason: pick it again.

A surface heat source's faces are found the same way. Its power is shared among them
by area (the areas picked) and written as the `power_W` of the face groups they fall in:
`source_<name>` (the name alone if it starts with "source": `source1`), or
`<surface>_source_<name>` for a face that also has an emissivity of its own (a name that
two settings would share gets `_2`) (one group, both settings; without radiation only the power is written). A face
not found keeps its share as `unmatched_<n>: { power_W: TODO }`.

A surface goal's faces are found the same way and get the goal's name (in lower case) in
their group's name and its `goal`: `top`, or `source_pad_top` for a face that is also in
the source pad (one group per combination of settings). A face not found only makes
the goal smaller: a warning, not a TODO. A face is in one goal (the first that has it).

A two-resistor component's top and bottom faces are found the same way and make the
groups `<component>_top` and `<component>_bottom`, whatever else was chosen on those
faces (an emissivity, a source or a goal there is dropped, with a warning). A face not
found leaves `two_resistor`'s `top` or `bottom` as TODO.

```json
"faces": [
  { "body": "lid", "area_m2": 0.00431, "point_m": [0.012, 0.034, 0.0061], "surface": "Bare aluminium" },
  { "body": "tray", "area_m2": 0.00264, "point_m": [0.0, 0.05, 0.002], "emissivity": 0.12 }
]
```
