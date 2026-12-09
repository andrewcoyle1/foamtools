using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// The Run dialog (Flow Simulation's Run: where, how many cores, load the results when
    /// it ends). A run always starts from scratch on the host (./Allclean && ./Allrun:
    /// meshing, then solving) and stops once its outputs settle.
    /// </summary>
    public sealed class RunForm : Form
    {
        readonly ComboBox host = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Width = 330, DropDownWidth = 480 };
        readonly NumericUpDown processes = new NumericUpDown { Minimum = 1, Maximum = 256, Width = 60 };
        readonly CheckBox build = new CheckBox { Text = "Check and build the case first (from the config)", AutoSize = true, Checked = true };
        readonly CheckBox load = new CheckBox { Text = "Load the results when it finishes (pull, then the goal table)", AutoSize = true, Checked = true };

        readonly TableLayoutPanel grid;

        /// <summary>Sized to the layout once it is scaled to the screen (a form scales its
        /// controls on load: a size set before then comes out too small).</summary>
        protected override void OnLoad(EventArgs e)
        {
            base.OnLoad(e);
            Size want = grid.GetPreferredSize(Size.Empty);
            ClientSize = new Size(want.Width + 2 * grid.Left, want.Height + 2 * grid.Top);
        }

        /// <summary>The host picked: a name, or null for the hosts file's default.</summary>
        public string Host => (host.SelectedItem as HostEntry)?.IsDefault == true ? null : (host.SelectedItem as HostEntry)?.Name;
        public string HostName => (host.SelectedItem as HostEntry)?.Name;
        public int Processes => (int)processes.Value;
        public bool Build => build.Checked;
        public bool LoadResults => load.Checked;

        public RunForm(string studyTitle, IList<HostEntry> hosts, string lastHost, int processesNow, bool caseBuilt)
        {
            Text = "Run: " + studyTitle;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = MinimizeBox = false;
            StartPosition = FormStartPosition.CenterParent;
            Padding = new Padding(10);

            foreach (var h in hosts) host.Items.Add(h);
            var pick = hosts.FirstOrDefault(h => h.Name == lastHost) ?? hosts.FirstOrDefault(h => h.IsDefault) ?? hosts.FirstOrDefault();
            if (pick != null) host.SelectedItem = pick;
            processes.Value = Math.Max(1, Math.Min(256, processesNow));
            if (!caseBuilt) { build.Checked = true; build.Enabled = false; }

            // not docked: an auto-sized form grows to an auto-sized child, not to a docked one
            grid = new TableLayoutPanel { AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, ColumnCount = 2, Location = new Point(10, 10) };
            grid.Controls.Add(new Label { Text = "Run at", AutoSize = true, Anchor = AnchorStyles.Left });
            grid.Controls.Add(host);
            grid.Controls.Add(new Label { Text = "Processes", AutoSize = true, Anchor = AnchorStyles.Left });
            var procRow = new FlowLayoutPanel { AutoSize = true, Margin = Padding.Empty };
            procRow.Controls.Add(processes);
            procRow.Controls.Add(new Label { Text = "(1: serial; more renders the config again)", AutoSize = true, Anchor = AnchorStyles.Left, Padding = new Padding(0, 4, 0, 0) });
            grid.Controls.Add(procRow);
            grid.Controls.Add(build);
            grid.SetColumnSpan(build, 2);
            grid.Controls.Add(load);
            grid.SetColumnSpan(load, 2);
            var note = new Label
            {
                AutoSize = true, MaximumSize = new Size(420, 0), ForeColor = SystemColors.GrayText,
                Text = "The case is pushed and started from scratch on the host (./Allclean && ./Allrun: meshing, " +
                       "then solving); it stops itself once its outputs settle. Closing SOLIDWORKS doesn't stop it.",
            };
            grid.Controls.Add(note);
            grid.SetColumnSpan(note, 2);

            var ok = new Button { Text = "Run", DialogResult = DialogResult.OK, AutoSize = true };
            var cancel = new Button { Text = "Cancel", DialogResult = DialogResult.Cancel, AutoSize = true };
            var buttons = new FlowLayoutPanel { AutoSize = true, FlowDirection = FlowDirection.RightToLeft, Anchor = AnchorStyles.Right };
            buttons.Controls.Add(cancel);
            buttons.Controls.Add(ok);
            grid.Controls.Add(buttons);
            grid.SetColumnSpan(buttons, 2);
            ok.Enabled = host.Items.Count > 0;
            AcceptButton = ok;
            CancelButton = cancel;
            Controls.Add(grid);
            Dpi.Fit(this);
        }

        /// <summary>A run host as <c>foamtools hosts</c> lists it.</summary>
        public sealed class HostEntry
        {
            public string Name, Where;
            public bool IsDefault;
            public override string ToString() => Name + (IsDefault ? " (default)" : "") + ": " + Where;
        }

        /// <summary>The hosts in <c>foamtools hosts</c>' output: a line per host,
        /// <c> * name  where  cases dir</c> (* marks the default).</summary>
        public static List<HostEntry> ParseHosts(IEnumerable<string> lines)
        {
            var list = new List<HostEntry>();
            foreach (string line in lines)
            {
                Match m = Regex.Match(line, @"^ ([* ]) (\S+)\s+(.*?)\s+cases\s+\S+\s*$");
                if (m.Success)
                    list.Add(new HostEntry { IsDefault = m.Groups[1].Value == "*", Name = m.Groups[2].Value, Where = m.Groups[3].Value });
            }
            return list;
        }

        /// <summary>What <c>foamtools status</c> says of the job: true running, false not,
        /// null can't tell (no such line: the host wasn't reached). A study (a sweep queued on
        /// the host) says QUEUE RUNNING / QUEUE NOT RUNNING first: that decides, since between
        /// two cases the current one is NOT RUNNING while the queue goes on.</summary>
        public static bool? Running(IEnumerable<string> output)
        {
            var lines = output.ToList();
            foreach (string line in lines)
            {
                string t = line.Trim();
                if (t.StartsWith("QUEUE NOT RUNNING", StringComparison.Ordinal)) return false;
                if (t.StartsWith("QUEUE RUNNING", StringComparison.Ordinal)) return true;
                if (t.StartsWith("---", StringComparison.Ordinal) && t.Contains("queue.log")) break;
            }
            foreach (string line in lines)
            {
                string t = line.Trim();
                if (t.StartsWith("NOT RUNNING", StringComparison.Ordinal)) return false;
                if (t.StartsWith("RUNNING", StringComparison.Ordinal)) return true;
            }
            return null;
        }
    }
}
