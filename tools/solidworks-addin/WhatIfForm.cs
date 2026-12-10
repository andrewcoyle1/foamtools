using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows.Forms;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>What the What If window asks of the add-in: run foamtools, pick dimensions.</summary>
    public interface IWhatIfHost
    {
        /// <summary>Picks, sets and puts back dimensions in SOLIDWORKS; null outside it.</summary>
        IDimensions Dimensions { get; }
        /// <summary>Writes the sweep and builds its cases (design points' geometry first).</summary>
        void BuildWhatIf(Study s, WhatIf w);
        /// <summary>The Run dialog for the design points: built, pushed, queued, followed, pulled.</summary>
        void RunWhatIf(Study s, WhatIf w);
        /// <summary>The Compare window with the study and the design points.</summary>
        void CompareWhatIf(Study s, WhatIf w);
        /// <summary>The What If was saved: the study tree lists it again.</summary>
        void WhatIfChanged(Study s);
    }

    /// <summary>
    /// A What If analysis (Flow Simulation's Parametric Study, What If mode): the Input
    /// Variables tab (Add Simulation Parameter, Add Dimension Parameter, Edit Variation,
    /// Combine / Separate, Remove Parameter), the Output Parameters tab (the goals reported per
    /// design point) and the Scenario tab (the design points: a column each, a row per input
    /// variable, output parameter and Status; edit a cell to change one, marked *; Refresh
    /// makes them again from the variations). Save keeps it beside the study; Build writes a
    /// foamtools sweep and builds a case per design point; Run queues them on the run host.
    /// </summary>
    public sealed class WhatIfForm : Form
    {
        readonly Study study;
        readonly WhatIf w;
        readonly IWhatIfHost host;
        Choices choices;
        Facts facts;

        readonly TextBox nameBox = new TextBox { Width = 260 };
        readonly TabControl tabs = new TabControl { Dock = DockStyle.Fill };
        readonly ListView parameters = new ListView { Dock = DockStyle.Fill, View = View.Details, FullRowSelect = true, GridLines = true, HideSelection = false };
        readonly CheckedListBox outputs = new CheckedListBox { Dock = DockStyle.Fill, CheckOnClick = true, IntegralHeight = false };
        readonly TextBox goalBox = new TextBox { Width = 220 };
        readonly DataGridView grid = new DataGridView
        {
            Dock = DockStyle.Fill, AllowUserToAddRows = false, AllowUserToDeleteRows = false, AllowUserToResizeRows = false,
            RowHeadersVisible = false, SelectionMode = DataGridViewSelectionMode.CellSelect, AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.None,
            BackgroundColor = SystemColors.Window,
        };
        readonly Label problems = new Label { Dock = DockStyle.Bottom, AutoSize = false, Height = 48, Padding = new Padding(4), ForeColor = Color.Firebrick };
        readonly Button build = new Button { Text = "Build", AutoSize = true };
        readonly Button run = new Button { Text = "Run…", AutoSize = true };
        readonly Button compare = new Button { Text = "Compare results", AutoSize = true };
        readonly ToolTip tips = new ToolTip();
        bool filling;

        public WhatIf Analysis => w;
        public bool Dirty { get; private set; }
        public ListView ParameterList => parameters;
        public CheckedListBox OutputList => outputs;
        public DataGridView ScenarioGrid => grid;
        public TabControl Tabs => tabs;
        public string ProblemsText => problems.Text;

        public WhatIfForm(Study s, WhatIf whatIf, IWhatIfHost host)
        {
            study = s;
            w = whatIf;
            this.host = host;
            Text = $"What If: {w.Name} ({s.Title()})";
            Width = 960;
            Height = 600;
            StartPosition = FormStartPosition.CenterScreen;
            LoadStudy();

            // the Input Variables tab
            parameters.Columns.Add("Input variable", 250);
            parameters.Columns.Add("Category", 130);
            parameters.Columns.Add("Variation", 240);
            parameters.Columns.Add("Values", 60, HorizontalAlignment.Right);
            parameters.Columns.Add("Group", 55, HorizontalAlignment.Right);
            parameters.Columns.Add("In the study", 100, HorizontalAlignment.Right);
            parameters.DoubleClick += (o, e) => EditVariation();
            var addSim = Btn("Add Simulation Parameter…", "A setting of the study's choices: ambient, background cell, a heat source's power, an emissivity, a material's k, a contact resistance, a mesh level", AddSimulationParameter);
            var addDim = Btn("Add Dimension Parameter", "The dimension selected in the graphics area (double click a feature to show its dimensions, click one). Untried in SOLIDWORKS.", AddDimension);
            addDim.Enabled = host?.Dimensions != null;
            var edit = Btn("Edit Variation…", "How the selected input variable's values are given: Discrete Values, Range with Number, Range with Step, Step Around", EditVariation);
            var combine = Btn("Combine", "The selected input variables (Discrete Values, as many each) vary together: one design point per value, not every combination", () => Note(w.Combine(Selected())));
            var separate = Btn("Separate", "The selected input variables vary on their own again", () => { w.Separate(Selected()); Changed(); });
            var remove = Btn("Remove Parameter", "Removes the selected input variables", RemoveParameter);
            var side = new FlowLayoutPanel { Dock = DockStyle.Right, FlowDirection = FlowDirection.TopDown, Width = 200, Padding = new Padding(4), WrapContents = false };
            side.Controls.AddRange(new Control[] { addSim, addDim, edit, combine, separate, remove });
            side.Controls.Add(new Label
            {
                AutoSize = true, MaximumSize = new Size(190, 0), ForeColor = SystemColors.GrayText,
                Text = "Dimension parameters: each design point's dimensions are set in SOLIDWORKS, the geometry exported and put back as it was (the document isn't saved). Untried in SOLIDWORKS.",
            });
            var inputs = new TabPage("Input Variables");
            inputs.Controls.Add(parameters);
            inputs.Controls.Add(side);

            // the Output Parameters tab
            outputs.ItemCheck += (o, e) => { if (!filling) BeginInvoke((Action)OutputsChanged); };
            var addGoal = new Button { Text = "Add Goal", AutoSize = true };
            addGoal.Click += (o, e) => AddGoal(goalBox.Text);
            var goalRow = new FlowLayoutPanel { Dock = DockStyle.Bottom, Height = 34, Padding = new Padding(2) };
            goalRow.Controls.Add(new Label { Text = "Output or pattern (T_max_*):", AutoSize = true, Padding = new Padding(0, 6, 0, 0) });
            goalRow.Controls.Add(goalBox);
            goalRow.Controls.Add(addGoal);
            var outTab = new TabPage("Output Parameters");
            outTab.Controls.Add(outputs);
            outTab.Controls.Add(new Label
            {
                Dock = DockStyle.Top, Height = 20, ForeColor = SystemColors.GrayText,
                Text = "The goals reported per design point (Scenario tab, Compare): ticked ones, in this order.",
            });
            outTab.Controls.Add(goalRow);

            // the Scenario tab
            grid.CellEndEdit += (o, e) => CommitCell(e.RowIndex, e.ColumnIndex);
            var refresh = Btn("Refresh", "Makes the design points again from the input variables' variations (edits are lost)", () =>
            {
                if (w.Points.Any(p => p.Edited) && Ask("Refresh makes the design points again from the variations: the edited ones (*) are lost.\n\nRefresh?") != DialogResult.Yes) return;
                w.Refresh();
                Changed();
            }, keep: false);
            var addPoint = Btn("Add Design Point", "A design point with the study's values (a dimension: its value when added)", AddPoint, keep: false);
            var delPoints = Btn("Delete Design Points", "Deletes the design points with a selected cell", DeletePoints, keep: false);
            var left = Btn("Move Left", "Moves the selected design point left", () => MovePoint(-1), keep: false);
            var right = Btn("Move Right", "Moves the selected design point right", () => MovePoint(1), keep: false);
            var copy = Btn("Copy", "The table on the clipboard, for a spreadsheet", () => Clipboard.SetText(ScenarioText()), keep: false);
            var scenBar = new FlowLayoutPanel { Dock = DockStyle.Top, Height = 34, Padding = new Padding(2) };
            scenBar.Controls.AddRange(new Control[] { refresh, addPoint, delPoints, left, right, copy });
            var scen = new TabPage("Scenario");
            scen.Controls.Add(grid);
            scen.Controls.Add(scenBar);

            tabs.TabPages.Add(inputs);
            tabs.TabPages.Add(outTab);
            tabs.TabPages.Add(scen);

            var top = new FlowLayoutPanel { Dock = DockStyle.Top, Height = 34, Padding = new Padding(4) };
            top.Controls.Add(new Label { Text = "Name", AutoSize = true, Padding = new Padding(0, 6, 0, 0) });
            nameBox.Text = w.Name;
            nameBox.TextChanged += (o, e) => { if (!filling && nameBox.Text.Trim().Length > 0) { w.Name = nameBox.Text.Trim(); Dirty = true; } };
            top.Controls.Add(nameBox);
            top.Controls.Add(new Label
            {
                AutoSize = true, ForeColor = SystemColors.GrayText, Padding = new Padding(8, 6, 0, 0),
                Text = $"of the study \"{s.Title()}\"; built into cases\\{w.SweepName(s)}",
            });

            var buttons = new FlowLayoutPanel { Dock = DockStyle.Bottom, Height = 36, FlowDirection = FlowDirection.RightToLeft, Padding = new Padding(4) };
            var close = new Button { Text = "Close", AutoSize = true };
            close.Click += (o, e) => Close();
            var save = new Button { Text = "Save", AutoSize = true };
            save.Click += (o, e) => Save();
            build.Click += (o, e) => { if (Save()) host.BuildWhatIf(study, w); };
            run.Click += (o, e) => { if (Save()) host.RunWhatIf(study, w); };
            compare.Click += (o, e) => { if (Save()) host.CompareWhatIf(study, w); };
            tips.SetToolTip(build, "Writes the foamtools sweep (a variant per design point) and builds its cases into the study's cases folder");
            tips.SetToolTip(run, "Builds, pushes the design points to the run host and runs them one after another; results loaded when they end");
            tips.SetToolTip(compare, "The design points' goals side by side with the study's (Compare)");
            build.Enabled = run.Enabled = compare.Enabled = host != null;
            buttons.Controls.AddRange(new Control[] { close, compare, run, build, save });
            CancelButton = close;

            Controls.Add(tabs);
            Controls.Add(problems);
            Controls.Add(buttons);
            Controls.Add(top);
            Dpi.Fit(this);
            Fill();
            Dirty = false;
        }

        void LoadStudy()
        {
            choices = study.LoadChoices();
            facts = study.LoadFacts();
        }

        Button Btn(string text, string tip, Action click, bool keep = true)
        {
            var b = new Button { Text = text, AutoSize = true };
            if (keep) b.MinimumSize = new Size(185, 0);
            tips.SetToolTip(b, tip);
            b.Click += (o, e) =>
            {
                try { click(); }
                catch (Exception ex) { MessageBox.Show(this, ex.Message, "foamtools", MessageBoxButtons.OK, MessageBoxIcon.Warning); }
            };
            return b;
        }

        DialogResult Ask(string text) =>
            MessageBox.Show(this, text, "foamtools", MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2);

        void Note(string problem)
        {
            if (problem != null) MessageBox.Show(this, problem, "foamtools", MessageBoxButtons.OK, MessageBoxIcon.Information);
            else Changed();
        }

        List<int> Selected() => parameters.SelectedIndices.Cast<int>().OrderBy(i => i).ToList();

        void Changed()
        {
            Dirty = true;
            Fill();
        }

        // --- filling ----------------------------------------------------------------

        public void Fill()
        {
            filling = true;
            try
            {
                var sel = Selected();
                parameters.BeginUpdate();
                parameters.Items.Clear();
                foreach (var p in w.Parameters)
                {
                    string unit = p.UnitFor(choices);
                    double? now = p.CurrentIn(choices, facts);
                    var vals = p.Variation.Expand();
                    parameters.Items.Add(new ListViewItem(new[]
                    {
                        p.Text, p.Category, p.Variation.Text + (unit.Length > 0 ? " " + unit : ""), vals.Count.ToString(CultureInfo.InvariantCulture),
                        p.Group > 0 ? p.Group.ToString(CultureInfo.InvariantCulture) : "", now is double v ? Json.Number(v) + (unit.Length > 0 ? " " + unit : "") : "",
                    }) { Tag = p });
                }
                foreach (int i in sel) if (i < parameters.Items.Count) parameters.Items[i].Selected = true;
                parameters.EndUpdate();

                var candidates = choices.AllGoals.Concat(w.Outputs).Concat(StudyOutputs()).Distinct().ToList();
                outputs.Items.Clear();
                foreach (string g in w.Outputs) outputs.Items.Add(g, true);
                foreach (string g in candidates.Where(g => !w.Outputs.Contains(g))) outputs.Items.Add(g, false);

                FillGrid();
                var list = w.Problems(choices, facts, File.Exists(study.Config) ? File.ReadAllText(study.Config, Encoding.UTF8) : "", study);
                if (!File.Exists(study.Config)) list.Insert(0, "the study has no config yet: 1 Geometry renders it");
                problems.Text = list.Count == 0
                    ? $"{w.Points.Count} design point{(w.Points.Count == 1 ? "" : "s")}: Build writes the sweep and builds them; Run queues them on the run host."
                    : string.Join(Environment.NewLine, list.Take(3)) + (list.Count > 3 ? $" (and {list.Count - 3} more)" : "");
                problems.ForeColor = list.Count == 0 ? SystemColors.ControlText : Color.Firebrick;
                build.Enabled = run.Enabled = host != null && list.Count == 0;
            }
            finally { filling = false; }
        }

        /// <summary>The study's outputs (its results.json, if read), offered as output parameters.</summary>
        IEnumerable<string> StudyOutputs()
        {
            try
            {
                var r = File.Exists(study.ResultsPath) ? Results.Load(study.ResultsPath, choices) : null;
                return r == null ? Enumerable.Empty<string>() : r.Rows.Where(x => !x.IsEquation).Select(x => x.Name).ToList();
            }
            catch (Exception) { return Enumerable.Empty<string>(); }
        }

        /// <summary>The design points' results, read from each case's results.json.</summary>
        List<Results> PointResults()
        {
            var list = new List<Results>();
            for (int k = 0; k < w.Points.Count; k++)
            {
                string path = Path.Combine(w.CaseDir(study, k), "results.json");
                try { list.Add(File.Exists(path) ? Results.Load(path, choices) : null); }
                catch (Exception) { list.Add(null); }
            }
            return list;
        }

        void FillGrid()
        {
            grid.Columns.Clear();
            grid.Rows.Clear();
            grid.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = "", Width = 250, ReadOnly = true, SortMode = DataGridViewColumnSortMode.NotSortable });
            grid.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = "Unit", Width = 60, ReadOnly = true, SortMode = DataGridViewColumnSortMode.NotSortable });
            for (int k = 0; k < w.Points.Count; k++)
                grid.Columns.Add(new DataGridViewTextBoxColumn
                {
                    HeaderText = w.PointTitle(k) + (w.Points[k].Edited ? " *" : ""), Width = 110, SortMode = DataGridViewColumnSortMode.NotSortable,
                    DefaultCellStyle = { Alignment = DataGridViewContentAlignment.MiddleRight },
                });
            var bold = new Font(grid.Font, FontStyle.Bold);
            for (int i = 0; i < w.Parameters.Count; i++)
            {
                var cells = new List<object> { w.Parameters[i].Text, w.Parameters[i].UnitFor(choices) };
                cells.AddRange(w.Points.Select(p => (object)Json.Number(p.Values[i])));
                int r = grid.Rows.Add(cells.ToArray());
                grid.Rows[r].Tag = i;
            }
            var res = PointResults();
            var names = new List<string>();
            foreach (var rr in res.Where(x => x != null))
                foreach (var row in rr.Ordered(w.Outputs))
                    if ((row.IsEquation || Results.IsGoal(row.Name, w.Outputs)) && !names.Contains(row.Name)) names.Add(row.Name);
            if (names.Count == 0) names.AddRange(w.Outputs);
            foreach (string n in names)
            {
                var cells = new List<object> { n, "" };
                string unit = "";
                for (int k = 0; k < w.Points.Count; k++)
                {
                    var hit = res[k]?.Rows.FirstOrDefault(x => x.Name == n);
                    if (hit != null && unit.Length == 0) unit = hit.UnitText;
                    cells.Add(hit == null ? "" : hit.Error != null ? "error" : hit.ValueText);
                }
                cells[1] = unit;
                int r = grid.Rows.Add(cells.ToArray());
                grid.Rows[r].Tag = "output";
                grid.Rows[r].ReadOnly = true;
                grid.Rows[r].DefaultCellStyle.BackColor = SystemColors.Control;
            }
            var status = new List<object> { "Status", "" };
            for (int k = 0; k < w.Points.Count; k++) status.Add(w.PointState(study, k));
            int sr = grid.Rows.Add(status.ToArray());
            grid.Rows[sr].Tag = "status";
            grid.Rows[sr].ReadOnly = true;
            grid.Rows[sr].DefaultCellStyle.BackColor = SystemColors.Control;
            grid.Rows[sr].DefaultCellStyle.Font = bold;
        }

        /// <summary>A design point's value typed into the Scenario tab: taken (the point marked
        /// edited) if it reads as a number, else put back.</summary>
        public void CommitCell(int row, int col)
        {
            if (filling || row < 0 || col < 2 || row >= grid.Rows.Count || !(grid.Rows[row].Tag is int i)) return;
            int k = col - 2;
            if (k >= w.Points.Count) return;
            string text = Convert.ToString(grid.Rows[row].Cells[col].Value, CultureInfo.InvariantCulture)?.Trim() ?? "";
            if (double.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out double v) && !double.IsNaN(v) && !double.IsInfinity(v))
            {
                if (v != w.Points[k].Values[i])
                {
                    w.Points[k].Values[i] = v;
                    w.Points[k].Edited = true;
                    BeginInvokeOrNow(Changed);
                }
                return;
            }
            BeginInvokeOrNow(Fill);
        }

        /// <summary>The grid can't be refilled inside its own edit event: after it, if shown.</summary>
        void BeginInvokeOrNow(Action a)
        {
            if (IsHandleCreated) BeginInvoke(a);
            else a();
        }

        public string ScenarioText()
        {
            var sb = new StringBuilder();
            for (int c = 0; c < grid.Columns.Count; c++) sb.Append(c > 0 ? "\t" : "").Append(grid.Columns[c].HeaderText);
            sb.Append('\n');
            foreach (DataGridViewRow r in grid.Rows)
            {
                for (int c = 0; c < grid.Columns.Count; c++) sb.Append(c > 0 ? "\t" : "").Append(Convert.ToString(r.Cells[c].Value, CultureInfo.InvariantCulture));
                sb.Append('\n');
            }
            return sb.ToString();
        }

        // --- input variables --------------------------------------------------------

        void AddSimulationParameter()
        {
            var offered = w.Offered(choices, facts);
            if (offered.Count == 0) { MessageBox.Show(this, "Every setting the study offers is an input variable already.", "foamtools"); return; }
            using (var dlg = new Form
            {
                Text = "Add Simulation Parameter", Width = 520, Height = 460, StartPosition = FormStartPosition.CenterParent,
                MinimizeBox = false, MaximizeBox = false, ShowInTaskbar = false,
            })
            {
                var box = new ListBox { Dock = DockStyle.Fill, SelectionMode = SelectionMode.MultiExtended, IntegralHeight = false };
                foreach (var p in offered)
                {
                    string unit = p.UnitFor(choices);
                    double? now = p.CurrentIn(choices, facts);
                    box.Items.Add(new Offer { P = p, Text = $"{p.Category}: {p.Text}" + (now is double v ? $" (now {Json.Number(v)}{(unit.Length > 0 ? " " + unit : "")})" : "") });
                }
                box.DoubleClick += (o, e) => dlg.DialogResult = DialogResult.OK;
                var bar = new FlowLayoutPanel { Dock = DockStyle.Bottom, Height = 36, FlowDirection = FlowDirection.RightToLeft, Padding = new Padding(4) };
                var ok = new Button { Text = "Add", DialogResult = DialogResult.OK, AutoSize = true };
                var cancel = new Button { Text = "Cancel", DialogResult = DialogResult.Cancel, AutoSize = true };
                bar.Controls.Add(cancel);
                bar.Controls.Add(ok);
                dlg.Controls.Add(box);
                dlg.Controls.Add(new Label
                {
                    Dock = DockStyle.Top, Height = 34, ForeColor = SystemColors.GrayText,
                    Text = "Materials: the study's own (Material page); a library or CAD material's k varies once it is one of them.",
                });
                dlg.Controls.Add(bar);
                dlg.AcceptButton = ok;
                dlg.CancelButton = cancel;
                Dpi.Fit(dlg);
                if (dlg.ShowDialog(this) != DialogResult.OK) return;
                foreach (Offer o in box.SelectedItems) w.Add(o.P, choices, facts);
            }
            Changed();
            if (w.Parameters.Count > 0) EditVariation(w.Parameters.Count - 1);
        }

        sealed class Offer
        {
            public WhatIfParameter P;
            public string Text;
            public override string ToString() => Text;
        }

        /// <summary>Adds an input variable (the checker's way in; the button's after its list).</summary>
        public void AddParameter(WhatIfParameter p)
        {
            w.Add(p, choices, facts);
            Changed();
        }

        void AddDimension()
        {
            var dims = host?.Dimensions;
            if (dims == null) return;
            var p = dims.Picked(out string problem);
            if (p == null) { MessageBox.Show(this, problem ?? "Select a dimension in the graphics area first.", "foamtools"); return; }
            if (w.Parameters.Any(p.Same)) { MessageBox.Show(this, p.Text + " is an input variable already.", "foamtools"); return; }
            if (p.Current is double v) p.Variation = new Variation { Values = { v } };
            w.Add(p, choices, facts);
            Changed();
            EditVariation(w.Parameters.Count - 1);
        }

        void RemoveParameter()
        {
            var sel = Selected();
            if (sel.Count == 0) return;
            foreach (int i in sel.OrderByDescending(i => i)) w.Remove(i);
            Changed();
        }

        void EditVariation()
        {
            var sel = Selected();
            if (sel.Count == 1) EditVariation(sel[0]);
        }

        /// <summary>Sets an input variable's variation (the checker's way in).</summary>
        public void SetVariation(int i, Variation v)
        {
            w.Parameters[i].Variation = v;
            if (w.Parameters[i].Group > 0 && (v.Type != Variation.Discrete
                || w.Parameters.Any(o => o.Group == w.Parameters[i].Group && o.Variation.Values.Count != v.Values.Count)))
                w.Parameters[i].Group = 0;  // no longer fits its group
            if (!w.Points.Any(p => p.Edited)) w.Refresh();
            Changed();
        }

        void EditVariation(int i)
        {
            var p = w.Parameters[i];
            var v = VariationDialog.Edit(this, p.Text, p.UnitFor(choices), p.Variation);
            if (v == null) return;
            if (w.Points.Any(x => x.Edited) && Ask("The design points were edited (*). Make them again from the variations (Refresh)?") == DialogResult.Yes)
                foreach (var pt in w.Points) pt.Edited = false;
            SetVariation(i, v);
        }

        // --- output parameters ------------------------------------------------------

        void OutputsChanged()
        {
            if (filling) return;
            w.Outputs = outputs.CheckedItems.Cast<string>().ToList();
            Changed();
        }

        public void AddGoal(string text)
        {
            text = (text ?? "").Trim();
            if (text.Length == 0 || w.Outputs.Contains(text)) return;
            w.Outputs.Add(text);
            goalBox.Text = "";
            Changed();
        }

        // --- design points ----------------------------------------------------------

        /// <summary>A design point with the study's values (or the last point's where it has none).</summary>
        public void AddPoint()
        {
            var pt = new DesignPoint();
            for (int i = 0; i < w.Parameters.Count; i++)
            {
                double? v = w.Parameters[i].CurrentIn(choices, facts);
                pt.Values.Add(v ?? (w.Points.Count > 0 ? w.Points.Last().Values[i] : w.Parameters[i].Variation.Expand().DefaultIfEmpty(0).First()));
            }
            pt.Edited = true;
            w.Points.Add(pt);
            Changed();
        }

        List<int> SelectedPoints() =>
            grid.SelectedCells.Cast<DataGridViewCell>().Select(c => c.ColumnIndex - 2).Where(k => k >= 0 && k < w.Points.Count).Distinct().OrderBy(k => k).ToList();

        void DeletePoints()
        {
            var ks = SelectedPoints();
            if (ks.Count == 0) return;
            foreach (int k in ks.OrderByDescending(k => k)) w.Points.RemoveAt(k);
            foreach (var p in w.Points) p.Edited = true;  // no longer the variations' set
            Changed();
        }

        void MovePoint(int by)
        {
            var ks = SelectedPoints();
            if (ks.Count != 1) return;
            int k = ks[0], to = k + by;
            if (to < 0 || to >= w.Points.Count) return;
            var p = w.Points[k];
            w.Points.RemoveAt(k);
            w.Points.Insert(to, p);
            p.Edited = true;
            Changed();
            grid.CurrentCell = grid.Rows[0].Cells[to + 2];
        }

        // --- saving -----------------------------------------------------------------

        public bool Save()
        {
            try
            {
                w.Save(study);
                Dirty = false;
                host?.WhatIfChanged(study);
                return true;
            }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException)
            {
                MessageBox.Show(this, "Can't save the What If: " + ex.Message, "foamtools", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return false;
            }
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            base.OnFormClosing(e);
            if (!Dirty || e.CloseReason != CloseReason.UserClosing) return;
            var answer = MessageBox.Show(this, $"Save the What If \"{w.Name}\"?", "foamtools", MessageBoxButtons.YesNoCancel, MessageBoxIcon.Question);
            if (answer == DialogResult.Cancel || (answer == DialogResult.Yes && !Save())) e.Cancel = true;
        }
    }

    /// <summary>Edit Variation: Discrete Values, Range with Number, Range with Step or Step
    /// Around, with the values it gives shown as they're typed.</summary>
    public sealed class VariationDialog : Form
    {
        readonly ComboBox type = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Width = 200 };
        readonly TextBox values = new TextBox { Width = 300 };
        readonly TextBox min = new TextBox { Width = 90 }, max = new TextBox { Width = 90 }, step = new TextBox { Width = 90 }, basic = new TextBox { Width = 90 };
        readonly NumericUpDown number = new NumericUpDown { Minimum = 1, Maximum = 1000, Width = 70 };
        readonly NumericUpDown negative = new NumericUpDown { Minimum = 0, Maximum = 500, Width = 70 }, positive = new NumericUpDown { Minimum = 0, Maximum = 500, Width = 70 };
        readonly Label preview = new Label { AutoSize = true, MaximumSize = new Size(420, 0), ForeColor = SystemColors.GrayText };
        readonly TableLayoutPanel table = new TableLayoutPanel { AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, ColumnCount = 2, Location = new Point(10, 10) };
        readonly Dictionary<Control, Label> labels = new Dictionary<Control, Label>();
        readonly Button ok = new Button { Text = "OK", DialogResult = DialogResult.OK, AutoSize = true };

        public VariationDialog(string what, string unit, Variation v)
        {
            Text = "Edit Variation: " + what;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = MinimizeBox = false;
            ShowInTaskbar = false;
            StartPosition = FormStartPosition.CenterParent;
            foreach (string n in Variation.Names) type.Items.Add(n);
            type.SelectedIndex = Math.Max(0, Array.IndexOf(Variation.Types, v.Type));
            string F(double x) => Json.Number(x);
            values.Text = string.Join(", ", v.Values.Select(F));
            min.Text = F(v.Min); max.Text = F(v.Max); step.Text = F(v.Step); basic.Text = F(v.Basic);
            number.Value = Math.Max(1, Math.Min(1000, v.Number));
            negative.Value = Math.Max(0, Math.Min(500, v.Negative));
            positive.Value = Math.Max(0, Math.Min(500, v.Positive));
            string u = unit.Length > 0 ? " (" + unit + ")" : "";
            Row("Variation", type);
            Row("Values" + u, values);
            Row("Min" + u, min);
            Row("Max" + u, max);
            Row("Number of values", number);
            Row("Basic value" + u, basic);
            Row("Steps below", negative);
            Row("Steps above", positive);
            Row("Step" + u, step);
            table.Controls.Add(preview);
            table.SetColumnSpan(preview, 2);
            var cancel = new Button { Text = "Cancel", DialogResult = DialogResult.Cancel, AutoSize = true };
            var bar = new FlowLayoutPanel { AutoSize = true, FlowDirection = FlowDirection.RightToLeft, Anchor = AnchorStyles.Right };
            bar.Controls.Add(cancel);
            bar.Controls.Add(ok);
            table.Controls.Add(bar);
            table.SetColumnSpan(bar, 2);
            AcceptButton = ok;
            CancelButton = cancel;
            Controls.Add(table);
            foreach (Control c in new Control[] { type, values, min, max, step, basic, number, negative, positive })
                c.TextChanged += (o, e) => Show();
            type.SelectedIndexChanged += (o, e) => Show();
            Dpi.Fit(this);
            Show();
        }

        protected override void OnLoad(EventArgs e)
        {
            base.OnLoad(e);
            Size want = table.GetPreferredSize(Size.Empty);
            ClientSize = new Size(want.Width + 2 * table.Left, want.Height + 2 * table.Top);
        }

        void Row(string text, Control c)
        {
            var l = new Label { Text = text, AutoSize = true, Anchor = AnchorStyles.Left };
            labels[c] = l;
            table.Controls.Add(l);
            table.Controls.Add(c);
        }

        static double? D(TextBox t) =>
            double.TryParse(t.Text.Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out double x) && !double.IsNaN(x) && !double.IsInfinity(x) ? x : (double?)null;

        /// <summary>The variation as typed, or null and why not.</summary>
        public Variation Result(out string problem)
        {
            problem = null;
            var v = new Variation { Type = Variation.Types[Math.Max(0, type.SelectedIndex)] };
            switch (v.Type)
            {
                case Variation.Discrete:
                    v.Values = Variation.ParseList(values.Text);
                    if (v.Values == null) { problem = "values: numbers, with commas between"; return null; }
                    break;
                case Variation.RangeNumber:
                    if (!(D(min) is double a) || !(D(max) is double b)) { problem = "min and max: numbers"; return null; }
                    v.Min = a; v.Max = b; v.Number = (int)number.Value;
                    break;
                case Variation.RangeStep:
                    if (!(D(min) is double a2) || !(D(max) is double b2) || !(D(step) is double s2)) { problem = "min, max and step: numbers"; return null; }
                    if (s2 <= 0 || b2 < a2) { problem = "the step above 0, max at or above min"; return null; }
                    v.Min = a2; v.Max = b2; v.Step = s2;
                    break;
                default:
                    if (!(D(basic) is double c) || !(D(step) is double s3)) { problem = "basic value and step: numbers"; return null; }
                    if (s3 <= 0) { problem = "the step above 0"; return null; }
                    v.Basic = c; v.Step = s3; v.Negative = (int)negative.Value; v.Positive = (int)positive.Value;
                    break;
            }
            if (v.Expand().Count == 0) { problem = "no values"; return null; }
            return v;
        }

        new void Show()
        {
            string t = Variation.Types[Math.Max(0, type.SelectedIndex)];
            void Vis(Control c, bool on) { c.Visible = on; labels[c].Visible = on; }
            Vis(values, t == Variation.Discrete);
            Vis(min, t == Variation.RangeNumber || t == Variation.RangeStep);
            Vis(max, t == Variation.RangeNumber || t == Variation.RangeStep);
            Vis(number, t == Variation.RangeNumber);
            Vis(basic, t == Variation.StepAround);
            Vis(negative, t == Variation.StepAround);
            Vis(positive, t == Variation.StepAround);
            Vis(step, t == Variation.RangeStep || t == Variation.StepAround);
            var v = Result(out string problem);
            preview.Text = v == null ? problem : "Values: " + string.Join(", ", v.Expand().Take(20).Select(Json.Number)) + (v.Expand().Count > 20 ? " …" : "");
            preview.ForeColor = v == null ? Color.Firebrick : SystemColors.GrayText;
            ok.Enabled = v != null;
        }

        /// <summary>The dialog; the new variation, or null if cancelled.</summary>
        public static Variation Edit(IWin32Window owner, string what, string unit, Variation v)
        {
            using (var dlg = new VariationDialog(what, unit, v))
                return dlg.ShowDialog(owner) == DialogResult.OK ? dlg.Result(out _) : null;
        }
    }
}
