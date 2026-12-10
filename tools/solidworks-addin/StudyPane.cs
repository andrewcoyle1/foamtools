using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>The open document as the pane needs it: its path and configuration, or why
    /// there's nothing to study.</summary>
    public struct DocInfo
    {
        public string Path, Configuration, Variant, Problem;  // Variant: the active study (null: the first)
    }

    /// <summary>
    /// The task pane: the active document's study and a button per step, each a foamtools
    /// command whose output goes to the log below. Steps in Flow Simulation's order:
    /// geometry (export, then the config rendered from the choices), check, build, run on
    /// the host, results. The choices themselves are set on the foamtools tab's
    /// PropertyManager pages and listed in the study tree; each change renders the config
    /// again (Apply).
    /// </summary>
    public sealed class StudyPane : UserControl, IWhatIfHost, ICompareHost, IGoalOptHost
    {
        readonly Func<DocInfo> activeDoc;
        readonly Runner runner = new Runner();
        readonly Dictionary<string, string> settings = Settings.Load();
        readonly Timer poll = new Timer { Interval = 1500 };

        readonly Label docLabel = new Label { AutoSize = true };
        readonly LinkLabel folderLink = new LinkLabel { AutoSize = true };
        readonly TextBox exePath = new TextBox { Width = 230 };
        readonly Label summary = new Label { AutoSize = true };
        readonly Label runState = new Label { AutoSize = true, ForeColor = Color.DarkGreen };
        readonly Timer watchTimer = new Timer { Interval = 60000 };
        readonly Runner probe = new Runner();
        Study watched;          // a run being followed until it ends, then loaded
        WhatIf watchedWhatIf;   // ... a What If's design points (queued on the host), or null
        GoalOptimization watchedGoalOpt;   // ... and the Goal Optimization whose step they are, or null
        readonly TextBox log = new TextBox
        {
            Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Both, WordWrap = false,
            Dock = DockStyle.Fill, Font = new Font("Consolas", 8.5f), BackColor = SystemColors.Window,
        };
        readonly List<Button> stepButtons = new List<Button>();
        readonly Button stopButton = new Button { Text = "Stop", AutoSize = true, Enabled = false };

        FlowLayoutPanel top;
        Study study;      // null while no saved part or assembly is active
        string shownDoc;  // what docLabel shows, to redraw only on a change
        Study pendingApply;  // changed while a command ran: apply once it ends

        public StudyPane(Func<DocInfo> activeDoc)
        {
            this.activeDoc = activeDoc;
            exePath.Text = Get("foamtools", Runner.FindFoamtools(null) ?? "");

            var top = new FlowLayoutPanel
            {
                Dock = DockStyle.Top, AutoSize = true, FlowDirection = FlowDirection.TopDown,
                WrapContents = false, Padding = new Padding(4),
            };
            top.Controls.Add(new Label { Text = "foamtools", AutoSize = true, Font = new Font(Font, FontStyle.Bold) });
            top.Controls.Add(docLabel);
            top.Controls.Add(folderLink);
            top.Controls.Add(summary);
            top.Controls.Add(runState);
            top.Controls.Add(Row(
                Step("1 Geometry", "Export the bodies from SOLIDWORKS, check them, render the config from the choices", ExportGeometry),
                Step("Apply choices", "Render the config from the choices again (each change on the foamtools tab does this)", () => Apply(study)),
                Step("View config", "Open the config (rendered: change the choices, not the file)", EditConfig),
                Step("2 Check", "foamtools check: validate the config", () => RunSteps(Cmd("check", s => s.Check()))),
                Step("3 Build", "Generate the case into cases\\", BuildCase)));
            top.Controls.Add(Row(
                Step("4 Run…", "Where and how: build, send the case to the run host, start it from scratch, load the results when it ends", OpenRun),
                Step("Status", "Where the run is: iteration, residuals, settle", () => RunSteps(Cmd("status", s => s.Status()))),
                Step("Watch", "A live view of the run on the host (Flow Simulation's Solver Monitor): step, iteration and time left, the settle check, residuals; every few seconds", () => OpenWatch()),
                Step("5 Pull", "Bring the results back (logs, postProcessing, foamtools.json)", () => RunSteps(Cmd("pull", s => s.Pull()))),
                Step("6 Results", "The goal table: outputs, goals first, and the energy balance", () =>
                    RunSteps(Cmd("results", s => s.Results(), after: ShowResults))),
                Step("7 ParaView", "Open the pulled case in ParaView: slices, contours, flow lines, surface temperatures", () =>
                    RunSteps(Cmd("paraview", s => s.Paraview()))),
                Step("8 Report", "One HTML page of the study: goals, energy balance, goal plots, cut plots, setup (report.html in the study's folder)", MakeReport),
                stopButton));
            var browse = new Button { Text = "…", Width = 28 };
            browse.Click += (o, e) => BrowseFoamtools();
            top.Controls.Add(Row(new Label { Text = "foamtools.exe", AutoSize = true, Anchor = AnchorStyles.Left }, exePath, browse));

            stopButton.Click += (o, e) =>
            {
                if (runner.Busy) { runner.Stop(); Append("(stopping)"); }
                else StopWatching("stopped following the run (it carries on: Status, 5 Pull)");
            };
            watchTimer.Tick += (o, e) => WatchTick();
            folderLink.LinkClicked += (o, e) => OpenFolder();
            exePath.Leave += (o, e) => Put("foamtools", exePath.Text.Trim());

            Controls.Add(log);
            Controls.Add(top);
            this.top = top;
            poll.Tick += (o, e) => { Dpi.Fit(this); RefreshDoc(); };
            Dpi.Fit(this);
            poll.Start();
            RefreshDoc();
        }

        // --- the document ----------------------------------------------------------

        /// <summary>Follows the active document and configuration (cheap in-process calls).</summary>
        void RefreshDoc()
        {
            if (!Visible || runner.Busy) return;
            DocInfo d;
            try { d = activeDoc(); }
            catch (Exception ex) { d = new DocInfo { Problem = "SOLIDWORKS: " + ex.Message }; }
            string shown = d.Problem ?? d.Path + "|" + d.Configuration + "|" + d.Variant;
            if (shown == shownDoc) return;
            shownDoc = shown;
            study = null;
            if (d.Problem == null)
            {
                try { study = new Study(d.Path, d.Configuration, d.Variant); }
                catch (ArgumentException ex) { d.Problem = ex.Message; }
            }
            docLabel.Text = study == null
                ? d.Problem
                : $"{Path.GetFileName(d.Path)}, configuration \"{d.Configuration}\", study \"{study.Title()}\"";
            folderLink.Text = study == null ? "" : "Study: " + study.Folder;
            summary.Text = study == null ? "" : Summary(study);
            foreach (var b in stepButtons) b.Enabled = study != null;
        }

        // --- the steps -------------------------------------------------------------

        sealed class Command
        {
            public string Title;
            public Func<Study, string[]> Args;
            public Action<Study> Before;  // runs on the UI thread first
            public Action<Study> After;   // on the UI thread, once it succeeded
            public bool Optional;         // failing doesn't stop the steps after it
        }

        static Command Cmd(string title, Func<Study, string[]> args, Action<Study> before = null, Action<Study> after = null, bool optional = false) =>
            new Command { Title = title, Args = args, Before = before, After = after, Optional = optional };

        void ExportGeometry()
        {
            if (study == null) return;
            if (!ConfirmRendered(study)) return;
            RunSteps(
                Cmd("export", s => s.Export(), s => { Directory.CreateDirectory(s.Folder); s.SetAsidePreviousExport(); }),
                ApplyCommand());
        }

        /// <summary>Saves new choices (from the 0.1 pane's settings) and renders the config;
        /// after the first export only (the import reads export\).</summary>
        public void Apply(Study s)
        {
            if (s == null) return;
            if (runner.Busy) { pendingApply = s; Append("(the config is rendered again once this command ends)"); return; }
            if (!File.Exists(s.ManifestPath))
            {
                Append("Choices saved. 1 Geometry exports the bodies and renders the config.");
                shownDoc = null;
                RefreshDoc();
                return;
            }
            if (!ConfirmRendered(s)) return;
            RunSteps(s, ApplyCommand());
        }

        Command ApplyCommand() => Cmd("import", s => s.Apply(), s =>
        {
            if (!File.Exists(s.ChoicesPath)) s.LoadChoices(settings).Save(s.ChoicesPath);
        });

        /// <summary>A config written before the choices (by hand, or a 0.1 draft) is
        /// replaced from now on: once, ask.</summary>
        bool ConfirmRendered(Study s)
        {
            if (File.Exists(s.ChoicesPath) || !File.Exists(s.Config)) return true;
            var answer = MessageBox.Show(this,
                $"{Path.GetFileName(s.Config)} is there, written before the add-in kept choices.\n\n" +
                "From now on the config is rendered from the choices (foamtools tab, study tree); " +
                "this one is kept as .yaml.previous.\n\nContinue?",
                "foamtools", MessageBoxButtons.OKCancel, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2);
            return answer == DialogResult.OK;
        }

        /// <summary>One line on the choices for the pane.</summary>
        string Summary(Study s)
        {
            try
            {
                var c = s.LoadChoices(settings);
                int heat = c.Bodies.Values.Count(b => b.PowerW > 0);
                double total = c.Bodies.Values.Sum(b => b.PowerW ?? 0);
                int todo = StudyTree.TodoCount(s.Config);
                return $"Choices: {heat} heat sources ({total.ToString("0.##", CultureInfo.InvariantCulture)} W), " +
                       $"{c.Contacts.Count} contact resistances, {c.Exclude.Count} left out; " +
                       (File.Exists(s.Config) ? $"config {todo} TODO" : "no config yet");
            }
            catch (Exception ex) { return "Choices: can't read them: " + ex.Message; }
        }

        void EditConfig()
        {
            if (study == null) return;
            if (!File.Exists(study.Config))
            {
                Append($"No config yet ({study.Config}): run 1 Geometry first.");
                return;
            }
            try { Process.Start(new ProcessStartInfo(study.Config) { UseShellExecute = true }); }
            catch (Win32Exception) { Process.Start("notepad.exe", Runner.Quote(study.Config)); }  // no app for .yaml
        }

        void BuildCase()
        {
            if (study == null) return;
            string c = study.Case;
            if (Directory.Exists(c) && Directory.EnumerateFiles(c, "log.*").Any())
            {
                var answer = MessageBox.Show(this,
                    $"{c} holds a run (its logs and results). Building replaces the folder: they go.\n\nBuild anyway?",
                    "foamtools", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2);
                if (answer != DialogResult.Yes) return;
            }
            RunSteps(Cmd("build", s => s.Build()));
        }

        /// <summary>Runs the commands one after another while each succeeds.</summary>
        void RunSteps(params Command[] steps) => RunSteps(study, steps);

        void RunSteps(Study target, params Command[] steps) => RunSteps(target, null, steps);

        /// <summary>The steps, then <paramref name="finish"/> (true: all ran) however they
        /// end: on the UI thread, once (the What If puts dimensions back there).</summary>
        void RunSteps(Study target, Action<bool> finish, params Command[] steps)
        {
            if (target == null || runner.Busy) { finish?.Invoke(false); return; }
            string exe = Runner.FindFoamtools(exePath.Text.Trim());
            if (exe == null)
            {
                Append("foamtools.exe not found: give its path below (e.g. <repo>\\.venv\\Scripts\\foamtools.exe).");
                finish?.Invoke(false);
                return;
            }
            Study s = target;
            if (s.Host == null) s.Host = HostSetting();
            var queue = new Queue<Command>(steps);
            SetBusy(true);
            Next();

            void End(bool ok)
            {
                SetBusy(false);
                try { finish?.Invoke(ok); }
                catch (Exception ex) { Append("finishing: " + ex.Message); }
            }

            void Next()
            {
                if (queue.Count == 0) { End(true); return; }
                Command c = queue.Dequeue();
                string[] args;
                try
                {
                    c.Before?.Invoke(s);
                    args = c.Args(s);
                }
                catch (Exception ex)
                {
                    // any exception: a step's Before may call SOLIDWORKS (COMException from
                    // a dimension's set); escaping here would skip End: the finish (dimensions
                    // put back) and the pane left busy
                    Append(ex is IOException || ex is UnauthorizedAccessException || ex is InvalidOperationException
                        ? $"{c.Title}: {ex.Message}"
                        : $"{c.Title}: {ex.GetType().Name}: {ex.Message}");
                    if (c.Optional) { Next(); return; }
                    End(false);
                    return;
                }
                Append("");
                Append("> foamtools " + Runner.Join(args));
                try
                {
                    runner.Start(exe, args, s.Folder, Append, code => BeginInvoke((Action)(() =>
                    {
                        if (code != 0)
                        {
                            Append($"({c.Title} failed: exit {code})");
                            if (c.Optional) { Next(); return; }
                            End(false);
                            return;
                        }
                        try { c.After?.Invoke(s); }
                        catch (Exception ex) { Append($"{c.Title}: {ex.Message}"); }
                        Next();
                    })));
                }
                catch (Exception ex) when (ex is Win32Exception || ex is InvalidOperationException)
                {
                    Append($"{c.Title}: could not start {exe}: {ex.Message}");
                    End(false);
                }
            }
        }

        /// <summary>A sequence of steps is running (the step buttons are greyed out).</summary>
        public bool StepsRunning { get; private set; }

        /// <summary>The pane's log, as shown (for the checker).</summary>
        public string LogText => log.Text;

        /// <summary>The foamtools.exe the pane runs (the box below the log).</summary>
        public string FoamtoolsPath { get => exePath.Text; set => exePath.Text = value; }

        void SetBusy(bool busy)
        {
            StepsRunning = busy;
            foreach (var b in stepButtons) b.Enabled = !busy && study != null;
            stopButton.Enabled = busy || watched != null;
            if (busy) return;
            shownDoc = null;
            RefreshDoc();
            if (pendingApply != null)
            {
                var s = pendingApply;
                pendingApply = null;
                Apply(s);
            }
        }

        // --- running and following a run (Flow Simulation's Run dialog) -------------

        /// <summary>The host the last run went to: null for the hosts file's default.</summary>
        string HostSetting() => settings.TryGetValue("host", out string h) && h.Length > 0 ? h : null;

        /// <summary>The Run dialog, then: render (if the processes changed), check, build,
        /// push, run from scratch; and, if asked, follow the run and load its results.</summary>
        public void OpenRun()
        {
            shownDoc = null;
            RefreshDoc();  // the study made active a moment ago
            if (study == null) return;
            if (runner.Busy) { Append("A command is running: wait for it (or Stop)."); return; }
            if (!File.Exists(study.Config)) { Append($"No config yet ({study.Config}): run 1 Geometry first."); return; }
            string exe = Runner.FindFoamtools(exePath.Text.Trim());
            if (exe == null) { Append("foamtools.exe not found: give its path below."); return; }
            int code;
            List<string> lines;
            try { code = Runner.Capture(exe, new[] { "hosts" }, study.Folder, 20000, out lines); }
            catch (Exception ex) { Append("foamtools hosts: " + ex.Message); return; }
            var hosts = RunForm.ParseHosts(lines);
            if (code != 0 || hosts.Count == 0)
            {
                Append("foamtools hosts: no run hosts (" + string.Join(" ", lines) + "). Set them up in ~/.foamtools.yaml (README).");
                return;
            }
            Study s = study;
            Choices c = s.LoadChoices(settings);
            bool built = Directory.Exists(s.Case) && File.Exists(Path.Combine(s.Case, "Allrun"));
            using (var form = new RunForm(s.Title(), hosts, HostSetting(), c.Processes ?? 1, built))
            {
                if (form.ShowDialog(this) != DialogResult.OK) return;
                Put("host", form.Host ?? "");
                s.Host = form.Host;
                var steps = new List<Command>();
                int? wanted = form.Processes > 1 ? (int?)form.Processes : null;
                if (wanted != c.Processes)
                {
                    c.Processes = wanted;
                    c.Save(s.ChoicesPath);
                    Append($"processes: {form.Processes} (choices saved; the config is rendered again)");
                    steps.Add(ApplyCommand());
                }
                if (form.Build || steps.Count > 0)
                {
                    if (Directory.Exists(s.Case) && Directory.EnumerateFiles(s.Case, "log.*").Any())
                    {
                        var answer = MessageBox.Show(this,
                            $"{s.Case} holds a run (its logs and results). Building replaces the folder: they go.\n\nRun anyway?",
                            "foamtools", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2);
                        if (answer != DialogResult.Yes) return;
                    }
                    steps.Add(Cmd("check", x => x.Check()));
                    steps.Add(Cmd("build", x => x.Build()));
                }
                steps.Add(Cmd("push", x => x.Push()));
                bool follow = form.LoadResults;
                string where = form.HostName;
                steps.Add(Cmd("run", x => x.Run(clean: true), after: x =>
                {
                    Append($"Started on {where}.");
                    if (follow) StartWatching(x);
                }));
                RunSteps(s, steps.ToArray());
            }
        }

        void StartWatching(Study s, WhatIf w = null, GoalOptimization g = null)
        {
            watched = s;
            watchedWhatIf = w;
            watchedGoalOpt = g;
            runState.Text = $"Run of {Running(s, w)}: started {DateTime.Now:HH:mm}; checked every minute, results loaded when it ends (Stop: stop following)";
            watchTimer.Start();
            stopButton.Enabled = true;
            if (OpenWatchWindows) OpenWatch(s, TargetOf(s, w));
        }

        // --- the Watch window (Flow Simulation's Solver Monitor) ---------------------

        /// <summary>Whether starting a run opens the Watch window (the checker turns it off).</summary>
        public static bool OpenWatchWindows = true;

        WatchForm watchForm;

        /// <summary>What a run of the study's case (<paramref name="w"/> null) or a What If's
        /// sweep is watched as.</summary>
        static WatchTarget TargetOf(Study s, WhatIf w) => w == null
            ? new WatchTarget { Title = $"The study's case ({Path.GetFileName(s.Case)})", Arg = s.CaseArg, Dir = Path.GetFullPath(s.Case) }
            : new WatchTarget
            {
                Title = $"What If \"{w.Name}\" ({w.Points.Count} design point{(w.Points.Count == 1 ? "" : "s")})",
                Arg = w.SweepArg(s), Dir = Path.GetFullPath(w.SweepDir(s)), Cases = w.Points.Count, WhatIf = w,
            };

        static bool SameDir(string a, string b) =>
            string.Equals(Path.GetFullPath(a).TrimEnd('\\'), Path.GetFullPath(b).TrimEnd('\\'), StringComparison.OrdinalIgnoreCase);

        /// <summary>The Watch window for the active study (or <paramref name="s"/>): the run
        /// being followed, else <paramref name="pick"/>, else the newest built case or sweep.</summary>
        public void OpenWatch(Study s = null, WatchTarget pick = null)
        {
            if (s == null) { shownDoc = null; RefreshDoc(); s = study; }
            if (s == null) return;
            if (pick == null && watched != null && watched.Folder == s.Folder) pick = TargetOf(watched, watchedWhatIf);
            if (watchForm != null && !watchForm.IsDisposed && watchForm.Tag as string == s.Folder)
            {
                if (pick != null) watchForm.Select(pick);
                if (watchForm.WindowState == FormWindowState.Minimized) watchForm.WindowState = FormWindowState.Normal;
                watchForm.Activate();
                return;
            }
            watchForm?.Close();
            var list = WatchTarget.List(s, WhatIf.All(s));
            if (pick != null && !list.Any(t => SameDir(t.Dir, pick.Dir))) list.Insert(0, pick);
            if (list.Count == 0) { Append("Nothing built to watch yet: 3 Build (or a What If's Build), then 4 Run…."); return; }
            if (s.Host == null) s.Host = HostSetting();
            watchForm = new WatchForm(s, list, pick, () => Runner.FindFoamtools(exePath.Text.Trim()), () => s.Host ?? HostSetting(),
                                      t => LoadWatched(s, t), t => WatchEnded(s, t)) { Tag = s.Folder };
            watchForm.Show(this);
        }

        /// <summary>The Watch window saw the run end: the run being followed is pulled now,
        /// not at its next minute.</summary>
        void WatchEnded(Study s, WatchTarget t)
        {
            if (watched != null && watched.Folder == s.Folder && SameDir(TargetOf(watched, watchedWhatIf).Dir, t.Dir)) WatchTick();
        }

        /// <summary>Load results in the Watch window: the run being followed as its end
        /// would; else a What If's design points into Compare, a sweep pulled, the study's
        /// case pulled into the goal table.</summary>
        void LoadWatched(Study s, WatchTarget t)
        {
            if (runner.Busy) { Append("A command is running: wait for it (or Stop), then Load results again."); return; }
            if (watched != null && watched.Folder == s.Folder && SameDir(TargetOf(watched, watchedWhatIf).Dir, t.Dir)) { WatchTick(); return; }
            if (t.WhatIf != null) RunSteps(s, ok => CompareWhatIf(s, t.WhatIf), WhatIfResultSteps(s, t.WhatIf).ToArray());
            else if (t.Sweep) RunSteps(s, Cmd("pull", x => string.IsNullOrEmpty(x.Host) ? new[] { "pull", t.Arg } : new[] { "pull", t.Arg, "--host", x.Host }));
            else RunSteps(s, Cmd("pull", x => x.Pull()), Cmd("results", x => x.Results(), after: ShowResults));
        }

        void StopWatching(string why)
        {
            if (watched == null) return;
            watchTimer.Stop();
            watched = null;
            watchedWhatIf = null;
            watchedGoalOpt = null;
            runState.Text = "";
            Append(why);
            stopButton.Enabled = runner.Busy;
        }

        /// <summary>foamtools status, quietly, every minute; once the job has ended:
        /// pull, results, the goal table.</summary>
        void WatchTick()
        {
            Study s = watched;
            WhatIf w = watchedWhatIf;
            GoalOptimization go = watchedGoalOpt;
            if (s == null || runner.Busy || probe.Busy) return;
            string exe = Runner.FindFoamtools(exePath.Text.Trim());
            if (exe == null) return;
            var got = new List<string>();
            try
            {
                probe.Start(exe, w != null ? w.Status(s) : s.Status(), s.Folder, l => { lock (got) got.Add(l); }, code => BeginInvoke((Action)(() =>
                {
                    if (watched != s || watchedWhatIf != w) return;
                    bool? running;
                    lock (got) running = RunForm.Running(got);
                    if (running == true)
                    {
                        runState.Text = $"Run of {Running(s, w)}: running (checked {DateTime.Now:HH:mm}); results loaded when it ends (Stop: stop following)";
                        return;
                    }
                    if (running == null)
                    {
                        runState.Text = $"Run of {Running(s, w)}: can't reach the host (checked {DateTime.Now:HH:mm}); trying again";
                        return;
                    }
                    StopWatching($"The run of {Running(s, w)} has ended: pulling its results.");
                    if (go != null) RunSteps(s, ok => BeginInvoke((Action)(() => GoalOptRead(s, go))), WhatIfResultSteps(s, w).ToArray());
                    else if (w != null) RunSteps(s, ok => CompareWhatIf(s, w), WhatIfResultSteps(s, w).ToArray());
                    else RunSteps(s, Cmd("pull", x => x.Pull()), Cmd("results", x => x.Results(), after: ShowResults));
                })));
            }
            catch (Exception ex) when (ex is System.ComponentModel.Win32Exception || ex is InvalidOperationException)
            {
                runState.Text = "Following the run: " + ex.Message;
            }
        }

        /// <summary>The goal table: from the case here if it has results, else (asked)
        /// pulled from the run host first.</summary>
        /// <summary>Whether a made report is opened in the browser (the checker turns it off).</summary>
        public static bool OpenReports = true;

        /// <summary>`foamtools report` of the active study into its folder, then opened.</summary>
        public void MakeReport()
        {
            shownDoc = null;
            RefreshDoc();
            if (study == null) return;
            if (runner.Busy) { Append("A command is running: wait for it (or Stop)."); return; }
            if (!Directory.Exists(Path.Combine(study.Case, "postProcessing")))
            {
                Append($"No results here yet ({study.Case}): 5 Pull first.");
                return;
            }
            RunSteps(Cmd("report", s => s.Report(), after: s =>
            {
                Append("Report: " + s.ReportPath);
                if (OpenReports && File.Exists(s.ReportPath))
                    Process.Start(new ProcessStartInfo(s.ReportPath) { UseShellExecute = true });
            }));
        }

        public void LoadResults()
        {
            shownDoc = null;
            RefreshDoc();  // the study made active a moment ago
            if (study == null) return;
            if (runner.Busy) { Append("A command is running: wait for it (or Stop)."); return; }
            if (Directory.Exists(Path.Combine(study.Case, "postProcessing")))
            {
                RunSteps(Cmd("results", x => x.Results(), after: ShowResults));
                return;
            }
            var answer = MessageBox.Show(this,
                $"No results here yet ({study.Case}).\n\nPull them from the run host?",
                "foamtools", MessageBoxButtons.YesNo, MessageBoxIcon.Question);
            if (answer == DialogResult.Yes)
                RunSteps(Cmd("pull", x => x.Pull()), Cmd("results", x => x.Results(), after: ShowResults));
        }

        // --- What If analyses and Compare (Flow Simulation's Parametric Study, Compare) ---

        static string Running(Study s, WhatIf w) => w != null ? $"the What If \"{w.Name}\" ({w.Points.Count} design points)" : $"\"{s.Title()}\"";

        /// <summary>Sets, puts back and picks dimensions in SOLIDWORKS (the add-in's); null in the checker.</summary>
        public IDimensions Dimensions { get; set; }

        readonly Dictionary<string, WhatIfForm> whatIfForms = new Dictionary<string, WhatIfForm>(StringComparer.OrdinalIgnoreCase);

        /// <summary>The What If window of the study's What If named <paramref name="slug"/>; null:
        /// a new one (its name asked).</summary>
        public void OpenWhatIf(Study s, string slug)
        {
            if (s == null) return;
            WhatIf w;
            if (slug == null)
            {
                string name = Microsoft.VisualBasic.Interaction.InputBox(
                    $"A new What If analysis of the study \"{s.Title()}\": input variables, their values and a design point per combination, built as a foamtools sweep.\n\nName:",
                    "New What If analysis", "What If " + (WhatIf.All(s).Count + 1));
                if (string.IsNullOrWhiteSpace(name)) return;
                w = WhatIf.New(s, name, s.LoadChoices(settings));
                w.Save(s);
                Append($"What If \"{w.Name}\": {Path.Combine(WhatIf.Folder, w.Slug + ".whatif.json")}");
                WhatIfChanged(s);
            }
            else
            {
                w = WhatIf.Find(s, slug);
                if (w == null) { Append($"No What If {slug} in {WhatIf.Dir(s)}."); return; }
            }
            string key = w.FilePath(s);
            if (whatIfForms.TryGetValue(key, out WhatIfForm open) && !open.IsDisposed) { open.Activate(); return; }
            var form = new WhatIfForm(s, w, this);
            whatIfForms[key] = form;
            form.FormClosed += (o, e) => whatIfForms.Remove(key);
            form.Show(this);
        }

        /// <summary>The tree lists What Ifs from their files: it sees a save at its next look.</summary>
        public event Action<Study> WhatIfSaved;

        public void WhatIfChanged(Study s) => WhatIfSaved?.Invoke(s);

        /// <summary>Why the What If can't be built now (Append'd), or null.</summary>
        string WhatIfProblem(Study s, WhatIf w)
        {
            if (runner.Busy) return "A command is running: wait for it (or Stop).";
            if (!File.Exists(s.Config)) return $"No config yet ({s.Config}): run 1 Geometry first.";
            var problems = w.Problems(s.LoadChoices(settings), s.LoadFacts(), File.ReadAllText(s.Config), s);
            if (problems.Count > 0) return $"What If \"{w.Name}\": " + string.Join("; ", problems);
            if (w.HasDimensions && Dimensions == null) return "Dimension parameters need SOLIDWORKS (the add-in's own dimensions): not here.";
            return null;
        }

        /// <summary>A built sweep with runs in it: ask before building over it.</summary>
        bool ConfirmRebuild(Study s, WhatIf w)
        {
            string dir = w.SweepDir(s);
            if (!Directory.Exists(dir) || !Directory.EnumerateFiles(dir, "log.*", SearchOption.AllDirectories).Any()) return true;
            return MessageBox.Show(this,
                $"{dir} holds runs (logs and results). Building replaces its cases: they go.\n\nBuild anyway?",
                "foamtools", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) == DialogResult.Yes;
        }

        /// <summary>The steps that build the What If's sweep: with dimension parameters, each
        /// design point's dimensions set, its geometry exported and rendered with the study's
        /// choices first (the dimensions are put back by <see cref="RestoreDimensions"/>).</summary>
        List<Command> WhatIfBuildSteps(Study s, WhatIf w)
        {
            var steps = new List<Command>();
            if (w.HasDimensions)
            {
                var dims = w.Parameters.Where(p => p.IsDimension).ToList();
                var which = w.Parameters.Select((p, i) => p.IsDimension ? i : -1).Where(i => i >= 0).ToList();
                for (int k = 0; k < w.Points.Count; k++)
                {
                    int point = k;
                    steps.Add(Cmd($"geometry of {w.PointTitle(point)}", x => w.ExportPoint(x, point), x =>
                    {
                        string export = Path.Combine(w.PointDir(x, point), "export");
                        if (Directory.Exists(export)) Study.DeleteTree(export);
                        Directory.CreateDirectory(w.PointDir(x, point));
                        var values = which.Select(i => w.Points[point].Values[i]).ToList();
                        Append($"{w.PointTitle(point)}: " + string.Join(", ", dims.Select((p, j) => $"{p.Text} = {Json.Number(values[j])} {p.UnitFor(null)}")));
                        string problem = Dimensions.Set(x.Document, dims, values);
                        if (problem != null) throw new InvalidOperationException("can't set the dimensions: " + problem);
                    }));
                    steps.Add(Cmd($"import of {w.PointTitle(point)}", x => w.ImportPoint(x, point)));
                }
            }
            steps.Add(Cmd("sweep", x => w.BuildSweep(x), x => w.WriteSweep(x, x.LoadChoices(settings), x.LoadFacts()),
                after: x => Append($"Built {w.Points.Count} design points into {w.SweepDir(x)}.")));
            return steps;
        }

        void RestoreDimensions(WhatIf w)
        {
            if (!w.HasDimensions || Dimensions == null) return;
            string problem = Dimensions.Restore();
            Append(problem == null ? "Dimensions put back as they were (the document isn't saved)." : "Putting the dimensions back: " + problem);
        }

        public void BuildWhatIf(Study s, WhatIf w)
        {
            string problem = WhatIfProblem(s, w);
            if (problem != null) { Append(problem); return; }
            if (!ConfirmRebuild(s, w)) return;
            RunSteps(s, ok => RestoreDimensions(w), WhatIfBuildSteps(s, w).ToArray());
        }

        /// <summary>The Run dialog for a What If: built (if asked), pushed as one study, its
        /// design points queued on the host one after another, followed until the queue ends;
        /// then pulled, read and shown in Compare.</summary>
        public void RunWhatIf(Study s, WhatIf w)
        {
            string problem = WhatIfProblem(s, w);
            if (problem != null) { Append(problem); return; }
            string exe = Runner.FindFoamtools(exePath.Text.Trim());
            if (exe == null) { Append("foamtools.exe not found: give its path below."); return; }
            int code;
            List<string> lines;
            try { code = Runner.Capture(exe, new[] { "hosts" }, s.Folder, 20000, out lines); }
            catch (Exception ex) { Append("foamtools hosts: " + ex.Message); return; }
            var hosts = RunForm.ParseHosts(lines);
            if (code != 0 || hosts.Count == 0)
            {
                Append("foamtools hosts: no run hosts (" + string.Join(" ", lines) + "). Set them up in ~/.foamtools.yaml (README).");
                return;
            }
            Choices c = s.LoadChoices(settings);
            bool built = File.Exists(Path.Combine(w.SweepDir(s), "study.json"));
            using (var form = new RunForm($"What If \"{w.Name}\" ({w.Points.Count} design points)", hosts, HostSetting(), c.Processes ?? 1, built))
            {
                if (form.ShowDialog(this) != DialogResult.OK) return;
                Put("host", form.Host ?? "");
                s.Host = form.Host;
                var steps = new List<Command>();
                int? wanted = form.Processes > 1 ? (int?)form.Processes : null;
                if (wanted != c.Processes)
                {
                    c.Processes = wanted;
                    c.Save(s.ChoicesPath);
                    Append($"processes: {form.Processes} (choices saved; the config is rendered again)");
                    steps.Add(ApplyCommand());
                }
                if (form.Build || steps.Count > 0)
                {
                    if (!ConfirmRebuild(s, w)) return;
                    steps.AddRange(WhatIfBuildSteps(s, w));
                }
                steps.Add(Cmd("push", x => w.Push(x)));
                bool follow = form.LoadResults;
                string where = form.HostName;
                steps.Add(Cmd("run", x => w.Run(x), after: x =>
                {
                    Append($"Queued {w.Points.Count} design points on {where} (one after another).");
                    if (follow) StartWatching(x, w);
                }));
                RunSteps(s, ok => RestoreDimensions(w), steps.ToArray());
            }
        }

        /// <summary>Pull the sweep, then `results` for each design point (one failing doesn't stop the rest).</summary>
        IEnumerable<Command> WhatIfResultSteps(Study s, WhatIf w)
        {
            yield return Cmd("pull", x => w.Pull(x));
            for (int k = 0; k < w.Points.Count; k++)
            {
                int point = k;
                yield return Cmd($"results of {w.PointTitle(point)}", x => w.Results(x, point), optional: true);
            }
        }

        public void CompareWhatIf(Study s, WhatIf w)
        {
            if (!File.Exists(Path.Combine(w.SweepDir(s), "study.json")))
                Append($"What If \"{w.Name}\" isn't built yet (Build): Compare shows the studies.");
            var keys = new List<string> { "study:" + (s.Variant ?? "") };
            for (int k = 0; k < w.Points.Count; k++) keys.Add("case:" + Path.GetFullPath(w.CaseDir(s, k)));
            OpenCompare(s, keys, "study:" + (s.Variant ?? ""), w.Outputs);
        }

        // --- Goal Optimization (Flow Simulation's Parametric Study, Goal Optimization mode) ---

        readonly Dictionary<string, GoalOptForm> goalOptForms = new Dictionary<string, GoalOptForm>(StringComparer.OrdinalIgnoreCase);

        /// <summary>The Goal Optimization window of the study's one named <paramref name="slug"/>;
        /// null: a new one (its name asked).</summary>
        public void OpenGoalOptimization(Study s, string slug)
        {
            if (s == null) return;
            GoalOptimization g;
            if (slug == null)
            {
                string name = Microsoft.VisualBasic.Interaction.InputBox(
                    $"A new Goal Optimization of the study \"{s.Title()}\": one input variable varied within a range until a goal reaches its target value.\n\nName:",
                    "New Goal Optimization", "Goal Optimization " + (GoalOptimization.All(s).Count + 1));
                if (string.IsNullOrWhiteSpace(name)) return;
                g = GoalOptimization.New(s, name);
                g.Save(s);
                Append($"Goal Optimization \"{g.Name}\": {Path.Combine(WhatIf.Folder, g.Slug + GoalOptimization.Ext)}");
                WhatIfChanged(s);
            }
            else
            {
                g = GoalOptimization.Find(s, slug);
                if (g == null) { Append($"No Goal Optimization {slug} in {GoalOptimization.Dir(s)}."); return; }
            }
            string key = g.FilePath(s);
            if (goalOptForms.TryGetValue(key, out GoalOptForm open) && !open.IsDisposed) { open.Activate(); return; }
            var form = new GoalOptForm(s, g, this);
            goalOptForms[key] = form;
            form.FormClosed += (o, e) => goalOptForms.Remove(key);
            form.Show(this);
        }

        /// <summary>Why the Goal Optimization can't run now, or null.</summary>
        string GoalOptProblem(Study s, GoalOptimization g)
        {
            if (runner.Busy) return "A command is running: wait for it (or Stop).";
            if (watched != null) return $"Following the run of {Running(watched, watchedWhatIf)}: Stop following it first.";
            if (!File.Exists(s.Config)) return $"No config yet ({s.Config}): run 1 Geometry first.";
            var problems = g.Problems(s.LoadChoices(settings), s.LoadFacts(), File.ReadAllText(s.Config), s);
            if (problems.Count > 0) return $"Goal Optimization \"{g.Name}\": " + string.Join("; ", problems);
            if (g.Parameter.IsDimension) return $"Goal Optimization \"{g.Name}\": a dimension as the input variable isn't offered yet.";
            return null;
        }

        /// <summary>Saved or moved on: its window shows it again, the tree lists it again.</summary>
        void GoalOptSaved(Study s, GoalOptimization g)
        {
            if (goalOptForms.TryGetValue(g.FilePath(s), out GoalOptForm f) && !f.IsDisposed && f.Optimization == g) f.Fill();
            WhatIfChanged(s);
        }

        /// <summary>Run: calculations already started are followed; else the Run dialog, then the
        /// next calculations (built, pushed, run, followed, pulled, read), on and on until the
        /// goal is within the deviation, the calculations run out, or no solution is in the range.</summary>
        public void RunGoalOptimization(Study s, GoalOptimization g)
        {
            string problem = GoalOptProblem(s, g);
            if (problem != null) { Append(problem); return; }
            var d = g.Decide();
            if (d.Stop != null) { Append($"Goal Optimization \"{g.Name}\": {d.Stop}."); return; }
            if (d.Waiting)
            {
                Append($"Goal Optimization \"{g.Name}\": following step {g.LastStep}'s calculations (started earlier).");
                StartWatching(s, g.StepWhatIf(g.LastStep), g);
                return;
            }
            string exe = Runner.FindFoamtools(exePath.Text.Trim());
            if (exe == null) { Append("foamtools.exe not found: give its path below."); return; }
            int code;
            List<string> lines;
            try { code = Runner.Capture(exe, new[] { "hosts" }, s.Folder, 20000, out lines); }
            catch (Exception ex) { Append("foamtools hosts: " + ex.Message); return; }
            var hosts = RunForm.ParseHosts(lines);
            if (code != 0 || hosts.Count == 0)
            {
                Append("foamtools hosts: no run hosts (" + string.Join(" ", lines) + "). Set them up in ~/.foamtools.yaml (README).");
                return;
            }
            Choices c = s.LoadChoices(settings);
            using (var form = new RunForm($"Goal Optimization \"{g.Name}\"", hosts, HostSetting(), c.Processes ?? 1, false))
            {
                if (form.ShowDialog(this) != DialogResult.OK) return;
                Put("host", form.Host ?? "");
                s.Host = form.Host;
                var steps = new List<Command>();
                int? wanted = form.Processes > 1 ? (int?)form.Processes : null;
                if (wanted != c.Processes)
                {
                    c.Processes = wanted;
                    c.Save(s.ChoicesPath);
                    Append($"processes: {form.Processes} (choices saved; the config is rendered again)");
                    steps.Add(ApplyCommand());
                }
                GoalOptStep(s, g, steps);
            }
        }

        /// <summary>The secant method's next values as a step: a sweep built, pushed and queued,
        /// then followed. A step that doesn't start is taken out again (Run tries it again).</summary>
        void GoalOptStep(Study s, GoalOptimization g, List<Command> steps)
        {
            var d = g.Decide();
            if (d.Stop != null)
            {
                Append($"Goal Optimization \"{g.Name}\": {d.Stop}.");
                GoalOptSaved(s, g);
                return;
            }
            if (d.Waiting) return;
            WhatIf w = g.Begin(d);
            int step = g.LastStep;
            try { g.Save(s); }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException)
            {
                Append($"Goal Optimization \"{g.Name}\": can't save it: {ex.Message}");
                g.Calculations.RemoveAll(x => x.Step == step);
                return;
            }
            GoalOptSaved(s, g);
            string unit = g.Parameter.UnitFor(s.LoadChoices(settings));
            Append($"Goal Optimization \"{g.Name}\", step {step}: {g.Parameter.Text} = "
                   + string.Join(", ", d.Next.Select(Json.Number)) + (unit.Length > 0 ? " " + unit : ""));
            steps.Add(Cmd("sweep", x => w.BuildSweep(x), x => w.WriteSweep(x, x.LoadChoices(settings), x.LoadFacts()),
                after: x => Append($"Built {w.Points.Count} calculation{(w.Points.Count == 1 ? "" : "s")} into {w.SweepDir(x)}.")));
            steps.Add(Cmd("push", x => w.Push(x)));
            steps.Add(Cmd("run", x => w.Run(x), after: x =>
            {
                Append($"Queued step {step} on the run host; followed every minute, the next step made when it ends.");
                StartWatching(x, w, g);
            }));
            RunSteps(s, ok =>
            {
                if (ok) return;
                g.Calculations.RemoveAll(x => x.Step == step && x.Pending);
                try { g.Save(s); } catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException) { /* said below */ }
                Append($"Goal Optimization \"{g.Name}\": step {step} didn't start; its calculations are taken out again (Run tries again).");
                GoalOptSaved(s, g);
            }, steps.ToArray());
        }

        /// <summary>The step's results read (the goal per calculation), then on to the next step.</summary>
        void GoalOptRead(Study s, GoalOptimization g)
        {
            int step = g.LastStep;
            g.ReadStep(s, step, s.LoadChoices(settings));
            try { g.Save(s); }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException) { Append("Saving the Goal Optimization: " + ex.Message); }
            foreach (var c in g.Calculations.Where(x => x.Step == step))
                Append($"  {g.Parameter.Text} = {Json.Number(c.X)}: " + (c.Goal is double v ? $"{g.Goal} = {v.ToString("0.000", System.Globalization.CultureInfo.InvariantCulture)}" : "no result: " + c.Error));
            GoalOptSaved(s, g);
            GoalOptStep(s, g, new List<Command>());
        }

        /// <summary>Compare: the study and every calculation with results, the target goal first.</summary>
        public void CompareGoalOptimization(Study s, GoalOptimization g)
        {
            var keys = new List<string> { "study:" + (s.Variant ?? "") };
            foreach (var c in g.Calculations)
                keys.Add("case:" + Path.GetFullPath(g.StepWhatIf(c.Step).CaseDir(s, c.Point)));
            var goals = new List<string> { g.Goal };
            goals.AddRange(s.LoadChoices(settings).AllGoals.Where(x => x != g.Goal));
            OpenCompare(s, keys, "study:" + (s.Variant ?? ""), goals);
        }

        CompareForm compareForm;

        /// <summary>The Compare window (one at a time): the configuration's studies, the
        /// columns <paramref name="pick"/> names ticked.</summary>
        public void OpenCompare(Study s, IList<string> pick = null, string reference = null, IList<string> goals = null)
        {
            if (s == null) return;
            compareForm?.Close();
            compareForm = new CompareForm(s, this, pick, reference, goals);
            compareForm.Show(this);
        }

        /// <summary>For the Compare window: pulls what isn't here (a sweep once for all its
        /// cases), then `foamtools results` for each column, by full paths.</summary>
        public void UpdateResults(IList<CompareColumn> columns, Action done)
        {
            var target = columns.FirstOrDefault()?.Study ?? study;
            if (target == null || runner.Busy) { Append("A command is running: wait for it (or Stop)."); done?.Invoke(); return; }
            string host = HostSetting();
            string[] OnHost(params string[] a) => host == null ? a : a.Concat(new[] { "--host", host }).ToArray();
            var steps = new List<Command>();
            var pulledSweeps = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var col in columns)
            {
                if (!col.Pulled)
                {
                    string what = col.SweepDir ?? col.CaseDir;
                    if (col.SweepDir == null || pulledSweeps.Add(col.SweepDir))
                        steps.Add(Cmd("pull " + Path.GetFileName(what), x => OnHost("pull", Path.GetFullPath(what)), optional: true));
                }
                var c = col;
                steps.Add(Cmd("results of " + c.Title, x => new[] { "results", Path.GetFullPath(c.CaseDir), "--json", Path.GetFullPath(c.ResultsPath) }, optional: true));
            }
            RunSteps(target, ok => done?.Invoke(), steps.ToArray());
        }

        // --- helpers ---------------------------------------------------------------

        Button Step(string text, string tip, Action click)
        {
            var b = new Button { Text = text, AutoSize = true };
            new ToolTip().SetToolTip(b, tip);
            b.Click += (o, e) =>
            {
                try { click(); }
                catch (Exception ex) { Append($"{text}: {ex.GetType().Name}: {ex.Message}"); SetBusy(runner.Busy); }
            };
            stepButtons.Add(b);
            return b;
        }

        static FlowLayoutPanel Row(params Control[] controls)
        {
            var row = new FlowLayoutPanel { AutoSize = true, WrapContents = true, Margin = new Padding(0, 2, 0, 2) };
            row.Controls.AddRange(controls);
            return row;
        }

        ResultsForm resultsForm;

        /// <summary>The goal table of <paramref name="s"/>'s last results (one window).</summary>
        public void ShowResults(Study s)
        {
            if (s == null) return;
            if (resultsForm != null && !resultsForm.IsDisposed && resultsForm.Tag as string == s.Folder)
            {
                resultsForm.Reload();
                resultsForm.Activate();
                return;
            }
            resultsForm?.Close();
            resultsForm = new ResultsForm(s) { Tag = s.Folder };
            resultsForm.Show(this);
        }

        /// <summary>Adds a line to the log; any thread.</summary>
        public void Append(string line)
        {
            if (InvokeRequired) { BeginInvoke((Action<string>)Append, line); return; }
            if (log.TextLength > 400000) log.Text = log.Text.Substring(log.TextLength - 200000);
            log.AppendText(line + Environment.NewLine);
        }

        void OpenFolder()
        {
            if (study == null) return;
            Directory.CreateDirectory(study.Folder);
            Process.Start(new ProcessStartInfo("explorer.exe", Runner.Quote(study.Folder)) { UseShellExecute = true });
        }

        void BrowseFoamtools()
        {
            using (var dlg = new OpenFileDialog { Filter = "foamtools.exe|foamtools.exe", Title = "foamtools.exe (in the venv's Scripts folder)" })
            {
                if (dlg.ShowDialog(this) != DialogResult.OK) return;
                exePath.Text = dlg.FileName;
                Put("foamtools", dlg.FileName);
            }
        }

        string Get(string key, string fallback) =>
            settings.TryGetValue(key, out string v) && v.Length > 0 ? v : fallback;

        void Put(string key, string value)
        {
            settings[key] = value;
            try { Settings.Save(settings); }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException)
            {
                Append("could not save settings: " + ex.Message);
            }
        }

        /// <summary>Task panes are narrow: rows and labels wrap to the pane's width.</summary>
        protected override void OnResize(EventArgs e)
        {
            base.OnResize(e);
            if (top == null) return;
            var max = new Size(Math.Max(ClientSize.Width - 12, 120), 0);
            foreach (Control c in top.Controls) c.MaximumSize = max;
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                poll.Dispose();
                watchTimer.Dispose();
                watchForm?.Close();
                runner.Stop();
                probe.Stop();
            }
            base.Dispose(disposing);
        }
    }
}
