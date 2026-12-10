using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows.Forms;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>What the Compare window asks of the task pane: fetch and read results.</summary>
    public interface ICompareHost
    {
        /// <summary>Pulls what isn't here and runs `foamtools results` for each column without
        /// results; <paramref name="done"/> on the UI thread once it ends (whether or not all did).</summary>
        void UpdateResults(IList<CompareColumn> columns, Action done);
    }

    /// <summary>
    /// Flow Simulation's Compare: the goals of several studies (or a What If's design points,
    /// a sweep's cases) side by side. Projects to compare on the left, ticked; one of them the
    /// reference ("Delta to this"): the others show their difference from it beside each
    /// value. Temperatures in °C, differences in K. Highlight min/max marks each row's lowest
    /// (blue) and highest (red) value. Copy and Save CSV as the goal table.
    /// </summary>
    public sealed class CompareForm : Form
    {
        readonly Study study;
        readonly ICompareHost host;
        readonly IList<string> goals;
        readonly List<CompareColumn> all = new List<CompareColumn>();
        readonly CheckedListBox projects = new CheckedListBox { Dock = DockStyle.Fill, CheckOnClick = true, HorizontalScrollbar = true, IntegralHeight = false };
        readonly ComboBox reference = new ComboBox { Dock = DockStyle.Top, DropDownStyle = ComboBoxStyle.DropDownList };
        readonly CheckBox highlight = new CheckBox { Text = "Highlight min/max", AutoSize = true, Dock = DockStyle.Bottom };
        readonly ListView list = new ListView { Dock = DockStyle.Fill, View = View.Details, FullRowSelect = true, GridLines = true, HideSelection = false };
        readonly Label head = new Label { Dock = DockStyle.Top, AutoSize = false, Height = 40, Padding = new Padding(4) };
        readonly Button update = new Button { Text = "Update results", AutoSize = true };
        readonly ToolTip tips = new ToolTip();
        List<CompareColumn> shown = new List<CompareColumn>();
        List<CompareRow> rows = new List<CompareRow>();
        int refIndex = -1;
        bool filling;

        /// <summary>The ticked columns, in the list's order.</summary>
        public IList<CompareColumn> Columns => shown;
        public IList<CompareRow> Rows => rows;
        public int ReferenceIndex => refIndex;
        public ListView Grid => list;
        public CheckedListBox Projects => projects;
        public string HeadText => head.Text;
        public string TableText => Compare.Table(shown, refIndex, rows);

        /// <param name="any">a study of the configuration (its studies and their sweeps are offered)</param>
        /// <param name="pick">keys of the columns ticked at first (null: every study's)</param>
        /// <param name="referenceKey">the reference column (null: the first ticked)</param>
        /// <param name="goals">the goals listed first (a What If's output parameters); null: the studies'</param>
        public CompareForm(Study any, ICompareHost host, IList<string> pick = null, string referenceKey = null, IList<string> goals = null)
        {
            study = any;
            this.host = host;
            this.goals = goals;
            Text = "foamtools: compare" + (any.Configuration.Length > 0 ? " (" + any.Configuration + ")" : "");
            Width = 1000;
            Height = 620;
            StartPosition = FormStartPosition.CenterScreen;

            all.AddRange(Compare.Available(any));
            foreach (var c in all) Compare.Load(c);
            var picked = pick ?? all.Where(c => c.SweepDir == null).Select(c => c.Key).ToList();
            filling = true;
            foreach (var c in all) projects.Items.Add(c, picked.Contains(c.Key));
            filling = false;
            projects.ItemCheck += (o, e) => { if (!filling) BeginInvoke((Action)(() => Fill(Key(reference.SelectedItem)))); };
            reference.SelectedIndexChanged += (o, e) => { if (!filling) Fill(Key(reference.SelectedItem)); };
            highlight.CheckedChanged += (o, e) => Fill(Key(reference.SelectedItem));

            var left = new Panel { Dock = DockStyle.Fill, Padding = new Padding(4) };
            var add = new Button { Text = "Add sweep folder…", Height = 28, Dock = DockStyle.Bottom };
            add.Click += (o, e) => AddSweep();
            var others = new Button { Text = "Add other configurations", Height = 28, Dock = DockStyle.Bottom };
            others.Click += (o, e) => Try(() => Note(AddStudies(Path.GetDirectoryName(study.ConfigurationFolder)), "other configurations of this document"));
            var folder = new Button { Text = "Add studies from a folder…", Height = 28, Dock = DockStyle.Bottom };
            folder.Click += (o, e) => AddStudiesFrom();
            tips.SetToolTip(others, "The studies of this document's other configurations (and their What If design points), unticked");
            tips.SetToolTip(folder, "Another document's foamtools folder (<document>.foamtools), a configuration's folder in it, or one study's folder");
            left.Controls.Add(projects);
            left.Controls.Add(new Label { Text = "Projects to compare", Dock = DockStyle.Top, Height = 20 });
            left.Controls.Add(add);
            left.Controls.Add(folder);
            left.Controls.Add(others);
            var refPanel = new Panel { Dock = DockStyle.Bottom, Height = 76, Padding = new Padding(0, 4, 0, 0) };
            refPanel.Controls.Add(highlight);
            refPanel.Controls.Add(reference);
            refPanel.Controls.Add(new Label { Text = "Reference (delta to this)", Dock = DockStyle.Top, Height = 20 });
            left.Controls.Add(refPanel);

            split = new SplitContainer { Dock = DockStyle.Fill, FixedPanel = FixedPanel.Panel1 };
            split.Panel1.Controls.Add(left);
            split.Panel2.Controls.Add(list);
            split.Panel2.Controls.Add(head);

            var buttons = new FlowLayoutPanel { Dock = DockStyle.Bottom, Height = 36, FlowDirection = FlowDirection.RightToLeft, Padding = new Padding(4) };
            var close = new Button { Text = "Close", AutoSize = true };
            close.Click += (o, e) => Close();
            var copy = new Button { Text = "Copy table", AutoSize = true };
            copy.Click += (o, e) => { if (shown.Count > 0) Clipboard.SetText(TableText); };
            var save = new Button { Text = "Save CSV…", AutoSize = true };
            save.Click += (o, e) => SaveCsv();
            var reload = new Button { Text = "Reload", AutoSize = true };
            reload.Click += (o, e) => Reload();
            update.Click += (o, e) => UpdateResults();
            update.Enabled = host != null;
            tips.SetToolTip(update, "Pulls the ticked cases that have no results here from the run host, then reads them (foamtools results)");
            buttons.Controls.AddRange(new Control[] { close, copy, save, reload, update });
            CancelButton = close;
            Controls.Add(split);
            Controls.Add(buttons);
            Dpi.Fit(this);
            Fill(referenceKey);
        }

        readonly SplitContainer split;

        /// <summary>The list a third of the window, once it has its size (set before, it is clamped).</summary>
        protected override void OnLoad(EventArgs e)
        {
            base.OnLoad(e);
            split.SplitterDistance = Math.Max(split.Panel1MinSize, ClientSize.Width * 3 / 10);
        }

        static string Key(object item) => (item as CompareColumn)?.Key;

        /// <summary>Ticks a column (by key) or unticks it; false if there's no such column.</summary>
        public bool SetChecked(string key, bool on)
        {
            int i = all.FindIndex(c => c.Key == key);
            if (i < 0) return false;
            filling = true;
            projects.SetItemChecked(i, on);
            filling = false;
            Fill(Key(reference.SelectedItem));
            return true;
        }

        public bool SetReference(string key)
        {
            int i = shown.FindIndex(c => c.Key == key);
            if (i < 0) return false;
            reference.SelectedIndex = i;  // fills again
            return true;
        }

        /// <summary>Reads every column's results again (after a pull outside the window).</summary>
        public void Reload()
        {
            foreach (var c in all) Compare.Load(c);
            Fill(Key(reference.SelectedItem));
        }

        /// <summary>Adds a sweep folder's cases (one with study.json, from `foamtools study sweep`).</summary>
        void AddSweep()
        {
            using (var dlg = new FolderBrowserDialog { Description = "A sweep folder (with study.json), from foamtools study sweep", SelectedPath = study.CasesDir })
            {
                if (dlg.ShowDialog(this) != DialogResult.OK) return;
                try { AddSweep(dlg.SelectedPath); }
                catch (Exception ex) { MessageBox.Show(this, ex.Message, "foamtools", MessageBoxButtons.OK, MessageBoxIcon.Warning); }
            }
        }

        void Try(Action a)
        {
            try { a(); }
            catch (Exception ex) when (ex is IOException || ex is InvalidDataException || ex is ArgumentException || ex is UnauthorizedAccessException)
            {
                MessageBox.Show(this, ex.Message, "foamtools", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }

        void Note(int added, string what)
        {
            if (added == 0) MessageBox.Show(this, $"No studies to add from the {what} (none with choices, or all listed already).", "foamtools");
        }

        void AddStudiesFrom()
        {
            using (var dlg = new FolderBrowserDialog
            {
                Description = "A document's foamtools folder (<document>.foamtools), a configuration's folder in it, or a study's folder",
                SelectedPath = Path.GetDirectoryName(Path.GetDirectoryName(study.ConfigurationFolder)),
            })
            {
                if (dlg.ShowDialog(this) != DialogResult.OK) return;
                Try(() => Note(AddStudies(dlg.SelectedPath), "folder"));
            }
        }

        /// <summary>Adds the studies a folder holds (other configurations' or documents': see
        /// <see cref="Compare.StudiesIn"/>), unticked; the number added.</summary>
        public int AddStudies(string folder)
        {
            var cols = Compare.OtherColumns(folder, study);
            int added = 0;
            filling = true;
            foreach (var c in cols)
            {
                if (all.Any(x => x.Key == c.Key)) continue;
                Compare.Load(c);
                all.Add(c);
                projects.Items.Add(c, false);
                added++;
            }
            filling = false;
            Fill(Key(reference.SelectedItem));
            return added;
        }

        /// <summary>Adds (and ticks) a sweep folder's cases; the number added.</summary>
        public int AddSweep(string folder)
        {
            if (!File.Exists(Path.Combine(folder, "study.json"))) throw new InvalidDataException(folder + ": no study.json here (not a sweep folder)");
            var cols = Compare.SweepColumns(folder, study);
            int added = 0;
            filling = true;
            foreach (var c in cols)
            {
                if (all.Any(x => x.Key == c.Key)) continue;
                Compare.Load(c);
                all.Add(c);
                projects.Items.Add(c, true);
                added++;
            }
            filling = false;
            Fill(Key(reference.SelectedItem));
            return added;
        }

        void Fill(string referenceKey)
        {
            filling = true;
            try
            {
                shown = new List<CompareColumn>();
                for (int i = 0; i < projects.Items.Count; i++)
                    if (projects.GetItemChecked(i)) shown.Add((CompareColumn)projects.Items[i]);
                projects.Invalidate();  // each column's state, drawn from ToString
                reference.Items.Clear();
                foreach (var c in shown) reference.Items.Add(c);
                refIndex = shown.FindIndex(c => c.Key == referenceKey);
                if (refIndex < 0 && shown.Count > 0) refIndex = Math.Max(0, shown.FindIndex(c => c.Results != null));
                if (refIndex >= 0) reference.SelectedIndex = refIndex;
                rows = Compare.Rows(shown, goals);
                FillList();
            }
            finally { filling = false; }
        }

        void FillList()
        {
            list.BeginUpdate();
            try
            {
                list.Items.Clear();
                list.Columns.Clear();
                list.Columns.Add("Goal", 210);
                list.Columns.Add("Unit", 60);
                for (int i = 0; i < shown.Count; i++)
                {
                    list.Columns.Add(shown[i].Title + (i == refIndex ? " (reference)" : ""), 110, HorizontalAlignment.Right);
                    if (i != refIndex) list.Columns.Add("Δ", 70, HorizontalAlignment.Right);
                }
                foreach (var r in rows)
                {
                    var cells = new List<string> { r.Name, r.IsTemperature ? "°C (Δ K)" : r.UnitText };
                    for (int i = 0; i < shown.Count; i++)
                    {
                        cells.Add(Compare.ValueText(r, i));
                        if (i != refIndex) cells.Add(Compare.DeltaText(r, i, refIndex));
                    }
                    var item = new ListViewItem(cells.ToArray()) { Tag = r, UseItemStyleForSubItems = false };
                    if (r.Goal || r.Equation)
                        foreach (ListViewItem.ListViewSubItem s in item.SubItems) s.Font = new Font(list.Font, FontStyle.Bold);
                    if (highlight.Checked && !r.Balance) Highlight(item, r);
                    list.Items.Add(item);
                }
            }
            finally { list.EndUpdate(); }

            var missing = shown.Where(c => c.Results == null).Select(c => $"{c.Title}: {c.Problem}").ToList();
            var open = shown.Where(c => c.Results != null && (c.Results.Finished == false || !c.Results.Closed)).Select(c => $"{c.Title}: {c.State}").ToList();
            var bits = new List<string>();
            if (shown.Count == 0) bits.Add("Tick the studies or cases to compare (left).");
            else bits.Add($"{shown.Count} compared; reference {(refIndex >= 0 ? shown[refIndex].Title : "none")}; goals in bold, first.");
            if (missing.Count > 0) bits.Add("No results: " + string.Join("; ", missing));
            if (open.Count > 0) bits.Add(string.Join("; ", open));
            head.Text = string.Join(Environment.NewLine, bits);
            head.ForeColor = missing.Count > 0 || open.Count > 0 ? Color.Firebrick : SystemColors.ControlText;
            update.Enabled = host != null && shown.Any(c => c.Results == null);
        }

        void Highlight(ListViewItem item, CompareRow r)
        {
            var have = Enumerable.Range(0, shown.Count).Where(i => r.Values[i] != null).ToList();
            if (have.Count < 2) return;
            double lo = have.Min(i => r.Values[i].Value), hi = have.Max(i => r.Values[i].Value);
            if (lo == hi) return;
            int cell = 2;
            for (int i = 0; i < shown.Count; i++)
            {
                if (r.Values[i] is double v)
                {
                    if (v == lo) item.SubItems[cell].BackColor = Color.FromArgb(210, 225, 255);
                    if (v == hi) item.SubItems[cell].BackColor = Color.FromArgb(255, 215, 210);
                }
                cell += i == refIndex ? 1 : 2;
            }
        }

        /// <summary>Update results: the host pulls and reads the ticked columns without results.</summary>
        public void UpdateResults()
        {
            if (host == null) return;
            var want = shown.Where(c => c.Results == null).ToList();
            if (want.Count == 0) return;
            update.Enabled = false;
            host.UpdateResults(want, () =>
            {
                if (IsDisposed) return;
                Reload();
            });
        }

        void SaveCsv()
        {
            if (shown.Count == 0) return;
            using (var dlg = new SaveFileDialog
            {
                Filter = "CSV (*.csv)|*.csv", FileName = "compare.csv", InitialDirectory = study.Folder,
            })
            {
                if (dlg.ShowDialog(this) != DialogResult.OK) return;
                File.WriteAllText(dlg.FileName, Compare.Csv(TableText), new UTF8Encoding(false));
            }
        }
    }
}
