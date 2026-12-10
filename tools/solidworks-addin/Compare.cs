using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Web.Script.Serialization;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>One column of the Compare window: a study's case, or a case of a sweep folder
    /// (a What If's design point), with its results.json once read.</summary>
    public sealed class CompareColumn
    {
        public string Key = "";      // "study:<variant>" or "case:<full path of the case>"
        public string Title = "";    // the column's heading
        public string Group = "";    // where it comes from: the studies, a What If, a sweep
        public string Detail = "";   // what it changes (a sweep case's settings), the tooltip
        public Study Study;          // whose choices give the equation goals and goals
        public string CaseDir = "";
        public string ResultsPath = "";
        public string SweepDir;      // a sweep case: its sweep folder (pulled whole); null: a study's case
        public Results Results;
        public string Problem;       // why there are no results; null when there are

        /// <summary>Pulled: postProcessing is here, so `foamtools results` can read it.</summary>
        public bool Pulled => Directory.Exists(Path.Combine(CaseDir, "postProcessing"));

        public string State =>
            Results == null ? Problem ?? "no results"
            : Results.Finished == false ? "NOT FINISHED"
            : Results.Closed ? "results" : "balance NOT CLOSED";

        public override string ToString() => $"{Title} ({State}), {Group}";
    }

    /// <summary>A row of the Compare window: one output (or goal) across the columns.</summary>
    public sealed class CompareRow
    {
        public string Name = "", Unit = "";
        public bool Goal, Equation, Balance;  // Balance: the energy balance mismatch (no differences)
        public double?[] Values;   // SI (K, W) per column; null where it has none
        public string[] Notes;     // per column without a value: why ("not in the mesh", an error)

        public bool IsTemperature => Unit == "K";
        public string UnitText => IsTemperature ? "°C" : Unit;
    }

    /// <summary>
    /// Flow Simulation's Compare (Goal Plot tab, Table mode, Delta to a reference project): the
    /// goals of several studies or cases side by side, each column but the reference with its
    /// difference from it. Rows as the goal table orders them: equation goals, then goals (the
    /// union across the columns), then every other output; outputs of boundaries the mesh
    /// lacks (`absent`) are left out. Temperatures in °C, differences in K, heat in W. No
    /// SOLIDWORKS here (check\ tests it).
    /// </summary>
    public static class Compare
    {
        /// <summary>The columns a configuration offers: each study's case, then the cases of
        /// every sweep folder (study.json, kind sweep) in each study's cases\ (What If design
        /// points among them), titled from the What If that made it if there is one.</summary>
        public static List<CompareColumn> Available(Study any)
        {
            var list = new List<CompareColumn>();
            var studies = any.All();
            string conf = any.Configuration.Length > 0 ? any.Configuration : "default";
            foreach (Study s in studies)
                list.Add(new CompareColumn
                {
                    Key = "study:" + (s.Variant ?? ""), Title = s.Title(), Group = "Studies of " + conf,
                    Detail = "the study's case " + Path.GetFileName(s.Case), Study = s, CaseDir = s.Case, ResultsPath = s.ResultsPath,
                });
            foreach (Study s in studies)
            {
                if (!Directory.Exists(s.CasesDir)) continue;
                var whatIfs = WhatIf.All(s);
                foreach (string dir in Directory.GetDirectories(s.CasesDir).OrderBy(x => x, StringComparer.OrdinalIgnoreCase))
                {
                    if (!File.Exists(Path.Combine(dir, "study.json"))) continue;
                    var w = whatIfs.FirstOrDefault(x => x.SweepName(s) == Path.GetFileName(dir));
                    try { list.AddRange(SweepColumns(dir, s, w)); }
                    catch (Exception ex) when (ex is IOException || ex is InvalidDataException || ex is ArgumentException || ex is InvalidOperationException)
                    {
                        // a damaged study.json: left out of the list
                    }
                }
            }
            return list;
        }

        /// <summary>The studies a folder holds, for Compare across configurations and documents:
        /// a document's foamtools folder (&lt;document&gt;.foamtools: every configuration's
        /// studies), a configuration's folder (its studies), or one study's folder (its choices
        /// file). Studies of <paramref name="any"/>'s own configuration are left out (Compare lists
        /// them already). The document needn't be here: a study's folders follow from its name.</summary>
        public static List<Study> StudiesIn(string folder, Study any)
        {
            folder = Path.GetFullPath(folder).TrimEnd(Path.DirectorySeparatorChar);
            var found = new List<Study>();
            string name = Path.GetFileName(folder);
            if (name.EndsWith(".foamtools", StringComparison.OrdinalIgnoreCase))
            {
                string doc = Path.Combine(Path.GetDirectoryName(folder), name.Substring(0, name.Length - ".foamtools".Length) + ".SLDPRT");
                foreach (string conf in Directory.GetDirectories(folder).OrderBy(x => x, StringComparer.OrdinalIgnoreCase))
                    if (Path.GetFileName(conf) == Study.Slug(Path.GetFileName(conf)))
                        found.AddRange(new Study(doc, Path.GetFileName(conf)).All().Where(s => Directory.Exists(s.Folder)));
            }
            else
            {
                // a configuration's folder (..\<doc>.foamtools\<conf>) or a study's in it (studies\<v>)
                string conf = folder, variant = null;
                string parent = Path.GetDirectoryName(folder) ?? "";
                if (Path.GetFileName(parent).Equals("studies", StringComparison.OrdinalIgnoreCase))
                {
                    variant = name;
                    conf = Path.GetDirectoryName(parent);
                }
                string top = Path.GetDirectoryName(conf) ?? "";
                if (!Path.GetFileName(top).EndsWith(".foamtools", StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException(folder + ": not a foamtools folder (a <document>.foamtools folder, a configuration's in it, or a study's)");
                string stem = Path.GetFileName(top);
                string doc = Path.Combine(Path.GetDirectoryName(top), stem.Substring(0, stem.Length - ".foamtools".Length) + ".SLDPRT");
                var first = new Study(doc, Path.GetFileName(conf));
                found.AddRange(variant == null ? first.All().Where(s => Directory.Exists(s.Folder)) : new[] { new Study(doc, Path.GetFileName(conf), variant) });
            }
            string own = Path.GetFullPath(any.ConfigurationFolder);
            return found.Where(s => !Path.GetFullPath(s.ConfigurationFolder).Equals(own, StringComparison.OrdinalIgnoreCase)
                                    && File.Exists(s.ChoicesPath)).ToList();
        }

        /// <summary>Columns for studies of other configurations or documents
        /// (<see cref="StudiesIn"/>): each study's case, keyed by its folder, grouped by document
        /// and configuration; then its sweeps' cases (What If design points among them).</summary>
        public static List<CompareColumn> OtherColumns(string folder, Study any)
        {
            var list = new List<CompareColumn>();
            foreach (Study s in StudiesIn(folder, any))
            {
                string where = Path.GetFileName(Path.GetDirectoryName(s.ConfigurationFolder));
                where = where.Substring(0, where.Length - ".foamtools".Length) + ", " + Path.GetFileName(s.ConfigurationFolder);
                list.Add(new CompareColumn
                {
                    Key = "folder:" + Path.GetFullPath(s.Folder), Title = s.Title(), Group = "Studies of " + where,
                    Detail = $"the study's case {Path.GetFileName(s.Case)} ({where})", Study = s, CaseDir = s.Case, ResultsPath = s.ResultsPath,
                });
                if (!Directory.Exists(s.CasesDir)) continue;
                var whatIfs = WhatIf.All(s);
                foreach (string dir in Directory.GetDirectories(s.CasesDir).OrderBy(x => x, StringComparer.OrdinalIgnoreCase))
                {
                    if (!File.Exists(Path.Combine(dir, "study.json"))) continue;
                    try { list.AddRange(SweepColumns(dir, s, whatIfs.FirstOrDefault(x => x.SweepName(s) == Path.GetFileName(dir)))); }
                    catch (Exception ex) when (ex is IOException || ex is InvalidDataException || ex is ArgumentException || ex is InvalidOperationException)
                    {
                        // a damaged study.json: left out
                    }
                }
            }
            return list;
        }

        /// <summary>A sweep folder's cases as columns; <paramref name="w"/>, the What If that made
        /// it (or null), names them by design point. The owner study's choices give the goals.</summary>
        public static List<CompareColumn> SweepColumns(string sweepDir, Study owner, WhatIf w = null)
        {
            var js = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
            var d = Choices.Obj(js.DeserializeObject(File.ReadAllText(Path.Combine(sweepDir, "study.json"), Encoding.UTF8)));
            if (Choices.Str(d, "kind") != "sweep") throw new InvalidDataException(sweepDir + ": not a sweep (study.json kind)");
            string sweep = Choices.Str(d, "sweep") ?? Path.GetFileName(sweepDir);
            string group = w != null ? $"What If \"{w.Name}\" ({owner.Title()})" : $"Sweep {sweep} ({owner.Title()})";
            var list = new List<CompareColumn>();
            foreach (object x in Choices.Arr(d.TryGetValue("cases", out object cs) ? cs : null))
            {
                var c = Choices.Obj(x);
                string name = Choices.Str(c, "name");
                if (string.IsNullOrEmpty(name)) continue;
                var settings = Choices.Obj(c.TryGetValue("settings", out object st) ? st : null);
                string variant = Choices.Str(c, "variant");
                int point = w?.PointOfVariant(variant) ?? -1;
                string title = point >= 0 ? w.PointTitle(point)
                    : name.StartsWith(sweep + "_", StringComparison.Ordinal) ? name.Substring(sweep.Length + 1) : name;
                string detail = point >= 0 ? w.PointText(point)
                    : settings.Count == 0 ? "the base config" : string.Join(", ", settings.Select(kv => kv.Key + " = " + Text(kv.Value)));
                string dir = Path.Combine(sweepDir, name);
                list.Add(new CompareColumn
                {
                    Key = "case:" + Path.GetFullPath(dir), Title = title, Group = group, Detail = detail, Study = owner,
                    CaseDir = dir, ResultsPath = Path.Combine(dir, "results.json"), SweepDir = sweepDir,
                });
            }
            return list;
        }

        static string Text(object v) =>
            v == null ? "null" : v is string s ? s : Choices.Num(v) is double n ? Json.Number(n) : new JavaScriptSerializer().Serialize(v);

        /// <summary>Reads a column's results (with its study's equation goals), or says why
        /// there are none.</summary>
        public static void Load(CompareColumn c)
        {
            c.Results = null;
            c.Problem = null;
            try
            {
                if (File.Exists(c.ResultsPath))
                {
                    c.Results = Results.Load(c.ResultsPath, c.Study?.LoadChoices());
                    return;
                }
            }
            catch (Exception ex) when (ex is IOException || ex is InvalidDataException || ex is ArgumentException || ex is InvalidOperationException || ex is UnauthorizedAccessException)
            {
                c.Problem = "can't read its results: " + ex.Message;
                return;
            }
            c.Problem = c.Pulled ? "results not read yet (Update results reads them)"
                : Directory.Exists(c.CaseDir) && File.Exists(Path.Combine(c.CaseDir, "Allrun")) ? "no results here yet (Update results pulls them)"
                : "not built yet";
        }

        /// <summary>The rows for these columns: equation goals, then goals (<paramref name="goals"/>,
        /// else each column's study's goals, the union in order), then the rest as foamtools
        /// lists them; last, the energy balance mismatch. An output only in some columns has
        /// a note in the others; one no column has (absent everywhere) isn't listed.</summary>
        public static List<CompareRow> Rows(IList<CompareColumn> cols, IList<string> goals = null)
        {
            var with = cols.Where(c => c.Results != null).ToList();
            var equations = new List<string>();
            var chosen = new List<string>();
            foreach (var c in with)
            {
                var ch = c.Study?.LoadChoices();
                if (ch == null) continue;
                foreach (var e in ch.EquationGoals) if (!equations.Contains(e.Name)) equations.Add(e.Name);
                foreach (string g in ch.AllGoals) if (!chosen.Contains(g)) chosen.Add(g);
            }
            var first = goals != null && goals.Count > 0 ? goals.Concat(equations).Distinct().ToList() : chosen;
            var order = new List<string>();
            foreach (string e in equations) if (with.Any(c => c.Results.Rows.Any(r => r.IsEquation && r.Name == e))) order.Add(e);
            foreach (string g in first)
                foreach (var c in with)
                    foreach (var r in c.Results.Rows)
                        if (!r.IsEquation && Results.IsGoal(r.Name, new[] { g }) && !order.Contains(r.Name)) order.Add(r.Name);
            int goalCount = order.Count;
            foreach (var c in with)
                foreach (var r in c.Results.Rows)
                    if (!order.Contains(r.Name)) order.Add(r.Name);

            var rows = new List<CompareRow>();
            for (int k = 0; k < order.Count; k++)
            {
                string n = order[k];
                var row = new CompareRow { Name = n, Goal = k < goalCount, Values = new double?[cols.Count], Notes = new string[cols.Count] };
                for (int i = 0; i < cols.Count; i++)
                {
                    var res = cols[i].Results;
                    if (res == null) { row.Notes[i] = "no results"; continue; }
                    var hit = res.Rows.FirstOrDefault(r => r.Name == n);
                    if (hit != null)
                    {
                        if (row.Unit.Length == 0) row.Unit = hit.Unit ?? "";
                        row.Equation |= hit.IsEquation;
                        if (hit.Error != null || double.IsNaN(hit.Value)) row.Notes[i] = hit.Error ?? "error";
                        else row.Values[i] = hit.Value;
                    }
                    else row.Notes[i] = res.Absent.Any(r => r.Name == n) ? "not in the mesh" : "not an output";
                }
                // Not in one mesh and nothing (0) in the others: a boundary none of the
                // cases has. Results read before `absent` (9 Dec 2026) list such outputs as 0.
                if (!row.Equation && row.Notes.Contains("not in the mesh")
                    && Enumerable.Range(0, cols.Count).All(i => cols[i].Results == null || row.Notes[i] == "not in the mesh"
                                                                || (row.Values[i] is double v && v == 0)))
                {
                    if (k < goalCount) goalCount--;
                    order.RemoveAt(k--);
                    continue;
                }
                rows.Add(row);
            }
            if (with.Count > 0)
            {
                var bal = new CompareRow { Name = "energy balance mismatch", Balance = true, Values = new double?[cols.Count], Notes = new string[cols.Count] };
                for (int i = 0; i < cols.Count; i++)
                {
                    if (cols[i].Results == null) bal.Notes[i] = "no results";
                    else if (double.IsNaN(cols[i].Results.RelError)) bal.Notes[i] = "?";
                    else bal.Values[i] = cols[i].Results.RelError;
                }
                rows.Add(bal);
            }
            return rows;
        }

        static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

        static string G(double x) => x != 0 && Math.Abs(x) < 0.01 ? x.ToString("0.###E+0", Inv) : x.ToString("0.#####", Inv);

        /// <summary>A cell's value as shown: °C for temperatures, the rest in SI; why not, if none.</summary>
        public static string ValueText(CompareRow r, int i)
        {
            if (!(r.Values[i] is double v)) return r.Notes[i] ?? "";
            if (r.Balance) return v.ToString("0.00E+0", Inv);
            return r.IsTemperature ? (v - 273.15).ToString("0.00", Inv) : G(v);
        }

        /// <summary>The difference from the reference column (K for temperatures), signed; ""
        /// for the reference itself, the balance row and a cell either side lacks.</summary>
        public static double? Delta(CompareRow r, int i, int reference)
        {
            if (r.Balance || i == reference || reference < 0 || reference >= r.Values.Length) return null;
            return r.Values[i] is double v && r.Values[reference] is double rv ? v - rv : (double?)null;
        }

        public static string DeltaText(CompareRow r, int i, int reference)
        {
            if (!(Delta(r, i, reference) is double d)) return "";
            string num = r.IsTemperature ? d.ToString("+0.00;-0.00;0.00", Inv)
                : d != 0 && Math.Abs(d) < 0.01 ? d.ToString("+0.###E+0;-0.###E+0", Inv) : d.ToString("+0.#####;-0.#####;0", Inv);
            string unit = r.IsTemperature ? "K" : r.Unit;
            return unit.Length > 0 ? num + " " + unit : num;
        }

        /// <summary>Tab-separated, as shown (°C, differences in K), for a spreadsheet: a column
        /// per case and a difference column beside each but the reference's.</summary>
        public static string Table(IList<CompareColumn> cols, int reference, IList<CompareRow> rows)
        {
            var sb = new StringBuilder("output\tunit");
            for (int i = 0; i < cols.Count; i++)
            {
                sb.Append('\t').Append(cols[i].Title + (i == reference ? " (reference)" : ""));
                if (i != reference) sb.Append('\t').Append("Δ " + cols[i].Title);
            }
            sb.Append('\n');
            foreach (var r in rows)
            {
                sb.Append(r.Name).Append('\t').Append(r.IsTemperature ? "°C (Δ K)" : r.UnitText);
                for (int i = 0; i < cols.Count; i++)
                {
                    sb.Append('\t').Append(ValueText(r, i));
                    if (i != reference) sb.Append('\t').Append(DeltaText(r, i, reference));
                }
                sb.Append('\n');
            }
            return sb.ToString();
        }

        /// <summary>CSV of the same table (fields with commas or quotes quoted).</summary>
        public static string Csv(string table) =>
            string.Join("\n", table.TrimEnd('\n').Split('\n').Select(l => string.Join(",", l.Split('\t').Select(f =>
                f.IndexOfAny(new[] { ',', '"', '\n' }) >= 0 ? "\"" + f.Replace("\"", "\"\"") + "\"" : f)))) + "\n";
    }
}
