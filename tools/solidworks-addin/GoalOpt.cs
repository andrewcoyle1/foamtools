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
    /// <summary>A calculation of a Goal Optimization: the input variable's value, the goal's
    /// value once its case has results (as the goal table shows it: temperatures in °C), or
    /// why it has none. Step k is built and run as its own sweep (the What If machinery).</summary>
    public sealed class Calculation
    {
        public double X;
        public double? Goal;
        public string Error;   // no result: why
        public int Step;       // 1, 2 ...: the sweep it was run in
        public int Point;      // its design point in that sweep (0, 1)

        public bool Pending => Goal == null && Error == null;
    }

    /// <summary>
    /// A Goal Optimization (Flow Simulation's Parametric Study, Goal Optimization mode: its
    /// help "Goal Optimization", UG_HTML/main/t/5s.html, "Make a Goal Optimization Study",
    /// t/bg.html, "Criteria", t/55.html, "Study Options", t/41.html): one input variable
    /// varied within a Range until the target goal equals the Target Value within the
    /// Maximum Deviation. "The secant method is used for choosing the new value"; "the
    /// first two calculations are made to obtain the goal value at the minimum and maximum
    /// variable values" unless Initial Values are given; it stops when the goal is within
    /// the deviation, at the Maximum number of calculations, or when "no solution can be
    /// found in the specified variable parameter range". Here the secant runs through the two
    /// values nearest the target and is kept inside the bracket; when the bracket hasn't
    /// halved over two calculations the next value is its middle (a curved goal made plain
    /// secant steps crawl: 17 calculations on a test curve, 5 with it). Each new value is built as a
    /// sweep of its own (whatif\&lt;slug&gt;_s&lt;k&gt;.sweep.yaml, cases\&lt;case&gt;_&lt;slug&gt;_s&lt;k&gt;),
    /// pushed, run and pulled as a What If's design points are. The target is in the goal
    /// table's units (temperatures in °C, a deviation in K).
    /// </summary>
    public sealed class GoalOptimization
    {
        public string Name = "";
        public string Slug = "";
        public WhatIfParameter Parameter;
        public double Min, Max;
        public string Goal = "";
        public double Target, Deviation = 0.5;
        public int MaxCalculations = 10;
        public double? AtMin, AtMax;   // Initial Values: the goal at the variable's minimum / maximum, if known
        public List<Calculation> Calculations = new List<Calculation>();

        public const string Ext = ".goalopt.json";
        public static string Dir(Study s) => WhatIf.Dir(s);
        public string FilePath(Study s) => Path.Combine(Dir(s), Slug + Ext);

        // --- the secant method --------------------------------------------------------

        /// <summary>What to do next: run <see cref="Next"/> (one or two values), wait for
        /// pending calculations, or stop (<see cref="Stop"/> says why; <see cref="Found"/>
        /// is the calculation that reached the target, -1 if none).</summary>
        public sealed class Decision
        {
            public List<double> Next = new List<double>();
            public bool Waiting;
            public string Stop;
            public int Found = -1;
            public bool Solved => Found >= 0;
        }

        /// <summary>The points known so far in the order the secant method takes them: the
        /// range's ends (given as Initial Values or calculated), then the other calculations.</summary>
        List<KeyValuePair<double, double>> Known()
        {
            var ends = new List<KeyValuePair<double, double>>();
            if (AtMin is double gmin) ends.Add(new KeyValuePair<double, double>(Min, gmin));
            if (AtMax is double gmax) ends.Add(new KeyValuePair<double, double>(Max, gmax));
            return ends.Concat(Calculations.Where(c => c.Goal != null).Select(c => new KeyValuePair<double, double>(c.X, c.Goal.Value))).ToList();
        }

        bool Near(double a, double b) => Math.Abs(a - b) <= 1e-9 * Math.Max(1e-300, Math.Abs(Max - Min));

        public Decision Decide()
        {
            var d = new Decision();
            var failed = Calculations.FirstOrDefault(c => c.Error != null);
            if (failed != null)
            {
                d.Stop = $"calculation {Calculations.IndexOf(failed) + 1} ({Json.Number(failed.X)}) has no result: {failed.Error}";
                return d;
            }
            for (int i = 0; i < Calculations.Count; i++)
                if (Calculations[i].Goal is double g && Math.Abs(g - Target) <= Deviation)
                {
                    d.Found = i;
                    d.Stop = $"solved: calculation {i + 1}, {Json.Number(Calculations[i].X)} gives {Json.Number(g)} (target {Json.Number(Target)} ± {Json.Number(Deviation)})";
                    return d;
                }
            if (Calculations.Any(c => c.Pending)) { d.Waiting = true; return d; }
            var known = Known();
            int left = MaxCalculations - Calculations.Count;
            bool haveMin = known.Any(p => Near(p.Key, Min)), haveMax = known.Any(p => Near(p.Key, Max));
            if (!haveMin || !haveMax)
            {
                if (!haveMin) d.Next.Add(Min);
                if (!haveMax) d.Next.Add(Max);
                if (d.Next.Count > left) { d.Next.Clear(); d.Stop = "the maximum number of calculations is reached"; }
                return d;
            }
            if (AtMin is double am && Math.Abs(am - Target) <= Deviation)
            {
                d.Stop = $"the Initial Value at the minimum is already within the deviation: {Json.Number(Min)}";
                return d;
            }
            if (AtMax is double aM && Math.Abs(aM - Target) <= Deviation)
            {
                d.Stop = $"the Initial Value at the maximum is already within the deviation: {Json.Number(Max)}";
                return d;
            }
            double fmin = known.First(p => Near(p.Key, Min)).Value - Target, fmax = known.First(p => Near(p.Key, Max)).Value - Target;
            if (Math.Sign(fmin) == Math.Sign(fmax))
            {
                d.Stop = "no solution can be found in the range: the goal is " + (fmin > 0 ? "above" : "below") + " the target at both ends";
                return d;
            }
            if (left <= 0) { d.Stop = "the maximum number of calculations is reached"; return d; }
            // the secant through the two values nearest the target, kept inside the bracket (the
            // neighbouring values either side of it); a bisection when the bracket hasn't halved
            // over the last two calculations (a curved goal makes plain secant steps crawl)
            var (lo, hi) = Bracket(known);
            double a = Math.Min(lo.Key, hi.Key), b = Math.Max(lo.Key, hi.Key);
            var best = known.OrderBy(p => Math.Abs(p.Value - Target)).ToList();
            double x = Secant(best[1], best[0]);
            if (double.IsNaN(x) || x <= a || x >= b) x = Secant(lo, hi);
            if (known.Count >= 4)
            {
                var (lo2, hi2) = Bracket(known.Take(known.Count - 2).ToList());
                if (b - a > 0.5 * Math.Abs(hi2.Key - lo2.Key)) x = 0.5 * (a + b);
            }
            if (double.IsNaN(x) || known.Any(p => Near(p.Key, x)))
            {
                d.Stop = "the goal doesn't change with the variable here: no new value to try";
                return d;
            }
            d.Next.Add(Clean(x));
            return d;
        }

        /// <summary>The first neighbouring pair (in x) with the goal either side of the target.</summary>
        (KeyValuePair<double, double>, KeyValuePair<double, double>) Bracket(List<KeyValuePair<double, double>> known)
        {
            var sorted = known.OrderBy(p => p.Key).ToList();
            for (int j = 0; j + 1 < sorted.Count; j++)
                if (Math.Sign(sorted[j].Value - Target) != Math.Sign(sorted[j + 1].Value - Target)) return (sorted[j], sorted[j + 1]);
            return (sorted[0], sorted[sorted.Count - 1]);
        }

        double Secant(KeyValuePair<double, double> p0, KeyValuePair<double, double> p1)
        {
            double f0 = p0.Value - Target, f1 = p1.Value - Target;
            if (f1 == f0) return double.NaN;
            return p1.Key - f1 * (p1.Key - p0.Key) / (f1 - f0);
        }

        static double Clean(double x) => double.Parse(x.ToString("G10", CultureInfo.InvariantCulture), CultureInfo.InvariantCulture);

        // --- the runs -------------------------------------------------------------------

        public int LastStep => Calculations.Count == 0 ? 0 : Calculations.Max(c => c.Step);

        /// <summary>Step k as a What If of its own: the input variable at the step's values,
        /// one design point each (not saved as a What If; only its sweep file is written).</summary>
        public WhatIf StepWhatIf(int step)
        {
            var xs = Calculations.Where(c => c.Step == step).OrderBy(c => c.Point).Select(c => c.X).ToList();
            return StepWhatIf(step, xs);
        }

        WhatIf StepWhatIf(int step, List<double> xs)
        {
            var json = new StringBuilder();
            Json.Write(json, Parameter.ToJson(), 0);
            var p = WhatIfParameter.From(Choices.Obj(new JavaScriptSerializer().DeserializeObject(json.ToString())));
            p.Variation = new Variation { Type = Variation.Discrete, Values = xs.ToList() };
            var w = new WhatIf { Name = $"{Name}, calculation step {step}", Slug = $"{Slug}_s{step}", Outputs = new List<string> { Goal } };
            w.Parameters.Add(p);
            foreach (double x in xs) w.Points.Add(new DesignPoint { Values = new List<double> { x } });
            return w;
        }

        /// <summary>Adds the decision's values as the next step's calculations; returns that step's What If.</summary>
        public WhatIf Begin(Decision d)
        {
            int step = LastStep + 1;
            for (int i = 0; i < d.Next.Count; i++) Calculations.Add(new Calculation { X = d.Next[i], Step = step, Point = i });
            return StepWhatIf(step);
        }

        /// <summary>Reads the step's results (each case's results.json, equation goals worked
        /// out with the choices): the goal's value as the goal table shows it, or why none.</summary>
        public void ReadStep(Study s, int step, Choices c)
        {
            var w = StepWhatIf(step);
            foreach (var calc in Calculations.Where(x => x.Step == step && x.Pending))
            {
                string path = Path.Combine(w.CaseDir(s, calc.Point), "results.json");
                Results r;
                try { r = Results.Load(path, c); }
                catch (Exception ex) when (ex is IOException || ex is InvalidDataException || ex is ArgumentException || ex is InvalidOperationException)
                {
                    calc.Error = ex.Message;
                    continue;
                }
                if (r == null) { calc.Error = "no results (" + path + ")"; continue; }
                var row = r.Rows.FirstOrDefault(x => x.Name == Goal);
                if (row == null) calc.Error = $"the results have no {Goal}";
                else if (row.Error != null || double.IsNaN(row.Value)) calc.Error = $"{Goal}: {row.Error ?? "no value"}";
                else calc.Goal = Shown(row);
            }
        }

        /// <summary>A goal's value in the goal table's units: temperatures in °C.</summary>
        public static double Shown(Results.Row row) => row.IsTemperature ? row.Value - 273.15 : row.Value;

        /// <summary>What stops it running (empty: nothing): the definition, then the input
        /// variable as a What If would check it at both ends of the range.</summary>
        public List<string> Problems(Choices c, Facts f, string configText, Study s = null)
        {
            var list = new List<string>();
            if (Parameter == null) { list.Add("no input variable"); return list; }
            if (!(Min < Max)) list.Add("the range's minimum must be below its maximum");
            if (string.IsNullOrWhiteSpace(Goal)) list.Add("no target goal");
            if (!(Deviation > 0)) list.Add("the Maximum Deviation must be above 0");
            if (MaxCalculations < 2 || MaxCalculations > 50) list.Add("the maximum number of calculations: 2 to 50");
            if (list.Count > 0) return list;
            list.AddRange(StepWhatIf(1, new List<double> { Min, Max }).Problems(c, f, configText, s));
            return list;
        }

        // --- the file -------------------------------------------------------------------

        public static List<GoalOptimization> All(Study s)
        {
            var list = new List<GoalOptimization>();
            string dir = Dir(s);
            if (!Directory.Exists(dir)) return list;
            foreach (string path in Directory.GetFiles(dir, "*" + Ext).OrderBy(x => x, StringComparer.OrdinalIgnoreCase))
            {
                try { list.Add(Load(path)); }
                catch (Exception ex) when (ex is IOException || ex is InvalidDataException || ex is ArgumentException || ex is InvalidOperationException)
                {
                    // a damaged file: left out
                }
            }
            return list;
        }

        public static GoalOptimization Find(Study s, string slug) => All(s).FirstOrDefault(g => g.Slug == slug);

        /// <summary>A new one named <paramref name="name"/>; its file's name from it (numbered
        /// if taken by another Goal Optimization or a What If).</summary>
        public static GoalOptimization New(Study s, string name)
        {
            if (string.IsNullOrWhiteSpace(name)) throw new ArgumentException("give the Goal Optimization a name");
            string slug = Regex.Replace(name.Trim().ToLowerInvariant(), "[^a-z0-9_]+", "_").Trim('_');
            if (slug.Length == 0) slug = "goal_optimization";
            string pick = slug;
            for (int i = 2; File.Exists(Path.Combine(Dir(s), pick + Ext)) || File.Exists(Path.Combine(Dir(s), pick + WhatIf.Ext)); i++)
                pick = slug + "_" + i;
            return new GoalOptimization { Name = name.Trim(), Slug = pick };
        }

        public static GoalOptimization Load(string path)
        {
            var d = Choices.Obj(new JavaScriptSerializer().DeserializeObject(File.ReadAllText(path, Encoding.UTF8)));
            if (!d.ContainsKey("foamtools_goal_optimization")) throw new InvalidDataException(path + ": not a foamtools Goal Optimization file");
            string file = Path.GetFileName(path);
            var g = new GoalOptimization
            {
                Name = Choices.Str(d, "name") ?? file,
                Slug = file.EndsWith(Ext, StringComparison.OrdinalIgnoreCase) ? file.Substring(0, file.Length - Ext.Length) : Path.GetFileNameWithoutExtension(path),
                Min = Choices.Num(d, "min") ?? 0,
                Max = Choices.Num(d, "max") ?? 0,
                Goal = Choices.Str(d, "goal") ?? "",
                Target = Choices.Num(d, "target") ?? 0,
                Deviation = Choices.Num(d, "max_deviation") ?? 0.5,
                MaxCalculations = (int)(Choices.Num(d, "max_calculations") ?? 10),
                AtMin = Choices.Num(d, "initial_at_min"),
                AtMax = Choices.Num(d, "initial_at_max"),
            };
            if (d.TryGetValue("parameter", out object p) && p != null) g.Parameter = WhatIfParameter.From(Choices.Obj(p));
            foreach (object x in Choices.Arr(d.TryGetValue("calculations", out object cs) ? cs : null))
            {
                var c = Choices.Obj(x);
                if (Choices.Num(c, "x") is double cx)
                    g.Calculations.Add(new Calculation
                    {
                        X = cx, Goal = Choices.Num(c, "goal"), Error = Choices.Str(c, "error"),
                        Step = (int)(Choices.Num(c, "step") ?? 1), Point = (int)(Choices.Num(c, "point") ?? 0),
                    });
            }
            return g;
        }

        public string ToJson()
        {
            var d = new List<KeyValuePair<string, object>>
            {
                Choices.P("foamtools_goal_optimization", 1),
                Choices.P("name", Name),
                Choices.P("parameter", Parameter?.ToJson()),
                Choices.P("min", Min),
                Choices.P("max", Max),
                Choices.P("goal", Goal),
                Choices.P("target", Target),
                Choices.P("max_deviation", Deviation),
                Choices.P("max_calculations", MaxCalculations),
                Choices.P("initial_at_min", AtMin),
                Choices.P("initial_at_max", AtMax),
                Choices.P("calculations", Calculations.Select(c => (object)new List<KeyValuePair<string, object>>
                {
                    Choices.P("x", c.X),
                    Choices.P("goal", c.Goal),
                    Choices.P("error", c.Error),
                    Choices.P("step", c.Step),
                    Choices.P("point", c.Point),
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

        /// <summary>Its file and its steps' sweep files to the Recycle Bin; built sweeps in
        /// cases\ stay (they may hold pulled results).</summary>
        public void Delete(Study s)
        {
            var files = new List<string> { FilePath(s) };
            for (int k = 1; k <= LastStep; k++) files.Add(StepWhatIf(k).SweepFile(s));
            foreach (string f in files.Where(File.Exists))
                Microsoft.VisualBasic.FileIO.FileSystem.DeleteFile(f, Microsoft.VisualBasic.FileIO.UIOption.OnlyErrorDialogs,
                    Microsoft.VisualBasic.FileIO.RecycleOption.SendToRecycleBin);
        }

        /// <summary>"x min: 2 to 8 W; T_max_soc → 85 °C ± 0.5" for the tree.</summary>
        public string Text(Choices c)
        {
            string unit = Parameter?.UnitFor(c) ?? "";
            return $"{Parameter?.Text ?? "(no input variable)"}: {Json.Number(Min)} to {Json.Number(Max)}{(unit.Length > 0 ? " " + unit : "")}; "
                   + $"{(Goal.Length > 0 ? Goal : "(no goal)")} to {Json.Number(Target)} ± {Json.Number(Deviation)}";
        }
    }
}
