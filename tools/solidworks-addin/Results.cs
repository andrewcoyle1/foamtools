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
    /// <summary>
    /// A finished case's outputs as `foamtools results &lt;case&gt; --json` writes them
    /// (results.json in the study folder): value, unit and change of each output, the
    /// energy balance, whether the run finished. Goals are the outputs the choices name
    /// (names or globs, * and ?), shown first, as Flow Simulation's goal table. No
    /// SOLIDWORKS here (check\ tests it).
    /// </summary>
    public sealed class Results
    {
        public sealed class Row
        {
            public string Name, Unit = "", Quantity = "", Region, Patch;
            public double Value;
            public double? Change;
            public string Expression, Error;  // an equation goal's; why it has no value

            public bool IsEquation => Expression != null;

            public bool IsTemperature => Unit == "K";

            /// <summary>Temperatures in °C (changes are the same in K), the rest in SI.</summary>
            public string ValueText => Error != null || double.IsNaN(Value) ? "error"
                                     : IsTemperature ? (Value - 273.15).ToString("0.00", CultureInfo.InvariantCulture)
                                     : G(Value);
            public string UnitText => IsTemperature ? "°C" : Unit;
            public string ChangeText => IsEquation ? "" : Change is double d
                ? d.ToString("+0.000E+0;-0.000E+0;0", CultureInfo.InvariantCulture) + (IsTemperature ? " K" : "")
                : "?";
            public string Where => IsEquation ? "= " + Expression + (Error != null ? "  (" + Error + ")" : "")
                                 : Patch != null ? (Region != null ? Region + " / " + Patch : Patch) : Region ?? "";
        }

        /// <summary>A cut plot (cht-steady 0.19.0): a plane's temperatures drawn as a PNG
        /// by `results --json` into the case's plots folder.</summary>
        public sealed class Plot
        {
            public string Name = "", Normal = "", Png;
            public double AtM;
            public double? TMinK, TMaxK;

            public string Title =>
                $"{Name} ({Normal} = {(1e3 * AtM).ToString("0.###", CultureInfo.InvariantCulture)} mm)"
                + (TMinK is double lo && TMaxK is double hi
                    ? $": {(lo - 273.15).ToString("0.00", CultureInfo.InvariantCulture)} to {(hi - 273.15).ToString("0.00", CultureInfo.InvariantCulture)} °C"
                    : ": not written by the run");
        }

        /// <summary>A goal's history (Flow Simulation's goal plot; `results --json` writes
        /// them beside the results as &lt;stem&gt;_history.json): its value at each iteration
        /// the run wrote, and how the settle watcher judges its last window.</summary>
        public sealed class Series
        {
            public string Name = "", Unit = "", Quantity = "";
            public double[] Iterations = new double[0], Values = new double[0];
            public double? Limit, Averaged, Delta, Min, Max;
            public bool Mean;
            public int Thinned = 1;

            public bool IsTemperature => Unit == "K";
            public double Current => Values.Length > 0 ? Values[Values.Length - 1] : double.NaN;

            /// <summary>Flow Simulation's Progress: the criterion over the delta, at most 100 %.
            /// Null when there is no criterion or no full window yet.</summary>
            public double? Progress => Limit is double l && Delta is double d
                ? Math.Min(100.0, d > 0 ? 100.0 * l / d : 100.0) : (double?)null;

            public bool Settled => Limit is double l && Delta is double d && d < l;

            /// <summary>A value as shown: temperatures in °C (a difference in K stays K).</summary>
            public string Show(double? v, bool difference = false) => v is double x
                ? (IsTemperature && !difference ? (x - 273.15).ToString("0.000", CultureInfo.InvariantCulture)
                                                : x.ToString("0.#####E+0", CultureInfo.InvariantCulture))
                : "";

            public string UnitText => IsTemperature ? "°C" : Unit;
        }

        public string Case = "";
        public List<Plot> Plots = new List<Plot>();
        public List<Series> History = new List<Series>();
        /// <summary>The settle window in iterations (null: the run doesn't stop itself).</summary>
        public int? HistoryWindow;
        public bool? Finished;
        public string LastTime;
        public int ChangeOver;
        public bool Window;
        public List<Row> Rows = new List<Row>();
        /// <summary>Outputs of boundaries the mesh doesn't have (`absent` in results.json:
        /// bodies that don't touch; value 0). Not in the tables; equations still see them.</summary>
        public List<Row> Absent = new List<Row>();
        public double InW, OutW, StoredW, RelError, Limit;
        public DateTime Written;

        public bool Closed => RelError <= Limit;

        public string BalanceText =>
            $"Energy balance: in {G(InW)} W, out {G(OutW)} W" + (Window ? $", stored {G(StoredW)} W" : "")
            + $", mismatch {RelError.ToString("0.00E+0", CultureInfo.InvariantCulture)} (limit {G(Limit)}) "
            + (Closed ? "OK" : "NOT CLOSED");

        public string StateText =>
            Finished == true ? $"finished at {LastTime}" :
            Finished == false ? $"NOT FINISHED (last time step {LastTime}): pull again when it ends" :
            "no solver log: can't tell whether it finished";

        static string G(double x) => x.ToString("0.#####", CultureInfo.InvariantCulture);

        /// <summary>The file, or null when there is none.</summary>
        public static Results Load(string path)
        {
            if (!File.Exists(path)) return null;
            var js = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
            var d = Choices.Obj(js.DeserializeObject(File.ReadAllText(path, Encoding.UTF8)));
            if (!d.ContainsKey("foamtools_results")) throw new InvalidDataException(path + ": not a foamtools results file");
            var r = new Results
            {
                Case = Choices.Str(d, "case") ?? "",
                Finished = d.TryGetValue("finished", out object f) ? f as bool? : null,
                LastTime = d.TryGetValue("last_time", out object t) && t != null ? Convert.ToString(t, CultureInfo.InvariantCulture) : null,
                ChangeOver = (int)(Choices.Num(d, "change_over") ?? 0),
                Window = d.TryGetValue("window", out object w) && w != null,
                Written = File.GetLastWriteTime(path),
            };
            foreach (object x in Choices.Arr(d.TryGetValue("outputs", out object o) ? o : null))
            {
                var row = Choices.Obj(x);
                bool absent = row.TryGetValue("absent", out object a) && a is bool yes && yes;
                (absent ? r.Absent : r.Rows).Add(new Row
                {
                    Name = Choices.Str(row, "name") ?? "",
                    Value = Choices.Num(row, "value") ?? double.NaN,
                    Change = Choices.Num(row, "change"),
                    Unit = Choices.Str(row, "unit") ?? "",
                    Quantity = Choices.Str(row, "quantity") ?? "",
                    Region = Choices.Str(row, "region"),
                    Patch = Choices.Str(row, "patch"),
                });
            }
            foreach (object x in Choices.Arr(d.TryGetValue("plots", out object pl) ? pl : null))
            {
                var p = Choices.Obj(x);
                r.Plots.Add(new Plot
                {
                    Name = Choices.Str(p, "name") ?? "",
                    Normal = Choices.Str(p, "normal") ?? "",
                    AtM = Choices.Num(p, "at_m") ?? double.NaN,
                    Png = Choices.Str(p, "png"),
                    TMinK = Choices.Num(p, "T_min_K"),
                    TMaxK = Choices.Num(p, "T_max_K"),
                });
            }
            string hist = Choices.Str(d, "history");
            if (hist != null) r.LoadHistory(Path.Combine(Path.GetDirectoryName(Path.GetFullPath(path)), Path.GetFileName(hist)));
            var b = Choices.Obj(d.TryGetValue("balance", out object bo) ? bo : null);
            r.InW = Choices.Num(b, "in_W") ?? 0;
            r.OutW = Choices.Num(b, "out_W") ?? 0;
            r.StoredW = Choices.Num(b, "stored_W") ?? 0;
            r.RelError = Choices.Num(b, "rel_error") ?? double.NaN;
            r.Limit = Choices.Num(b, "limit") ?? 0;
            return r;
        }

        /// <summary>Reads the goal histories; a missing or unreadable file leaves none.</summary>
        public void LoadHistory(string path)
        {
            History.Clear();
            HistoryWindow = null;
            if (!File.Exists(path)) return;
            var js = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
            Dictionary<string, object> d;
            try { d = Choices.Obj(js.DeserializeObject(File.ReadAllText(path, Encoding.UTF8))); }
            catch (Exception) { return; }
            if (!d.ContainsKey("foamtools_history")) return;
            HistoryWindow = Choices.Num(d, "window") is double w ? (int?)(int)w : null;
            foreach (object x in Choices.Arr(d.TryGetValue("outputs", out object o) ? o : null))
            {
                var s = Choices.Obj(x);
                var lw = Choices.Arr(s.TryGetValue("last_window", out object l) ? l : null).Select(v => Convert.ToDouble(v, CultureInfo.InvariantCulture)).ToArray();
                var series = new Series
                {
                    Name = Choices.Str(s, "name") ?? "",
                    Unit = Choices.Str(s, "unit") ?? "",
                    Quantity = Choices.Str(s, "quantity") ?? "",
                    Iterations = Choices.Arr(s.TryGetValue("iterations", out object it) ? it : null).Select(v => Convert.ToDouble(v, CultureInfo.InvariantCulture)).ToArray(),
                    Values = Choices.Arr(s.TryGetValue("values", out object vs) ? vs : null).Select(v => Convert.ToDouble(v, CultureInfo.InvariantCulture)).ToArray(),
                    Limit = Choices.Num(s, "limit"),
                    Averaged = Choices.Num(s, "averaged"),
                    Delta = Choices.Num(s, "delta"),
                    Mean = s.TryGetValue("mean", out object m) && m is bool yes && yes,
                    Thinned = (int)(Choices.Num(s, "thinned") ?? 1),
                    Min = lw.Length == 2 ? lw[0] : (double?)null,
                    Max = lw.Length == 2 ? lw[1] : (double?)null,
                };
                if (series.Iterations.Length == series.Values.Length && series.Values.Length > 0) History.Add(series);
            }
        }

        /// <summary>The histories, goals first (in the goals' order), then the rest.</summary>
        public List<Series> OrderedHistory(IList<string> goals)
        {
            var first = new List<Series>();
            foreach (string g in goals)
                foreach (Series s in History)
                    if (Glob(g).IsMatch(s.Name) && !first.Contains(s)) first.Add(s);
            return first.Concat(History.Where(s => !first.Contains(s))).ToList();
        }

        /// <summary>The equation goals (in their order, each may use the ones before it)
        /// worked out from the outputs and put first, as goals; one that can't be worked out
        /// has its error instead of a value. Earlier equation rows are replaced.</summary>
        public void AddEquations(IList<EquationGoal> goals)
        {
            Rows.RemoveAll(r => r.IsEquation);
            var made = new List<Row>();
            foreach (EquationGoal g in goals ?? new List<EquationGoal>())
            {
                var pool = made.Concat(Rows).Concat(Absent).ToList();
                double v = Equation.Evaluate(g.Expression, n => Lookup(pool, n), out string error);
                made.Add(new Row
                {
                    Name = g.Name, Value = v, Unit = g.Unit ?? "", Quantity = "equation",
                    Expression = g.Expression, Error = error,
                });
            }
            Rows.InsertRange(0, made);
        }

        /// <summary>The values of the outputs a name (exactly) or a glob (* ?) stands for.</summary>
        static List<double> Lookup(List<Row> rows, string name)
        {
            var exact = rows.Where(r => r.Name == name).Select(r => r.Value).ToList();
            if (exact.Count > 0 || name.IndexOfAny(new[] { '*', '?' }) < 0) return exact;
            var g = Glob(name);
            return rows.Where(r => !r.IsEquation && g.IsMatch(r.Name)).Select(r => r.Value).ToList();
        }

        /// <summary>The file with the choices' equation goals worked out, or null.</summary>
        public static Results Load(string path, Choices choices)
        {
            var r = Load(path);
            r?.AddEquations(choices?.EquationGoals);
            return r;
        }

        /// <summary>Whether <paramref name="name"/> is one of the goals (a name or a glob).</summary>
        public static bool IsGoal(string name, IEnumerable<string> goals) => goals.Any(g => Glob(g).IsMatch(name));

        static Regex Glob(string pattern) =>
            new Regex("^" + Regex.Escape(pattern).Replace("\\*", ".*").Replace("\\?", ".") + "$", RegexOptions.CultureInvariant);

        /// <summary>The goals with <paramref name="name"/> taken out: a glob that matched it
        /// becomes the other names it matched in <paramref name="all"/>.</summary>
        public static List<string> WithoutGoal(string name, IList<string> goals, IEnumerable<string> all)
        {
            var kept = new List<string>();
            foreach (string g in goals)
            {
                if (!Glob(g).IsMatch(name)) { kept.Add(g); continue; }
                if (g == name) continue;
                kept.AddRange(all.Where(n => n != name && Glob(g).IsMatch(n) && !kept.Contains(n)));
            }
            return kept;
        }

        /// <summary>Goals first (in the goals' order), then the rest as foamtools lists them.</summary>
        public List<Row> Ordered(IList<string> goals)
        {
            var first = new List<Row>();
            foreach (string g in goals)
                foreach (Row r in Rows)
                    if (Glob(g).IsMatch(r.Name) && !first.Contains(r)) first.Add(r);
            return first.Concat(Rows.Where(r => !first.Contains(r))).ToList();
        }

        /// <summary>Tab-separated, for a spreadsheet (values in SI: K, W).</summary>
        public string Table(IList<string> goals)
        {
            var sb = new StringBuilder("output\tgoal\tvalue\tunit\tchange\twhere\n");
            foreach (Row r in Ordered(goals))
                sb.Append(r.Name).Append('\t').Append(IsGoal(r.Name, goals) ? "yes" : "").Append('\t')
                  .Append(r.Value.ToString("R", CultureInfo.InvariantCulture)).Append('\t').Append(r.Unit).Append('\t')
                  .Append(r.Change?.ToString("R", CultureInfo.InvariantCulture) ?? "").Append('\t').Append(r.Where).Append('\n');
            sb.Append(BalanceText).Append('\n');
            return sb.ToString();
        }
    }
}
