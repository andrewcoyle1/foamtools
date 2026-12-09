using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows.Forms;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// The goal table (Flow Simulation's): a finished case's outputs, goals ticked and
    /// first, temperatures in °C, the change over the last write interval and the energy
    /// balance. Ticking an output makes it a goal (saved in the choices; the study tree
    /// lists goals with their values). Copy puts the table on the clipboard for a
    /// spreadsheet; Save writes it as CSV. A second tab shows the cut plots (the planes'
    /// temperatures, drawn by `results --json`), one at a time.
    /// </summary>
    public sealed class ResultsForm : Form
    {
        readonly Study study;
        readonly Label head = new Label { Dock = DockStyle.Top, AutoSize = false, Height = 54, Padding = new Padding(4) };
        readonly ListView list = new ListView
        {
            Dock = DockStyle.Fill, View = View.Details, CheckBoxes = true, FullRowSelect = true,
            GridLines = true, HideSelection = false,
        };
        readonly ComboBox planes = new ComboBox { Dock = DockStyle.Top, DropDownStyle = ComboBoxStyle.DropDownList };
        readonly PictureBox picture = new PictureBox { Dock = DockStyle.Fill, SizeMode = PictureBoxSizeMode.Zoom, BackColor = Color.White };
        readonly Label noPlots = new Label
        {
            Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter, ForeColor = SystemColors.GrayText,
            Text = "No cut plots: the study's choices have \"plots\": false, or the case was built before they came (cht-steady 0.19.0).",
        };
        Results results;
        Choices choices;
        bool filling, shown;

        protected override void OnShown(EventArgs e)
        {
            shown = true;
            base.OnShown(e);
        }

        public ResultsForm(Study study)
        {
            this.study = study;
            Text = "foamtools results: " + study.Configuration;
            Width = 720;
            Height = 560;
            StartPosition = FormStartPosition.CenterScreen;
            list.Columns.Add("Output", 230);
            list.Columns.Add("Value", 90, HorizontalAlignment.Right);
            list.Columns.Add("Unit", 45);
            list.Columns.Add("Change", 110, HorizontalAlignment.Right);
            list.Columns.Add("Where", 200);
            // the list reports its ticks again while its window is made: only a click after that counts
            list.ItemChecked += (o, e) => { if (!filling && shown) GoalChanged(e.Item); };

            var buttons = new FlowLayoutPanel { Dock = DockStyle.Bottom, Height = 36, FlowDirection = FlowDirection.RightToLeft, Padding = new Padding(4) };
            var close = new Button { Text = "Close", AutoSize = true };
            close.Click += (o, e) => Close();
            var copy = new Button { Text = "Copy table", AutoSize = true };
            copy.Click += (o, e) => { if (results != null) Clipboard.SetText(results.Table(choices.AllGoals)); };
            var save = new Button { Text = "Save CSV…", AutoSize = true };
            save.Click += (o, e) => SaveCsv();
            var reload = new Button { Text = "Reload", AutoSize = true };
            reload.Click += (o, e) => Reload();
            buttons.Controls.AddRange(new Control[] { close, copy, save, reload });
            var tip = new Label
            {
                Dock = DockStyle.Bottom, AutoSize = false, Height = 20, Padding = new Padding(4, 2, 4, 2),
                Text = "Tick an output to make it a goal (listed first and in the study tree); equation goals come first.",
                ForeColor = SystemColors.GrayText,
            };
            CancelButton = close;
            planes.SelectedIndexChanged += (o, e) => ShowPlot();
            var tabs = new TabControl { Dock = DockStyle.Fill };
            var goalsTab = new TabPage("Goals and outputs");
            goalsTab.Controls.Add(list);
            goalsTab.Controls.Add(tip);
            var plotsTab = new TabPage("Cut plots");
            plotsTab.Controls.Add(picture);
            plotsTab.Controls.Add(noPlots);
            plotsTab.Controls.Add(planes);
            tabs.TabPages.Add(goalsTab);
            tabs.TabPages.Add(plotsTab);
            Controls.Add(tabs);
            Controls.Add(buttons);
            Controls.Add(head);
            Dpi.Fit(this);
            Reload();
        }

        public void Reload()
        {
            try
            {
                choices = study.LoadChoices(Settings.Load());
                results = Results.Load(study.ResultsPath, choices);
            }
            catch (Exception ex)
            {
                head.Text = "Can't read the results: " + ex.Message;
                return;
            }
            filling = true;
            list.BeginUpdate();
            try
            {
                list.Items.Clear();
                if (results == null)
                {
                    head.Text = "No results yet: 6 Results (after 5 Pull) reads them from the case.";
                    head.ForeColor = SystemColors.ControlText;
                    return;
                }
                head.Text = $"{results.Case}: {results.StateText}; read {results.Written:d MMM HH:mm}" + Environment.NewLine
                            + results.BalanceText + Environment.NewLine
                            + (results.Window ? "Change: the averaging window minus its first half" : $"Change: over the last {results.ChangeOver} iterations");
                head.ForeColor = results.Finished == false || !results.Closed ? Color.Firebrick : SystemColors.ControlText;
                var goals = choices.AllGoals;
                foreach (var r in results.Ordered(goals))
                {
                    bool goal = r.IsEquation || Results.IsGoal(r.Name, goals);
                    var item = new ListViewItem(new[] { r.Name, r.ValueText, r.UnitText, r.ChangeText, r.Where })
                    {
                        Checked = goal, Tag = r,
                    };
                    if (goal) item.Font = new Font(list.Font, FontStyle.Bold);
                    if (r.Error != null) item.ForeColor = Color.Firebrick;
                    list.Items.Add(item);
                }
            }
            finally
            {
                list.EndUpdate();
                filling = false;
                FillPlots();
            }
        }

        void FillPlots()
        {
            string was = (planes.SelectedItem as Results.Plot)?.Name;
            planes.Items.Clear();
            foreach (var p in results?.Plots ?? new List<Results.Plot>()) planes.Items.Add(p);
            planes.DisplayMember = "Title";
            bool any = planes.Items.Count > 0;
            planes.Visible = picture.Visible = any;
            noPlots.Visible = !any;
            if (!any) { SetPicture(null); return; }
            int i = planes.Items.Cast<Results.Plot>().ToList().FindIndex(p => p.Name == was);
            planes.SelectedIndex = Math.Max(i, 0);
            ShowPlot();
        }

        void ShowPlot()
        {
            var p = planes.SelectedItem as Results.Plot;
            SetPicture(p?.Png != null && File.Exists(p.Png) ? ReadImage(p.Png) : null);
        }

        /// <summary>A copy of the picture: the file stays free for the next `results`.</summary>
        static Image ReadImage(string path)
        {
            try
            {
                using (var ms = new MemoryStream(File.ReadAllBytes(path)))
                using (var img = Image.FromStream(ms))
                    return new Bitmap(img);
            }
            catch (Exception) { return null; }
        }

        void SetPicture(Image img)
        {
            var old = picture.Image;
            picture.Image = img;
            old?.Dispose();
        }

        void GoalChanged(ListViewItem item)
        {
            if (!(item.Tag is Results.Row row)) return;
            if (row.IsEquation)
            {
                // ticks are applied again when the list is first shown: only an untick counts
                if (item.Checked) return;
                // an equation goal is always a goal: it is deleted in the study tree
                filling = true;
                item.Checked = true;
                filling = false;
                MessageBox.Show(this, $"\"{row.Name}\" is an equation goal: edit or delete it in the study tree.", "foamtools");
                return;
            }
            if (item.Checked && choices != null && Results.IsGoal(row.Name, choices.Goals)) return;  // already one
            try
            {
                var c = study.LoadChoices(Settings.Load());
                if (item.Checked)
                {
                    if (!Results.IsGoal(row.Name, c.Goals)) c.Goals.Add(row.Name);
                }
                else c.Goals = Results.WithoutGoal(row.Name, c.Goals, results.Rows.Select(r => r.Name));
                c.Save(study.ChoicesPath);
                choices = c;
                item.Font = new Font(list.Font, item.Checked ? FontStyle.Bold : FontStyle.Regular);
            }
            catch (Exception ex)
            {
                MessageBox.Show(this, "Can't save the goals: " + ex.Message, "foamtools", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }

        void SaveCsv()
        {
            if (results == null) return;
            using (var dlg = new SaveFileDialog
            {
                Filter = "CSV (*.csv)|*.csv", FileName = study.Name + "_results.csv", InitialDirectory = study.Folder,
            })
            {
                if (dlg.ShowDialog(this) != DialogResult.OK) return;
                string csv = string.Join("\n", results.Table(choices.AllGoals).Split('\n')
                    .Select(l => string.Join(",", l.Split('\t').Select(Csv))));
                File.WriteAllText(dlg.FileName, csv, new UTF8Encoding(false));
            }
        }

        static string Csv(string field) =>
            field.IndexOfAny(new[] { ',', '"', '\n' }) >= 0 ? "\"" + field.Replace("\"", "\"\"") + "\"" : field;
    }
}
