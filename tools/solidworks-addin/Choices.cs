using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Web.Script.Serialization;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// The study's choices file (&lt;name&gt;.choices.json), as foamtools reads it
    /// (src/foamtools/geometry/choices.py): what the user chose, keyed by the exported
    /// body names. `foamtools geometry import --choices` renders the config from it and the
    /// facts the bodies show. Keys this class doesn't know are kept as they were.
    /// No SOLIDWORKS here (check\ tests it).
    /// </summary>
    public sealed class Choices
    {
        public string Title;        // the study's name in the tree (several per configuration)
        public string Description;
        public List<string> Exclude = new List<string>();
        public string Gravity = "-y";
        public double AmbientDegC = 25;
        public bool Radiation;
        public double? DefaultEmissivity;
        public string InternalAir = "fluid";  // fluid, solid, void
        public string MountingFace;           // null: none
        public double? MountingEmissivity;
        public double[] DomainMin, DomainMax;  // null: one model length around, two above
        // "boundaries": a domain face's own condition (a face not listed is open)
        public Dictionary<string, BoundaryChoice> Boundaries = new Dictionary<string, BoundaryChoice>(StringComparer.Ordinal);
        public SortedDictionary<string, MaterialChoice> Materials = new SortedDictionary<string, MaterialChoice>(StringComparer.Ordinal);
        public SortedDictionary<string, double> Surfaces = new SortedDictionary<string, double>(StringComparer.Ordinal);  // named emissivities
        public SortedDictionary<string, BodyChoice> Bodies = new SortedDictionary<string, BodyChoice>(StringComparer.Ordinal);
        public List<FaceChoice> FaceChoices = new List<FaceChoice>();  // "faces": their own emissivity
        public List<SourceChoice> Sources = new List<SourceChoice>();  // "sources": surface heat sources
        public List<ComponentChoice> Components = new List<ComponentChoice>();  // "components": two-resistor (0.21.0)
        public List<OuterWallChoice> OuterWalls = new List<OuterWallChoice>();  // "outer_walls": h on faces (0.22.0)
        public List<HeatPipeChoice> HeatPipes = new List<HeatPipeChoice>();  // "heat_pipes": k 50000 + R at the heat-in contacts
        public List<SurfaceGoalChoice> SurfaceGoals = new List<SurfaceGoalChoice>();  // "surface_goals": goals on faces
        public List<ContactChoice> Contacts = new List<ContactChoice>();
        public double? BackgroundCellSizeM;
        public int MaxCells = 5000000;
        public int Iterations = 4000;
        public int? Processes;
        public List<string> Goals = new List<string>();
        public List<EquationGoal> EquationGoals = new List<EquationGoal>();

        /// <summary>The goals shown first: the equation goals, then the outputs chosen.</summary>
        public List<string> AllGoals => EquationGoals.Select(g => g.Name).Concat(Goals)
            .Concat(SurfaceGoals.SelectMany(g => g.Outputs)).Distinct().ToList();
        readonly Dictionary<string, object> extra = new Dictionary<string, object>(StringComparer.Ordinal);

        public static readonly string[] Faces = { "x-", "x+", "y-", "y+", "z-", "z+" };

        /// <summary>The ways down the General page offers, written as foamtools reads them
        /// (-y, not the domain face y-: up to 0.9.0 the page listed Faces, found no "-y" there
        /// and saved its first item, "x-", which the import refuses).</summary>
        public static readonly string[] Gravities = { "-x", "+x", "-y", "+y", "-z", "+z" };

        /// <summary>Where a gravity value is in Gravities (a bare axis is +, as in foamtools);
        /// -1 for anything else.</summary>
        public static int GravityIndex(string g)
        {
            g = (g ?? "").Trim().ToLowerInvariant();
            return Array.IndexOf(Gravities, g.Length == 1 ? "+" + g : g);
        }

        /// <summary>What a domain face is: "mounting", "open" or "wall".</summary>
        public string ConditionOf(string face) =>
            MountingFace == face ? "mounting" : Boundaries.TryGetValue(face, out BoundaryChoice b) ? b.Type : "open";

        /// <summary>The boundary foamtools makes of a chosen wall: x- -> wall_x_minus.</summary>
        public static string WallName(string face) => $"wall_{face[0]}_{(face[1] == '-' ? "minus" : "plus")}";

        /// <summary>A face's name as Flow Simulation's view words it: x- -> "x min".</summary>
        public static string FaceText(string face) => $"{face[0]} {(face[1] == '-' ? "min" : "max")}";
        public static readonly string[] Airs = { "fluid", "solid", "void" };

        public BodyChoice Body(string name)
        {
            if (!Bodies.TryGetValue(name, out BodyChoice b)) Bodies[name] = b = new BodyChoice();
            return b;
        }

        /// <summary>Drops body entries that hold nothing (after a value was cleared).</summary>
        public void Tidy()
        {
            foreach (string k in Bodies.Where(kv => kv.Value.IsEmpty).Select(kv => kv.Key).ToList()) Bodies.Remove(k);
            Exclude = Exclude.Distinct().OrderBy(x => x, StringComparer.Ordinal).ToList();
            var used = new HashSet<string>(Bodies.Values.Where(b => b.Surface != null).Select(b => b.Surface)
                                           .Concat(FaceChoices.Where(f => f.Surface != null).Select(f => f.Surface)));
            foreach (string k in Surfaces.Keys.Where(k => !used.Contains(k)).ToList()) Surfaces.Remove(k);
        }

        /// <summary>A body's own emissivity: its named surface's, else its number (null:
        /// the default).</summary>
        public double? EmissivityOf(string body) =>
            !Bodies.TryGetValue(body, out BodyChoice b) ? null
            : b.Surface != null && Surfaces.TryGetValue(b.Surface, out double e) ? e : b.Emissivity;

        /// <summary>Gives the bodies a named surface (or a number: <paramref name="name"/> null).</summary>
        public void SetSurface(string body, string name, double? emissivity)
        {
            var b = Body(body);
            if (name != null && emissivity is double e) { Surfaces[name] = e; b.Surface = name; b.Emissivity = null; }
            else { b.Surface = null; b.Emissivity = emissivity; }
        }

        /// <summary>Gives a face a named surface (or a number), replacing what it had; both
        /// null: the face goes back to its body's emissivity.</summary>
        public void SetFaceSurface(FaceChoice face, string name, double? emissivity)
        {
            FaceChoices.RemoveAll(f => f.Same(face));
            if (name == null && emissivity == null) return;
            var f2 = face.Copy();
            if (name != null && emissivity is double e) { Surfaces[name] = e; f2.Surface = name; f2.Emissivity = null; }
            else { f2.Surface = null; f2.Emissivity = emissivity; }
            FaceChoices.Add(f2);
        }

        /// <summary>A face's own emissivity: its named surface's, else its number.</summary>
        public double? EmissivityOf(FaceChoice f) =>
            f.Surface != null && Surfaces.TryGetValue(f.Surface, out double e) ? e : f.Emissivity;

        public ContactChoice ContactOf(string a, string b) =>
            Contacts.FirstOrDefault(c => (c.A == a && c.B == b) || (c.A == b && c.B == a));

        // --- reading -------------------------------------------------------------------

        public static Choices Load(string path)
        {
            var c = new Choices();
            if (!File.Exists(path)) return c;
            string text = File.ReadAllText(path, Encoding.UTF8);
            var doc = new JavaScriptSerializer().DeserializeObject(text) as Dictionary<string, object>;
            if (doc == null) throw new InvalidDataException(path + ": not a JSON object");
            foreach (var kv in doc)
            {
                object v = kv.Value;
                switch (kv.Key)
                {
                    case "foamtools_choices": break;
                    case "title": c.Title = v as string; break;
                    case "description": c.Description = v as string; break;
                    case "exclude": c.Exclude = Strings(v); break;
                    case "gravity": c.Gravity = (v as string) ?? "-y"; break;
                    case "ambient_degC": c.AmbientDegC = Num(v) ?? 25; break;
                    case "radiation": c.Radiation = v is bool r && r; break;
                    case "default_emissivity": c.DefaultEmissivity = Num(v); break;
                    case "internal_air": c.InternalAir = (v as string) ?? "fluid"; break;
                    case "mounting":
                        if (v is Dictionary<string, object> m)
                        {
                            c.MountingFace = m.TryGetValue("face", out object f) ? f as string : null;
                            c.MountingEmissivity = m.TryGetValue("emissivity", out object e) ? Num(e) : null;
                        }
                        break;
                    case "boundaries":
                        foreach (var kv2 in Obj(v))
                            if (Array.IndexOf(Faces, kv2.Key) >= 0 && BoundaryChoice.From(Obj(kv2.Value)) is BoundaryChoice bc)
                                c.Boundaries[kv2.Key] = bc;
                        break;
                    case "domain":
                        {
                            var d = Obj(v);
                            DomainFrom(c, d.TryGetValue("min_m", out object lo) ? lo : null, d.TryGetValue("max_m", out object hi) ? hi : null);
                        }
                        break;
                    case "materials":
                        foreach (var mc in Obj(v)) c.Materials[mc.Key] = MaterialChoice.From(Obj(mc.Value));
                        break;
                    case "surfaces":
                        foreach (var sc in Obj(v)) if (Num(sc.Value) is double e) c.Surfaces[sc.Key] = e;
                        break;
                    case "equation_goals":
                        foreach (object x in Arr(v)) c.EquationGoals.Add(EquationGoal.From(Obj(x)));
                        break;
                    case "bodies":
                        foreach (var b in Obj(v)) c.Bodies[b.Key] = BodyChoice.From(Obj(b.Value));
                        break;
                    case "contacts":
                        foreach (object x in Arr(v)) c.Contacts.Add(ContactChoice.From(Obj(x)));
                        break;
                    case "faces":
                        foreach (object x in Arr(v)) if (FaceChoice.From(Obj(x)) is FaceChoice f) c.FaceChoices.Add(f);
                        break;
                    case "sources":
                        foreach (var sc in Obj(v)) if (SourceChoice.From(sc.Key, Obj(sc.Value)) is SourceChoice src) c.Sources.Add(src);
                        break;
                    case "components":
                        foreach (var cc in Obj(v)) if (ComponentChoice.From(cc.Key, Obj(cc.Value)) is ComponentChoice comp) c.Components.Add(comp);
                        break;
                    case "heat_pipes":
                        foreach (var hp in Obj(v)) if (HeatPipeChoice.From(hp.Key, Obj(hp.Value)) is HeatPipeChoice pipe) c.HeatPipes.Add(pipe);
                        break;
                    case "outer_walls":
                        foreach (var ow in Obj(v)) if (OuterWallChoice.From(ow.Key, Obj(ow.Value)) is OuterWallChoice wall) c.OuterWalls.Add(wall);
                        break;
                    case "surface_goals":
                        foreach (var gc in Obj(v)) if (SurfaceGoalChoice.From(gc.Key, Obj(gc.Value)) is SurfaceGoalChoice fg) c.SurfaceGoals.Add(fg);
                        break;
                    case "background_cell_size_m": c.BackgroundCellSizeM = Num(v); break;
                    case "max_cells": c.MaxCells = (int)(Num(v) ?? 5000000); break;
                    case "iterations": c.Iterations = (int)(Num(v) ?? 4000); break;
                    case "processes": c.Processes = Num(v) is double p ? (int?)p : null; break;
                    case "goals": c.Goals = Strings(v); break;
                    default: c.extra[kv.Key] = v; break;  // e.g. domain: kept as it was
                }
            }
            return c;
        }

        // --- writing: indented JSON, LF, keys in a fixed order, nulls left out ---------

        public string ToJson()
        {
            var d = new List<KeyValuePair<string, object>>
            {
                P("foamtools_choices", 1),
                P("title", Title),
                P("description", Description),
                P("exclude", Exclude),
                P("gravity", Gravity),
                P("ambient_degC", AmbientDegC),
                P("radiation", Radiation),
                P("default_emissivity", DefaultEmissivity),
                P("internal_air", InternalAir),
                P("mounting", MountingFace == null ? null : new List<KeyValuePair<string, object>>
                    { P("face", MountingFace), P("emissivity", MountingEmissivity) }),
                P("boundaries", Boundaries.Count == 0 ? null : Faces.Where(Boundaries.ContainsKey)
                    .Select(f => P(f, (object)Boundaries[f].ToJson())).ToList()),
                P("domain", DomainMin == null || DomainMax == null ? null : new List<KeyValuePair<string, object>>
                    { P("min_m", DomainMin.Cast<object>().ToList()), P("max_m", DomainMax.Cast<object>().ToList()) }),
                P("materials", Materials.Select(kv => P(kv.Key, kv.Value.ToJson())).ToList()),
                P("surfaces", Surfaces.Count == 0 ? null : Surfaces.Select(kv => P(kv.Key, (object)kv.Value)).ToList()),
                P("bodies", Bodies.Where(kv => !kv.Value.IsEmpty).Select(kv => P(kv.Key, kv.Value.ToJson())).ToList()),
                P("faces", FaceChoices.Count == 0 ? null : FaceChoices.Select(x => (object)x.ToJson()).ToList()),
                P("sources", Sources.Count == 0 ? null : Sources.Select(x => P(x.Name, x.ToJson())).ToList()),
                P("surface_goals", SurfaceGoals.Count == 0 ? null : SurfaceGoals.Select(x => P(x.Name, x.ToJson())).ToList()),
                P("components", Components.Count == 0 ? null : Components.Select(x => P(x.Name, x.ToJson())).ToList()),
                P("outer_walls", OuterWalls.Count == 0 ? null : OuterWalls.Select(x => P(x.Name, x.ToJson())).ToList()),
                P("heat_pipes", HeatPipes.Count == 0 ? null : HeatPipes.Select(x => P(x.Name, x.ToJson())).ToList()),
                P("contacts", Contacts.Select(x => (object)x.ToJson()).ToList()),
                P("background_cell_size_m", BackgroundCellSizeM),
                P("max_cells", MaxCells),
                P("iterations", Iterations),
                P("processes", Processes),
                P("goals", Goals),
                P("equation_goals", EquationGoals.Count == 0 ? null : EquationGoals.Select(x => (object)x.ToJson()).ToList()),
            };
            foreach (var kv in extra.OrderBy(kv => kv.Key, StringComparer.Ordinal)) d.Add(P(kv.Key, kv.Value));
            var sb = new StringBuilder();
            Json.Write(sb, d, 0);
            return sb.Append('\n').ToString();
        }

        /// <summary>Writes the file whole (a temporary file, then a replace): foamtools never
        /// reads half of it.</summary>
        public void Save(string path)
        {
            Tidy();
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            string tmp = path + ".tmp";
            File.WriteAllText(tmp, ToJson(), new UTF8Encoding(false));
            if (File.Exists(path))
            {
                File.SetAttributes(path, File.GetAttributes(path) & ~FileAttributes.ReadOnly);
                File.Replace(tmp, path, null);
            }
            else File.Move(tmp, path);
        }

        static void DomainFrom(Choices c, object lo, object hi)
        {
            var a = Arr(lo).Select(Num).ToList();
            var b = Arr(hi).Select(Num).ToList();
            if (a.Count != 3 || b.Count != 3 || a.Any(x => x == null) || b.Any(x => x == null))
                throw new InvalidDataException("domain: min_m and max_m, three numbers each");
            c.DomainMin = a.Select(x => x.Value).ToArray();
            c.DomainMax = b.Select(x => x.Value).ToArray();
        }

        internal static KeyValuePair<string, object> P(string k, object v) => new KeyValuePair<string, object>(k, v);

        internal static string F(double x) => x.ToString("0.###", System.Globalization.CultureInfo.InvariantCulture);

        internal static double? Num(object v)
        {
            if (v == null || v is string || v is bool) return null;
            // JavaScriptSerializer reads 0.1-like numbers as decimal, and decimal -> double can
            // miss by a bit: through the text, a coordinate written with "R" reads back the same
            if (v is decimal m) return double.Parse(m.ToString(CultureInfo.InvariantCulture), CultureInfo.InvariantCulture);
            try { return Convert.ToDouble(v, CultureInfo.InvariantCulture); }
            catch (Exception ex) when (ex is FormatException || ex is InvalidCastException) { return null; }
        }

        internal static Dictionary<string, object> Obj(object v) =>
            v as Dictionary<string, object> ?? new Dictionary<string, object>();

        internal static IEnumerable<object> Arr(object v) =>
            v is object[] a ? a : v is ArrayList l ? l.Cast<object>() : Enumerable.Empty<object>();

        static List<string> Strings(object v) => Arr(v).OfType<string>().ToList();

        internal static string Str(Dictionary<string, object> d, string k) =>
            d.TryGetValue(k, out object v) ? v as string : null;

        internal static double? Num(Dictionary<string, object> d, string k) =>
            d.TryGetValue(k, out object v) ? Num(v) : null;
    }

    public sealed class MaterialChoice
    {
        public double[] K = { 1 };  // one value, or kx, ky, kz
        public double Rho = 1000, Cp = 1000;
        public string Note = "";

        public bool Orthotropic => K.Length == 3;

        public string KText => string.Join(", ", K.Select(Json.Number));

        /// <summary>"55" or "55, 55, 2" (commas or spaces between).</summary>
        public static double[] ParseK(string text)
        {
            var parts = (text ?? "").Split(new[] { ',', ' ', ';', '/' }, StringSplitOptions.RemoveEmptyEntries);
            if (parts.Length != 1 && parts.Length != 3) return null;
            var k = new double[parts.Length];
            for (int i = 0; i < parts.Length; i++)
            {
                if (!double.TryParse(parts[i], NumberStyles.Float, CultureInfo.InvariantCulture, out k[i]) || !(k[i] > 0))
                    return null;
            }
            return k;
        }

        internal static MaterialChoice From(Dictionary<string, object> d)
        {
            var m = new MaterialChoice();
            if (d.TryGetValue("k_W_per_mK", out object k))
                m.K = Choices.Num(k) is double one ? new[] { one } : Choices.Arr(k).Select(x => Choices.Num(x) ?? 0).ToArray();
            m.Rho = Choices.Num(d, "rho_kg_per_m3") ?? 1000;
            m.Cp = Choices.Num(d, "cp_J_per_kgK") ?? 1000;
            m.Note = Choices.Str(d, "note") ?? "";
            return m;
        }

        internal object ToJson() => new List<KeyValuePair<string, object>>
        {
            Choices.P("k_W_per_mK", K.Length == 1 ? (object)K[0] : K.ToList()),
            Choices.P("rho_kg_per_m3", Rho),
            Choices.P("cp_J_per_kgK", Cp),
            Choices.P("note", Note.Length > 0 ? Note : null),
        };
    }

    public sealed class BodyChoice
    {
        public string Region, Material, Surface, Note = "";
        public double? PowerW, Emissivity;
        public int? Level;

        public bool IsEmpty => Region == null && Material == null && PowerW == null && Emissivity == null
                               && Surface == null && Level == null && Note.Length == 0;

        internal static BodyChoice From(Dictionary<string, object> d) => new BodyChoice
        {
            Region = Choices.Str(d, "region"),
            Material = Choices.Str(d, "material"),
            Note = Choices.Str(d, "note") ?? "",
            PowerW = Choices.Num(d, "power_W"),
            Emissivity = Choices.Num(d, "emissivity"),
            Surface = Choices.Str(d, "surface"),
            Level = Choices.Num(d, "level") is double l ? (int?)l : null,
        };

        internal object ToJson() => new List<KeyValuePair<string, object>>
        {
            Choices.P("region", Region),
            Choices.P("material", Material),
            Choices.P("power_W", PowerW),
            Choices.P("emissivity", Emissivity),
            Choices.P("surface", Surface),
            Choices.P("level", Level),
            Choices.P("note", Note.Length > 0 ? Note : null),
        };
    }

    /// <summary>A goal worked out from outputs (Flow Simulation's equation goal):
    /// <see cref="Equation"/> evaluates it from the results.</summary>
    public sealed class EquationGoal
    {
        public string Name = "", Expression = "", Unit = "";

        internal static EquationGoal From(Dictionary<string, object> d) => new EquationGoal
        {
            Name = Choices.Str(d, "name") ?? "",
            Expression = Choices.Str(d, "expression") ?? "",
            Unit = Choices.Str(d, "unit") ?? "",
        };

        internal object ToJson() => new List<KeyValuePair<string, object>>
        {
            Choices.P("name", Name),
            Choices.P("expression", Expression),
            Choices.P("unit", Unit.Length > 0 ? Unit : null),
        };
    }

    /// <summary>
    /// One CAD face with an emissivity of its own (Flow Simulation applies radiative
    /// surfaces to faces): its body's exported name, its area (IFace2.GetArea, m²) and a
    /// point inside it (metres), as read from the face picked in SOLIDWORKS; in an
    /// assembly also that point moved by its component's Transform2 (which space the face
    /// reports in isn't relied on). geometry import --choices finds it among the export's
    /// faces of that body (docs/choices-format.md).
    /// </summary>
    /// <summary>A domain face's condition (choices "boundaries"): open, or a still wall where
    /// the domain is, adiabatic or at a temperature.</summary>
    public sealed class BoundaryChoice
    {
        public string Type = "open";  // open, wall
        public double? TDegC;         // wall: null is adiabatic
        public double? Emissivity;    // wall, with radiation: null is the default
        public double? HWPerM2K;      // wall: a heat transfer coefficient to an external fluid at TDegC (0.22.0)
        public double? VelocityMPerS;   // inlet (0.15.0): normal to the face, into the domain
        public double? MassFlowKgPerS;  // inlet: through the whole face; one of the two
        public List<double[]> Curve;    // fan (0.16.0): (volume flow m³/s, total pressure rise Pa) points
        public double? PlateK;          // open or fan (0.17.0): a perforated plate's loss coefficient
        public string Note = "";

        internal static BoundaryChoice From(Dictionary<string, object> d)
        {
            string t = Choices.Str(d, "type");
            if (t != "open" && t != "wall" && t != "inlet" && t != "fan") return null;
            var b = new BoundaryChoice
            {
                Type = t, TDegC = Choices.Num(d, "T_degC"), Emissivity = Choices.Num(d, "emissivity"),
                HWPerM2K = Choices.Num(d, "h_W_per_m2K"), Note = Choices.Str(d, "note") ?? "",
                VelocityMPerS = Choices.Num(d, "velocity_m_per_s"), MassFlowKgPerS = Choices.Num(d, "mass_flow_kg_per_s"),
            };
            if (!(b.HWPerM2K > 0) || b.TDegC == null) b.HWPerM2K = null;  // the import needs both
            if (!(b.VelocityMPerS > 0)) b.VelocityMPerS = null;
            if (!(b.MassFlowKgPerS > 0) || b.VelocityMPerS != null) b.MassFlowKgPerS = null;  // one of the two
            if (t == "inlet" && b.VelocityMPerS == null && b.MassFlowKgPerS == null) return null;
            if (t == "fan")
            {
                var pts = Choices.Arr(d.TryGetValue("curve_m3_per_s_Pa", out object cv) ? cv : null)
                    .Select(o => Choices.Arr(o).Select(Choices.Num).ToArray())
                    .Where(xy => xy.Length == 2 && xy[0] != null && xy[1] != null)
                    .Select(xy => new[] { xy[0].Value, xy[1].Value }).ToList();
                b.Curve = FanCurve.Parse(FanCurve.Text(pts), out string _);  // null if not a fan curve
                if (b.Curve == null) return null;
                b.TDegC = b.Emissivity = null;
            }
            b.PlateK = Choices.Num(d, "perforated_loss_coefficient");
            if (!(b.PlateK > 0) || (t != "open" && t != "fan")) b.PlateK = null;
            return b;
        }

        internal List<KeyValuePair<string, object>> ToJson() => new List<KeyValuePair<string, object>>
        {
            Choices.P("type", Type),
            Choices.P("T_degC", Type != "open" && Type != "fan" ? TDegC : null),
            Choices.P("emissivity", Type == "wall" ? Emissivity : null),
            Choices.P("h_W_per_m2K", Type == "wall" ? HWPerM2K : null),
            Choices.P("velocity_m_per_s", Type == "inlet" ? VelocityMPerS : null),
            Choices.P("mass_flow_kg_per_s", Type == "inlet" ? MassFlowKgPerS : null),
            Choices.P("curve_m3_per_s_Pa", Type == "fan" && Curve != null ? Curve.Select(p => (object)p.Cast<object>().ToList()).ToList() : null),
            Choices.P("perforated_loss_coefficient", Type == "open" || Type == "fan" ? PlateK : null),
            Choices.P("note", Note.Length > 0 ? Note : null),
        };

        /// <summary>"open", "adiabatic wall", "wall at 30 °C", "outer wall, h 15 W/m²/K, 30 °C" or
        /// "inlet velocity 2 m/s, 25 °C".</summary>
        public string Text => Base + (PlateK is double k && (Type == "open" || Type == "fan") ? $", perforated plate K {Choices.F(k)}" : "");

        string Base => Type == "open" ? "open"
            : Type == "fan" ? $"external inlet fan, {Choices.F(Curve?.First()[1] ?? 0)} Pa at no flow, free delivery {Curve?.Last()[0].ToString("G4", CultureInfo.InvariantCulture)} m³/s"
            : Type == "inlet" ? (VelocityMPerS is double v ? $"inlet velocity {Choices.F(v)} m/s" : $"inlet mass flow {Choices.F(MassFlowKgPerS ?? 0)} kg/s")
                + (TDegC is double ti ? $", {Choices.F(ti)} °C" : "")
            : HWPerM2K is double h && TDegC is double tf ? $"outer wall, h {Choices.F(h)} W/m²/K, {Choices.F(tf)} °C"
            : TDegC is double t ? $"wall at {Choices.F(t)} °C" : "adiabatic wall";
    }

    public sealed class FaceChoice
    {
        public string Body, Surface, Note = "";
        public double AreaM2;
        public double[] PointM, PointAltM;
        public double? Emissivity;

        /// <summary>The same CAD face (an item's face against a fresh load of the choices).</summary>
        public bool Same(FaceChoice o) =>
            o != null && o.Body == Body && Math.Abs(o.AreaM2 - AreaM2) <= 1e-9 * Math.Max(AreaM2, 1e-12)
            && Near(o.PointM, PointM);

        static bool Near(double[] a, double[] b) =>
            a != null && b != null && a.Length == 3 && b.Length == 3 && Enumerable.Range(0, 3).All(i => Math.Abs(a[i] - b[i]) <= 1e-9);

        public FaceChoice Copy() => new FaceChoice
        {
            Body = Body, Surface = Surface, Note = Note, AreaM2 = AreaM2, Emissivity = Emissivity,
            PointM = (double[])PointM?.Clone(), PointAltM = (double[])PointAltM?.Clone(),
        };

        /// <summary>A face entry, or null if it lacks its body, area or point.</summary>
        internal static FaceChoice From(Dictionary<string, object> d)
        {
            double[] V(string k)
            {
                var a = Choices.Arr(d.TryGetValue(k, out object v) ? v : null).Select(Choices.Num).ToList();
                return a.Count == 3 && a.All(x => x != null) ? a.Select(x => x.Value).ToArray() : null;
            }
            var f = new FaceChoice
            {
                Body = Choices.Str(d, "body"), AreaM2 = Choices.Num(d, "area_m2") ?? 0, PointM = V("point_m"),
                PointAltM = V("point_alt_m"), Emissivity = Choices.Num(d, "emissivity"),
                Surface = Choices.Str(d, "surface"), Note = Choices.Str(d, "note") ?? "",
            };
            return f.Body == null || f.AreaM2 <= 0 || f.PointM == null ? null : f;
        }

        internal object ToJson() => new List<KeyValuePair<string, object>>
        {
            Choices.P("body", Body),
            Choices.P("area_m2", AreaM2),
            Choices.P("point_m", PointM.Cast<object>().ToList()),
            Choices.P("point_alt_m", PointAltM?.Cast<object>().ToList()),
            Choices.P("surface", Surface),
            Choices.P("emissivity", Surface != null ? null : Emissivity),
            Choices.P("note", Note.Length > 0 ? Note : null),
        };

        /// <summary>"pcb face 123.4 mm²", for the tree.</summary>
        public string Text => $"{Body} face {(AreaM2 * 1e6).ToString("0.#", System.Globalization.CultureInfo.InvariantCulture)} mm²";
    }

    /// <summary>A surface heat source (Flow Simulation's): W generated on CAD faces,
    /// shared among them by area at the import (choices `sources`; cht-steady 0.17.0).</summary>
    public sealed class SourceChoice
    {
        public string Name, Note = "";
        public double PowerW;
        public List<FaceChoice> Faces = new List<FaceChoice>();  // body, area, point only

        public static bool ValidName(string name) =>
            name != null && System.Text.RegularExpressions.Regex.IsMatch(name, "^[A-Za-z][A-Za-z0-9_]*$");

        /// <summary>A source entry, or null if it has no power or no faces found in it.</summary>
        internal static SourceChoice From(string name, Dictionary<string, object> d)
        {
            var s = new SourceChoice { Name = name, PowerW = Choices.Num(d, "power_W") ?? 0, Note = Choices.Str(d, "note") ?? "" };
            foreach (object x in Choices.Arr(d.TryGetValue("faces", out object v) ? v : null))
                if (FaceChoice.From(Choices.Obj(x)) is FaceChoice f)
                {
                    f.Emissivity = null;
                    f.Surface = null;
                    f.Note = "";
                    s.Faces.Add(f);
                }
            return ValidName(name) && s.PowerW > 0 && s.Faces.Count > 0 ? s : null;
        }

        internal object ToJson() => new List<KeyValuePair<string, object>>
        {
            Choices.P("power_W", PowerW),
            Choices.P("faces", Faces.Select(f => (object)f.ToJson()).ToList()),
            Choices.P("note", Note.Length > 0 ? Note : null),
        };

        /// <summary>"pad: 3 W", for the tree.</summary>
        public string Text => $"{Name}: {PowerW.ToString("0.###", System.Globalization.CultureInfo.InvariantCulture)} W";
    }

    /// <summary>Flow Simulation's outer wall with a heat transfer coefficient on faces
    /// (choices `outer_walls`; cht-steady 0.22.0): the faces lose h (T - T_f) to an external
    /// fluid at TDegC and touch nothing in the model.</summary>
    public sealed class OuterWallChoice
    {
        public string Name, Note = "";
        public double HWPerM2K, TDegC;
        public List<FaceChoice> Faces = new List<FaceChoice>();  // body, area, point only

        /// <summary>Its group's config key part (the import's: lower case, _ between words).</summary>
        public string Key => System.Text.RegularExpressions.Regex.Replace(Name.ToLowerInvariant(), "[^a-z0-9]+", "_").Trim('_');

        /// <summary>A wall, or null if it has no h, no temperature or no faces.</summary>
        internal static OuterWallChoice From(string name, Dictionary<string, object> d)
        {
            double? h = Choices.Num(d, "h_W_per_m2K"), t = Choices.Num(d, "T_degC");
            var w = new OuterWallChoice { Name = name, HWPerM2K = h ?? 0, TDegC = t ?? 0, Note = Choices.Str(d, "note") ?? "" };
            foreach (object x in Choices.Arr(d.TryGetValue("faces", out object v) ? v : null))
                if (FaceChoice.From(Choices.Obj(x)) is FaceChoice f)
                {
                    f.Emissivity = null;
                    f.Surface = null;
                    f.Note = "";
                    w.Faces.Add(f);
                }
            return SourceChoice.ValidName(name) && h > 0 && t > -273.15 && w.Faces.Count > 0 ? w : null;
        }

        internal object ToJson() => new List<KeyValuePair<string, object>>
        {
            Choices.P("h_W_per_m2K", HWPerM2K),
            Choices.P("T_degC", TDegC),
            Choices.P("faces", Faces.Select(f => (object)f.ToJson()).ToList()),
            Choices.P("note", Note.Length > 0 ? Note : null),
        };

        /// <summary>"plate: h 500 W/m²/K, 30 °C", for the tree.</summary>
        public string Text => $"{Name}: h {Choices.F(HWPerM2K)} W/m²/K, {Choices.F(TDegC)} °C";
    }

    /// <summary>A heat pipe (Flow Simulation's Heat Pipe, its help "Heat Pipes", t/5x.html, and
    /// "Create a Heat Pipe", t/9c.html; choices `heat_pipes`): the body becomes a solid of
    /// high conductivity (k 50000 W/(m K), Flow Simulation's), its Effective Thermal Resistance
    /// (K/W) going on its contacts with the bodies at its heat-in faces (HeatIn), R'' = R x
    /// their contact area in all.</summary>
    public sealed class HeatPipeChoice
    {
        public const double DefaultK = 50000;
        public string Name, Body, Note = "";
        public List<string> HeatIn = new List<string>();
        public double RKPerW, KWPerMK = DefaultK;

        public string Key => Name.ToLowerInvariant();

        /// <summary>A heat pipe entry, or null if it lacks a body or heat-in bodies.</summary>
        internal static HeatPipeChoice From(string name, Dictionary<string, object> d)
        {
            var h = new HeatPipeChoice
            {
                Name = name, Body = Choices.Str(d, "body"), Note = Choices.Str(d, "note") ?? "",
                HeatIn = Choices.Arr(d.TryGetValue("heat_in", out object v) ? v : null).OfType<string>().ToList(),
                RKPerW = Choices.Num(d, "R_K_per_W") ?? 0, KWPerMK = Choices.Num(d, "k_W_per_mK") ?? DefaultK,
            };
            bool ok = SourceChoice.ValidName(name) && !string.IsNullOrEmpty(h.Body) && h.HeatIn.Count > 0 && !h.HeatIn.Contains(h.Body)
                      && h.RKPerW >= 0 && h.KWPerMK > 0;
            return ok ? h : null;
        }

        internal object ToJson() => new List<KeyValuePair<string, object>>
        {
            Choices.P("body", Body),
            Choices.P("heat_in", HeatIn.Cast<object>().ToList()),
            Choices.P("R_K_per_W", RKPerW),
            Choices.P("k_W_per_mK", KWPerMK == DefaultK ? null : (object)KWPerMK),
            Choices.P("note", Note.Length > 0 ? Note : null),
        };

        static string N(double x) => x.ToString("0.###", System.Globalization.CultureInfo.InvariantCulture);

        /// <summary>"hp1: pipe, heat in from spreader, 0.1 K/W", for the tree.</summary>
        public string Text => $"{Name}: {Body}, heat in from {string.Join(", ", HeatIn)}, {N(RKPerW)} K/W"
                              + (KWPerMK == DefaultK ? "" : $", k {N(KWPerMK)} W/m/K");
    }

    /// <summary>A two-resistor component (Flow Simulation's compact chip model; choices
    /// `components`; cht-steady 0.21.0): the body is the junction, generating PowerW, reaching
    /// out only through its top faces (θJC, junction to case) and its bottom faces (θJB,
    /// junction to board); its other faces are adiabatic.</summary>
    public sealed class ComponentChoice
    {
        public string Name, Body, Note = "";
        public double ThetaJc, ThetaJb, PowerW;
        public List<FaceChoice> Top = new List<FaceChoice>(), Bottom = new List<FaceChoice>();  // body, area, point only

        public string Key => Name.ToLowerInvariant();
        /// <summary>Its junction temperature: the region's maximum (the body's name in the
        /// config, unless the study renames it).</summary>
        public string TjOutput(Choices c) => "T_max_" + (c.Bodies.TryGetValue(Body, out BodyChoice bc) && bc.Region != null ? bc.Region : Body);

        static List<FaceChoice> Faces(Dictionary<string, object> d, string key)
        {
            var list = new List<FaceChoice>();
            foreach (object x in Choices.Arr(d.TryGetValue(key, out object v) ? v : null))
                if (FaceChoice.From(Choices.Obj(x)) is FaceChoice f)
                {
                    f.Emissivity = null;
                    f.Surface = null;
                    f.Note = "";
                    list.Add(f);
                }
            return list;
        }

        /// <summary>A component entry, or null if it lacks a body, faces or resistances.</summary>
        internal static ComponentChoice From(string name, Dictionary<string, object> d)
        {
            var c = new ComponentChoice
            {
                Name = name, Body = Choices.Str(d, "body"), Note = Choices.Str(d, "note") ?? "",
                ThetaJc = Choices.Num(d, "theta_jc_K_per_W") ?? 0, ThetaJb = Choices.Num(d, "theta_jb_K_per_W") ?? 0,
                PowerW = Choices.Num(d, "power_W") ?? 0, Top = Faces(d, "top"), Bottom = Faces(d, "bottom"),
            };
            bool ok = SourceChoice.ValidName(name) && !string.IsNullOrEmpty(c.Body) && c.ThetaJc > 0 && c.ThetaJb > 0
                      && c.Top.Count > 0 && c.Bottom.Count > 0 && c.Top.Concat(c.Bottom).All(f => f.Body == c.Body);
            return ok ? c : null;
        }

        internal object ToJson() => new List<KeyValuePair<string, object>>
        {
            Choices.P("body", Body),
            Choices.P("theta_jc_K_per_W", ThetaJc),
            Choices.P("theta_jb_K_per_W", ThetaJb),
            Choices.P("power_W", PowerW),
            Choices.P("top", Top.Select(f => (object)f.ToJson()).ToList()),
            Choices.P("bottom", Bottom.Select(f => (object)f.ToJson()).ToList()),
            Choices.P("note", Note.Length > 0 ? Note : null),
        };

        static string N(double x) => x.ToString("0.###", System.Globalization.CultureInfo.InvariantCulture);

        /// <summary>"CPU: chip, 12 W, θJC 0.2, θJB 4 K/W", for the tree.</summary>
        public string Text => $"{Name}: {Body}, {N(PowerW)} W, θJC {N(ThetaJc)}, θJB {N(ThetaJb)} K/W";
    }

    /// <summary>A goal on CAD faces of one body (Flow Simulation's surface goal; choices
    /// `surface_goals`; cht-steady 0.18.0): the faces' mean and maximum temperature and the
    /// heat through them into the body, T_mean_/T_max_/Q_&lt;name in lower case&gt;.</summary>
    public sealed class SurfaceGoalChoice
    {
        public string Name, Note = "";
        public List<FaceChoice> Faces = new List<FaceChoice>();  // body, area, point only

        public string Key => Name.ToLowerInvariant();
        public IEnumerable<string> Outputs => new[] { "T_mean_" + Key, "T_max_" + Key, "Q_" + Key };

        /// <summary>A goal entry, or null if it has no faces or they're on several bodies.</summary>
        internal static SurfaceGoalChoice From(string name, Dictionary<string, object> d)
        {
            var g = new SurfaceGoalChoice { Name = name, Note = Choices.Str(d, "note") ?? "" };
            foreach (object x in Choices.Arr(d.TryGetValue("faces", out object v) ? v : null))
                if (FaceChoice.From(Choices.Obj(x)) is FaceChoice f)
                {
                    f.Emissivity = null;
                    f.Surface = null;
                    f.Note = "";
                    g.Faces.Add(f);
                }
            bool oneBody = g.Faces.Select(f => f.Body).Distinct().Count() == 1;
            return SourceChoice.ValidName(name) && oneBody ? g : null;
        }

        internal object ToJson() => new List<KeyValuePair<string, object>>
        {
            Choices.P("faces", Faces.Select(f => (object)f.ToJson()).ToList()),
            Choices.P("note", Note.Length > 0 ? Note : null),
        };

        /// <summary>"lid_top: 3 faces of heatsink_lid", for the tree.</summary>
        public string Text => $"{Name}: {Faces.Count} face{(Faces.Count == 1 ? "" : "s")} of {Faces[0].Body}";
    }

    public sealed class ContactChoice
    {
        public string A, B, Note = "";
        public double? RKPerW, RM2KPerW;

        internal static ContactChoice From(Dictionary<string, object> d)
        {
            var c = new ContactChoice { Note = Choices.Str(d, "note") ?? "" };
            var between = Choices.Arr(d.TryGetValue("between", out object v) ? v : null).OfType<string>().ToList();
            if (between.Count == 2) { c.A = between[0]; c.B = between[1]; }
            c.RKPerW = Choices.Num(d, "R_K_per_W");
            c.RM2KPerW = Choices.Num(d, "R_m2K_per_W");
            return c;
        }

        internal object ToJson() => new List<KeyValuePair<string, object>>
        {
            Choices.P("between", new List<string> { A, B }),
            Choices.P("R_K_per_W", RKPerW),
            Choices.P("R_m2K_per_W", RM2KPerW),
            Choices.P("note", Note.Length > 0 ? Note : null),
        };

        public string RText => RKPerW is double k ? Json.Number(k) + " K/W" : Json.Number(RM2KPerW ?? 0) + " m²K/W";
    }

    /// <summary>What the bodies show (geometry\facts.json, written by the import) and what
    /// the export holds (export\cad_export.json: every body, the left-out ones too).</summary>
    public sealed class Facts
    {
        public sealed class Body
        {
            public string Name, CadBody, Occurrence = "", Material;
            public double? K;
            public double VolumeM3, ThicknessM;
            public int Level;
        }

        public sealed class Contact
        {
            public string A, B;
            public double AreaM2;
        }

        public List<Body> Bodies = new List<Body>();       // imported (facts.json)
        public List<Body> Exported = new List<Body>();     // all exported (manifest)
        public List<Contact> Contacts = new List<Contact>();
        public List<double> Spaces = new List<double>();   // enclosed volumes, m3
        public SortedDictionary<string, double> Library = new SortedDictionary<string, double>(StringComparer.Ordinal);  // name -> k
        public double BackgroundM;
        public double[] Lo, Hi;  // the bodies' box (m), or null
        public bool HasFacts, HasExport;

        public static Facts Load(string factsPath, string manifestPath)
        {
            var f = new Facts();
            var js = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
            if (File.Exists(factsPath))
            {
                var d = Choices.Obj(js.DeserializeObject(File.ReadAllText(factsPath, Encoding.UTF8)));
                f.HasFacts = true;
                f.BackgroundM = Choices.Num(d, "background_cell_size_m") ?? 0;
                var lo = Choices.Arr(d.TryGetValue("lo_m", out object lv) ? lv : null).Select(Choices.Num).ToList();
                var hi = Choices.Arr(d.TryGetValue("hi_m", out object hv) ? hv : null).Select(Choices.Num).ToList();
                if (lo.Count == 3 && hi.Count == 3 && lo.Concat(hi).All(x => x != null))
                {
                    f.Lo = lo.Select(x => x.Value).ToArray();
                    f.Hi = hi.Select(x => x.Value).ToArray();
                }
                foreach (object x in Choices.Arr(d.TryGetValue("bodies", out object b) ? b : null)) f.Bodies.Add(ReadBody(Choices.Obj(x)));
                foreach (object x in Choices.Arr(d.TryGetValue("contacts", out object c) ? c : null))
                {
                    var o = Choices.Obj(x);
                    var between = Choices.Arr(o.TryGetValue("between", out object bt) ? bt : null).OfType<string>().ToList();
                    if (between.Count == 2) f.Contacts.Add(new Contact { A = between[0], B = between[1], AreaM2 = Choices.Num(o, "area_m2") ?? 0 });
                }
                foreach (object x in Choices.Arr(d.TryGetValue("spaces", out object s) ? s : null)) f.Spaces.Add(Choices.Num(Choices.Obj(x), "volume_m3") ?? 0);
                foreach (var kv in Choices.Obj(d.TryGetValue("library", out object l) ? l : null))
                    f.Library[kv.Key] = Choices.Num(Choices.Obj(kv.Value), "k_W_per_mK") ?? 0;
            }
            if (File.Exists(manifestPath))
            {
                var d = Choices.Obj(js.DeserializeObject(File.ReadAllText(manifestPath, Encoding.UTF8)));
                f.HasExport = true;
                foreach (object x in Choices.Arr(d.TryGetValue("bodies", out object b) ? b : null)) f.Exported.Add(ReadBody(Choices.Obj(x)));
            }
            return f;
        }

        static Body ReadBody(Dictionary<string, object> o)
        {
            var m = Choices.Obj(o.TryGetValue("material", out object mv) ? mv : null);
            return new Body
            {
                Name = Choices.Str(o, "name") ?? "",
                CadBody = Choices.Str(o, "body") ?? "",
                Occurrence = Choices.Str(o, "occurrence") ?? "",
                Material = Choices.Str(m, "name"),
                K = Choices.Num(m, "k_W_per_mK"),
                VolumeM3 = Choices.Num(o, "volume_m3") ?? 0,
                ThicknessM = Choices.Num(o, "thickness_m") ?? 0,
                Level = (int)(Choices.Num(o, "level") ?? 0),
            };
        }

        /// <summary>The exported name of a SOLIDWORKS body: by its own name and its
        /// component's (empty in a part), as the export recorded them.</summary>
        public string NameOf(string cadBody, string occurrence) =>
            Exported.FirstOrDefault(b => b.CadBody == cadBody && b.Occurrence == (occurrence ?? ""))?.Name;

        public Body Exported1(string name) => Exported.FirstOrDefault(b => b.Name == name);

        public Contact ContactOf(string a, string b) =>
            Contacts.FirstOrDefault(c => (c.A == a && c.B == b) || (c.A == b && c.B == a));

        /// <summary>The material a body ends with: the user's, else the CAD's.</summary>
        public string MaterialOf(string body, Choices c)
        {
            if (c.Bodies.TryGetValue(body, out BodyChoice bc) && bc.Material != null) return bc.Material;
            var cad = Bodies.FirstOrDefault(b => b.Name == body) ?? Exported1(body);
            return cad?.Material != null ? "CAD: " + cad.Material : null;
        }
    }

    /// <summary>A small JSON writer: indented, keys in the given order, nulls left out.</summary>
    public static class Json
    {
        public static string Number(double x) =>
            Math.Abs(x - Math.Round(x)) < 1e-12 && Math.Abs(x) < 1e15
                ? ((long)Math.Round(x)).ToString(CultureInfo.InvariantCulture)
                : x.ToString("R", CultureInfo.InvariantCulture);

        public static void Write(StringBuilder sb, object v, int indent)
        {
            string pad = new string(' ', 2 * indent), inner = new string(' ', 2 * indent + 2);
            switch (v)
            {
                case null: sb.Append("null"); return;
                case string s: Str(sb, s); return;
                case bool b: sb.Append(b ? "true" : "false"); return;
                case int i: sb.Append(i.ToString(CultureInfo.InvariantCulture)); return;
                case long l: sb.Append(l.ToString(CultureInfo.InvariantCulture)); return;
                case double d: sb.Append(Number(d)); return;
                case decimal m: sb.Append(Number((double)m)); return;
                case List<KeyValuePair<string, object>> obj:
                {
                    var items = obj.Where(kv => kv.Value != null).ToList();
                    if (items.Count == 0) { sb.Append("{}"); return; }
                    sb.Append("{\n");
                    for (int k = 0; k < items.Count; k++)
                    {
                        sb.Append(inner);
                        Str(sb, items[k].Key);
                        sb.Append(": ");
                        Write(sb, items[k].Value, indent + 1);
                        sb.Append(k + 1 < items.Count ? ",\n" : "\n");
                    }
                    sb.Append(pad).Append('}');
                    return;
                }
                case Dictionary<string, object> dict:
                    Write(sb, dict.OrderBy(kv => kv.Key, StringComparer.Ordinal).ToList(), indent);
                    return;
                case IEnumerable seq:
                {
                    var items = seq.Cast<object>().ToList();
                    if (items.Count == 0) { sb.Append("[]"); return; }
                    bool flat = items.All(x => !(x is IEnumerable) || x is string);
                    if (flat)
                    {
                        sb.Append('[');
                        for (int k = 0; k < items.Count; k++) { if (k > 0) sb.Append(", "); Write(sb, items[k], indent + 1); }
                        sb.Append(']');
                        return;
                    }
                    sb.Append("[\n");
                    for (int k = 0; k < items.Count; k++)
                    {
                        sb.Append(inner);
                        Write(sb, items[k], indent + 1);
                        sb.Append(k + 1 < items.Count ? ",\n" : "\n");
                    }
                    sb.Append(pad).Append(']');
                    return;
                }
                default:
                    sb.Append(Number(Convert.ToDouble(v, CultureInfo.InvariantCulture)));
                    return;
            }
        }

        static void Str(StringBuilder sb, string s)
        {
            sb.Append('"');
            foreach (char c in s)
            {
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (c < 0x20) sb.Append("\\u").Append(((int)c).ToString("x4"));
                        else sb.Append(c);
                        break;
                }
            }
            sb.Append('"');
        }
    }
}
