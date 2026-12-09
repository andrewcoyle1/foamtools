using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// Goals as Flow Simulation offers them (volume, surface, global, equation), as the
    /// names of the outputs foamtools writes for a case (cht-steady's outputs: T_max_ and
    /// T_mean_ per region, Q_ and T_ per interface patch <c>&lt;region&gt;_to_&lt;other&gt;</c>,
    /// positive into the region, and the open faces' and mounting wall's totals). A goal is
    /// a name in the choices' `goals`; the pages tick and untick them. No SOLIDWORKS here.
    /// </summary>
    public static class GoalNames
    {
        public const string OutsideAir = "air", InsideAir = "inner_air";

        /// <summary>A body's region name in the config (the choices may rename it).</summary>
        public static string Region(Choices c, string body) =>
            c.Bodies.TryGetValue(body, out BodyChoice b) && b.Region != null ? b.Region : body;

        public static string MaxT(Choices c, string body) => "T_max_" + Region(c, body);
        public static string MeanT(Choices c, string body) => "T_mean_" + Region(c, body);

        /// <summary>Heat into A across its contact with B (W, positive into A).</summary>
        public static string HeatInto(string regionA, string regionB) => $"Q_{regionA}_to_{regionB}";

        /// <summary>The mean temperature of A's face at its contact with B.</summary>
        public static string ContactT(string regionA, string regionB) => $"T_{regionA}_to_{regionB}";

        /// <summary>The global goals: output (or glob) and what it is.</summary>
        public static readonly (string Name, string Text)[] Global =
        {
            ("T_max_*", "Every region's maximum temperature"),
            ("T_mean_*", "Every region's mean temperature"),
            ("Q_open_faces", "Heat through the open faces (relative to ambient, W)"),
            ("Q_rad_open_faces", "Radiation through the open faces (W)"),
            ("m_open_faces", "Air mass flow through the open faces (kg/s)"),
            ("Q_mounting", "Heat into the mounting wall (W)"),
        };

        /// <summary>Whether every one of <paramref name="names"/> is a goal now.</summary>
        public static bool All(Choices c, IEnumerable<string> names)
        {
            var list = names.ToList();
            return list.Count > 0 && list.All(n => c.Goals.Contains(n));
        }

        /// <summary>Makes the names goals (on) or takes them out (off: only those names
        /// themselves; a glob that also covers them stays).</summary>
        public static void Set(Choices c, IEnumerable<string> names, bool on)
        {
            foreach (string n in names.ToList())
            {
                if (on) { if (!c.Goals.Contains(n)) c.Goals.Add(n); }
                else c.Goals.Remove(n);
            }
        }

        /// <summary>A name as an expression takes it: bare, or in braces if it has other
        /// characters than letters, digits and _.</summary>
        public static string Reference(string name) =>
            Regex.IsMatch(name, "^[A-Za-z_][A-Za-z0-9_]*$") ? name : "{" + name + "}";

        /// <summary>The outputs an equation goal can use: the case's (from its results) or,
        /// before a run, those its bodies and contacts will give; then the equation goals
        /// before <paramref name="upTo"/> (all of them when null).</summary>
        public static List<string> Candidates(Choices c, Facts f, Results r, string upTo = null)
        {
            var names = new List<string>();
            if (r != null) names.AddRange(r.Rows.Where(x => !x.IsEquation).Select(x => x.Name));
            else
            {
                var bodies = (f.HasFacts ? f.Bodies.Select(b => b.Name) : f.Exported.Select(b => b.Name))
                             .Where(b => !c.Exclude.Contains(b)).ToList();
                foreach (string b in bodies) { names.Add(MaxT(c, b)); names.Add(MeanT(c, b)); }
                foreach (var x in f.Contacts.Where(x => bodies.Contains(x.A) && bodies.Contains(x.B)))
                {
                    string a = Region(c, x.A), b = Region(c, x.B);
                    names.Add(HeatInto(a, b)); names.Add(HeatInto(b, a));
                    names.Add(ContactT(a, b)); names.Add(ContactT(b, a));
                }
                names.AddRange(Global.Where(g => !g.Name.Contains("*")).Select(g => g.Name));
            }
            foreach (EquationGoal e in c.EquationGoals)
            {
                if (e.Name == upTo) break;
                names.Add(Reference(e.Name));
            }
            return names.Distinct().ToList();
        }

        /// <summary>Why an equation goal can't be saved (null: it can). Its syntax is
        /// checked; names it uses that aren't <paramref name="known"/> are only warned of
        /// (<paramref name="warning"/>): a case built later may have them.</summary>
        public static string CheckEquation(Choices c, string name, string expression, string editing,
                                           IEnumerable<string> known, out string warning)
        {
            warning = null;
            if (!SurfaceLibrary.Valid(name ?? "")) return "a name: one line, without '#'";
            if (c.EquationGoals.Any(e => e.Name == name && e.Name != editing))
                return $"there is an equation goal \"{name}\" already";
            if (string.IsNullOrWhiteSpace(expression)) return "an expression";
            if (!Equation.Parses(expression, out string error)) return error;
            var all = new HashSet<string>((known ?? Enumerable.Empty<string>()).Select(k => k.Trim('{', '}')));
            var unknown = Equation.Names(expression)
                .Where(n => n.IndexOfAny(new[] { '*', '?' }) < 0 && !all.Contains(n)).ToList();
            if (unknown.Count > 0) warning = "not an output (yet): " + string.Join(", ", unknown);
            return null;
        }
    }
}
