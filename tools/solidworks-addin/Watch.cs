using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// One frame of `foamtools watch --once` (foam-remote.sh frame): '@key value' lines,
    /// a blank line, then the dashboard `foamtools watch` draws. No SOLIDWORKS here.
    /// </summary>
    public sealed class WatchFrame
    {
        public string State;          // running, ended, none, starting; null: no frame came back
        public string Case;           // the case the frame is of (a study's: its queue's current case)
        public double? Iteration, EndTime;
        public int? Moving, Watched;  // settle: outputs still moving, outputs watched
        public int? QueueStarted;     // a study's queue: cases started so far
        public bool? QueueRunning;
        public readonly List<string> Body = new List<string>();
        public readonly List<string> Notes = new List<string>();   // output before the '@' lines

        /// <summary>The run host's foam-remote.sh predates `frame` (it printed its usage).</summary>
        public bool OldHelper => State == null && Notes.Any(n => n.Contains("foam-remote.sh"));

        /// <summary>Nothing more will happen: the case (and its queue, if any) has ended.</summary>
        public bool Over => (State == "ended" || State == "none") && QueueRunning != true;

        public static WatchFrame Parse(IEnumerable<string> lines)
        {
            var f = new WatchFrame();
            var inv = CultureInfo.InvariantCulture;
            bool keys = false, body = false;
            foreach (string raw in lines ?? Enumerable.Empty<string>())
            {
                string l = (raw ?? "").TrimEnd('\r');
                if (body) { f.Body.Add(l); continue; }
                if (l.StartsWith("@", StringComparison.Ordinal))
                {
                    keys = true;
                    string[] p = l.Substring(1).Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries);
                    if (p.Length < 2) continue;
                    switch (p[0])
                    {
                        case "state": f.State = p[1]; break;
                        case "case": f.Case = p[1]; break;
                        case "iteration":
                            if (double.TryParse(p[1], NumberStyles.Float, inv, out double it)) f.Iteration = it;
                            if (p.Length > 2 && double.TryParse(p[2], NumberStyles.Float, inv, out double end)) f.EndTime = end;
                            break;
                        case "settle":
                            if (p.Length > 2 && int.TryParse(p[1], out int m) && int.TryParse(p[2], out int n)) { f.Moving = m; f.Watched = n; }
                            break;
                        case "queue":
                            if (int.TryParse(p[1], out int k)) f.QueueStarted = k;
                            if (p.Length > 2) f.QueueRunning = p[2] == "running";
                            break;
                    }
                    continue;
                }
                if (keys && l.Length == 0) { body = true; continue; }
                if (l.Trim().Length > 0) f.Notes.Add(l);
            }
            while (f.Body.Count > 0 && f.Body[f.Body.Count - 1].Trim().Length == 0) f.Body.RemoveAt(f.Body.Count - 1);
            return f;
        }

        /// <summary>"Iteration 1234 / 10000  12.3 %  3.2 it/s  to endTime 0:40:00": the
        /// dashboard's iteration line without its bar; else its step line; else "".</summary>
        public string Progress
        {
            get
            {
                string it = Body.FirstOrDefault(l => l.StartsWith("Iteration ", StringComparison.Ordinal));
                if (it != null) return Regex.Replace(Regex.Replace(it, @"\s*\[[#.]*\]\s*", "   "), @"\s{3,}", "   ").Trim();
                return Body.FirstOrDefault(l => l.StartsWith("step: ", StringComparison.Ordinal))?.Trim() ?? "";
            }
        }
    }

    /// <summary>What the Watch window can follow: the study's own case or a sweep (a What
    /// If's design points, a Goal Optimization's step) in its cases\ folder.</summary>
    public sealed class WatchTarget
    {
        public string Title = "";
        public string Arg = "";      // as foamtools takes it, from the study's folder: cases\<name>
        public string Dir = "";      // full path here
        public int Cases = 1;        // a sweep's cases (its queue's length)
        public WhatIf WhatIf;        // the What If it was built from, or null
        public bool Sweep => WhatIf != null || Cases > 1 || File.Exists(Path.Combine(Dir, "study.json"));
        public override string ToString() => Title;

        /// <summary>Newest built first: the study's case (if built) and every sweep in cases\.</summary>
        public static List<WatchTarget> List(Study s, IList<WhatIf> whatIfs)
        {
            var found = new List<(WatchTarget t, DateTime when)>();
            if (File.Exists(Path.Combine(s.Case, "Allrun")))
                found.Add((new WatchTarget { Title = $"The study's case ({Path.GetFileName(s.Case)})", Arg = s.CaseArg, Dir = Path.GetFullPath(s.Case) },
                           File.GetLastWriteTimeUtc(Path.Combine(s.Case, "Allrun"))));
            if (Directory.Exists(s.CasesDir))
            {
                foreach (string dir in Directory.GetDirectories(s.CasesDir))
                {
                    string json = Path.Combine(dir, "study.json");
                    if (!File.Exists(json)) continue;
                    string name = Path.GetFileName(dir);
                    var w = whatIfs?.FirstOrDefault(x => x.SweepName(s) == name);
                    int n = CasesIn(json);
                    found.Add((new WatchTarget
                    {
                        Title = w != null ? $"What If \"{w.Name}\" ({n} design point{(n == 1 ? "" : "s")})" : $"{name} ({n} case{(n == 1 ? "" : "s")})",
                        Arg = Path.Combine("cases", name), Dir = Path.GetFullPath(dir), Cases = n, WhatIf = w,
                    }, File.GetLastWriteTimeUtc(json)));
                }
            }
            return found.OrderByDescending(x => x.when).Select(x => x.t).ToList();
        }

        static int CasesIn(string studyJson)
        {
            try
            {
                var d = new JavaScriptSerializer().DeserializeObject(File.ReadAllText(studyJson, Encoding.UTF8)) as Dictionary<string, object>;
                return d != null && d.TryGetValue("cases", out object c) && c is object[] a ? a.Length : 1;
            }
            catch (Exception) { return 1; }
        }
    }

    /// <summary>
    /// Flow Simulation's Solver Monitor, for a run on the host: `foamtools watch --once`
    /// every few seconds (one frame of the dashboard `foamtools watch` draws in a
    /// terminal): the step, iteration and time left, the settle check, residuals and T
    /// ranges per region. Closing it doesn't stop the run.
    /// </summary>
    public sealed class WatchForm : Form
    {
        /// <summary>Seconds between frames (after the last one came back).</summary>
        public static int EverySeconds = 5;

        readonly Study study;
        readonly string folder;
        readonly Func<string> exe;
        readonly Func<string> host;
        readonly Action<WatchTarget> loadResults;
        readonly Action<WatchTarget> ended;

        readonly ComboBox targets = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Width = 380 };
        readonly Label state = new Label { AutoSize = true };
        readonly ProgressBar bar = new ProgressBar { Maximum = 1000, Height = 16, Dock = DockStyle.Fill };
        readonly Label progress = new Label { AutoSize = true };
        readonly Label settle = new Label { AutoSize = true };
        readonly Label note = new Label { AutoSize = true, ForeColor = SystemColors.GrayText, MaximumSize = new Size(760, 0) };
        readonly Label checkedAt = new Label { AutoSize = true, ForeColor = SystemColors.GrayText, Anchor = AnchorStyles.Left };
        readonly Button setup = new Button { Text = "Install it (foamtools setup)", AutoSize = true, Visible = false };
        readonly Button stop = new Button { Text = "Stop the run…", AutoSize = true };
        readonly Button load = new Button { Text = "Load results", AutoSize = true, Enabled = false };
        readonly TextBox body = new TextBox
        {
            Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Both, WordWrap = false,
            Dock = DockStyle.Fill, Font = new Font("Consolas", 9f), BackColor = SystemColors.Window,
        };
        readonly Timer timer = new Timer();

        bool fetching, endedSaid, setupOffered;
        int generation;   // a frame asked for before the target changed is dropped

        public WatchTarget Target => targets.SelectedItem as WatchTarget;

        public WatchForm(Study s, IList<WatchTarget> list, WatchTarget pick, Func<string> exe, Func<string> host,
                         Action<WatchTarget> loadResults, Action<WatchTarget> ended)
        {
            study = s;
            folder = s.Folder;
            this.exe = exe;
            this.host = host;
            this.loadResults = loadResults;
            this.ended = ended;
            Text = "Watch: " + s.Title();
            StartPosition = FormStartPosition.CenterParent;
            Size = new Size(860, 640);
            MinimumSize = new Size(520, 360);
            ShowInTaskbar = false;

            state.Font = new Font(Font.FontFamily, Font.Size * 1.25f, FontStyle.Bold);
            foreach (var t in list) targets.Items.Add(t);
            var picked = pick == null ? null : list.FirstOrDefault(t => SameDir(t.Dir, pick.Dir));
            if (pick != null && picked == null) { targets.Items.Insert(0, pick); picked = pick; }   // not built here (run elsewhere)
            targets.SelectedItem = picked ?? list.FirstOrDefault();

            var refresh = new Button { Text = "Refresh", AutoSize = true };
            var top = new FlowLayoutPanel { AutoSize = true, WrapContents = false, Dock = DockStyle.Fill, Margin = Padding.Empty };
            top.Controls.Add(new Label { Text = "Run of", AutoSize = true, Anchor = AnchorStyles.Left, Padding = new Padding(0, 6, 0, 0) });
            top.Controls.Add(targets);
            top.Controls.Add(refresh);
            top.Controls.Add(checkedAt);

            var noteRow = new FlowLayoutPanel { AutoSize = true, WrapContents = false, Dock = DockStyle.Fill, Margin = Padding.Empty };
            noteRow.Controls.Add(note);
            noteRow.Controls.Add(setup);

            var close = new Button { Text = "Close", AutoSize = true };
            var buttons = new FlowLayoutPanel { AutoSize = true, FlowDirection = FlowDirection.RightToLeft, Dock = DockStyle.Fill, Margin = Padding.Empty };
            buttons.Controls.Add(close);
            buttons.Controls.Add(load);
            buttons.Controls.Add(stop);
            buttons.Controls.Add(new Label
            {
                Text = "Closing this window doesn't stop the run.", AutoSize = true, ForeColor = SystemColors.GrayText,
                Anchor = AnchorStyles.Left, Padding = new Padding(0, 6, 12, 0),
            });

            var grid = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, Padding = new Padding(8) };
            grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            foreach (Control c in new Control[] { top, state, bar, progress, settle, noteRow })
            {
                grid.RowStyles.Add(new RowStyle(SizeType.AutoSize));
                grid.Controls.Add(c);
            }
            grid.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            grid.Controls.Add(body);
            grid.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            grid.Controls.Add(buttons);
            Controls.Add(grid);

            refresh.Click += (o, e) => Fetch();
            targets.SelectedIndexChanged += (o, e) => { generation++; Clear(); Fetch(); };
            close.Click += (o, e) => Close();
            stop.Click += (o, e) => StopRun();
            load.Click += (o, e) => { if (Target != null) loadResults(Target); };
            setup.Click += (o, e) => Setup();
            timer.Tick += (o, e) => { timer.Stop(); if (WindowState != FormWindowState.Minimized) Fetch(); else timer.Start(); };
            FormClosed += (o, e) => { timer.Stop(); timer.Dispose(); };

            Clear();
            Dpi.Fit(this);
        }

        static bool SameDir(string a, string b) =>
            string.Equals(Path.GetFullPath(a).TrimEnd('\\'), Path.GetFullPath(b).TrimEnd('\\'), StringComparison.OrdinalIgnoreCase);

        /// <summary>Shows <paramref name="t"/> (a run just started, say) and looks at once.</summary>
        public void Select(WatchTarget t)
        {
            var same = targets.Items.Cast<WatchTarget>().FirstOrDefault(x => SameDir(x.Dir, t.Dir));
            if (same == null) { targets.Items.Insert(0, t); same = t; }
            if (targets.SelectedItem != same) targets.SelectedItem = same;   // fetches
            else { endedSaid = false; Fetch(); }
        }

        protected override void OnShown(EventArgs e)
        {
            base.OnShown(e);
            Fetch();
        }

        void Clear()
        {
            endedSaid = false;
            state.Text = Target == null ? "Nothing built to watch: 3 Build or a What If's Build first." : "Looking…";
            state.ForeColor = SystemColors.ControlText;
            bar.Style = ProgressBarStyle.Continuous;
            bar.Value = 0;
            progress.Text = settle.Text = note.Text = "";
            setup.Visible = false;
            body.Text = "";
            load.Enabled = false;
            stop.Enabled = Target != null;
        }

        string[] Args(params string[] args)
        {
            string h = host();
            return string.IsNullOrEmpty(h) ? args : args.Concat(new[] { "--host", h }).ToArray();
        }

        /// <summary>One `foamtools watch --once`, off the UI thread; then the next in
        /// <see cref="EverySeconds"/> s while the run goes on.</summary>
        void Fetch()
        {
            timer.Stop();
            var t = Target;
            if (t == null || fetching || IsDisposed) return;
            string foamtools = exe();
            if (foamtools == null) { Problem("foamtools.exe not found: give its path in the task pane."); return; }
            fetching = true;
            int asked = generation;
            string[] args = Args("watch", t.Arg, "--once");
            Task.Run(() => RunCaptured(foamtools, args, folder, 60000)).ContinueWith(task =>
            {
                if (IsDisposed || !IsHandleCreated) return;
                try
                {
                    BeginInvoke((Action)(() =>
                    {
                        fetching = false;
                        if (asked != generation) { Fetch(); return; }
                        if (task.Exception != null) Problem("foamtools: " + task.Exception.GetBaseException().Message);
                        else ShowFrame(t, task.Result);
                    }));
                }
                catch (InvalidOperationException) { }   // closed meanwhile
            });
        }

        sealed class Output { public int Code; public List<string> Out = new List<string>(), Err = new List<string>(); }

        /// <summary>Runs foamtools with stdout and stderr kept apart (ssh's notes on stderr
        /// would otherwise land inside the frame).</summary>
        static Output RunCaptured(string exe, string[] args, string folder, int timeoutMs)
        {
            var info = new ProcessStartInfo(exe, Runner.Join(args))
            {
                WorkingDirectory = folder, UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardOutput = true, RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
            };
            info.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            info.EnvironmentVariables["PYTHONUTF8"] = "1";
            info.EnvironmentVariables["NO_COLOR"] = "1";
            info.EnvironmentVariables["COLUMNS"] = "200";
            using (var p = Process.Start(info))
            {
                var o = p.StandardOutput.ReadToEndAsync();
                var e = p.StandardError.ReadToEndAsync();
                if (!p.WaitForExit(timeoutMs))
                {
                    try { p.Kill(); } catch (Exception) { }
                    return new Output { Code = -1, Err = { $"no answer in {timeoutMs / 1000} s" } };
                }
                var r = new Output { Code = p.ExitCode };
                r.Out.AddRange(o.Result.Replace("\r", "").Split('\n'));
                r.Err.AddRange(e.Result.Replace("\r", "").Split('\n').Where(l => l.Trim().Length > 0));
                return r;
            }
        }

        void Problem(string text)
        {
            note.Text = text;
            note.ForeColor = Color.DarkRed;
            checkedAt.Text = "checked " + DateTime.Now.ToString("HH:mm:ss");
            timer.Interval = Math.Max(1, EverySeconds) * 2000;
            timer.Start();
        }

        /// <summary>For the checker: a frame as if foamtools had printed it, and what shows.</summary>
        public void ShowLines(IList<string> stdout, IList<string> stderr, int code)
        {
            var r = new Output { Code = code };
            r.Out.AddRange(stdout);
            r.Err.AddRange(stderr);
            ShowFrame(Target, r);
            timer.Stop();
        }
        public string StateText => state.Text;
        public string ProgressText => progress.Text;
        public string SettleText => settle.Text;
        public string NoteText => note.Text;
        public string BodyText => body.Text;
        public int Bar => bar.Style == ProgressBarStyle.Marquee ? -1 : bar.Value;
        public bool CanLoad => load.Enabled;
        public bool CanStop => stop.Enabled;
        public bool OffersSetup => setupOffered;

        void ShowFrame(WatchTarget t, Output r)
        {
            if (t == null) return;
            var f = WatchFrame.Parse(r.Out);
            checkedAt.Text = "checked " + DateTime.Now.ToString("HH:mm:ss");
            note.ForeColor = SystemColors.GrayText;
            setup.Visible = setupOffered = false;
            if (f.State == null)
            {
                var said = f.Notes.Concat(r.Err).ToList();
                if (f.OldHelper)
                {
                    state.Text = "The run host's foam-remote.sh is older than this add-in";
                    state.ForeColor = Color.DarkRed;
                    note.Text = "It has no one-frame view yet: install the new one (foamtools setup, once per host), then Refresh.";
                    note.ForeColor = Color.DarkRed;
                    setup.Visible = setupOffered = true;
                    return;   // no more tries until it's installed
                }
                Problem((r.Code != 0 ? "Can't reach the run host: " : "No frame came back: ") + string.Join(" ", said.Take(4)) + " (trying again)");
                return;
            }
            note.Text = string.Join("  ", r.Err.Take(2));   // "couldn't reach ...": went by the fallback address

            bool sweep = t.Sweep;
            string which = sweep && f.QueueStarted > 0
                ? $"{(t.WhatIf != null ? "design point" : "case")} {f.QueueStarted} of {Math.Max(t.Cases, f.QueueStarted ?? 0)} ({f.Case})"
                : f.Case ?? "";
            switch (f.State)
            {
                case "running":
                    state.Text = "Running" + (which.Length > 0 ? " · " + which : "");
                    state.ForeColor = Color.DarkGreen;
                    break;
                case "starting":
                    state.Text = "Queued: the first case is starting";
                    state.ForeColor = Color.DarkGreen;
                    break;
                case "ended":
                    state.Text = f.QueueRunning == true ? $"Between cases: {which} has ended, the queue starts the next"
                                                        : "Finished" + (which.Length > 0 ? " · " + which : "") + ": Load results pulls them";
                    state.ForeColor = f.QueueRunning == true ? Color.DarkGreen : Color.FromArgb(0, 90, 170);
                    break;
                default:
                    state.Text = "Not started on the run host: 4 Run… (or the What If's Run) pushes and starts it";
                    state.ForeColor = SystemColors.ControlText;
                    break;
            }

            if (f.Iteration != null && f.EndTime > 0)
            {
                bar.Style = ProgressBarStyle.Continuous;
                bar.Value = (int)Math.Max(0, Math.Min(1000, 1000 * f.Iteration.Value / f.EndTime.Value));
            }
            else if (f.State == "running" || f.State == "starting")
            {
                bar.Style = ProgressBarStyle.Marquee;   // meshing: no iteration yet
            }
            else
            {
                bar.Style = ProgressBarStyle.Continuous;
                bar.Value = f.State == "ended" ? 1000 : 0;
            }
            progress.Text = f.Progress;
            settle.Text = f.Watched == null ? ""
                : f.Moving == 0 ? $"Settle: all {f.Watched} watched outputs have settled" + (f.State == "running" ? " (the run is being stopped)" : "")
                : $"Settle: {f.Moving} of {f.Watched} watched outputs still moving; the run stops itself once none are";

            int keep = body.SelectionStart;
            string text = string.Join(Environment.NewLine, f.Body);
            if (body.Text != text) { body.Text = text; body.SelectionStart = Math.Min(keep, text.Length); }

            load.Enabled = f.Over && f.State == "ended";
            stop.Enabled = !f.Over;
            if (f.Over)
            {
                if (!endedSaid && f.State == "ended") { endedSaid = true; ended?.Invoke(t); }
                return;   // nothing more to look at (Refresh looks again)
            }
            timer.Interval = Math.Max(1, EverySeconds) * 1000;
            timer.Start();
        }

        void StopRun()
        {
            var t = Target;
            if (t == null) return;
            if (MessageBox.Show(this, $"Stop the run of {t.Title} on the run host?\n\nIts job (and the rest of its queue) is killed; what it has written so far stays there.",
                                "foamtools", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
            OneShot(Args("stop", t.Arg), "Stopping…");
        }

        void Setup()
        {
            setup.Visible = false;
            OneShot(Args("setup"), "Installing foam-remote.sh on the run host…");
        }

        /// <summary>A command's output in the note, then a fresh frame.</summary>
        void OneShot(string[] args, string doing)
        {
            string foamtools = exe();
            if (foamtools == null) { Problem("foamtools.exe not found: give its path in the task pane."); return; }
            note.Text = doing;
            note.ForeColor = SystemColors.GrayText;
            Task.Run(() => RunCaptured(foamtools, args, folder, 120000)).ContinueWith(task =>
            {
                if (IsDisposed || !IsHandleCreated) return;
                try
                {
                    BeginInvoke((Action)(() =>
                    {
                        var r = task.Exception == null ? task.Result : new Output { Code = -1, Err = { task.Exception.GetBaseException().Message } };
                        note.Text = string.Join("  ", r.Out.Concat(r.Err).Where(l => l.Trim().Length > 0).Take(4));
                        note.ForeColor = r.Code == 0 ? SystemColors.GrayText : Color.DarkRed;
                        endedSaid = false;
                        Fetch();
                    }));
                }
                catch (InvalidOperationException) { }
            });
        }
    }
}
