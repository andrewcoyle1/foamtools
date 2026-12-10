using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.Linq;
using System.Windows.Forms;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>What the Goal Optimization window asks of the pane.</summary>
    public interface IGoalOptHost
    {
        /// <summary>Runs the next calculations (or follows the ones running) until it stops.</summary>
        void RunGoalOptimization(Study s, GoalOptimization g);
        /// <summary>The Compare window with the study and every calculation with results.</summary>
        void CompareGoalOptimization(Study s, GoalOptimization g);
        /// <summary>Saved: the study tree lists it again.</summary>
        void WhatIfChanged(Study s);
    }

    /// <summary>
    /// The Goal Optimization window (Flow Simulation's Parametric Study in Goal Optimization
    /// mode, help t/bg.html): the Input Variables tab's one variable with a Range (Minimum,
    /// Maximum), the Criteria tab's target goal, Target Value, Maximum Deviation and Initial
    /// Values (t/55.html), the Study Options' Maximum number of calculations (t/41.html), and
    /// the calculations made so far with what the secant method does next.
    /// </summary>
    public sealed class GoalOptForm : Form
    {
        readonly Study study;
        readonly GoalOptimization g;
        readonly IGoalOptHost host;
        Choices choices;
        Facts facts;
        List<WhatIfParameter> offered;

        readonly TextBox nameBox = new TextBox { Width = 260 };
        readonly ComboBox variable = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Width = 420, DropDownWidth = 560 };
        readonly TextBox min = new TextBox { Width = 100 }, max = new TextBox { Width = 100 };
        readonly ComboBox goal = new ComboBox { DropDownStyle = ComboBoxStyle.DropDown, Width = 260 };
        readonly TextBox target = new TextBox { Width = 100 }, deviation = new TextBox { Width = 100 };
        readonly TextBox atMin = new TextBox { Width = 100 }, atMax = new TextBox { Width = 100 };
        readonly NumericUpDown maxCalcs = new NumericUpDown { Minimum = 2, Maximum = 50, Width = 60 };
        readonly ListView calcs = new ListView { View = View.Details, FullRowSelect = true, GridLines = true, Height = 170, Width = 640 };
        readonly Label next = new Label { AutoSize = true, MaximumSize = new Size(640, 0) };
        readonly Label unit = new Label { AutoSize = true, ForeColor = SystemColors.GrayText, Padding = new Padding(0, 4, 0, 0) };

        public GoalOptimization Optimization => g;
        public ComboBox VariableBox => variable;
        public ComboBox GoalBox => goal;
        public ListView Calculations => calcs;
        public string NextText => next.Text;

        public GoalOptForm(Study s, GoalOptimization opt, IGoalOptHost host)
        {
            study = s;
            g = opt;
            this.host = host;
            Text = $"Goal Optimization: {g.Name} ({s.Title()})";
            StartPosition = FormStartPosition.CenterScreen;
            AutoSize = true;
            AutoSizeMode = AutoSizeMode.GrowAndShrink;
            choices = s.LoadChoices();
            facts = s.LoadFacts();

            var grid = new TableLayoutPanel { AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, ColumnCount = 2, Location = new Point(10, 10), Padding = new Padding(4) };
            void Row(string label, Control c)
            {
                grid.Controls.Add(new Label { Text = label, AutoSize = true, Anchor = AnchorStyles.Left });
                grid.Controls.Add(c);
            }
            FlowLayoutPanel Line(params Control[] cs)
            {
                var p = new FlowLayoutPanel { AutoSize = true, Margin = Padding.Empty, WrapContents = false };
                p.Controls.AddRange(cs);
                return p;
            }
            Label Gray(string t) => new Label { Text = t, AutoSize = true, ForeColor = SystemColors.GrayText, Padding = new Padding(0, 4, 0, 0) };

            nameBox.Text = g.Name;
            Row("Name", nameBox);
            offered = new WhatIf().Offered(choices, facts);
            foreach (var p in offered) variable.Items.Add(p.Text + Unit(p));
            int pick = g.Parameter == null ? -1 : offered.FindIndex(p => p.Same(g.Parameter));
            if (pick < 0 && g.Parameter != null) { offered.Add(g.Parameter); variable.Items.Add(g.Parameter.Text + Unit(g.Parameter)); pick = offered.Count - 1; }
            variable.SelectedIndex = pick;
            variable.SelectedIndexChanged += (o, e) => ShowUnit();
            Row("Input variable", variable);
            Row("Range", Line(Gray("Minimum"), min, Gray("Maximum"), max, unit));
            foreach (string n in choices.AllGoals) goal.Items.Add(n);
            goal.Text = g.Goal;
            Row("Target goal", goal);
            Row("Target Value", Line(target, Gray("Maximum Deviation"), deviation, Gray("(temperatures in °C, a deviation in K)")));
            Row("Initial Values", Line(Gray("At variable minimum"), atMin, Gray("At variable maximum"), atMax, Gray("(blank: calculated)")));
            Row("Maximum number of calculations", maxCalcs);
            min.Text = Json.Number(g.Min);
            max.Text = Json.Number(g.Max);
            target.Text = Json.Number(g.Target);
            deviation.Text = Json.Number(g.Deviation);
            atMin.Text = g.AtMin is double a ? Json.Number(a) : "";
            atMax.Text = g.AtMax is double b ? Json.Number(b) : "";
            maxCalcs.Value = Math.Max(2, Math.Min(50, g.MaxCalculations));

            calcs.Columns.Add("Calculation", 80);
            calcs.Columns.Add("Step", 50, HorizontalAlignment.Right);
            calcs.Columns.Add("Input variable", 130, HorizontalAlignment.Right);
            calcs.Columns.Add("Goal", 130, HorizontalAlignment.Right);
            calcs.Columns.Add("State", 230);
            grid.Controls.Add(calcs);
            grid.SetColumnSpan(calcs, 2);
            grid.Controls.Add(next);
            grid.SetColumnSpan(next, 2);
            var note = Gray("The secant method: the range's ends first (unless their Initial Values are given), then a value at a time, " +
                            "each built and run on the run host as a sweep of its own and pulled, until the goal is within the Maximum " +
                            "Deviation of the Target Value. Only settings of the study's choices: not dimensions (yet).");
            note.MaximumSize = new Size(640, 0);
            grid.Controls.Add(note);
            grid.SetColumnSpan(note, 2);

            var save = new Button { Text = "Save", AutoSize = true };
            var run = new Button { Text = "Run", AutoSize = true };
            var compare = new Button { Text = "Compare", AutoSize = true };
            var clear = new Button { Text = "Clear Calculations", AutoSize = true };
            var close = new Button { Text = "Close", AutoSize = true, DialogResult = DialogResult.Cancel };
            save.Click += (o, e) => Save();
            run.Click += (o, e) => { if (Save()) host?.RunGoalOptimization(study, g); };
            compare.Click += (o, e) => { if (Save()) host?.CompareGoalOptimization(study, g); };
            clear.Click += (o, e) => Clear();
            close.Click += (o, e) => Close();
            run.Enabled = compare.Enabled = host != null;
            var buttons = new FlowLayoutPanel { AutoSize = true, FlowDirection = FlowDirection.RightToLeft, Anchor = AnchorStyles.Right };
            buttons.Controls.AddRange(new Control[] { close, compare, run, clear, save });
            grid.Controls.Add(buttons);
            grid.SetColumnSpan(buttons, 2);
            CancelButton = close;
            Controls.Add(grid);
            Dpi.Fit(this);
            ShowUnit();
            Fill();
        }

        string Unit(WhatIfParameter p)
        {
            string u = p.UnitFor(choices);
            return u.Length > 0 ? " (" + u + ")" : "";
        }

        void ShowUnit() => unit.Text = variable.SelectedIndex >= 0 ? offered[variable.SelectedIndex].UnitFor(choices) : "";

        /// <summary>The calculations and what comes next, from the file as it is now.</summary>
        public void Fill()
        {
            calcs.Items.Clear();
            var d = g.Decide();
            for (int i = 0; i < g.Calculations.Count; i++)
            {
                var c = g.Calculations[i];
                string state = c.Error != null ? "no result: " + c.Error : c.Goal != null ? (i == d.Found ? "results: within the deviation" : "results") : "to run";
                calcs.Items.Add(new ListViewItem(new[]
                {
                    (i + 1).ToString(CultureInfo.InvariantCulture), c.Step.ToString(CultureInfo.InvariantCulture), Json.Number(c.X),
                    c.Goal is double v ? v.ToString("0.000", CultureInfo.InvariantCulture) : "", state,
                }));
            }
            next.Text = d.Stop != null ? "Stopped: " + d.Stop
                      : d.Waiting ? "Calculations are running (Run follows them and goes on when they end)."
                      : "Next (Run): " + string.Join(", ", d.Next.Select(Json.Number));
        }

        static bool Number(TextBox box, out double v) =>
            double.TryParse(box.Text.Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out v) && !double.IsNaN(v) && !double.IsInfinity(v);

        /// <summary>The boxes into the Goal Optimization and its file; a value it can't take says why.</summary>
        public bool Save()
        {
            var problems = new List<string>();
            if (variable.SelectedIndex < 0) problems.Add("pick an input variable");
            if (!Number(min, out double lo)) problems.Add("Minimum: a number");
            if (!Number(max, out double hi)) problems.Add("Maximum: a number");
            if (!Number(target, out double t)) problems.Add("Target Value: a number");
            if (!Number(deviation, out double dev) || dev <= 0) problems.Add("Maximum Deviation: a number above 0");
            double? a = null, b = null;
            if (atMin.Text.Trim().Length > 0) { if (Number(atMin, out double x)) a = x; else problems.Add("Initial Value at the minimum: a number or blank"); }
            if (atMax.Text.Trim().Length > 0) { if (Number(atMax, out double x)) b = x; else problems.Add("Initial Value at the maximum: a number or blank"); }
            if (goal.Text.Trim().Length == 0) problems.Add("pick a target goal");
            if (problems.Count > 0)
            {
                MessageBox.Show(this, string.Join("\n", problems), "foamtools", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return false;
            }
            var p = offered[variable.SelectedIndex];
            bool same = g.Parameter != null && g.Parameter.Same(p) && g.Min == lo && g.Max == hi && g.Goal == goal.Text.Trim()
                        && g.Target == t && g.AtMin == a && g.AtMax == b;
            if (!same && g.Calculations.Count > 0)
            {
                if (MessageBox.Show(this, "The definition changed: the calculations made so far no longer apply and are cleared (built cases stay).\n\nSave?",
                                    "foamtools", MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) != DialogResult.Yes)
                    return false;
                g.Calculations.Clear();
            }
            if (nameBox.Text.Trim().Length > 0) g.Name = nameBox.Text.Trim();
            g.Parameter = p;
            g.Min = lo;
            g.Max = hi;
            g.Goal = goal.Text.Trim();
            g.Target = t;
            g.Deviation = dev;
            g.AtMin = a;
            g.AtMax = b;
            g.MaxCalculations = (int)maxCalcs.Value;
            try { g.Save(study); }
            catch (Exception ex) when (ex is System.IO.IOException || ex is UnauthorizedAccessException)
            {
                MessageBox.Show(this, "Can't save it: " + ex.Message, "foamtools");
                return false;
            }
            host?.WhatIfChanged(study);
            Fill();
            return true;
        }

        void Clear()
        {
            if (g.Calculations.Count == 0) return;
            if (MessageBox.Show(this, "Clear the calculations made so far (built cases stay)?", "foamtools",
                                MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) != DialogResult.Yes)
                return;
            g.Calculations.Clear();
            g.Save(study);
            host?.WhatIfChanged(study);
            Fill();
        }
    }
}
