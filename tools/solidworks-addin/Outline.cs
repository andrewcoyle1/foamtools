using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// The study tree's contents, from the choices and the facts, as Flow Simulation's
    /// analysis tree lists its input data: general settings, the bodies left out,
    /// materials, heat sources, radiative surfaces, contact resistances, mesh levels.
    /// Each item knows its bodies (a click selects them) and how to edit or delete it.
    /// No SOLIDWORKS here (check\ tests it).
    /// </summary>
    public sealed class Item
    {
        public enum What { Info, General, Domain, LeaveOut, Material, HeatSource, SurfaceSource, Emissivity, Contact, MeshLevel, SurfaceGoal, Goals, Study, WhatIf, TwoResistor, OuterWall, GoalOpt, HeatPipe, Folder }

        public string Text;
        public string Tip;            // the node's tooltip (null: Text): what a setting is applied to,
                                      // kept out of the name as Flow Simulation's tree does (the user,
                                      // 9 Dec 2026: a click highlights it, a double click opens it)
        public What Kind;
        public List<string> Bodies = new List<string>();
        public List<FaceChoice> Faces = new List<FaceChoice>();  // Emissivity: faces with their own; SurfaceSource: its faces
        public string Key;            // Material: its key (null: the CAD's); Emissivity: the surface's name; SurfaceSource: its name; Contact: "a|b"; Goals: the goal; Study: its variant ("" the first); WhatIf: its file's name (null: the group)
        public bool Todo;             // something foamtools check will ask for
        public bool CanDelete;
        public bool Group;            // a top-level group: Insert adds to it, Delete all empties it
        public bool Equation;         // Goals: an equation goal (Key: its name)
        public bool Folder;           // holds groups (Flow Simulation's folders: Input data, Heat sources,
                                      // Goals ...); Kind Folder: only that, Key names it (Outline.Folders)
        public List<Item> Children = new List<Item>();

        /// <summary>Who the item is, apart from counts and values in its text ("Heat sources
        /// (28 W)" is "Heat sources"): the tree keeps what's open by it.</summary>
        public string Id
        {
            get
            {
                string head = Text ?? "";
                if (head.StartsWith("▶ ")) head = head.Substring(2);
                int cut = head.IndexOf(" (", StringComparison.Ordinal);
                return $"{Kind}|{Key}|{(cut < 0 ? head : head.Substring(0, cut))}";
            }
        }

        /// <summary>The item and everything under it.</summary>
        public IEnumerable<Item> All()
        {
            yield return this;
            foreach (Item c in Children)
                foreach (Item x in c.All()) yield return x;
        }

        public override string ToString() => Text;
    }

    public static class Outline
    {
        static string F(double x) => x.ToString("0.###", CultureInfo.InvariantCulture);

        /// <summary>The folders' keys (Kind Folder).</summary>
        public const string InputKey = "input", BoundaryKey = "boundary", HeatKey = "heat", ElectronicsKey = "electronics", ParametricKey = "parametric";

        static Item NewFolder(string text, string key, bool group) =>
            new Item { Text = text, Kind = Item.What.Folder, Key = key, Folder = true, Group = group };

        /// <summary>Every item of these and under them.</summary>
        public static IEnumerable<Item> All(IEnumerable<Item> items) => items.SelectMany(i => i.All());

        /// <summary>Flow Simulation's Input Data: the study's settings, from the choices and the facts.</summary>
        public static Item InputData(Choices c, Facts f, Results r = null)
        {
            var input = NewFolder("Input data", InputKey, false);
            input.Children.AddRange(Build(c, f, r));
            input.Todo = input.Children.Any(x => x.Todo);
            return input;
        }

        /// <summary>The study's What If analyses and Goal Optimizations (Flow Simulation's Parametric Studies).</summary>
        public static Item Parametric(Study s)
        {
            var folder = NewFolder("Parametric studies", ParametricKey, false);
            folder.Children.Add(WhatIfs(s));
            folder.Children.Add(GoalOptimizations(s));
            return folder;
        }

        /// <param name="r">The last results (results.json), or null: goals then show their values.</param>
        public static List<Item> Build(Choices c, Facts f, Results r = null)
        {
            var items = new List<Item>();
            var modelled = (f.HasFacts ? f.Bodies.Select(b => b.Name) : f.Exported.Select(b => b.Name).Except(c.Exclude)).ToList();

            string general = $"General settings: gravity {c.Gravity}, ambient {F(c.AmbientDegC)} °C, "
                + (c.Radiation ? "radiation on" : "radiation off") + ", air inside "
                + (c.InternalAir == "fluid" ? "a fluid" : c.InternalAir == "solid" ? "conducting" : "left out")
                + (c.DomainMin != null ? ", domain chosen" : "");
            items.Add(new Item { Text = "General settings", Tip = general, Kind = Item.What.General });
            items.Add(DomainBox(c));
            // Flow Simulation's Boundary Conditions: the domain's faces, outer walls on the model's
            var boundary = NewFolder("Boundary conditions", BoundaryKey, true);
            boundary.Children.Add(DomainFaces(c));
            items.Add(boundary);

            if (!f.HasExport)
            {
                boundary.Todo = boundary.Children.Any(x => x.Todo);
                items.Add(new Item { Text = "No geometry yet: 1 Geometry exports the bodies", Kind = Item.What.Info });
                return items;
            }

            var left = new Item { Text = $"Bodies left out ({c.Exclude.Count})", Kind = Item.What.LeaveOut, Bodies = c.Exclude.ToList(), Group = true };
            foreach (string b in c.Exclude)
                left.Children.Add(new Item { Text = b, Kind = Item.What.LeaveOut, Bodies = { b }, CanDelete = true });

            // materials: grouped by what each modelled body ends with
            var mats = new Item { Text = "Solid materials", Kind = Item.What.Material, Group = true };
            foreach (var g in modelled.GroupBy(b => c.Bodies.TryGetValue(b, out BodyChoice bc) && bc.Material != null ? bc.Material : null)
                                      .OrderBy(g => g.Key == null ? 1 : 0).ThenBy(g => g.Key, StringComparer.Ordinal))
            {
                if (g.Key != null)
                {
                    string k = c.Materials.TryGetValue(g.Key, out MaterialChoice m) ? "k " + m.KText
                        : f.Library.TryGetValue(g.Key, out double lk) ? $"k {F(lk)}, library" : "unknown";
                    mats.Children.Add(new Item
                    {
                        Text = $"{g.Key} ({k})", Tip = $"{g.Key} ({k}): {string.Join(", ", g)}", Kind = Item.What.Material, Key = g.Key,
                        Bodies = g.ToList(), CanDelete = true, Todo = k == "unknown",
                    });
                    continue;
                }
                foreach (var cad in g.GroupBy(b => (f.Bodies.FirstOrDefault(x => x.Name == b) ?? f.Exported1(b))?.Material))
                {
                    var any = f.Bodies.FirstOrDefault(x => x.Name == cad.First()) ?? f.Exported1(cad.First());
                    bool todo = cad.Key == null || any?.K == null;
                    string text = cad.Key == null ? "no material (TODO)" : $"CAD: {cad.Key}" + (any?.K is double k ? $" (k {F(k)})" : " (no k: TODO)");
                    mats.Children.Add(new Item
                    {
                        Text = text, Tip = $"{text}: {string.Join(", ", cad)}", Kind = Item.What.Material, Key = null,
                        Bodies = cad.ToList(), Todo = todo,
                    });
                }
            }
            mats.Todo = mats.Children.Any(x => x.Todo);

            var heat = modelled.Where(b => c.Bodies.TryGetValue(b, out BodyChoice bc) && bc.PowerW > 0).ToList();
            double total = heat.Sum(b => c.Bodies[b].PowerW ?? 0);
            double surfaceTotal = c.Sources.Sum(x => x.PowerW);
            // Flow Simulation's Heat Sources: volume and surface sources (two-resistor
            // components are under Electronics; with only those the model isn't unheated)
            var heatFolder = NewFolder($"Heat sources ({F(total + surfaceTotal)} W)", HeatKey, true);
            heatFolder.Todo = heat.Count == 0 && c.Sources.Count == 0 && c.Components.Count == 0;
            var sources = new Item { Text = $"Volume sources ({F(total)} W)", Kind = Item.What.HeatSource, Group = true };
            foreach (string b in heat)
                sources.Children.Add(new Item { Text = $"{b}: {F(c.Bodies[b].PowerW ?? 0)} W", Kind = Item.What.HeatSource, Bodies = { b }, CanDelete = true });
            heatFolder.Children.Add(sources);

            // surface heat sources (Flow Simulation's): W on faces, shared by area
            var surface = new Item { Text = $"Surface sources ({F(surfaceTotal)} W)", Kind = Item.What.SurfaceSource, Group = true };
            foreach (SourceChoice s in c.Sources)
            {
                var gone = s.Faces.Select(x => x.Body).Distinct().Where(b => !modelled.Contains(b)).ToList();
                surface.Children.Add(new Item
                {
                    Text = s.Text + (gone.Count > 0 ? " (A BODY IS LEFT OUT)" : ""),
                    Tip = $"{s.Text} on {s.Faces.Count} face{(s.Faces.Count == 1 ? "" : "s")}, shared by area: "
                          + string.Join("; ", s.Faces.Select(x => x.Text))
                          + (gone.Count > 0 ? $". Not modelled: {string.Join(", ", gone)}" : "")
                          + (s.Note.Length > 0 ? $". {s.Note}" : ""),
                    Kind = Item.What.SurfaceSource, Key = s.Name, Faces = s.Faces.ToList(), CanDelete = true, Todo = gone.Count > 0,
                });
            }
            heatFolder.Children.Add(surface);
            heatFolder.Todo |= heatFolder.Children.Any(x => x.Todo);

            // two-resistor components (Flow Simulation's): the body is the junction
            var comps = new Item { Text = $"Two-resistor components ({F(c.Components.Sum(x => x.PowerW))} W)", Kind = Item.What.TwoResistor, Group = true };
            foreach (ComponentChoice k in c.Components)
            {
                bool gone = !modelled.Contains(k.Body);
                comps.Children.Add(new Item
                {
                    Text = k.Text + (gone ? " (THE BODY IS LEFT OUT)" : ""),
                    Tip = $"{k.Text}: top {k.Top.Count} face{(k.Top.Count == 1 ? "" : "s")} (θJC), bottom {k.Bottom.Count} (θJB); "
                          + $"its junction temperature is the goal {k.TjOutput(c)}" + (k.Note.Length > 0 ? $". {k.Note}" : ""),
                    Kind = Item.What.TwoResistor, Key = k.Name, Faces = k.Top.Concat(k.Bottom).ToList(), CanDelete = true, Todo = gone,
                });
            }

            // heat pipes (Flow Simulation's): a body of k 50000, an Effective Thermal
            // Resistance at its heat-in contacts
            var pipes = new Item { Text = $"Heat pipes ({c.HeatPipes.Count})", Kind = Item.What.HeatPipe, Group = true };
            foreach (HeatPipeChoice h in c.HeatPipes)
            {
                var gone = new[] { h.Body }.Concat(h.HeatIn).Where(b => !modelled.Contains(b)).ToList();
                pipes.Children.Add(new Item
                {
                    Text = h.Text + (gone.Count > 0 ? $" ({string.Join(", ", gone)} LEFT OUT)" : ""),
                    Tip = $"{h.Text}: {h.Body} a solid of k {F(h.KWPerMK)} W/m/K; its Effective Thermal Resistance on its contacts with "
                          + string.Join(", ", h.HeatIn) + (h.Note.Length > 0 ? $". {h.Note}" : ""),
                    Kind = Item.What.HeatPipe, Key = h.Name, Bodies = new List<string> { h.Body }, CanDelete = true, Todo = gone.Count > 0,
                });
            }
            // Flow Simulation's Electronics module: components and heat pipes
            var electronics = NewFolder("Electronics", ElectronicsKey, true);
            electronics.Children.Add(comps);
            electronics.Children.Add(pipes);
            electronics.Todo = electronics.Children.Any(x => x.Todo);

            // outer walls (Flow Simulation's, with a heat transfer coefficient): faces
            // cooled from outside the model
            var outer = new Item { Text = $"Outer walls ({c.OuterWalls.Count})", Kind = Item.What.OuterWall, Group = true };
            foreach (OuterWallChoice w in c.OuterWalls)
            {
                var gone = w.Faces.Select(x => x.Body).Distinct().Where(b => !modelled.Contains(b)).ToList();
                outer.Children.Add(new Item
                {
                    Text = w.Text + (gone.Count > 0 ? " (A BODY IS LEFT OUT)" : ""),
                    Tip = $"{w.Text} on {w.Faces.Count} face{(w.Faces.Count == 1 ? "" : "s")}: "
                          + string.Join("; ", w.Faces.Select(x => x.Text))
                          + $"; the heat they lose: the output Q_<region>_…{w.Key}"
                          + (gone.Count > 0 ? $". Not modelled: {string.Join(", ", gone)}" : "")
                          + (w.Note.Length > 0 ? $". {w.Note}" : ""),
                    Kind = Item.What.OuterWall, Key = w.Name, Faces = w.Faces.ToList(), CanDelete = true, Todo = gone.Count > 0,
                });
            }
            boundary.Children.Add(outer);
            boundary.Todo = boundary.Children.Any(x => x.Todo);
            // Flow Simulation's order: bodies left out, materials, heat sources, radiation,
            // contacts, electronics, mesh, goals
            items.Add(left);
            items.Add(mats);
            items.Add(heatFolder);

            if (c.Radiation)
            {
                var rad = new Item
                {
                    Text = "Radiative surfaces" + (c.DefaultEmissivity is double d ? $" (default {F(d)})" : " (no default)"),
                    Kind = Item.What.Emissivity, Group = true,
                };
                // by named surface (Flow Simulation's radiative surfaces), then by a body's own ε;
                // faces with their own (over their body's) beside the bodies of the same setting
                var byBodies = modelled.GroupBy(b =>
                {
                    string name = c.Bodies.TryGetValue(b, out BodyChoice bc) && bc.Surface != null ? bc.Surface : null;
                    return (name, e: c.EmissivityOf(b));
                }).ToDictionary(g => g.Key, g => g.ToList());
                var byFaces = c.FaceChoices.GroupBy(x => (name: x.Surface, e: c.EmissivityOf(x))).ToDictionary(g => g.Key, g => g.ToList());
                foreach (var key in byBodies.Keys.Union(byFaces.Keys)
                         .OrderBy(k => k.name == null ? 1 : 0).ThenBy(k => k.name, StringComparer.Ordinal).ThenBy(k => k.e ?? -1))
                {
                    var bodies = byBodies.TryGetValue(key, out var bl) ? bl : new List<string>();
                    var faces = byFaces.TryGetValue(key, out var fl) ? fl : new List<FaceChoice>();
                    bool own = key.e != null;
                    bool todo = !own && c.DefaultEmissivity == null;
                    string what = key.name != null ? $"{key.name} (ε {F(key.e ?? double.NaN)})"
                        : own ? $"ε {F(key.e.Value)}" + (key.e == 1 ? " (blackbody)" : key.e == 0 ? " (whitebody)" : "")
                        : todo ? "no emissivity (TODO)" : $"default ε {F(c.DefaultEmissivity.Value)}";
                    var on = new List<string>();
                    if (bodies.Count > 0) on.Add(string.Join(", ", bodies));
                    if (faces.Count > 0 && faces.Count <= 3) on.Add(string.Join(", ", faces.Select(x => x.Text)));
                    else if (faces.Count > 3) on.Add($"{faces.Count} faces of " + string.Join(", ", faces.Select(x => x.Body).Distinct()));
                    rad.Children.Add(new Item
                    {
                        Text = what, Tip = $"{what}: {string.Join("; ", on)}", Kind = Item.What.Emissivity, Bodies = bodies, Faces = faces,
                        Key = key.name, CanDelete = own, Todo = todo,
                    });
                }
                rad.Todo = rad.Children.Any(x => x.Todo);
                items.Add(rad);
            }

            var contacts = new Item { Text = $"Contact resistances ({c.Contacts.Count})", Kind = Item.What.Contact, Group = true };
            foreach (var x in c.Contacts)
            {
                var hit = f.ContactOf(x.A, x.B);
                string area = hit != null ? $", {F(hit.AreaM2 * 1e6)} mm²" : f.HasFacts ? ", NOT TOUCHING" : "";
                contacts.Children.Add(new Item
                {
                    // the name up to the resistance; the area and the note in the tooltip
                    Text = $"{x.A} – {x.B}: {x.RText}" + (f.HasFacts && hit == null ? ", NOT TOUCHING" : ""),
                    Tip = $"{x.A} – {x.B}: {x.RText}{area}" + (x.Note.Length > 0 ? $" ({x.Note})" : ""),
                    Kind = Item.What.Contact, Key = x.A + "|" + x.B, Bodies = { x.A, x.B }, CanDelete = true,
                    Todo = f.HasFacts && hit == null,
                });
            }
            var perfect = f.Contacts.Where(x => c.ContactOf(x.A, x.B) == null).ToList();
            if (perfect.Count > 0)
            {
                var p = new Item { Text = $"Perfect contact ({perfect.Count})", Kind = Item.What.Info };
                foreach (var x in perfect)
                    p.Children.Add(new Item
                    {
                        Text = $"{x.A} – {x.B}", Tip = $"{x.A} – {x.B}: {F(x.AreaM2 * 1e6)} mm²", Kind = Item.What.Contact,
                        Key = x.A + "|" + x.B, Bodies = { x.A, x.B },
                    });
                contacts.Children.Add(p);
            }
            items.Add(contacts);
            items.Add(electronics);

            string cell = c.BackgroundCellSizeM is double bg ? $"{F(bg * 1000)} mm" : f.BackgroundM > 0 ? $"{F(f.BackgroundM * 1000)} mm, automatic" : "automatic";
            var mesh = new Item { Text = $"Mesh (background {cell}, limit {F(c.MaxCells / 1e6)} M cells)", Kind = Item.What.MeshLevel, Group = true };
            foreach (var g in modelled.GroupBy(b =>
                     {
                         bool chosen = c.Bodies.TryGetValue(b, out BodyChoice bc) && bc.Level != null;
                         int level = chosen ? bc.Level.Value : f.Bodies.FirstOrDefault(x => x.Name == b)?.Level ?? -1;
                         return (level, chosen);
                     }).OrderByDescending(g => g.Key.level).ThenBy(g => g.Key.chosen))
            {
                string what = g.Key.level < 0 ? "level after 1 Geometry" : $"level {g.Key.level}" + (g.Key.chosen ? "" : " (from the wall thickness)");
                mesh.Children.Add(new Item
                {
                    Text = what, Tip = $"{what}: {string.Join(", ", g)}", Kind = Item.What.MeshLevel, Bodies = g.ToList(), CanDelete = g.Key.chosen,
                });
            }
            items.Add(mesh);
            items.Add(Goals(c, r, SurfaceGoals(c, modelled)));
            return items;
        }

        /// <summary>The configuration's studies (Flow Simulation's projects), the active
        /// one marked; each with its state: no config yet, ready, results.</summary>
        public static Item Studies(Study active)
        {
            var all = active.All();
            var group = new Item { Text = $"Studies of {(active.Configuration.Length > 0 ? active.Configuration : "default")} ({all.Count})", Kind = Item.What.Study, Group = true };
            foreach (Study s in all)
            {
                bool on = s.Folder == active.Folder;
                string state = File.Exists(s.ResultsPath) ? "results" : File.Exists(s.Config) ? "config ready" : "no config yet";
                group.Children.Add(new Item
                {
                    Text = (on ? "▶ " : "") + s.Title() + $" ({state})",
                    Kind = Item.What.Study, Key = s.Variant ?? "", CanDelete = s.Variant != null,
                });
            }
            return group;
        }

        /// <summary>The study's Goal Optimizations (Flow Simulation's Parametric Studies in Goal
        /// Optimization mode): each with its definition and calculations. A double click opens
        /// its window; on the group, a new one.</summary>
        public static Item GoalOptimizations(Study s)
        {
            var all = GoalOptimization.All(s);
            var group = new Item { Text = $"Goal Optimizations ({all.Count})", Kind = Item.What.GoalOpt, Group = true, Tip = "Double click: a new Goal Optimization of this study" };
            Choices c = null;
            try { c = s.LoadChoices(); } catch (Exception) { /* units left out */ }
            foreach (GoalOptimization g in all)
            {
                var d = g.Decide();
                string state = d.Solved ? "solved" : d.Stop != null ? "stopped" : d.Waiting ? "running" : g.Calculations.Count > 0 ? "to go on" : "not run";
                var item = new Item
                {
                    Text = $"{g.Name} ({g.Calculations.Count} calculation{(g.Calculations.Count == 1 ? "" : "s")}, {state})",
                    Tip = $"{g.Name}: {(d.Stop ?? "")}; double click opens it",
                    Kind = Item.What.GoalOpt, Key = g.Slug, CanDelete = true,
                };
                item.Children.Add(new Item { Text = g.Text(c), Kind = Item.What.GoalOpt, Key = g.Slug });
                for (int i = 0; i < g.Calculations.Count; i++)
                {
                    var calc = g.Calculations[i];
                    item.Children.Add(new Item
                    {
                        Text = $"Calculation {i + 1}: {Json.Number(calc.X)} → "
                               + (calc.Goal is double v ? v.ToString("0.000", System.Globalization.CultureInfo.InvariantCulture) : calc.Error != null ? "no result" : "to run"),
                        Tip = calc.Error, Kind = Item.What.GoalOpt, Key = g.Slug,
                    });
                }
                group.Children.Add(item);
            }
            return group;
        }

        /// <summary>The study's What If analyses (Flow Simulation's Parametric Studies): each
        /// with its input variables and design points (their state: built, pulled, results).
        /// A double click opens the What If window; on the group, a new one.</summary>
        public static Item WhatIfs(Study s)
        {
            var all = WhatIf.All(s);
            var group = new Item { Text = $"What If analyses ({all.Count})", Kind = Item.What.WhatIf, Group = true, Tip = "Double click: a new What If analysis of this study" };
            Choices c = null;
            try { c = s.LoadChoices(); } catch (Exception) { /* units left out */ }
            foreach (WhatIf w in all)
            {
                var states = Enumerable.Range(0, w.Points.Count).Select(k => w.PointState(s, k)).ToList();
                int done = states.Count(x => x == "results");
                var item = new Item
                {
                    Text = $"{w.Name} ({w.Parameters.Count} input variable{(w.Parameters.Count == 1 ? "" : "s")}, {w.Points.Count} design point{(w.Points.Count == 1 ? "" : "s")}"
                           + (done > 0 ? $", {done} with results" : "") + ")",
                    Tip = $"{w.Name}: built into cases\\{w.SweepName(s)}; double click opens it",
                    Kind = Item.What.WhatIf, Key = w.Slug, CanDelete = true,
                };
                var inputs = new Item { Text = $"Input variables ({w.Parameters.Count})", Kind = Item.What.WhatIf, Key = w.Slug };
                foreach (var p in w.Parameters)
                {
                    string unit = c != null ? p.UnitFor(c) : "";
                    inputs.Children.Add(new Item { Text = $"{p.Text}: {p.Variation.Text}{(unit.Length > 0 ? " " + unit : "")}", Kind = Item.What.WhatIf, Key = w.Slug });
                }
                item.Children.Add(inputs);
                var points = new Item { Text = $"Design points ({w.Points.Count})", Kind = Item.What.WhatIf, Key = w.Slug };
                for (int k = 0; k < w.Points.Count; k++)
                    points.Children.Add(new Item
                    {
                        Text = $"{w.PointTitle(k)}{(w.Points[k].Edited ? " *" : "")} ({states[k]})", Tip = w.PointText(k, c),
                        Kind = Item.What.WhatIf, Key = w.Slug,
                    });
                item.Children.Add(points);
                group.Children.Add(item);
            }
            return group;
        }

        /// <summary>The goals: with their values once there are results, else as named.</summary>
        /// <param name="r">Results with the equation goals worked out (Results.Load(path, choices)).</param>
        /// <param name="surface">The surface goals' group: the folder's first child.</param>
        static Item Goals(Choices c, Results r, Item surface)
        {
            var all = c.AllGoals;
            var equations = new HashSet<string>(c.EquationGoals.Select(e => e.Name));
            string state = r == null ? "no results yet" : r.Finished == false ? "run NOT FINISHED" : r.Closed ? "balance OK" : "balance NOT CLOSED";
            var goals = new Item
            {
                Text = $"Goals ({all.Count}; {state})", Kind = Item.What.Goals, Group = true, Folder = true,
                Todo = r != null && (r.Finished == false || !r.Closed) || surface.Todo, Children = { surface },
            };
            if (r == null)
            {
                foreach (EquationGoal e in c.EquationGoals)
                    goals.Children.Add(new Item { Text = $"{e.Name} = {e.Expression}", Kind = Item.What.Goals, Key = e.Name, CanDelete = true, Equation = true });
                foreach (string g in c.Goals)
                    goals.Children.Add(new Item { Text = g, Kind = Item.What.Goals, Key = g, CanDelete = true });
                return goals;
            }
            foreach (Results.Row row in r.Ordered(all).Where(x => Results.IsGoal(x.Name, all)))
            {
                bool eq = row.IsEquation && equations.Contains(row.Name);
                goals.Children.Add(new Item
                {
                    Text = row.Error != null ? $"{row.Name}: {row.Error}" : $"{row.Name}: {row.ValueText} {row.UnitText}".TrimEnd(),
                    Kind = Item.What.Goals, Key = row.Name, Equation = eq, Todo = row.Error != null,
                    CanDelete = eq || c.Goals.Contains(row.Name),
                });
            }
            foreach (string g in c.Goals.Where(g => !r.Rows.Any(x => Results.IsGoal(x.Name, new[] { g }))))
            {
                bool meshless = r.Absent.Any(x => Results.IsGoal(x.Name, new[] { g }));
                goals.Children.Add(new Item
                {
                    Text = g + (meshless ? ": not in the mesh (bodies that don't touch)" : ": not an output of this case"),
                    Kind = Item.What.Goals, Key = g, CanDelete = true, Todo = true,
                });
            }
            return goals;
        }

        /// <summary>Goals on faces (Flow Simulation's surface goals): their outputs show in
        /// the Goals group once there are results.</summary>
        static Item SurfaceGoals(Choices c, ICollection<string> modelled)
        {
            var group = new Item { Text = $"Surface goals ({c.SurfaceGoals.Count})", Kind = Item.What.SurfaceGoal, Group = true };
            foreach (SurfaceGoalChoice g in c.SurfaceGoals)
            {
                bool gone = !modelled.Contains(g.Faces[0].Body);
                group.Children.Add(new Item
                {
                    Text = g.Text + (gone ? " (THE BODY IS LEFT OUT)" : ""),
                    Tip = $"{string.Join(", ", g.Outputs)} over: " + string.Join("; ", g.Faces.Select(x => x.Text))
                          + (g.Note.Length > 0 ? $". {g.Note}" : ""),
                    Kind = Item.What.SurfaceGoal, Key = g.Name, Faces = g.Faces.ToList(), CanDelete = true, Todo = gone,
                });
            }
            return group;
        }

        /// <summary>Takes every setting of a group out (the tree's Delete all); how many.</summary>
        public static int DeleteAll(Item group, Choices c)
        {
            if (!group.Group) return 0;
            // a folder (Heat sources, Boundary conditions, Electronics): each of its groups
            if (group.Kind == Item.What.Folder) return group.Children.Where(x => x.Group).Sum(x => DeleteAll(x, c));
            if (group.Kind == Item.What.LeaveOut)
            {
                int n = c.Exclude.Count;
                c.Exclude.Clear();
                return n;
            }
            if (group.Kind == Item.What.Goals)
            {
                // the surface goals inside too (they're in the config: the caller renders)
                int n = c.Goals.Count + c.EquationGoals.Count + c.SurfaceGoals.Count;
                c.Goals.Clear();
                c.EquationGoals.Clear();
                c.SurfaceGoals.Clear();
                return n;
            }
            int done = 0;
            foreach (Item child in group.Children.Where(x => x.CanDelete).ToList())
                if (Delete(child, c)) done++;
            return done;
        }

        /// <summary>The computational domain (automatic or chosen; Delete: back to automatic).</summary>
        static Item DomainBox(Choices c)
        {
            string MM(double[] v) => string.Join(", ", v.Select(x => F(x * 1000)));
            return new Item
            {
                Text = "Computational domain",
                Tip = c.DomainMin == null ? "Automatic: one model length around the bodies, two above"
                    : $"From ({MM(c.DomainMin)}) to ({MM(c.DomainMax)}) mm",
                Kind = Item.What.Domain, CanDelete = c.DomainMin != null,
            };
        }

        /// <summary>The domain's six faces' conditions (Delete: open again).</summary>
        static Item DomainFaces(Choices c)
        {
            var group = new Item { Text = "Domain faces", Kind = Item.What.Domain, Group = true };
            foreach (string f in Choices.Faces)
            {
                string cond = c.ConditionOf(f);
                c.Boundaries.TryGetValue(f, out BoundaryChoice b);
                double? e = cond == "mounting" ? c.MountingEmissivity : b?.Emissivity;
                string what = cond == "mounting" ? "mounting face" : b?.Text ?? "open";  // with a perforated plate
                string tip = cond == "mounting" ? "Mounting face: a still, adiabatic wall moved to the bodies, which stand on it"
                    : cond == "open" ? "Open: still ambient air at the ambient temperature and pressure"
                    : cond == "inlet" ? $"Air blown in ({b.Text}); it leaves by the open faces"
                    : cond == "fan" ? $"An external inlet fan drawing ambient air in (curve {FanCurve.Text(b.Curve)} m³/s Pa); it leaves by the open faces"
                    : $"A still wall where the domain is, {(b.TDegC is double t ? $"at {F(t)} °C" : "adiabatic")}";
                if (cond != "open" && cond != "inlet" && cond != "fan" && c.Radiation)
                    tip += e is double ev ? $"; emissivity {F(ev)}" : c.DefaultEmissivity is double dv ? $"; emissivity {F(dv)} (the default)" : "; no emissivity (TODO)";
                if (b?.PlateK is double pk && (cond == "open" || cond == "fan"))
                    tip += $"; behind a perforated plate, loss coefficient {F(pk)} (dp = K rho U²/2)";
                if (b != null && b.Note.Length > 0) tip += $" ({b.Note})";
                group.Children.Add(new Item
                {
                    Text = $"{Choices.FaceText(f)}: {what}", Tip = tip, Kind = Item.What.Domain, Key = f,
                    CanDelete = cond != "open" || b?.PlateK != null, Todo = cond != "open" && c.Radiation && e == null && c.DefaultEmissivity == null,
                });
            }
            group.Todo = group.Children.Any(x => x.Todo);
            return group;
        }

        /// <summary>Takes an item's setting out of the choices (the tree's Delete).</summary>
        public static bool Delete(Item item, Choices c)
        {
            if (!item.CanDelete) return false;
            switch (item.Kind)
            {
                case Item.What.LeaveOut: c.Exclude.RemoveAll(item.Bodies.Contains); break;
                case Item.What.Material: foreach (string b in item.Bodies) c.Body(b).Material = null; break;
                case Item.What.HeatSource: foreach (string b in item.Bodies) c.Body(b).PowerW = null; break;
                case Item.What.SurfaceSource: if (c.Sources.RemoveAll(src => src.Name == item.Key) == 0) return false; break;
                case Item.What.SurfaceGoal: if (c.SurfaceGoals.RemoveAll(fg => fg.Name == item.Key) == 0) return false; break;
                case Item.What.TwoResistor: if (c.Components.RemoveAll(k => k.Name == item.Key) == 0) return false; break;
                case Item.What.OuterWall: if (c.OuterWalls.RemoveAll(w => w.Name == item.Key) == 0) return false; break;
                case Item.What.HeatPipe: if (c.HeatPipes.RemoveAll(h => h.Name == item.Key) == 0) return false; break;
                case Item.What.Emissivity:
                    foreach (string b in item.Bodies) c.SetSurface(b, null, null);
                    foreach (FaceChoice f in item.Faces) c.SetFaceSurface(f, null, null);
                    break;
                case Item.What.MeshLevel: foreach (string b in item.Bodies) c.Body(b).Level = null; break;
                case Item.What.Domain:
                    if (item.Key == null) c.DomainMin = c.DomainMax = null;  // the box: automatic again
                    else if (c.MountingFace == item.Key) { c.MountingFace = null; c.MountingEmissivity = null; }
                    else if (!c.Boundaries.Remove(item.Key)) return false;
                    break;
                case Item.What.Goals:
                    if (item.Equation) { if (c.EquationGoals.RemoveAll(e => e.Name == item.Key) == 0) return false; }
                    else if (!c.Goals.Remove(item.Key)) return false;
                    break;
                case Item.What.Contact:
                    var x = c.ContactOf(item.Bodies[0], item.Bodies[1]);
                    if (x == null) return false;
                    c.Contacts.Remove(x);
                    break;
                default: return false;
            }
            c.Tidy();
            return true;
        }
    }
}
