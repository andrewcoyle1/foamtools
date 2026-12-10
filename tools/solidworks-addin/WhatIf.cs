using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>How an input variable's values are given (Flow Simulation's variation types
    /// for What If Analysis): Discrete Values, Range with Number, Range with Step, Step Around.</summary>
    public sealed class Variation
    {
        public const string Discrete = "discrete", RangeNumber = "range_number", RangeStep = "range_step", StepAround = "step_around";
        public static readonly string[] Types = { Discrete, RangeNumber, RangeStep, StepAround };
        public static readonly string[] Names = { "Discrete Values", "Range with Number", "Range with Step", "Step Around" };

        public string Type = Discrete;
        public List<double> Values = new List<double>();  // Discrete
        public double Min, Max, Step, Basic;              // the ranges; Step Around: Basic and Step
        public int Number = 2, Negative, Positive;        // Range with Number; Step Around's steps

        /// <summary>The values it stands for, in order (an empty list if it can't be worked out).</summary>
        public List<double> Expand()
        {
            var v = new List<double>();
            switch (Type)
            {
                case Discrete: v.AddRange(Values); break;
                case RangeNumber:
                    if (Number == 1) v.Add(Min);
                    else if (Number > 1 && Number <= 1000)
                        for (int i = 0; i < Number; i++) v.Add(Clean(Min + (Max - Min) * i / (Number - 1)));
                    break;
                case RangeStep:
                    if (Step > 0 && Max >= Min && (Max - Min) / Step <= 1000)
                        for (int i = 0; Min + i * Step <= Max + 1e-9 * Math.Max(1, Math.Abs(Max)); i++) v.Add(Clean(Min + i * Step));
                    break;
                case StepAround:
                    if (Step > 0 && Negative >= 0 && Positive >= 0 && Negative + Positive <= 1000)
                        for (int i = -Negative; i <= Positive; i++) v.Add(Clean(Basic + i * Step));
                    break;
            }
            return v;
        }

        /// <summary>Round-off of a sum (0.1 * 3) taken away: 12 significant figures.</summary>
        static double Clean(double x) => x == 0 ? 0 : double.Parse(x.ToString("G12", CultureInfo.InvariantCulture), CultureInfo.InvariantCulture);

        public string Text
        {
            get
            {
                string F(double x) => Json.Number(x);
                switch (Type)
                {
                    case RangeNumber: return $"{F(Min)} to {F(Max)}, {Number} values";
                    case RangeStep: return $"{F(Min)} to {F(Max)}, step {F(Step)}";
                    case StepAround: return $"{F(Basic)} − {Negative} / + {Positive} steps of {F(Step)}";
                    default: return string.Join(", ", Values.Select(F));
                }
            }
        }

        /// <summary>"0.1, 0.5 0.9": commas, semicolons or spaces between; null if one isn't a number.</summary>
        public static List<double> ParseList(string text)
        {
            var list = new List<double>();
            foreach (string p in (text ?? "").Split(new[] { ',', ';', ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries))
            {
                if (!double.TryParse(p, NumberStyles.Float, CultureInfo.InvariantCulture, out double x) || double.IsNaN(x) || double.IsInfinity(x)) return null;
                list.Add(x);
            }
            return list;
        }

        internal static Variation From(Dictionary<string, object> d)
        {
            var v = new Variation { Type = Choices.Str(d, "type") ?? Discrete };
            if (Array.IndexOf(Types, v.Type) < 0) v.Type = Discrete;
            v.Values = Choices.Arr(d.TryGetValue("values", out object vs) ? vs : null).Select(Choices.Num).Where(x => x != null).Select(x => x.Value).ToList();
            v.Min = Choices.Num(d, "min") ?? 0;
            v.Max = Choices.Num(d, "max") ?? 0;
            v.Step = Choices.Num(d, "step") ?? 0;
            v.Basic = Choices.Num(d, "basic") ?? 0;
            v.Number = (int)(Choices.Num(d, "number") ?? 2);
            v.Negative = (int)(Choices.Num(d, "negative") ?? 0);
            v.Positive = (int)(Choices.Num(d, "positive") ?? 0);
            return v;
        }

        internal object ToJson()
        {
            var d = new List<KeyValuePair<string, object>> { Choices.P("type", Type) };
            switch (Type)
            {
                case RangeNumber: d.Add(Choices.P("min", Min)); d.Add(Choices.P("max", Max)); d.Add(Choices.P("number", Number)); break;
                case RangeStep: d.Add(Choices.P("min", Min)); d.Add(Choices.P("max", Max)); d.Add(Choices.P("step", Step)); break;
                case StepAround:
                    d.Add(Choices.P("basic", Basic)); d.Add(Choices.P("negative", Negative)); d.Add(Choices.P("positive", Positive)); d.Add(Choices.P("step", Step));
                    break;
                default: d.Add(Choices.P("values", Values.Cast<object>().ToList())); break;
            }
            return d;
        }

        public Variation Copy() => new Variation
        {
            Type = Type, Values = Values.ToList(), Min = Min, Max = Max, Step = Step, Basic = Basic,
            Number = Number, Negative = Negative, Positive = Positive,
        };
    }

    /// <summary>
    /// An input variable of a What If analysis: a setting the study's choices hold (ambient,
    /// the background cell, a body's power, emissivity or mesh level, a material's
    /// conductivity, a contact resistance) or a model dimension (set in SOLIDWORKS, the
    /// geometry exported again per design point). Values are in the units the add-in shows
    /// (°C, mm, W, K/W ...); <see cref="WhatIf.Setting"/> turns one into the config's dotted key
    /// and value, as foamtools' sweeps take them.
    /// </summary>
    public sealed class WhatIfParameter
    {
        public const string Ambient = "ambient", Background = "background_cell", Power = "power", Emissivity = "emissivity",
            Level = "level", K = "k", Contact = "contact", Dimension = "dimension";

        public string Kind = "";
        public string Target = "";   // a body, a material, "a|b" (contact), a dimension's full name; "" otherwise
        public int Component = -1;   // k of an orthotropic material: 0, 1, 2 (kx, ky, kz)
        public string Label = "";    // a dimension: its name as SOLIDWORKS shows it
        public string DimUnit = "";  // a dimension: "mm" (linear) or "deg" (angular)
        public double? Current;      // a dimension: its value when picked (settings: read from the choices)
        public Variation Variation = new Variation();
        public int Group;            // 0: varies on its own; n > 0: with the others of group n (Combine)

        public bool IsDimension => Kind == Dimension;

        /// <summary>What it is, as the lists show it.</summary>
        public string Text
        {
            get
            {
                switch (Kind)
                {
                    case Ambient: return "Ambient temperature";
                    case Background: return "Background cell size";
                    case Power: return $"{Target}: heat source power";
                    case Emissivity: return $"{Target}: emissivity";
                    case Level: return $"{Target}: mesh level";
                    case K: return $"{Target}: " + (Component < 0 ? "k" : "k" + "xyz"[Component]);
                    case Contact: return $"{Target.Replace("|", " – ")}: contact resistance";
                    case Dimension: return $"{(Label.Length > 0 ? Label : Target)} (dimension)";
                    default: return Kind;
                }
            }
        }

        /// <summary>Flow Simulation's groups in its Add Parameter list.</summary>
        public string Category
        {
            get
            {
                switch (Kind)
                {
                    case Ambient: return "General Settings";
                    case Background: return "Global Mesh";
                    case Power: return "Heat Sources";
                    case Emissivity: return "Radiative Surfaces";
                    case Level: return "Local Mesh";
                    case K: return "Solid Materials";
                    case Contact: return "Contact Resistances";
                    default: return "Dimensions";
                }
            }
        }

        /// <summary>The unit values are given in (contact: the unit of its choice).</summary>
        public string UnitFor(Choices c)
        {
            switch (Kind)
            {
                case Ambient: return "°C";
                case Background: return "mm";
                case Power: return "W";
                case K: return "W/(m·K)";
                case Contact:
                    var x = ContactChoice(c);
                    return x?.RKPerW == null && x?.RM2KPerW != null ? "m²K/W" : "K/W";
                case Dimension: return DimUnit == "deg" ? "°" : "mm";
                default: return "";
            }
        }

        internal ContactChoice ContactChoice(Choices c)
        {
            var ab = Target.Split('|');
            return ab.Length == 2 ? c?.ContactOf(ab[0], ab[1]) : null;
        }

        /// <summary>Its value in the study as it is (null: not set there).</summary>
        public double? CurrentIn(Choices c, Facts f)
        {
            switch (Kind)
            {
                case Ambient: return c.AmbientDegC;
                case Background: return c.BackgroundCellSizeM is double bg ? bg * 1000 : f != null && f.BackgroundM > 0 ? f.BackgroundM * 1000 : (double?)null;
                case Power: return c.Bodies.TryGetValue(Target, out BodyChoice b) ? b.PowerW : null;
                case Emissivity: return c.EmissivityOf(Target) ?? c.DefaultEmissivity;
                case Level:
                    if (c.Bodies.TryGetValue(Target, out BodyChoice bl) && bl.Level != null) return bl.Level;
                    var fb = f?.Bodies.FirstOrDefault(y => y.Name == Target);
                    return fb != null ? fb.Level : (double?)null;
                case K:
                    if (!c.Materials.TryGetValue(Target, out MaterialChoice m)) return null;
                    return Component < 0 ? m.K[0] : Component < m.K.Length ? m.K[Component] : (double?)null;
                case Contact:
                    var x = ContactChoice(c);
                    return x?.RKPerW ?? x?.RM2KPerW;
                default: return Current;
            }
        }

        /// <summary>The same input variable (whatever its values).</summary>
        public bool Same(WhatIfParameter o) => o != null && o.Kind == Kind && o.Target == Target && o.Component == Component;

        internal static WhatIfParameter From(Dictionary<string, object> d) => new WhatIfParameter
        {
            Kind = Choices.Str(d, "kind") ?? "",
            Target = Choices.Str(d, "target") ?? "",
            Component = (int)(Choices.Num(d, "component") ?? -1),
            Label = Choices.Str(d, "label") ?? "",
            DimUnit = Choices.Str(d, "unit") ?? "",
            Current = Choices.Num(d, "current"),
            Group = (int)(Choices.Num(d, "group") ?? 0),
            Variation = Variation.From(Choices.Obj(d.TryGetValue("variation", out object v) ? v : null)),
        };

        internal object ToJson() => new List<KeyValuePair<string, object>>
        {
            Choices.P("kind", Kind),
            Choices.P("target", Target.Length > 0 ? Target : null),
            Choices.P("component", Component >= 0 ? (object)Component : null),
            Choices.P("label", Label.Length > 0 ? Label : null),
            Choices.P("unit", DimUnit.Length > 0 ? DimUnit : null),
            Choices.P("current", IsDimension ? Current : null),
            Choices.P("group", Group > 0 ? (object)Group : null),
            Choices.P("variation", Variation.ToJson()),
        };
    }

    /// <summary>A design point (Flow Simulation's Scenario column): a value per input variable.</summary>
    public sealed class DesignPoint
    {
        public List<double> Values = new List<double>();
        public bool Edited;  // changed by hand on the Scenario tab (Flow Simulation marks it *)
    }

    /// <summary>Picks, sets and puts back model dimensions in SOLIDWORKS (Dimensions.cs);
    /// none outside it.</summary>
    public interface IDimensions
    {
        /// <summary>The dimension selected in the graphics area as an input variable, or null and why.</summary>
        WhatIfParameter Picked(out string problem);
        /// <summary>Sets each dimension of <paramref name="document"/> (it must be the active one)
        /// to its value (the parameter's units) and rebuilds; null, or what went wrong.</summary>
        string Set(string document, IList<WhatIfParameter> dims, IList<double> values);
        /// <summary>Every dimension Set changed back as it was, rebuilt; null, or what went wrong.</summary>
        string Restore();
    }

    /// <summary>
    /// A What If analysis of a study (Flow Simulation's Parametric Study, What If mode): input
    /// variables with their variations, output parameters (goals) and the design points, kept
    /// in &lt;study&gt;\whatif\&lt;name&gt;.whatif.json. Built as a foamtools sweep: a variant per design
    /// point (dp1, dp2 ...) of the study's rendered config, written to
    /// whatif\&lt;name&gt;.sweep.yaml and built into cases\&lt;sweep&gt;\ (<see cref="SweepName"/>); with dimension
    /// parameters each design point's geometry is exported and rendered into
    /// whatif\&lt;name&gt;\dp&lt;k&gt;\, and its variant starts from that config. No SOLIDWORKS here.
    /// </summary>
    public sealed class WhatIf
    {
        public string Name = "";
        public string Slug = "";     // the file's name: whatif\<slug>.whatif.json
        public List<WhatIfParameter> Parameters = new List<WhatIfParameter>();
        public List<string> Outputs = new List<string>();   // goals (names or globs); empty: the study's goals
        public List<DesignPoint> Points = new List<DesignPoint>();

        public const string Folder = "whatif";
        public const string Ext = ".whatif.json";

        public static string Dir(Study s) => Path.Combine(s.Folder, Folder);
        public string FilePath(Study s) => Path.Combine(Dir(s), Slug + Ext);
        public string SweepFile(Study s) => Path.Combine(Dir(s), Slug + ".sweep.yaml");
        /// <summary>The sweep (its folder in cases\, its cases &lt;sweep&gt;_dp1 ...): this one's
        /// name cut to 12 characters and 6 hex digits of a hash of the study's case name and
        /// this one's, so two studies' What Ifs never share a folder on the run host. Short,
        /// since the sweep's name is in every case's path twice and a study's folder can be
        /// deep (a OneDrive project folder: 124 characters before cases\); Windows refuses
        /// paths past 260 characters (10 Dec 2026: the 0.20 name, the study's case name and
        /// this one's, made 256-character folders). A sweep built under the 0.20 name keeps it.</summary>
        public string SweepName(Study s)
        {
            string old = LongSweepName(s);
            if (File.Exists(Path.Combine(s.CasesDir, old, "study.json"))) return old;
            string head = Regex.Replace(Slug.ToLowerInvariant(), "[^a-z0-9_]+", "_").Trim('_');
            if (head.Length > 12) head = head.Substring(0, 12).TrimEnd('_');
            if (head.Length == 0 || !char.IsLetter(head[0])) head = "w" + head;
            return head + "_" + Hash6(s.Name + "/" + Slug);
        }

        /// <summary>The 0.20 sweep name: the study's case name and this one's.</summary>
        public string LongSweepName(Study s)
        {
            string n = Regex.Replace((s.Name + "_" + Slug).ToLowerInvariant(), "[^a-z0-9_]+", "_").Trim('_');
            return n.Length > 0 && char.IsLetter(n[0]) ? n : "w_" + n;
        }

        static string Hash6(string text)
        {
            using (var sha = System.Security.Cryptography.SHA1.Create())
            {
                byte[] h = sha.ComputeHash(Encoding.UTF8.GetBytes(text));
                return string.Concat(h.Take(3).Select(b => b.ToString("x2")));
            }
        }
        public string SweepDir(Study s) => Path.Combine(s.CasesDir, SweepName(s));
        /// <summary>A design point's variant in the sweep: dp1, dp2 ...; its case &lt;sweep&gt;_dp1.</summary>
        public static string Variant(int k) => "dp" + (k + 1);
        public int PointOfVariant(string v)
        {
            if (v == null || !v.StartsWith("dp", StringComparison.Ordinal) || !int.TryParse(v.Substring(2), out int n)) return -1;
            return n >= 1 && n <= Points.Count ? n - 1 : -1;
        }
        public string CaseName(Study s, int k) => SweepName(s) + "_" + Variant(k);
        public string CaseDir(Study s, int k) => Path.Combine(SweepDir(s), CaseName(s, k));
        /// <summary>A design point's geometry (dimension parameters): export\, geometry\ and its config.</summary>
        public string PointDir(Study s, int k) => Path.Combine(Dir(s), Slug, Variant(k));
        public string PointConfig(Study s, int k) => Path.Combine(PointDir(s, k), s.Name + ".yaml");

        public string PointTitle(int k) => "Design point " + (k + 1);

        public bool HasDimensions => Parameters.Any(p => p.IsDimension);

        /// <summary>"tray: emissivity 0.85, ambient temperature 40 °C", for the tree and the Compare window.</summary>
        public string PointText(int k, Choices c = null)
        {
            if (k < 0 || k >= Points.Count) return "";
            var bits = new List<string>();
            for (int i = 0; i < Parameters.Count && i < Points[k].Values.Count; i++)
            {
                string unit = c != null ? Parameters[i].UnitFor(c) : Parameters[i].Kind == WhatIfParameter.Contact ? "" : Parameters[i].UnitFor(null);
                bits.Add(Parameters[i].Text + " " + Json.Number(Points[k].Values[i]) + (unit.Length > 0 ? " " + unit : ""));
            }
            return string.Join(", ", bits);
        }

        // --- the study's What Ifs -----------------------------------------------------

        public static List<WhatIf> All(Study s)
        {
            var list = new List<WhatIf>();
            string dir = Dir(s);
            if (!Directory.Exists(dir)) return list;
            foreach (string f in Directory.GetFiles(dir, "*" + Ext).OrderBy(x => x, StringComparer.OrdinalIgnoreCase))
            {
                try { list.Add(Load(f)); }
                catch (Exception ex) when (ex is IOException || ex is InvalidDataException || ex is ArgumentException || ex is InvalidOperationException)
                {
                    // a damaged file: left out (the tree says nothing of it)
                }
            }
            return list;
        }

        public static WhatIf Find(Study s, string slug) => All(s).FirstOrDefault(w => w.Slug == slug);

        /// <summary>A new What If of the study, named <paramref name="name"/> (its file's name
        /// from it, numbered if taken), with the study's goals as its output parameters.</summary>
        public static WhatIf New(Study s, string name, Choices c)
        {
            if (string.IsNullOrWhiteSpace(name)) throw new ArgumentException("give the What If analysis a name");
            string slug = Regex.Replace(name.Trim().ToLowerInvariant(), "[^a-z0-9_]+", "_").Trim('_');
            if (slug.Length > 24) slug = slug.Substring(0, 24).TrimEnd('_');  // in whatif\<slug>\dp<k>\ paths
            if (slug.Length == 0) slug = "whatif";
            string pick = slug;
            for (int i = 2; File.Exists(Path.Combine(Dir(s), pick + Ext)); i++) pick = slug + "_" + i;
            return new WhatIf { Name = name.Trim(), Slug = pick, Outputs = c?.AllGoals.ToList() ?? new List<string>() };
        }

        public static WhatIf Load(string path)
        {
            var d = Choices.Obj(new JavaScriptSerializer().DeserializeObject(File.ReadAllText(path, Encoding.UTF8)));
            if (!d.ContainsKey("foamtools_whatif")) throw new InvalidDataException(path + ": not a foamtools What If file");
            string file = Path.GetFileName(path);
            var w = new WhatIf
            {
                Name = Choices.Str(d, "name") ?? file,
                Slug = file.EndsWith(Ext, StringComparison.OrdinalIgnoreCase) ? file.Substring(0, file.Length - Ext.Length) : Path.GetFileNameWithoutExtension(path),
            };
            foreach (object x in Choices.Arr(d.TryGetValue("parameters", out object ps) ? ps : null))
                w.Parameters.Add(WhatIfParameter.From(Choices.Obj(x)));
            w.Outputs = Choices.Arr(d.TryGetValue("outputs", out object os) ? os : null).OfType<string>().ToList();
            foreach (object x in Choices.Arr(d.TryGetValue("points", out object pts) ? pts : null))
            {
                var p = Choices.Obj(x);
                var vals = Choices.Arr(p.TryGetValue("values", out object vs) ? vs : null).Select(Choices.Num).ToList();
                if (vals.Count != w.Parameters.Count || vals.Any(v => v == null)) continue;  // made for other parameters
                w.Points.Add(new DesignPoint { Values = vals.Select(v => v.Value).ToList(), Edited = p.TryGetValue("edited", out object e) && e is bool b && b });
            }
            return w;
        }

        public string ToJson()
        {
            var d = new List<KeyValuePair<string, object>>
            {
                Choices.P("foamtools_whatif", 1),
                Choices.P("name", Name),
                Choices.P("parameters", Parameters.Select(p => p.ToJson()).ToList()),
                Choices.P("outputs", Outputs),
                Choices.P("points", Points.Select(p => (object)new List<KeyValuePair<string, object>>
                {
                    Choices.P("values", p.Values.Cast<object>().ToList()),
                    Choices.P("edited", p.Edited ? (object)true : null),
                }).ToList()),
            };
            var sb = new StringBuilder();
            Json.Write(sb, d, 0);
            return sb.Append('\n').ToString();
        }

        public void Save(Study s)
        {
            Directory.CreateDirectory(Dir(s));
            string path = FilePath(s), tmp = path + ".tmp";
            File.WriteAllText(tmp, ToJson(), new UTF8Encoding(false));
            if (File.Exists(path))
            {
                File.SetAttributes(path, File.GetAttributes(path) & ~FileAttributes.ReadOnly);
                File.Replace(tmp, path, null);
            }
            else File.Move(tmp, path);
        }

        /// <summary>Its files to the Recycle Bin (the definition, the sweep file, the design
        /// points' geometry); a built sweep in cases\ stays (it may hold pulled results).</summary>
        public void Delete(Study s)
        {
            foreach (string f in new[] { FilePath(s), SweepFile(s) })
                if (File.Exists(f))
                    Microsoft.VisualBasic.FileIO.FileSystem.DeleteFile(f, Microsoft.VisualBasic.FileIO.UIOption.OnlyErrorDialogs,
                        Microsoft.VisualBasic.FileIO.RecycleOption.SendToRecycleBin);
            string geo = Path.Combine(Dir(s), Slug);
            if (Directory.Exists(geo))
                Microsoft.VisualBasic.FileIO.FileSystem.DeleteDirectory(geo, Microsoft.VisualBasic.FileIO.UIOption.OnlyErrorDialogs,
                    Microsoft.VisualBasic.FileIO.RecycleOption.SendToRecycleBin);
        }

        // --- input variables and design points --------------------------------------

        /// <summary>Every setting the study's choices hold that can vary (Flow Simulation's
        /// Add Parameter list), but those already added: ambient, the background cell, each
        /// heat source's power, each body's emissivity (with radiation), each of the study's
        /// own materials' k (kx, ky, kz of an orthotropic one), each contact resistance and
        /// each body's mesh level.</summary>
        public List<WhatIfParameter> Offered(Choices c, Facts f)
        {
            var list = new List<WhatIfParameter>
            {
                new WhatIfParameter { Kind = WhatIfParameter.Ambient },
                new WhatIfParameter { Kind = WhatIfParameter.Background },
            };
            var bodies = Modelled(c, f);
            foreach (string b in bodies.Where(b => c.Bodies.TryGetValue(b, out BodyChoice bc) && bc.PowerW > 0))
                list.Add(new WhatIfParameter { Kind = WhatIfParameter.Power, Target = b });
            if (c.Radiation)
                foreach (string b in bodies) list.Add(new WhatIfParameter { Kind = WhatIfParameter.Emissivity, Target = b });
            foreach (var m in c.Materials)
            {
                if (m.Value.Orthotropic)
                    for (int i = 0; i < 3; i++) list.Add(new WhatIfParameter { Kind = WhatIfParameter.K, Target = m.Key, Component = i });
                else list.Add(new WhatIfParameter { Kind = WhatIfParameter.K, Target = m.Key });
            }
            foreach (var x in c.Contacts.Where(x => bodies.Contains(x.A) && bodies.Contains(x.B)))
                list.Add(new WhatIfParameter { Kind = WhatIfParameter.Contact, Target = x.A + "|" + x.B });
            foreach (string b in bodies) list.Add(new WhatIfParameter { Kind = WhatIfParameter.Level, Target = b });
            foreach (var p in list)
            {
                double? now = p.CurrentIn(c, f);
                if (now is double v) p.Variation = new Variation { Values = { v } };
            }
            return list.Where(p => !Parameters.Any(p.Same)).ToList();
        }

        /// <summary>The bodies the config models: the import's (facts), else the export's
        /// less those left out.</summary>
        public static List<string> Modelled(Choices c, Facts f) =>
            f == null ? new List<string>() : f.HasFacts ? f.Bodies.Select(b => b.Name).ToList() : f.Exported.Select(b => b.Name).Except(c.Exclude).ToList();

        /// <summary>Adds an input variable; existing design points get its current value
        /// (or its first value), unless none was edited: then they're made again.</summary>
        public void Add(WhatIfParameter p, Choices c, Facts f)
        {
            if (Parameters.Any(p.Same)) return;
            Parameters.Add(p);
            if (!Points.Any(x => x.Edited)) { Refresh(); return; }
            double v = p.CurrentIn(c, f) ?? p.Variation.Expand().DefaultIfEmpty(0).First();
            foreach (var pt in Points) pt.Values.Add(v);
        }

        public void Remove(int i)
        {
            if (i < 0 || i >= Parameters.Count) return;
            Parameters.RemoveAt(i);
            foreach (var pt in Points) if (i < pt.Values.Count) pt.Values.RemoveAt(i);
            if (!Points.Any(x => x.Edited)) Refresh();
        }

        /// <summary>The design points from the variations (Flow Simulation's Refresh): every
        /// combination of the separate input variables, a group's (Combine) values taken
        /// together; the first variable changes slowest.</summary>
        public void Refresh()
        {
            Points.Clear();
            if (Parameters.Count == 0 || GroupProblem() != null) return;
            var units = new List<List<int>>();  // each: the parameters that vary together
            var seen = new Dictionary<int, List<int>>();
            for (int i = 0; i < Parameters.Count; i++)
            {
                int g = Parameters[i].Group;
                if (g > 0 && seen.TryGetValue(g, out var members)) { members.Add(i); continue; }
                var u = new List<int> { i };
                units.Add(u);
                if (g > 0) seen[g] = u;
            }
            var values = Parameters.Select(p => p.Variation.Expand()).ToList();
            if (values.Any(v => v.Count == 0)) return;
            var counts = units.Select(u => values[u[0]].Count).ToList();
            long total = counts.Aggregate(1L, (a, n) => a * n);
            if (total > 1000) return;  // more than anyone runs: say so (Problems)
            var index = new int[units.Count];
            for (long n = 0; n < total; n++)
            {
                var pt = new DesignPoint { Values = new List<double>(new double[Parameters.Count]) };
                for (int k = 0; k < units.Count; k++)
                    foreach (int i in units[k]) pt.Values[i] = values[i][index[k]];
                Points.Add(pt);
                for (int k = units.Count - 1; k >= 0; k--)
                {
                    if (++index[k] < counts[k]) break;
                    index[k] = 0;
                }
            }
        }

        /// <summary>Puts the selected input variables in one group (Combine): their values go
        /// together, so they must be Discrete Values of the same number.</summary>
        public string Combine(IList<int> which)
        {
            if (which.Count < 2) return "select two input variables or more";
            var ps = which.Select(i => Parameters[i]).ToList();
            if (ps.Any(p => p.Variation.Type != Variation.Discrete)) return "only Discrete Values can be combined";
            if (ps.Select(p => p.Variation.Values.Count).Distinct().Count() != 1) return "combined input variables need the same number of values";
            int g = Parameters.Select(p => p.Group).DefaultIfEmpty(0).Max() + 1;
            foreach (var p in ps) p.Group = g;
            if (!Points.Any(x => x.Edited)) Refresh();
            return null;
        }

        public void Separate(IList<int> which)
        {
            foreach (int i in which) Parameters[i].Group = 0;
            if (!Points.Any(x => x.Edited)) Refresh();
        }

        string GroupProblem()
        {
            foreach (var g in Parameters.Where(p => p.Group > 0).GroupBy(p => p.Group))
            {
                if (g.Count() < 2) continue;
                if (g.Any(p => p.Variation.Type != Variation.Discrete) || g.Select(p => p.Variation.Values.Count).Distinct().Count() != 1)
                    return $"Group of Parameters {g.Key}: combined input variables need Discrete Values, the same number each";
            }
            return null;
        }

        // --- what goes wrong, before anything is built ------------------------------

        /// <summary>What stops it being built (empty: nothing): no input variables or design
        /// points, a target the study no longer has, a value out of range, a contact the
        /// config has no interface for, too many design points.</summary>
        public List<string> Problems(Choices c, Facts f, string configText, Study s = null)
        {
            var list = new List<string>();
            if (s != null && PathProblem(s) is string tooLong) list.Add(tooLong);
            if (Parameters.Count == 0) list.Add("no input variables: Add Simulation Parameter (Input Variables tab)");
            if (GroupProblem() is string gp) list.Add(gp);
            if (Parameters.Count > 0 && Points.Count == 0) list.Add("no design points: Refresh (Scenario tab) makes them from the variations");
            if (Points.Count > 200) list.Add($"{Points.Count} design points: more than 200 is more than a queue should hold");
            var bodies = Modelled(c, f);
            var interfaces = Interfaces(configText);
            for (int i = 0; i < Parameters.Count; i++)
            {
                var p = Parameters[i];
                string why = null;
                switch (p.Kind)
                {
                    case WhatIfParameter.Ambient: case WhatIfParameter.Background: case WhatIfParameter.Dimension: break;
                    case WhatIfParameter.Power: case WhatIfParameter.Level:
                        if (!bodies.Contains(p.Target)) why = "the study doesn't model this body";
                        break;
                    case WhatIfParameter.Emissivity:
                        if (!bodies.Contains(p.Target)) why = "the study doesn't model this body";
                        else if (!c.Radiation) why = "radiation is off in the study (General settings)";
                        break;
                    case WhatIfParameter.K:
                        if (!c.Materials.TryGetValue(p.Target, out MaterialChoice m)) why = "not one of the study's own materials";
                        else if (p.Component >= 0 && !m.Orthotropic) why = "the material has one k, not three";
                        else if (p.Component < 0 && m.Orthotropic) why = "the material is orthotropic: vary kx, ky or kz";
                        break;
                    case WhatIfParameter.Contact:
                        var x = p.ContactChoice(c);
                        if (x == null) why = "the study has no contact resistance between these bodies";
                        else if (InterfaceIndex(interfaces, Region(c, x.A), Region(c, x.B)) < 0) why = "the config has no interface for this contact (render the config: Apply choices)";
                        else if (x.RKPerW != null && f?.ContactOf(x.A, x.B) == null) why = "the import found no contact area between these bodies";
                        break;
                    default: why = "unknown kind " + p.Kind; break;
                }
                if (why != null) { list.Add($"{p.Text}: {why}"); continue; }
                for (int k = 0; k < Points.Count; k++)
                {
                    if (i >= Points[k].Values.Count) continue;
                    string bad = ValueProblem(p, Points[k].Values[i]);
                    if (bad != null) list.Add($"{PointTitle(k)}, {p.Text}: {bad}");
                }
            }
            return list;
        }

        /// <summary>Windows' limit: a path of at most 259 characters (MAX_PATH 260 with its
        /// end), unless long paths are on (LongPathsEnabled, which the foamtools Python
        /// follows). The design points' case folders plus the longest path inside the study's
        /// own case (pulled: postProcessing\...), else <see cref="InsideAllowance"/>.</summary>
        public string PathProblem(Study s)
        {
            if (LongPathsOn()) return null;
            int inside = Math.Max(InsideAllowance, LongestInside(s.Case));
            int k = Math.Max(0, Points.Count - 1);
            int n = Path.GetFullPath(CaseDir(s, k)).Length + 1 + inside;
            if (n <= 259) return null;
            return $"the design points' case files would reach about {n} characters (cases\\{SweepName(s)}\\{CaseName(s, k)}\\...), past Windows' 260: "
                   + $"the study's folder is {Path.GetFullPath(s.Folder).Length} characters deep. A shorter folder for the document, or Windows long paths on (LongPathsEnabled), fixes it";
        }

        /// <summary>Characters inside a case allowed for when the study's own case isn't here:
        /// postProcessing\&lt;region&gt;\T_&lt;a&gt;_to_&lt;b&gt;\0\surfaceFieldValue.dat with body names of
        /// about 12 characters.</summary>
        public const int InsideAllowance = 64;

        static readonly Dictionary<string, int> insideCache = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);

        /// <summary>The longest path inside a case folder (0 if it isn't there), kept per folder
        /// and its time: the window asks on every change.</summary>
        static int LongestInside(string caseDir)
        {
            try
            {
                if (!Directory.Exists(caseDir)) return 0;
                string key = caseDir + "|" + Directory.GetLastWriteTimeUtc(caseDir).Ticks;
                if (insideCache.TryGetValue(key, out int known)) return known;
                int root = Path.GetFullPath(caseDir).TrimEnd('\\').Length + 1, most = 0;
                foreach (string f in Directory.EnumerateFiles(caseDir, "*", SearchOption.AllDirectories))
                    if (f.IndexOf("\\processor", StringComparison.OrdinalIgnoreCase) < 0) most = Math.Max(most, f.Length - root);
                insideCache[key] = most;
                return most;
            }
            catch (Exception) { return 0; }
        }

        static bool LongPathsOn()
        {
            try
            {
                using (var k = Microsoft.Win32.Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Control\FileSystem"))
                    return k?.GetValue("LongPathsEnabled") is int v && v == 1;
            }
            catch (Exception) { return false; }
        }

        static string ValueProblem(WhatIfParameter p, double v)
        {
            if (double.IsNaN(v) || double.IsInfinity(v)) return "not a number";
            switch (p.Kind)
            {
                case WhatIfParameter.Background: return v > 0 ? null : "must be above 0 mm";
                case WhatIfParameter.Power: return v >= 0 ? null : "must be 0 W or more";
                case WhatIfParameter.Emissivity: return v >= 0 && v <= 1 ? null : "must be 0 to 1";
                case WhatIfParameter.Level: return v >= 0 && v <= 7 && v == Math.Floor(v) ? null : "a whole number 0 to 7";
                case WhatIfParameter.K: return v > 0 ? null : "must be above 0";
                case WhatIfParameter.Contact: return v > 0 ? null : "must be above 0";
                case WhatIfParameter.Ambient: return v > -273.15 ? null : "below absolute zero";
                case WhatIfParameter.Dimension: return p.DimUnit != "deg" && v <= 0 ? "a length above 0" : null;
                default: return null;
            }
        }

        /// <summary>A body's region in the config: the choices' `region`, else its name.</summary>
        public static string Region(Choices c, string body) =>
            c.Bodies.TryGetValue(body, out BodyChoice b) && !string.IsNullOrEmpty(b.Region) ? b.Region : body;

        /// <summary>The config's interfaces, in order, as "a|b" (the regions between).</summary>
        public static List<string> Interfaces(string configText)
        {
            var list = new List<string>();
            bool inside = false;
            foreach (string line in (configText ?? "").Replace("\r", "").Split('\n'))
            {
                if (line.Length > 0 && !char.IsWhiteSpace(line[0]) && line[0] != '#')
                    inside = line.StartsWith("interfaces:", StringComparison.Ordinal) && !line.Substring(11).TrimStart().StartsWith("[]", StringComparison.Ordinal);
                if (!inside) continue;
                Match m = Regex.Match(line, @"^\s*-\s*between:\s*\[\s*([^,\]\s]+)\s*,\s*([^,\]\s]+)\s*\]");
                if (m.Success) list.Add(m.Groups[1].Value + "|" + m.Groups[2].Value);
            }
            return list;
        }

        static int InterfaceIndex(List<string> interfaces, string a, string b)
        {
            int i = interfaces.IndexOf(a + "|" + b);
            return i >= 0 ? i : interfaces.IndexOf(b + "|" + a);
        }

        /// <summary>The config's dotted key for an input variable and its value as YAML; null
        /// for a dimension (it changes the geometry, not a setting).</summary>
        public static KeyValuePair<string, string>? Setting(WhatIfParameter p, double v, Choices c, Facts f, List<string> interfaces)
        {
            string N(double x) => Json.Number(x);
            switch (p.Kind)
            {
                case WhatIfParameter.Ambient: return Pair("physics.ambient.T_degC", N(v));
                case WhatIfParameter.Background: return Pair("mesh.background_cell_size_m", N(v / 1000));
                case WhatIfParameter.Power:
                    return Pair($"regions.{Region(c, p.Target)}.heat_sources", v > 0 ? $"[{{ power_W: {N(v)} }}]" : "[]");
                case WhatIfParameter.Emissivity: return Pair($"regions.{Region(c, p.Target)}.emissivity", N(v));
                case WhatIfParameter.Level:
                    int l = (int)Math.Round(v);
                    return Pair($"regions.{Region(c, p.Target)}.mesh.level", $"[{l}, {l}]");
                case WhatIfParameter.K:
                    return Pair($"materials.{p.Target}.k_W_per_mK" + (p.Component >= 0 ? "." + p.Component : ""), N(v));
                case WhatIfParameter.Contact:
                    var x = p.ContactChoice(c);
                    int i = InterfaceIndex(interfaces, Region(c, x.A), Region(c, x.B));
                    double r2 = x.RKPerW != null ? v * f.ContactOf(x.A, x.B).AreaM2 : v;
                    return Pair($"interfaces.{i}.contact.R_m2K_per_W", N(r2));
                default: return null;
            }
        }

        static KeyValuePair<string, string>? Pair(string k, string v) => new KeyValuePair<string, string>(k, v);

        /// <summary>The foamtools sweep file: the study's rendered config as the base, a
        /// variant per design point with each input variable's dotted key (from its own
        /// rendered geometry's config when it has dimension parameters). Throws with the
        /// problems if there are any.</summary>
        public string SweepYaml(Study s, Choices c, Facts f, string configText)
        {
            var problems = Problems(c, f, configText, s);
            if (problems.Count > 0) throw new InvalidOperationException(string.Join("\n", problems));
            var interfaces = Interfaces(configText);
            var sb = new StringBuilder();
            sb.Append($"# What If \"{Ascii(Name)}\" of the study \"{Ascii(s.Title())}\": written by the foamtools add-in\n");
            sb.Append($"# from {Slug}{Ext} each time it is built. Change the What If, not this file.\n");
            sb.Append("foamtools: 1\n");
            sb.Append("sweep: ").Append(SweepName(s)).Append('\n');
            sb.Append("base: ../").Append(Path.GetFileName(s.Config)).Append('\n');
            sb.Append("description: ").Append(Quote("What If " + Name)).Append('\n');
            sb.Append("variants:\n");
            for (int k = 0; k < Points.Count; k++)
            {
                sb.Append("  ").Append(Variant(k)).Append(":   # ").Append(PointTitle(k)).Append(": ").Append(Ascii(PointText(k, c))).Append('\n');
                bool any = false;
                if (HasDimensions)
                {
                    sb.Append("    base: ").Append(Slug).Append('/').Append(Variant(k)).Append('/').Append(Path.GetFileName(s.Config)).Append('\n');
                    any = true;
                }
                for (int i = 0; i < Parameters.Count; i++)
                {
                    var kv = Setting(Parameters[i], Points[k].Values[i], c, f, interfaces);
                    if (kv == null) continue;
                    sb.Append("    ").Append(kv.Value.Key).Append(": ").Append(kv.Value.Value).Append('\n');
                    any = true;
                }
                if (!any) sb.Length -= 1;  // only dimensions and none: {} on the same line
                if (!any) sb.Append(" {}\n");
            }
            return sb.ToString();
        }

        static string Quote(string s) => "\"" + Ascii(s).Replace("\\", "\\\\").Replace("\"", "\\\"") + "\"";

        /// <summary>Comments and the description in plain ASCII (ε as e, – as -, ° as deg).</summary>
        static string Ascii(string s)
        {
            var sb = new StringBuilder();
            foreach (char ch in s ?? "")
            {
                if (ch == 'ε') sb.Append("e");
                else if (ch == '–' || ch == '−') sb.Append('-');
                else if (ch == '°') sb.Append("deg ");
                else if (ch == '²') sb.Append('2');
                else if (ch == '·') sb.Append('.');
                else if (ch < 128 && ch >= 32) sb.Append(ch);
                else sb.Append('?');
            }
            return sb.ToString().Replace("deg C", "degC");
        }

        public void WriteSweep(Study s, Choices c, Facts f)
        {
            string text = SweepYaml(s, c, f, File.Exists(s.Config) ? File.ReadAllText(s.Config, Encoding.UTF8) : "");
            Directory.CreateDirectory(Dir(s));
            File.WriteAllText(SweepFile(s), text, new UTF8Encoding(false));
        }

        // --- the commands (run in the study folder) ---------------------------------

        string Rel(Study s, string path) => path.StartsWith(s.Folder + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)
            ? path.Substring(s.Folder.Length + 1) : path;

        /// <summary>A design point's geometry: export the model as it is now (its dimensions
        /// set), into whatif\&lt;name&gt;\dp&lt;k&gt;\export.</summary>
        public string[] ExportPoint(Study s, int k)
        {
            string dir = Rel(s, Path.Combine(PointDir(s, k), "export"));
            return s.Configuration.Length > 0
                ? new[] { "geometry", "solidworks", dir, "--configuration", s.Configuration }
                : new[] { "geometry", "solidworks", dir };
        }

        /// <summary>That export rendered with the study's choices into the design point's config.</summary>
        public string[] ImportPoint(Study s, int k) => new[]
        {
            "geometry", "import", Rel(s, Path.Combine(PointDir(s, k), "export")),
            "--out", Rel(s, Path.Combine(PointDir(s, k), "geometry")),
            "--config", Rel(s, PointConfig(s, k)), "--choices", Path.GetFileName(s.ChoicesPath),
        };

        public string[] BuildSweep(Study s) => new[] { "study", "sweep", Rel(s, SweepFile(s)), "--out", "cases", "--overwrite" };

        public string SweepArg(Study s) => Path.Combine("cases", SweepName(s));

        public string[] Push(Study s) => OnHost(s, "push", SweepArg(s));
        public string[] Run(Study s) => OnHost(s, "run", SweepArg(s), "--clean");
        public string[] Status(Study s) => OnHost(s, "status", SweepArg(s));
        public string[] Pull(Study s) => OnHost(s, "pull", SweepArg(s));
        /// <summary>A design point's case read into results.json in its folder (the Compare window's).</summary>
        public string[] Results(Study s, int k) => new[] { "results", Path.Combine(SweepArg(s), CaseName(s, k)), "--json", Path.Combine(SweepArg(s), CaseName(s, k), "results.json") };

        static string[] OnHost(Study s, params string[] args) =>
            string.IsNullOrEmpty(s.Host) ? args : args.Concat(new[] { "--host", s.Host }).ToArray();

        /// <summary>The design points' state, for the Scenario tab and the tree.</summary>
        public string PointState(Study s, int k)
        {
            string dir = CaseDir(s, k);
            if (File.Exists(Path.Combine(dir, "results.json"))) return "results";
            if (Directory.Exists(Path.Combine(dir, "postProcessing"))) return "pulled";
            if (File.Exists(Path.Combine(dir, "Allrun"))) return "built";
            return "not built";
        }
    }
}
