using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Foamtools.SolidWorksAddin;

// Checks what can be checked without SOLIDWORKS:
//   Check.exe <foamtools.exe> <an export folder (geometry solidworks)> <empty work folder>
//             [--choices choices.json] [--case <a finished case>]
// 1. command-line quoting and study paths; 2. the choices file: the 0.1 pane's settings
// carried over, a JSON round trip, keys it doesn't know kept; 3. the geometry step
// (import, config rendered from the choices, facts.json) and check through Runner in a
// study made in the work folder; 4. the study tree's outline from those choices and
// facts, and a delete; 5. the pane and the tree drawn in plain windows (pane.png,
// tree.png in the work folder). With a choices file that fills everything in, the config
// must have no TODO and foamtools check must pass. With a finished case: its results
// through `foamtools results --json`, read back, goals, the tree's goal group and the goal
// table drawn (results.png). Then studies (clone, render a variant from the shared export,
// active, rename, delete: the deleted clone goes to the Recycle Bin) and the Run dialog's
// parsing (hosts, status), drawn (run.png). Prints PASS/FAIL lines; exit code = failures.
static class Program
{
    static int failures;

    static void Expect(bool ok, string what)
    {
        Console.WriteLine((ok ? "PASS " : "FAIL ") + what);
        if (!ok) failures++;
    }

    [STAThread]
    static int Main(string[] args)
    {
        string given = null, finished = null;
        for (int i = 3; i + 1 < args.Length; i += 2)
        {
            if (args[i] == "--choices") given = Path.GetFullPath(args[i + 1]);
            else if (args[i] == "--case") finished = Path.GetFullPath(args[i + 1]);
            else args = new string[0];
        }
        if (args.Length < 3 || args.Length % 2 == 0)
        {
            Console.WriteLine("usage: Check.exe <foamtools.exe> <export folder> <empty work folder> [--choices f.json] [--case dir]");
            return 2;
        }
        string exe = args[0], export = args[1], work = Path.GetFullPath(args[2]);
        Dpi.Factor = 1f;  // not this program's window's: the 200 % check sets 2

        // 1. quoting (CommandLineToArgvW rules) and paths
        Expect(Runner.Quote("plain") == "plain", "plain argument unquoted");
        Expect(Runner.Quote("a b") == "\"a b\"", "space quoted");
        Expect(Runner.Quote("") == "\"\"", "empty argument kept");
        Expect(Runner.Quote(@"C:\x y\") == "\"C:\\x y\\\\\"", "trailing backslash doubled");
        Expect(Runner.Quote("say \"hi\"") == "\"say \\\"hi\\\"\"", "inner quotes escaped");
        var s0 = new Study(@"C:\p\Housing Rev2.SLDPRT", "Config B");
        Expect(s0.Folder == @"C:\p\Housing Rev2.foamtools\config_b", "study folder " + s0.Folder);
        Expect(s0.Name == "housing_rev2_config_b", "case name " + s0.Name);
        Expect(Study.IsGravity("-y") && Study.IsGravity("z") && !Study.IsGravity("down"), "gravity check");
        Expect(Choices.Gravities.All(Study.IsGravity) && Choices.GravityIndex("-y") == 2 && Choices.GravityIndex(" -Y ") == 2
               && Choices.GravityIndex("z") == 5 && Choices.GravityIndex("x-") < 0 && Choices.GravityIndex(null) < 0,
               "the General page's gravity list is the choices' form (-y), and finds the value it opens with");
        var sv = new Study(@"C:\p\Housing Rev2.SLDPRT", "Config B", "Lying Flat");
        Expect(sv.Folder == @"C:\p\Housing Rev2.foamtools\config_b\studies\lying_flat" && sv.Name == "housing_rev2_config_b_lying_flat",
               "a variant's folder and case name: " + sv.Folder + ", " + sv.Name);
        Expect(sv.ExportDir == s0.ExportDir && sv.Apply()[2] == @"..\..\export" && sv.Export()[2] == @"..\..\export",
               "a variant uses the configuration's export");
        sv.Host = "wsl";
        Expect(sv.Push().Reverse().Take(2).SequenceEqual(new[] { "wsl", "--host" }) && s0.Push().Length == 2, "a chosen run host goes to push/run/status/pull");
        Expect(sv.Paraview().SequenceEqual(new[] { "paraview", sv.Results()[1] }), "ParaView opens the local case (no host): " + string.Join(" ", sv.Paraview()));
        try { new Study("", "x"); Expect(false, "unsaved document refused"); }
        catch (ArgumentException) { Expect(true, "unsaved document refused"); }
        Expect(MaterialChoice.ParseK("55, 55, 2")?.Length == 3 && MaterialChoice.ParseK("200")?[0] == 200
               && MaterialChoice.ParseK("1, 2") == null && MaterialChoice.ParseK("-3") == null, "k parsed: one or three positive values");

        CheckPageFields();

        // 2. the choices file
        Directory.CreateDirectory(work);
        var study = new Study(Path.Combine(work, "Model One.SLDPRT"), "Config A");
        Directory.CreateDirectory(study.Folder);
        CopyTree(export, study.ExportDir);
        var facts0 = study.LoadFacts();
        Expect(facts0.HasExport && !facts0.HasFacts && facts0.Exported.Count > 0, $"manifest read: {facts0.Exported.Count} bodies");
        string firstBody = facts0.Exported[0].Name;
        var old = new Dictionary<string, string>
        {
            ["gravity"] = "+z", ["ambient_degc"] = "31.5", ["skip:" + study.Folder] = firstBody + ", not_a_body",
        };
        var migrated = study.LoadChoices(old);
        Expect(migrated.Gravity == "+z" && migrated.AmbientDegC == 31.5 && migrated.Exclude.Contains(firstBody),
               "the 0.1 pane's gravity, ambient and leave-out carried over");

        Choices c = given != null ? Choices.Load(given) : migrated;
        if (given == null) c.Exclude.Remove("not_a_body");
        c.Save(study.ChoicesPath);
        string once = File.ReadAllText(study.ChoicesPath);
        var back = Choices.Load(study.ChoicesPath);
        Expect(back.ToJson() == once, "choices: save, load, save gives the same file");
        Expect(!once.Contains("\r"), "choices written with LF");
        File.WriteAllText(study.ChoicesPath + ".x", once.TrimEnd().TrimEnd('}') + ",\n  \"later_key\": {\"a\": [1, 2.5, \"t\"]}\n}\n");
        var withExtra = Choices.Load(study.ChoicesPath + ".x");
        Expect(withExtra.ToJson().Contains("\"later_key\"") && withExtra.ToJson().Contains("2.5"), "a key it doesn't know is kept");
        File.Delete(study.ChoicesPath + ".x");
        Choices.Load(study.ChoicesPath).Save(study.ChoicesPath);
        Expect(File.ReadAllText(study.ChoicesPath) == once, "saving unchanged choices changes nothing");

        // 3. geometry: import + render, then check
        int code = RunSync(exe, study.Apply(), study.Folder);
        Expect(code == 0 && File.Exists(study.Config) && File.Exists(study.FactsPath),
               "import rendered " + Path.GetFileName(study.Config) + " and facts.json");
        Expect(study.ConfigName() == study.Name, "config name read back: " + study.ConfigName());
        var facts = study.LoadFacts();
        c = study.LoadChoices();
        int modelled = facts.Exported.Count(b => !c.Exclude.Contains(b.Name));
        Expect(facts.HasFacts && facts.Bodies.Count == modelled, $"facts: {facts.Bodies.Count} bodies imported, {modelled} expected");
        Expect(facts.Bodies.All(b => b.Level > 0 && b.ThicknessM > 0), "facts: a mesh level and wall thickness per body");
        Expect(facts.Library.Count > 0, $"facts: {facts.Library.Count} library materials");
        Expect(facts.Lo != null && facts.Hi != null && facts.Lo[0] < facts.Hi[0], "facts: the bodies' box");
        if (c.DomainMin != null)
        {
            string yaml = File.ReadAllText(study.Config);
            Expect(yaml.Contains("domain:  # chosen"), "a chosen domain reaches the config");
            Expect(back.DomainMin.SequenceEqual(c.DomainMin) && back.DomainMax.SequenceEqual(c.DomainMax), "domain read back");
        }
        Expect(c.Exclude.All(x => !File.ReadAllText(study.Config).Contains(x + ".stl")), "left-out bodies not in the config");
        int todo = StudyTree.TodoCount(study.Config);
        Console.WriteLine($"(config: {todo} TODO; {facts.Contacts.Count} contacts found)");
        code = RunSync(exe, study.Check(), study.Folder);
        if (given != null)
        {
            Expect(todo == 0, "a full choices file leaves no TODO");
            Expect(code == 0, "foamtools check passes the rendered config");
            Expect(c.Contacts.All(x => facts.ContactOf(x.A, x.B) != null), "every contact resistance is on a contact the import found");
        }
        else
        {
            Expect(todo > 0 && code != 0, "empty choices leave TODO (materials, heat) and check says so");
        }
        string yaml1 = File.ReadAllText(study.Config);
        Expect(RunSync(exe, study.Apply(), study.Folder) == 0 && File.ReadAllText(study.Config) == yaml1,
               "rendering again from the same choices gives the same config");

        // 4. the tree's outline
        var top = Outline.Build(c, facts);
        var items = Outline.All(top).ToList();
        Expect(top.Count >= 6 && top[0].Kind == Item.What.General, $"outline: {top.Count} groups, general settings first");
        var sources = items.First(i => i.Kind == Item.What.HeatSource);
        double total = c.Bodies.Values.Sum(b => b.PowerW ?? 0);
        Expect(sources.Children.Count == c.Bodies.Values.Count(b => b.PowerW > 0) && sources.Text.Contains(F(total) + " W"),
               "outline: heat sources " + sources.Text);
        var mats = items.First(i => i.Kind == Item.What.Material);
        Expect(mats.Children.Sum(m => m.Bodies.Count) == modelled, "outline: every modelled body has one material line");
        if (given != null)
        {
            Expect(!top.Any(i => i.Todo), "outline: nothing to do with full choices: "
                   + string.Join("; ", items.Where(i => i.Todo).Select(i => i.Text)));
            var resist = items.First(i => i.Kind == Item.What.Contact);
            Expect(resist.Children.Count(x => x.CanDelete) == c.Contacts.Count, "outline: " + resist.Text);
            var r0 = resist.Children.First(x => x.CanDelete);
            Expect(r0.Text.EndsWith(" K/W") && !r0.Text.Contains("mm²") && r0.Tip.Contains("mm²"),
                   $"outline: a contact resistance named up to its K/W (\"{r0.Text}\"), its area in the tooltip (\"{r0.Tip}\")");
        }
        if (sources.Children.Count > 0)
        {
            var one = sources.Children[0];
            var d = Choices.Load(study.ChoicesPath);
            bool deleted = Outline.Delete(one, d);
            Expect(deleted && (!d.Bodies.TryGetValue(one.Bodies[0], out BodyChoice bc) || bc.PowerW == null),
                   "delete takes the power off " + one.Bodies[0]);
            var again = Outline.All(Outline.Build(d, facts)).First(i => i.Kind == Item.What.HeatSource);
            Expect(again.Children.Count == sources.Children.Count - 1, "outline after the delete: " + again.Text);
        }

        // 5. results
        Results res = null;
        if (finished != null)
        {
            code = RunSync(exe, new[] { "results", finished, "--json", "results.json" }, study.Folder);
            res = Results.Load(study.ResultsPath);
            Expect(code == 0 && res != null && res.Rows.Count > 0, $"results read back: {res?.Rows.Count} outputs");
            var t = res.Rows.First(r => r.IsTemperature);
            Expect(Math.Abs(double.Parse(t.ValueText, System.Globalization.CultureInfo.InvariantCulture) - (t.Value - 273.15)) < 0.006
                   && t.UnitText == "°C", $"temperatures shown in °C: {t.Name} {t.ValueText} {t.UnitText}");
            Expect(res.BalanceText.Contains("mismatch") && res.Limit > 0, res.BalanceText);
            var temps = res.Rows.Where(r => r.Name.StartsWith("T_max_")).Select(r => r.Name).ToList();
            var goals = new List<string> { "T_max_*" };
            var ordered = res.Ordered(goals);
            Expect(ordered.Take(temps.Count).All(r => r.Name.StartsWith("T_max_")), "goals listed first");
            if (temps.Count >= 2)
            {
                var without = Results.WithoutGoal(temps[0], goals, res.Rows.Select(r => r.Name));
                Expect(without.Count == temps.Count - 1 && !without.Contains(temps[0]) && !without.Contains("T_max_*"),
                       "unticking one output of a glob keeps the others: " + string.Join(", ", without));
            }
            Expect(res.Table(goals).Split('\n')[0].StartsWith("output\tgoal\tvalue"), "table for a spreadsheet");
            var g = Choices.Load(study.ChoicesPath);
            g.Goals = new List<string>(goals) { "not_an_output" };
            g.Save(study.ChoicesPath);
            var tree = Outline.All(Outline.Build(g, facts, res)).First(i => i.Kind == Item.What.Goals);
            Expect(tree.Children.Count == temps.Count + 2 && tree.Children[0].Kind == Item.What.SurfaceGoal && tree.Children.Last().Todo,
                   "tree: goals with values after the surface goals, an unknown one flagged: " + tree.Text);
            var d = Choices.Load(study.ChoicesPath);
            Expect(Outline.Delete(tree.Children.Last(), d) && d.Goals.SequenceEqual(goals), "tree: a goal deleted");
            d.Save(study.ChoicesPath);
        }

        study.SetAsidePreviousExport();
        Expect(!Directory.Exists(study.ExportDir) && Directory.Exists(study.ExportDir + ".previous"),
               "an earlier export is set aside");
        // a second time, with the previous export's folders read-only (as OneDrive marks them)
        CopyTree(export, study.ExportDir);
        var ro = new DirectoryInfo(study.ExportDir + ".previous");
        ro.Attributes |= FileAttributes.ReadOnly;
        try
        {
            study.SetAsidePreviousExport();
            Expect(!Directory.Exists(study.ExportDir) && Directory.Exists(study.ExportDir + ".previous"),
                   "a read-only earlier export.previous is replaced");
        }
        catch (Exception ex) { Expect(false, "a read-only earlier export.previous is replaced: " + ex.Message); }
        CopyTree(export, study.ExportDir);

        // 6. studies of the configuration (Flow Simulation's projects): clone, render from
        // the shared export, make active, rename, delete (to the Recycle Bin)
        Expect(Study.Active(study.Document, study.Configuration).Folder == study.Folder && study.All().Count == 1,
               "one study to begin with, and it's the active one");
        var v = study.Clone("Rev B filler");
        Expect(v.Variant == "rev_b_filler" && v.Folder == Path.Combine(study.Folder, "studies", "rev_b_filler")
               && v.Name == study.Name + "_rev_b_filler", "clone: " + v.Folder + ", case " + v.Name);
        Expect(v.ManifestPath == study.ManifestPath, "a clone shares the configuration's export");
        var vc = v.LoadChoices();
        Expect(vc.Title == "Rev B filler" && v.Title() == "Rev B filler" && study.Title() == study.Configuration,
               $"titles: \"{v.Title()}\", the first study's \"{study.Title()}\"");
        vc.Title = null;
        Expect(vc.ToJson() == Choices.Load(study.ChoicesPath).ToJson(), "the clone's choices are the original's, but for its title");
        var v2 = study.Clone("Rev B filler");
        Expect(v2.Variant == "rev_b_filler_2", "a second clone of the same name is numbered: " + v2.Variant);
        Expect(study.All().Select(x => x.Variant ?? "").SequenceEqual(new[] { "", "rev_b_filler", "rev_b_filler_2" }),
               "studies listed: the first, then by name");
        v.MakeActive();
        Expect(Study.Active(study.Document, study.Configuration).Folder == v.Folder && v.IsActive && !study.IsActive, "the clone made active");
        vc = v.LoadChoices();
        vc.Iterations = c.Iterations + 1000;
        var changed = vc.Contacts.FirstOrDefault(x => x.RKPerW != null);
        if (changed != null) changed.RKPerW = 3.88;
        vc.Save(v.ChoicesPath);
        code = RunSync(exe, v.Apply(), v.Folder);
        Expect(code == 0 && File.Exists(v.Config) && File.Exists(v.FactsPath) && v.ConfigName() == v.Name,
               "the clone rendered in its own folder from the shared export: " + Path.GetFileName(v.Config));
        code = RunSync(exe, v.Check(), v.Folder);
        if (given != null) Expect(code == 0, "foamtools check passes the clone's config");
        var la = File.ReadAllLines(study.Config);
        var lb = File.ReadAllLines(v.Config);
        var differ = la.Length != lb.Length ? null : Enumerable.Range(0, la.Length).Where(i => la[i] != lb[i]).Select(i => la[i] + "  ->  " + lb[i]).ToList();
        foreach (string l in differ ?? new List<string>()) Console.WriteLine("  | " + l.Trim());
        Expect(differ != null && differ.Count > 0 && differ.All(l => l.Contains(study.Name) || l.Contains("iterations") || l.Contains("R_m2K_per_W") || l.Contains("K/W")),
               $"the clone's config differs only in its name, iterations and the changed resistance ({differ?.Count} lines)");
        v2.Rename("Lying flat");
        Expect(v2.Title() == "Lying flat" && Directory.Exists(v2.Folder), "renamed: the title, not the folder");
        var group = Outline.Studies(v);
        Expect(group.Children.Count == 3 && group.Children.Count(x => x.Text.StartsWith("▶ ")) == 1
               && group.Children[1].Text.StartsWith("▶ Rev B filler") && !group.Children[0].CanDelete,
               "tree: " + group.Text + ": " + string.Join("; ", group.Children.Select(x => x.Text)));
        try { study.Delete(); Expect(false, "the first study can't be deleted"); }
        catch (InvalidOperationException) { Expect(true, "the first study can't be deleted"); }
        v2.MakeActive();
        v2.Delete();
        Expect(!Directory.Exists(v2.Folder) && Study.Active(study.Document, study.Configuration).Folder == study.Folder,
               "deleting the active study: to the Recycle Bin, the first one active again");
        v.MakeActive();

        // 7. the Run dialog's pieces
        int hc = Runner.Capture(exe, new[] { "hosts" }, work, 20000, out List<string> hostLines);
        var hosts = RunForm.ParseHosts(hostLines);
        Expect(hc != 0 || hosts.Count == hostLines.Count(l => l.Contains(" cases ")), $"foamtools hosts: {hosts.Count} read: " + string.Join("; ", hosts));
        var made = RunForm.ParseHosts(new[]
        {
            @"C:\Users\x\.foamtools.yaml:",
            " * mac          me@192.168.100.1 (or me@mac.local)  cases ~/cases",
            "   wsl          local  cases ~/runs",
        });
        Expect(made.Count == 2 && made[0].IsDefault && made[0].Name == "mac" && made[0].Where == "me@192.168.100.1 (or me@mac.local)"
               && !made[1].IsDefault && made[1].Where == "local", "hosts parsed: " + string.Join("; ", made));
        Expect(RunForm.Running(new[] { "RUNNING (pid 12)", "--- log.x ---" }) == true
               && RunForm.Running(new[] { "NOT RUNNING", "--- log.x ---" }) == false
               && RunForm.Running(new[] { "QUEUE RUNNING (pid 3)", "=== a ===", "RUNNING (pid 4)" }) == true
               && RunForm.Running(new[] { "ssh: connect to host x port 22: Connection refused" }) == null,
               "status read: running, ended, can't tell");

        // 9.-12. phase 2: equation goals, named radiative surfaces, goals, Delete all
        CheckEquations();
        CheckTab();
        CheckSurfaces(exe, study, facts, given != null, work);
        CheckGoals(study, facts, res);
        CheckDeleteAll(study, facts);
        CheckFaces(exe, study, facts, given != null);
        CheckDomain(exe, study, facts, given != null);
        CheckSources(exe, study, facts, given != null);
        CheckSurfaceGoals(exe, study, facts, given != null);
        CheckComponents(exe, study, facts, given != null);
        CheckOuterWalls(exe, study, facts, given != null);
        CheckInlets(exe, study, facts, given != null);
        CheckFans(exe, study, facts, given != null);
        CheckPlates(exe, study, facts, given != null);
        CheckHeatPipes(exe, study, facts, given != null);
        CheckCompareElsewhere(study, res, work);
        CheckGoalOptimization(exe, study, facts);
        CheckWatch(study);

        // 8. the pane and the tree in plain windows, with the stand-in document
        Application.EnableVisualStyles();
        var doc = new DocInfo { Path = study.Document, Configuration = study.Configuration, Variant = v.Variant };
        Draw(new StudyPane(() => doc), 316, 640, Path.Combine(work, "pane.png"));
        Draw(new StudyTree(new Host(v), "doc"), 300, 640, Path.Combine(work, "tree.png"));
        // on a 200 % display (SOLIDWORKS at 192 DPI, WinForms at 96): everything twice the size
        var normal = new StudyTree(new Host(v), "doc");
        var normalResults = new ResultsForm(study);
        Dpi.Factor = 2f;
        var big = new StudyTree(new Host(v), "doc");
        var bigResults = new ResultsForm(study);
        Control Header(Control t) => t.Controls.Cast<Control>().First(x => x is Label);
        Expect(normal.Font.Name == "Segoe UI" && Math.Abs(normal.Font.SizeInPoints - 9) < 0.01 && Header(normal).Font.Bold
               && Math.Abs(Header(normal).Font.SizeInPoints - 9) < 0.01,
               $"WinForms' default font (11 px at any DPI: 4 pt in SOLIDWORKS at 192 DPI) replaced: tree {normal.Font.Name} {F(normal.Font.SizeInPoints)} pt, header bold");
        ListView Columns(Control f) => Descend(f).OfType<ListView>().First();
        Expect(Math.Abs(big.Font.SizeInPoints - 2 * normal.Font.SizeInPoints) < 0.01
               && Math.Abs(Header(big).Font.SizeInPoints - 2 * Header(normal).Font.SizeInPoints) < 0.01 && Header(big).Font.Bold
               && Header(big).Height == 2 * Header(normal).Height
               && Columns(bigResults).Columns[0].Width == 2 * Columns(normalResults).Columns[0].Width && bigResults.Width > normalResults.Width,  // a window is capped at the screen
               $"at 200 %: tree font {F(normal.Font.SizeInPoints)} -> {F(big.Font.SizeInPoints)} pt, header {Header(normal).Height} -> {Header(big).Height} px, "
               + $"goal table {normalResults.Width} -> {bigResults.Width} px, first column {Columns(normalResults).Columns[0].Width} -> {Columns(bigResults).Columns[0].Width} px");
        var moved = new StudyTree(new Host(v), "doc");  // made at 200 %
        Dpi.Factor = 1.5f;  // the session reconnected at 150 %: the tree's timer rescales it
        Dpi.Fit(moved);
        Expect(Math.Abs(moved.Font.SizeInPoints - 1.5 * normal.Font.SizeInPoints) < 0.01 && Header(moved).Height == 57,
               $"scale changed from 200 to 150 %: tree font {F(moved.Font.SizeInPoints)} pt, header {Header(moved).Height} px");
        moved.Dispose();
        Dpi.Factor = 2f;
        Draw(big, 600, 1280, Path.Combine(work, "tree_200.png"));
        Dpi.Factor = 1f;
        Draw(new RunForm(v.Title(), made, null, 8, true), 0, 0, Path.Combine(work, "run.png"));
        Expect(File.Exists(Path.Combine(work, "run.png")), "Run dialog drawn: " + Path.Combine(work, "run.png"));
        Expect(File.Exists(Path.Combine(work, "pane.png")), "pane drawn: " + Path.Combine(work, "pane.png"));
        Expect(File.Exists(Path.Combine(work, "tree.png")), "tree drawn: " + Path.Combine(work, "tree.png"));
        CheckTreeActions(study);
        if (res != null)
        {
            Draw(new ResultsForm(study), 0, 0, Path.Combine(work, "results.png"));
            Expect(File.Exists(Path.Combine(work, "results.png")), "goal table drawn: " + Path.Combine(work, "results.png"));
        }
        CheckPlots(study, work);
        if (res != null) CheckGoalPlots(study, work);
        if (res != null) CheckReport(exe, study, finished);
        CheckAbsent(study, facts, work);
        Expect(RunForm.Running(new[] { "QUEUE RUNNING (pid 3)", "--- queue.log ---", "12:00:01 done a: End", "=== a_dp1 ===", "NOT RUNNING" }) == true
               && RunForm.Running(new[] { "QUEUE NOT RUNNING", "--- queue.log ---", "12:00:01 queue finished", "=== a_dp2 ===", "RUNNING (pid 9)" }) == false,
               "a queued study's status: the queue decides (between two cases it runs on; ended, a stale case pid doesn't count)");
        var whatIf = CheckWhatIf(exe, study, facts, work);
        CheckDimensionFailure(exe, study, facts, doc);
        CheckCompare(study, whatIf, res, work);
        Console.WriteLine(failures == 0 ? "all passed" : $"{failures} failed");
        return failures;
    }

    sealed class WhatIfHost : IWhatIfHost
    {
        public IDimensions Dimensions => null;
        public readonly List<string> Calls = new List<string>();
        public void BuildWhatIf(Study s, WhatIf w) => Calls.Add("build " + w.Slug);
        public void RunWhatIf(Study s, WhatIf w) => Calls.Add("run " + w.Slug);
        public void CompareWhatIf(Study s, WhatIf w) => Calls.Add("compare " + w.Slug);
        public void WhatIfChanged(Study s) => Calls.Add("changed");
    }

    /// <summary>SOLIDWORKS' dimensions, standing in: Set throws what a dropped COM call throws.</summary>
    sealed class ThrowingDimensions : IDimensions
    {
        public readonly List<string> Calls = new List<string>();
        public WhatIfParameter Picked(out string problem) { problem = "stand-in"; return null; }
        public string Set(string document, IList<WhatIfParameter> dims, IList<double> values)
        {
            Calls.Add("set " + string.Join(",", values.Select(Json.Number)));
            throw new System.Runtime.InteropServices.COMException("The remote procedure call failed.", unchecked((int)0x800706BE));
        }
        public string Restore()
        {
            Calls.Add("restore");
            return null;
        }
    }

    // 19b. a dimension's set failing inside SOLIDWORKS (a COMException from the step that sets
    // it): the build stops with the error in the log, the dimensions are put back (Restore
    // called) and the pane isn't left busy.
    static void CheckDimensionFailure(string exe, Study study, Facts facts, DocInfo doc)
    {
        var c = study.LoadChoices();
        var w = WhatIf.New(study, "Failing dimension", c);
        w.Add(new WhatIfParameter
        {
            Kind = WhatIfParameter.Dimension, Target = "D1@Boss-Extrude1@Model One.Part", Label = "D1@Boss-Extrude1@Model One.Part", DimUnit = "mm", Current = 2,
            Variation = new Variation { Values = { 12, 14 } },
        }, c, facts);
        var dims = new ThrowingDimensions();
        var pane = new StudyPane(() => doc) { Dimensions = dims, FoamtoolsPath = exe };
        Exception escaped = null;
        try { pane.BuildWhatIf(study, w); }
        catch (Exception ex) { escaped = ex; }
        Expect(escaped == null && dims.Calls.SequenceEqual(new[] { "set 12", "restore" }) && !pane.StepsRunning
               && pane.LogText.Contains("COMException: The remote procedure call failed.")
               && pane.LogText.Contains("Dimensions put back"),
               $"a COMException setting a dimension: {(escaped == null ? "caught" : "ESCAPED " + escaped.GetType().Name)}; calls {string.Join(", ", dims.Calls)}; "
               + $"pane {(pane.StepsRunning ? "still busy" : "not busy")}; logged: "
               + string.Join(" / ", pane.LogText.Split('\n').Select(l => l.Trim()).Where(l => l.Contains("COMException") || l.Contains("Dimensions put back"))));
        string made = Path.Combine(WhatIf.Dir(study), w.Slug);
        if (Directory.Exists(made)) Directory.Delete(made, true);
        pane.Dispose();
    }

    sealed class CompareHost : ICompareHost
    {
        public readonly List<string> Asked = new List<string>();
        public void UpdateResults(IList<CompareColumn> columns, Action done)
        {
            Asked.AddRange(columns.Select(c => c.Title));
            done();
        }
    }

    static Dictionary<string, object> JObj(object v) => v as Dictionary<string, object> ?? new Dictionary<string, object>();
    static IEnumerable<object> JArr(object v) => v is object[] a ? a : v is System.Collections.ArrayList l ? l.Cast<object>() : Enumerable.Empty<object>();
    static string JStr(Dictionary<string, object> d, string k) => d.TryGetValue(k, out object v) ? v as string : null;
    static double? JNum(Dictionary<string, object> d, string k) => d.TryGetValue(k, out object v) && v != null && !(v is string) && !(v is bool)
        ? Convert.ToDouble(v, System.Globalization.CultureInfo.InvariantCulture) : (double?)null;

    static double Num(string text) => double.Parse(text, System.Globalization.CultureInfo.InvariantCulture);

    /// <summary>The values the rendered config gives each interface's R_m2K_per_W, in order.</summary>
    static List<double?> InterfaceR(string config)
    {
        var list = new List<double?>();
        bool inside = false;
        foreach (string line in config.Replace("\r", "").Split('\n'))
        {
            if (line.Length > 0 && !char.IsWhiteSpace(line[0]) && line[0] != '#') inside = line.StartsWith("interfaces:");
            if (!inside) continue;
            if (System.Text.RegularExpressions.Regex.IsMatch(line, @"^\s*-\s*between:")) list.Add(null);
            var m = System.Text.RegularExpressions.Regex.Match(line, @"R_m2K_per_W:\s*([0-9.eE+-]+)");
            if (m.Success && list.Count > 0) list[list.Count - 1] = Num(m.Groups[1].Value);
        }
        return list;
    }

    // 19. What If analyses (Flow Simulation's Parametric Study, What If mode): variations,
    // design points (combinations, combined groups), the input variables Flow Simulation
    // offers from the choices, their dotted keys against the rendered config, the file read
    // back, the sweep built by foamtools (study.json read back), a dimension parameter's
    // per-point geometry (the export copied in for SOLIDWORKS' and rendered by `geometry
    // import`), the window drawn and driven, the tree's What If group and menu.
    static WhatIf CheckWhatIf(string exe, Study study, Facts facts, string work)
    {
        var inv = System.Globalization.CultureInfo.InvariantCulture;
        Expect(new Variation { Type = Variation.RangeStep, Min = 0, Max = 1, Step = 0.25 }.Expand().SequenceEqual(new[] { 0, 0.25, 0.5, 0.75, 1.0 })
               && new Variation { Type = Variation.RangeNumber, Min = 0.1, Max = 0.9, Number = 3 }.Expand().SequenceEqual(new[] { 0.1, 0.5, 0.9 })
               && new Variation { Type = Variation.StepAround, Basic = 10, Step = 2, Negative = 1, Positive = 2 }.Expand().SequenceEqual(new double[] { 8, 10, 12, 14 })
               && new Variation { Type = Variation.RangeStep, Min = 0, Max = 0.3, Step = 0.1 }.Expand().SequenceEqual(new[] { 0, 0.1, 0.2, 0.3 })
               && Variation.ParseList("1, 2;3 4.5").SequenceEqual(new[] { 1, 2, 3, 4.5 }) && Variation.ParseList("1, x") == null,
               "variations: range with step, range with number, step around (no round-off: 0.1 x 3 = 0.3), discrete values typed");
        var c = study.LoadChoices();
        string config = File.ReadAllText(study.Config);
        var w = WhatIf.New(study, "Ambient & surface", c);
        Expect(w.Slug == "ambient_surface" && w.Outputs.SequenceEqual(c.AllGoals)
               && System.Text.RegularExpressions.Regex.IsMatch(w.SweepName(study), "^ambient_surf_[0-9a-f]{6}$"),
               $"a new What If: file {w.Slug}, sweep {w.SweepName(study)} (12 characters of its name, a hash), the study's {c.AllGoals.Count} goals as output parameters");
        CheckSweepNames(study, w);
        var offered = w.Offered(c, facts);
        var bodies = WhatIf.Modelled(c, facts);
        int expected = 2 + bodies.Count(b => c.Bodies.TryGetValue(b, out BodyChoice bc) && bc.PowerW > 0) + (c.Radiation ? bodies.Count : 0)
            + c.Materials.Values.Sum(m => m.Orthotropic ? 3 : 1) + c.Contacts.Count(x => bodies.Contains(x.A) && bodies.Contains(x.B)) + bodies.Count;
        Expect(offered.Count == expected && offered.All(p => p.Variation.Expand().Count == 1 || p.CurrentIn(c, facts) == null),
               $"Add Simulation Parameter offers {offered.Count} settings ({expected} expected), each starting at its value in the study: "
               + string.Join("; ", offered.Take(6).Select(p => p.Text + " " + p.Variation.Text)));

        // ambient (2 values) x a body's emissivity or power (2 values): 4 design points
        var ambient = offered.First(p => p.Kind == WhatIfParameter.Ambient);
        ambient.Variation = new Variation { Values = { c.AmbientDegC, c.AmbientDegC + 10 } };
        var second = offered.FirstOrDefault(p => p.Kind == WhatIfParameter.Emissivity) ?? offered.First(p => p.Kind == WhatIfParameter.Power);
        second.Variation = second.Kind == WhatIfParameter.Emissivity
            ? new Variation { Type = Variation.RangeNumber, Min = 0.1, Max = 0.9, Number = 2 }
            : new Variation { Type = Variation.RangeNumber, Min = 1, Max = 2, Number = 2 };
        w.Add(ambient, c, facts);
        w.Add(second, c, facts);
        Expect(w.Points.Count == 4 && w.Points[0].Values.SequenceEqual(new[] { c.AmbientDegC, second.Variation.Min })
               && w.Points[1].Values.SequenceEqual(new[] { c.AmbientDegC, second.Variation.Max }) && w.Points[2].Values[0] == c.AmbientDegC + 10,
               "design points: every combination, the first input variable slowest: " + string.Join(" | ", Enumerable.Range(0, w.Points.Count).Select(k => w.PointText(k, c))));
        Expect(w.Problems(c, facts, config).Count == 0, "no problems: " + string.Join("; ", w.Problems(c, facts, config)));

        // the dotted keys of every kind the study offers, against the rendered config
        var interfaces = WhatIf.Interfaces(config);
        var rs = InterfaceR(config);
        var report = new List<string>();
        bool keysOk = true;
        foreach (var p in offered)
        {
            double now = p.CurrentIn(c, facts) ?? 1;
            var kv = WhatIf.Setting(p, now, c, facts, interfaces);
            if (kv == null) { keysOk = false; report.Add(p.Text + ": no key"); continue; }
            string k = kv.Value.Key, val = kv.Value.Value;
            bool ok;
            switch (p.Kind)
            {
                case WhatIfParameter.Ambient: ok = k == "physics.ambient.T_degC" && Num(val) == c.AmbientDegC; break;
                case WhatIfParameter.Background: ok = k == "mesh.background_cell_size_m" && Math.Abs(Num(val) - now / 1000) < 1e-12; break;
                case WhatIfParameter.Power: ok = k == $"regions.{WhatIf.Region(c, p.Target)}.heat_sources" && val == $"[{{ power_W: {Json.Number(now)} }}]"; break;
                case WhatIfParameter.Emissivity: ok = k == $"regions.{WhatIf.Region(c, p.Target)}.emissivity"; break;
                case WhatIfParameter.Level: ok = k == $"regions.{WhatIf.Region(c, p.Target)}.mesh.level" && val == $"[{(int)now}, {(int)now}]"; break;
                case WhatIfParameter.K: ok = k == $"materials.{p.Target}.k_W_per_mK" + (p.Component >= 0 ? "." + p.Component : ""); break;
                case WhatIfParameter.Contact:
                    var m = System.Text.RegularExpressions.Regex.Match(k, @"^interfaces\.(\d+)\.contact\.R_m2K_per_W$");
                    int i = m.Success ? int.Parse(m.Groups[1].Value) : -1;
                    double? inConfig = i >= 0 && i < rs.Count ? rs[i] : null;
                    // the import writes 6 significant figures
                    ok = inConfig != null && Math.Abs(Num(val) - inConfig.Value) <= 5e-6 * inConfig.Value;
                    if (!ok) report.Add($"{p.Text}: {k} = {val}, the config's {inConfig}");
                    break;
                default: ok = false; break;
            }
            keysOk &= ok;
        }
        Expect(keysOk, $"every offered setting's dotted key, and a contact's R (K/W x area) equal to the rendered config's ({interfaces.Count} interfaces)"
               + (report.Count > 0 ? ": " + string.Join("; ", report) : ""));
        var ortho = c.Materials.FirstOrDefault(m => m.Value.Orthotropic);
        if (ortho.Key != null)
        {
            var kz = new WhatIfParameter { Kind = WhatIfParameter.K, Target = ortho.Key, Component = 2 };
            Expect(WhatIf.Setting(kz, 3, c, facts, interfaces)?.Key == $"materials.{ortho.Key}.k_W_per_mK.2" && kz.CurrentIn(c, facts) == ortho.Value.K[2],
                   $"an orthotropic material's kz: materials.{ortho.Key}.k_W_per_mK.2, now {Json.Number(ortho.Value.K[2])}");
        }

        // combined (Flow Simulation's Combine): one design point per value
        var wc = WhatIf.New(study, "Combined", c);
        wc.Add(new WhatIfParameter { Kind = WhatIfParameter.Ambient, Variation = new Variation { Values = { 20, 30, 40 } } }, c, facts);
        wc.Add(new WhatIfParameter { Kind = WhatIfParameter.Background, Variation = new Variation { Values = { 10, 12 } } }, c, facts);
        string refused = wc.Combine(new[] { 0, 1 });
        wc.Parameters[1].Variation = new Variation { Values = { 10, 12, 14 } };
        string combined = wc.Combine(new[] { 0, 1 });
        Expect(refused != null && combined == null && wc.Points.Count == 3 && wc.Points[2].Values.SequenceEqual(new double[] { 40, 14 }),
               $"Combine: refused for 3 and 2 values (\"{refused}\"), then 3 design points taken together");
        wc.Separate(new[] { 0 });
        Expect(wc.Points.Count == 9, "Separate: every combination again (9)");

        // a value out of range is a problem, named
        w.Points[3].Values[1] = second.Kind == WhatIfParameter.Emissivity ? 1.5 : -1;
        var probs = w.Problems(c, facts, config);
        Expect(probs.Count == 1 && probs[0].StartsWith("Design point 4, "), "a value out of range is named: " + string.Join("; ", probs));
        try { w.SweepYaml(study, c, facts, config); Expect(false, "no sweep with a problem"); }
        catch (InvalidOperationException ex) { Expect(ex.Message.Contains("Design point 4"), "no sweep written with a problem: " + ex.Message); }
        w.Points[3].Values[1] = second.Variation.Max;

        // the file: saved, read back the same
        w.Points[3].Edited = true;
        w.Save(study);
        string text = File.ReadAllText(w.FilePath(study));
        var back = WhatIf.Load(w.FilePath(study));
        Expect(back.ToJson() == text && !text.Contains("\r") && back.Points[3].Edited && back.Parameters[1].Variation.Type == Variation.RangeNumber,
               "What If saved (LF), loaded, saved: the same file " + w.FilePath(study));
        Expect(WhatIf.All(study).Count == 1 && WhatIf.Find(study, w.Slug) != null, "the study's What Ifs listed from whatif\\");

        // the sweep, built by foamtools
        w.WriteSweep(study, c, facts);
        string yaml = File.ReadAllText(w.SweepFile(study));
        Console.WriteLine(string.Join("\n", yaml.Split('\n').Select(l => "  | " + l)));
        Expect(yaml.Contains("base: ../" + study.Name + ".yaml") && yaml.Contains("  dp4:") && !yaml.Contains("\r") && yaml.All(ch => ch < 128),
               "the sweep file: the study's config as the base, a variant per design point (dp1-dp4), ASCII, LF");
        int code = RunSync(exe, w.BuildSweep(study), study.Folder);
        string studyJson = Path.Combine(w.SweepDir(study), "study.json");
        Expect(code == 0 && File.Exists(studyJson), "foamtools study sweep built it: " + w.SweepDir(study));
        var sj = JObj(new System.Web.Script.Serialization.JavaScriptSerializer().DeserializeObject(File.ReadAllText(studyJson)));
        var cases = JArr(sj.TryGetValue("cases", out object cs) ? cs : null).Select(JObj).ToList();
        bool settingsOk = cases.Count == 4;
        for (int k = 0; k < cases.Count && settingsOk; k++)
        {
            var sets = JObj(cases[k]["settings"]);
            settingsOk &= JStr(cases[k], "variant") == WhatIf.Variant(k) && JStr(cases[k], "name") == w.CaseName(study, k)
                          && JNum(sets, "physics.ambient.T_degC") == w.Points[k].Values[0]
                          && File.Exists(Path.Combine(w.CaseDir(study, k), "Allrun"));
        }
        Expect(settingsOk, $"study.json read back: {cases.Count} cases, each its design point's ambient, built");
        Expect(Enumerable.Range(0, 4).All(k => w.PointState(study, k) == "built"), "design points' state: built");

        // a dimension parameter: each design point's geometry exported (here: the export
        // copied, as SOLIDWORKS would write it), rendered with the study's choices, its
        // variant starting from that config
        var wd = WhatIf.New(study, "Wall thickness", c);
        wd.Add(new WhatIfParameter
        {
            Kind = WhatIfParameter.Dimension, Target = "D1@Boss-Extrude1@Model One.Part", Label = "D1@Boss-Extrude1@Model One.Part", DimUnit = "mm", Current = 2,
            Variation = new Variation { Values = { 2, 3 } },
        }, c, facts);
        wd.Add(new WhatIfParameter { Kind = WhatIfParameter.Ambient, Variation = new Variation { Values = { c.AmbientDegC } } }, c, facts);
        var exportArgs = wd.ExportPoint(study, 1);
        Expect(wd.HasDimensions && wd.Points.Count == 2 && exportArgs[0] == "geometry" && exportArgs[1] == "solidworks"
               && exportArgs[2] == @"whatif\wall_thickness\dp2\export" && (study.Configuration.Length == 0 || exportArgs.Contains("--configuration")),
               "a dimension's design point exported into whatif\\<name>\\dp<k>\\export: " + Runner.Join(exportArgs));
        Expect(WhatIf.Setting(wd.Parameters[0], 3, c, facts, interfaces) == null && wd.Parameters[0].UnitFor(c) == "mm",
               "a dimension changes the geometry, not a setting (no dotted key)");
        bool imported = true;
        for (int k = 0; k < 2; k++)
        {
            CopyTree(study.ExportDir, Path.Combine(wd.PointDir(study, k), "export"));
            imported &= RunSync(exe, wd.ImportPoint(study, k), study.Folder) == 0 && File.Exists(wd.PointConfig(study, k));
        }
        Expect(imported, "each design point's export rendered with the study's choices: " + wd.PointConfig(study, 0));
        wd.WriteSweep(study, c, facts);
        string dyaml = File.ReadAllText(wd.SweepFile(study));
        Expect(dyaml.Contains("    base: wall_thickness/dp1/" + study.Name + ".yaml"), "each variant starts from its design point's config");
        code = RunSync(exe, wd.BuildSweep(study), study.Folder);
        string djson = Path.Combine(wd.SweepDir(study), "study.json");
        Expect(code == 0 && File.Exists(djson) && File.ReadAllText(djson).Contains("wall_thickness/dp2/"),
               "foamtools built the dimension sweep, each case from its own base (study.json records it)");
        wd.Save(study);

        // the window: drawn on each tab and driven
        Application.EnableVisualStyles();
        var host = new WhatIfHost();
        var form = new WhatIfForm(study, WhatIf.Load(w.FilePath(study)), host);
        var a = form.Analysis;
        Expect(form.ParameterList.Items.Count == 2 && form.ScenarioGrid.Columns.Count == 2 + 4
               && form.ScenarioGrid.Columns[5].HeaderText == "Design point 4 *"
               && form.ScenarioGrid.Rows.Cast<DataGridViewRow>().Last().Cells[2].Value as string == "built",
               $"the window: {form.ParameterList.Items.Count} input variables, {form.ScenarioGrid.Columns.Count - 2} design points (the edited one marked *), status built");
        form.ScenarioGrid.Rows[0].Cells[2].Value = "41.5";
        form.CommitCell(0, 2);
        form.ScenarioGrid.Rows[1].Cells[3].Value = "abc";
        form.CommitCell(1, 3);
        Expect(a.Points[0].Values[0] == 41.5 && a.Points[0].Edited && a.Points[1].Values[1] == second.Variation.Max && form.Dirty
               && form.ScenarioGrid.Columns[2].HeaderText == "Design point 1 *",
               "a design point's value typed in the Scenario tab taken (marked *); one that isn't a number put back");
        form.AddPoint();
        form.AddGoal("T_max_*");
        Expect(a.Points.Count == 5 && a.Points[4].Values[0] == c.AmbientDegC && a.Outputs.Contains("T_max_*"),
               "Add Design Point (the study's values) and Add Goal");
        form.SetVariation(1, new Variation { Values = { 0.2, 0.4, 0.6 } });
        Expect(a.Points.Count == 5 && a.Parameters[1].Variation.Values.Count == 3, "a new variation keeps edited design points (Refresh makes them again)");
        Expect(form.Save() && !form.Dirty && host.Calls.Contains("changed") && WhatIf.Load(w.FilePath(study)).Points.Count == 5,
               "Save: written, the tree told");
        a.Points.RemoveAt(4);
        a.Points[0].Values[0] = c.AmbientDegC;
        a.Outputs.Remove("T_max_*");
        a.Parameters[1].Variation = second.Variation;
        a.Save(study);
        form.Dispose();
        foreach (int tab in new[] { 0, 2 })
        {
            var f = new WhatIfForm(study, WhatIf.Load(w.FilePath(study)), host);
            f.Tabs.SelectedIndex = tab;
            string png = Path.Combine(work, tab == 0 ? "whatif_inputs.png" : "whatif_scenario.png");
            Draw(f, 0, 0, png);
            Expect(File.Exists(png), "What If window drawn: " + png);
        }
        var vd = new VariationDialog("ambient", "°C", new Variation { Type = Variation.StepAround, Basic = 25, Step = 5, Negative = 1, Positive = 1 });
        var got = vd.Result(out string vprob);
        Expect(got != null && got.Expand().SequenceEqual(new double[] { 20, 25, 30 }), "Edit Variation reads back what it shows: " + (vprob ?? got.Text));
        Draw(vd, 0, 0, Path.Combine(work, "variation.png"));

        // the tree: the What If group, its menu
        var group = Outline.WhatIfs(study);
        var wi = group.Children.FirstOrDefault(x => x.Key == w.Slug);
        Expect(group.Text == "What If analyses (2)" && wi != null && wi.CanDelete && wi.Children.Count == 2 && wi.Children[1].Children.Count == 4
               && wi.Children[1].Children[3].Text == "Design point 4 * (built)",
               "tree: " + group.Text + ": " + string.Join("; ", group.Children.Select(x => x.Text)));
        var rec = new Recorder(study);
        var st = new StudyTree(rec, "doc") { Dock = DockStyle.Fill };
        using (var tf = new Form { Width = 320, Height = 700, StartPosition = FormStartPosition.Manual, Location = new Point(0, 0) })
        {
            tf.Controls.Add(st);
            tf.Show();
            Application.DoEvents();
            var tv = st.Controls.OfType<TreeView>().Single();
            tv.ExpandAll();
            var nodes = new List<TreeNode>();
            void Walk(TreeNodeCollection ns) { foreach (TreeNode n in ns) { nodes.Add(n); Walk(n.Nodes); } }
            Walk(tv.Nodes);
            var menu = tv.ContextMenuStrip;
            ToolStripMenuItem MenuItem(string t) => menu.Items.OfType<ToolStripMenuItem>().First(x => x.Text.StartsWith(t));
            tv.SelectedNode = nodes.First(n => n.Tag is Item i && i.Kind == Item.What.WhatIf && i.Group);
            menu.Show(tv, new Point(5, 5));
            Application.DoEvents();
            bool insert = MenuItem("Insert ").Available && MenuItem("Insert ").Text == "Insert What If analysis…" && !MenuItem("Delete all").Available;
            menu.Close();
            MenuItem("Insert ").PerformClick();
            tv.SelectedNode = nodes.First(n => n.Tag is Item i && i.Kind == Item.What.WhatIf && i.Key == w.Slug && i.CanDelete);
            menu.Show(tv, new Point(5, 5));
            Application.DoEvents();
            string compareText = MenuItem("Compare ").Text;
            menu.Close();
            MenuItem("Compare ").PerformClick();
            MenuItem("Edit").PerformClick();
            tv.SelectedNode = nodes.First(n => n.Tag is Item i && i.Kind == Item.What.Study && i.Group);
            MenuItem("Compare ").PerformClick();
            Expect(insert && compareText == "Compare design points…" && rec.WhatIfs.SequenceEqual(new[] { "(new)", w.Slug })
                   && rec.Compares.SequenceEqual(new[] { w.Slug, "(studies)" }),
                   $"tree menu: Insert What If analysis on the group, Compare design points / Edit on one, Compare studies on Studies: opened {string.Join(", ", rec.WhatIfs)}; compared {string.Join(", ", rec.Compares)}");
            tf.Close();
        }

        // deleting one: its files to the Recycle Bin, a built sweep stays
        var gone = WhatIf.New(study, "Scratch", c);
        gone.Save(study);
        gone.Delete(study);
        Expect(!File.Exists(gone.FilePath(study)) && WhatIf.All(study).Count == 2, "a What If deleted (to the Recycle Bin)");
        return WhatIf.Load(w.FilePath(study));
    }

    // 1b. the pages' controls: values kept as they change, never read as the page closes.
    // SOLIDWORKS crashed in IPropertyManagerPageTextbox.get_Text called from OnClose (10
    // Dec 2026); every page holds its text, number, check and combo boxes as fields that
    // keep the value (Fields.cs), and warns through the page (shown after it closes). The
    // sources are read for that: no page may hold a bare control again.
    static void CheckPageFields([System.Runtime.CompilerServices.CallerFilePath] string self = "")
    {
        string dir = Path.GetDirectoryName(Path.GetDirectoryName(self));
        if (!File.Exists(Path.Combine(dir ?? "", "Pages.cs"))) { Console.WriteLine("(page sources not found, skipped)"); return; }
        var bare = new System.Text.RegularExpressions.Regex(@"IPropertyManagerPage(Textbox|Numberbox|Checkbox|Combobox)\b");
        var bad = new List<string>();
        int pages = 0;
        foreach (string f in Directory.GetFiles(dir, "*.cs"))
        {
            string name = Path.GetFileName(f);
            if (name == "Fields.cs") continue;
            string src = File.ReadAllText(f);
            if (name == "Pages.cs")
            {
                int at = src.IndexOf("class GeneralPage", StringComparison.Ordinal);
                string helpers = src.Substring(0, at);
                // the base class: bare controls only in the helpers' casts (and its comments)
                foreach (string line in helpers.Split('\n'))
                    if (bare.IsMatch(line) && !line.Contains(")Add(g, id") && !line.TrimStart().StartsWith("///"))
                        bad.Add("Pages.cs base: " + line.Trim());
                src = src.Substring(at);
            }
            if (!System.Text.RegularExpressions.Regex.IsMatch(src, @":\s*Page\b")) continue;
            pages += System.Text.RegularExpressions.Regex.Matches(src, @"class \w+ : Page\b").Count;
            foreach (string line in src.Split('\n'))
            {
                if (bare.IsMatch(line)) bad.Add(name + ": " + line.Trim());
                if (line.Contains("Session.Warn(")) bad.Add(name + " (warn through the page): " + line.Trim());
                if (System.Text.RegularExpressions.Regex.IsMatch(line, @"override void On(Checkbox|Combobox|Numberbox|Textbox)"))
                    bad.Add(name + " (override CheckChanged etc.): " + line.Trim());
            }
        }
        // a refused OK keeps the page open: OnClose raises HRESULT 1 (S_FALSE) as the help's
        // VB.NET example, and the domain page's box stays drawn (OnClosing after Commit)
        string pagesSrc = File.ReadAllText(Path.Combine(dir, "Pages.cs"));
        int on = pagesSrc.IndexOf("public void OnClose(int Reason)", StringComparison.Ordinal);
        string body = on < 0 ? "" : pagesSrc.Substring(on, pagesSrc.IndexOf("static void Later", on, StringComparison.Ordinal) - on);
        int commit = body.IndexOf("Commit()", StringComparison.Ordinal), thrown = body.IndexOf("throw new COMException(", StringComparison.Ordinal);
        Expect(commit > 0 && thrown > commit && body.Contains("\", 1);") && body.LastIndexOf("OnClosing()", StringComparison.Ordinal) > thrown,
               "OnClose: a refused OK raises S_FALSE (the page stays open, its box drawn); OnClosing only once it closes");
        Expect(pages >= 13 && bad.Count == 0,
               $"{pages} pages hold no bare text/number/check/combo control and warn through the page"
               + (bad.Count > 0 ? ": " + string.Join(" | ", bad) : ""));
    }

    // 21. The Watch window (0.21.0; Flow Simulation's Solver Monitor): `foamtools watch
    // --once` (foam-remote.sh frame) every few seconds: '@key value' lines, a blank line,
    // the dashboard. Parsed, shown: state, progress, settle, ssh's notes kept out of the
    // frame; the end said once; an older helper offers `foamtools setup`; the targets are
    // the study's case and its built sweeps.
    static void CheckWatch(Study study)
    {
        var running = new[]
        {
            "@queue 1 running", "@state running", "@case sw_dp1", "@iteration 1234 10000", "@settle 3 62", "",
            "s/sw_dp1   chtMultiRegionSimpleFoam   running 0:12:34   8 processes",
            "step: log.chtMultiRegionSimpleFoam   (written 1 s ago)", "",
            "Iteration 1234 / 10000  [####..........................]  12.3 %   3.2 it/s   to endTime 0:45:39", "",
            "region           kind    target         h    p_rgh  T min K  T max K", "",
        };
        var f = WatchFrame.Parse(running);
        Expect(f.State == "running" && f.Case == "sw_dp1" && f.Iteration == 1234 && f.EndTime == 10000 && f.Moving == 3 && f.Watched == 62
               && f.QueueStarted == 1 && f.QueueRunning == true && !f.Over && f.Body[0].StartsWith("s/sw_dp1") && f.Body.Last().StartsWith("region")
               && f.Progress == "Iteration 1234 / 10000   12.3 %   3.2 it/s   to endTime 0:45:39",
               $"a running sweep's frame parsed: case {f.Case}, iteration {f.Iteration} of {f.EndTime}, settle {f.Moving} of {f.Watched} moving, queue at {f.QueueStarted}; \"{f.Progress}\"");
        var usage = new[] { "# foam-remote.sh - lives on the run host", "#   foam-remote.sh run    <case> [\"command\"]   start a job" };
        Expect(WatchFrame.Parse(usage).OldHelper && !WatchFrame.Parse(running).OldHelper && WatchFrame.Parse(new string[0]).State == null,
               "an older foam-remote.sh (its usage, no '@' lines) is told apart from a frame and from no answer");

        var target = new WatchTarget { Title = "What If \"x\" (2 design points)", Arg = @"cases\sw", Dir = Path.Combine(study.CasesDir, "sw"), Cases = 2, WhatIf = new WhatIf { Name = "x" } };
        string built = Path.Combine(study.CasesDir, "sw_check");
        Directory.CreateDirectory(built);
        File.WriteAllText(Path.Combine(built, "study.json"), "{\"cases\": [{\"name\": \"sw_check_a\"}, {\"name\": \"sw_check_b\"}]}");
        var list = WatchTarget.List(study, WhatIf.All(study));
        File.Delete(Path.Combine(built, "study.json"));
        Directory.Delete(built);
        var said = new List<WatchTarget>();
        using (var form = new WatchForm(study, list, target, () => null, () => null, t => { }, t => said.Add(t)))
        {
            form.CreateControl();
            Expect(form.Target != null && form.Target.Dir == target.Dir, $"the target asked for is picked though not built here ({form.Target?.Title})");
            form.ShowLines(running, new[] { "banner exchange: Connection to UNKNOWN port -1: Connection aborted", "(couldn't reach me@primary)" }, 0);
            Expect(form.StateText == "Running · design point 1 of 2 (sw_dp1)" && form.Bar == 123 && form.ProgressText.StartsWith("Iteration 1234 / 10000")
                   && form.SettleText.Contains("3 of 62") && form.NoteText.Contains("couldn't reach") && !form.BodyText.Contains("banner")
                   && form.BodyText.Contains("region") && form.CanStop && !form.CanLoad && said.Count == 0,
                   $"running: \"{form.StateText}\", bar {form.Bar}/1000, \"{form.SettleText}\"; ssh's notes under it, not in the frame: \"{form.NoteText}\"");
            form.ShowLines(new[] { "@state running", "@case sw_dp1", "", "s/sw_dp1   Allrun   running 0:01:10", "step: log.snappyHexMesh   (written 3 s ago)" }, new string[0], 0);
            Expect(form.Bar == -1 && form.ProgressText.StartsWith("step: log.snappyHexMesh") && form.SettleText == "",
                   $"meshing: a moving bar, \"{form.ProgressText}\"");
            var done = new[] { "@queue 2 ended", "@state ended", "@case sw_dp2", "@iteration 5339 10000", "@settle 0 62", "", "s/sw_dp2   chtMultiRegionSimpleFoam   finished" };
            form.ShowLines(done, new string[0], 0);
            form.ShowLines(done, new string[0], 0);
            Expect(form.StateText.StartsWith("Finished · design point 2 of 2 (sw_dp2)") && form.CanLoad && !form.CanStop && form.Bar == 533
                   && form.SettleText.StartsWith("Settle: all 62") && said.Count == 1 && said[0] == form.Target,
                   $"ended: \"{form.StateText}\", Load results on, the pane told once ({said.Count})");
            form.ShowLines(usage, new[] { "" }, 1);
            Expect(form.OffersSetup && form.StateText.Contains("older"), "an older helper: \"" + form.StateText + "\", Install it (foamtools setup) offered");
            form.ShowLines(new string[0], new[] { "ssh: connect to host primary port 22: Operation timed out" }, 255);
            Expect(form.NoteText.StartsWith("Can't reach the run host: ssh: connect") && !form.OffersSetup,
                   "the host out of reach: \"" + form.NoteText + "\"");
        }
        Expect(list.Count > 0 && list[0].Title == "sw_check (2 cases)" && list[0].Arg == @"cases\sw_check" && list[0].Sweep
               && list.All(t => t.Arg.StartsWith("cases")),
               "targets here: " + string.Join("; ", list.Select(t => t.Title + " = " + t.Arg)));
    }

    // 19b. What If folders short enough for Windows (10 Dec 2026: a study in a OneDrive
    // project folder, 124 characters deep, made 256-character folders under the 0.20 names
    // and the sweep failed, WinError 206): the sweep's name is 12 characters of the What
    // If's and a hash of the study's case name and its own (unique on the run host); a
    // sweep built under the 0.20 name keeps it; a build whose paths would pass 260
    // characters is refused before anything is written, unless Windows long paths are on.
    static void CheckSweepNames(Study study, WhatIf w)
    {
        var other = new Study(Path.Combine(Path.GetDirectoryName(study.Document), "Other Part.SLDPRT"), "Config A");
        var twin = new WhatIf { Name = w.Name, Slug = w.Slug };
        Expect(twin.SweepName(other) != w.SweepName(study) && twin.SweepName(other).StartsWith("ambient_surf_"),
               $"the same What If in another document's study: {twin.SweepName(other)}, not {w.SweepName(study)}");
        string old = Path.Combine(study.CasesDir, w.LongSweepName(study));
        Directory.CreateDirectory(old);
        File.WriteAllText(Path.Combine(old, "study.json"), "{}");
        bool kept = w.SweepName(study) == w.LongSweepName(study);
        File.Delete(Path.Combine(old, "study.json"));
        Directory.Delete(old);
        Expect(kept && w.SweepName(study) != w.LongSweepName(study),
               $"a sweep built under the 0.20 name keeps it ({w.LongSweepName(study)}); none built: {w.SweepName(study)}");
        bool longOn = false;
        using (var k = Microsoft.Win32.Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Control\FileSystem"))
            longOn = k?.GetValue("LongPathsEnabled") is int v && v == 1;
        string deepDoc = Path.Combine(Path.GetDirectoryName(study.Document), new string('d', 60), new string('e', 60), "Deep Model.SLDPRT");
        var deep = new Study(deepDoc, "Config A", "A study with a long name");
        var dw = new WhatIf { Name = "x", Slug = "x", Points = { new DesignPoint() } };
        string tooDeep = dw.PathProblem(deep), shallow = w.PathProblem(study);
        Expect(shallow == null && (longOn ? tooDeep == null : tooDeep != null && tooDeep.Contains("260")),
               longOn ? "Windows long paths are on: no path limit checked"
                      : $"a study {Path.GetFullPath(deep.Folder).Length} characters deep: refused before building (\"{tooDeep}\"); this one ({Path.GetFullPath(study.Folder).Length}) passes");
    }

    // 20. Compare (Flow Simulation's Compare, Delta mode): the configuration's studies and a
    // What If's design points as columns; values and differences from a reference, goals
    // first, outputs a column lacks noted; the table and CSV; the window drawn and driven.
    // Results: the study's real results.json, and copies with temperatures moved by a known
    // amount for the other study and the design points.
    static void CheckCompare(Study study, WhatIf w, Results res, string work)
    {
        if (res == null) { Console.WriteLine("(Compare: no finished case given, skipped)"); return; }
        var js = new System.Web.Script.Serialization.JavaScriptSerializer { MaxJsonLength = int.MaxValue };
        string Shifted(double by, string drop)
        {
            var d = (Dictionary<string, object>)js.DeserializeObject(File.ReadAllText(study.ResultsPath));
            foreach (var o in JArr(d["outputs"]).Select(JObj))
            {
                if (JStr(o, "unit") == "K" && JNum(o, "value") is double v) o["value"] = v + by;
                if (JStr(o, "name") == drop) o["absent"] = true;
            }
            var sb = new StringBuilder();
            Json.Write(sb, d, 0);
            return sb.ToString();
        }
        var t = res.Rows.First(r => r.IsTemperature && !r.IsEquation);
        var other = study.All().First(s => s.Folder != study.Folder);
        File.WriteAllText(other.ResultsPath, Shifted(0.5, t.Name));
        for (int k = 0; k < 3; k++) File.WriteAllText(Path.Combine(w.CaseDir(study, k), "results.json"), Shifted(0.1 * (k + 1), null));

        var cols = Compare.Available(study);
        var mine = cols.Where(x => x.Group.StartsWith("What If \"" + w.Name)).ToList();
        Expect(cols.Count(x => x.SweepDir == null) == study.All().Count && mine.Count == w.Points.Count
               && mine[0].Title == "Design point 1" && mine[0].Detail == w.PointText(0),
               $"Compare offers {cols.Count} columns: the {study.All().Count} studies, the design points of each built What If: "
               + string.Join("; ", cols.Select(x => x.Group + ": " + x.Title)));
        foreach (var col in cols) Compare.Load(col);
        Expect(mine[3].Results == null && mine[3].Problem.StartsWith("no results here yet") && mine[0].Results != null,
               $"a built design point without results says so: \"{mine[3].Problem}\"");
        var pick = new List<CompareColumn> { cols.First(x => x.Study.Folder == study.Folder && x.SweepDir == null), cols.First(x => x.Study.Folder == other.Folder && x.SweepDir == null) };
        pick.AddRange(mine);
        var rows = Compare.Rows(pick, w.Outputs.Count > 0 ? w.Outputs : new List<string> { "T_max_*" });
        var row = rows.First(r => r.Name == t.Name);
        var any = rows.First(r => r.IsTemperature && r.Name != t.Name && !r.Equation && r.Values[1] != null);
        Expect(Math.Abs(Compare.Delta(any, 1, 0).Value - 0.5) < 1e-9 && Compare.DeltaText(any, 1, 0) == "+0.50 K"
               && Math.Abs(Compare.Delta(any, 3, 0).Value - 0.2) < 1e-9 && Compare.Delta(any, 0, 0) == null
               && Compare.ValueText(any, 0) == (any.Values[0].Value - 273.15).ToString("0.00", System.Globalization.CultureInfo.InvariantCulture),
               $"{any.Name}: {Compare.ValueText(any, 0)} °C, the other study {Compare.DeltaText(any, 1, 0)}, design point 2 {Compare.DeltaText(any, 3, 0)}");
        Expect(row.Values[1] == null && row.Notes[1] == "not in the mesh" && Compare.DeltaText(row, 1, 0) == "" && row.Notes[5] == "no results",
               $"{t.Name}, absent in the other study: \"{row.Notes[1]}\"; a column without results: \"{row.Notes[5]}\"");
        {
            // not in one mesh and 0 in the other (results read before `absent` list such
            // outputs as 0): a boundary neither case has, not listed; one with a value is
            var two = pick.Take(2).ToList();
            var zero = two[0].Results.Rows.First(r => !r.IsEquation && !r.IsTemperature);
            var gone = two[1].Results.Rows.First(r => r.Name == zero.Name);
            double was = zero.Value;
            zero.Value = 0;
            two[1].Results.Rows.Remove(gone);
            two[1].Results.Absent.Add(gone);
            var hidden = Compare.Rows(two);
            zero.Value = 1.5;
            var listed = Compare.Rows(two);
            zero.Value = was;
            two[1].Results.Absent.Remove(gone);
            two[1].Results.Rows.Add(gone);
            var kept = listed.FirstOrDefault(r => r.Name == zero.Name);
            Expect(!hidden.Any(r => r.Name == zero.Name) && kept != null && kept.Notes[1] == "not in the mesh"
                   && hidden.Any(r => r.Name == t.Name) && hidden.Count == listed.Count - 1 && hidden.Last().Balance,
                   $"{zero.Name}: 0 in the reference and not in the other mesh: not listed ({hidden.Count} rows); 1.5 W there: listed, \"{kept?.Notes[1]}\"");
        }
        int firstOther = rows.FindIndex(r => !r.Goal && !r.Balance);
        Expect(rows.Take(firstOther < 0 ? rows.Count : firstOther).All(r => r.Goal) && rows.Last().Balance
               && rows.Where(r => r.Goal).All(r => r.Equation || Results.IsGoal(r.Name, w.Outputs.Count > 0 ? w.Outputs : new List<string> { "T_max_*" })),
               $"rows: {rows.Count(r => r.Goal)} goals first (equation goals among them), then the rest, the energy balance last");
        string table = Compare.Table(pick, 0, rows);
        var head = table.Split('\n')[0].Split('\t');
        Expect(head[2].EndsWith("(reference)") && head[4] == "Δ " + pick[1].Title && head.Length == 2 + 1 + 2 * (pick.Count - 1)
               && table.Split('\n').Count(l => l.Length > 0) == rows.Count + 1,
               $"table: {head.Length} columns (value and Δ for each but the reference), {rows.Count} rows");
        string csv = Compare.Csv("a,b\tc\"d\te\n");
        Expect(csv == "\"a,b\",\"c\"\"d\",e\n", "CSV quoting: " + csv.Trim());

        // the window
        var host = new CompareHost();
        var keys = pick.Select(x => x.Key).ToList();
        var form = new CompareForm(study, host, keys, pick[1].Key, w.Outputs);
        Expect(form.Columns.Count == pick.Count && form.ReferenceIndex == 1 && form.Grid.Columns.Count == 2 + 1 + 2 * (pick.Count - 1)
               && form.Grid.Columns[4].Text.EndsWith("(reference)") && form.HeadText.Contains("No results: Design point 4"),
               $"the Compare window: {form.Columns.Count} ticked, reference {form.Columns[form.ReferenceIndex].Title}; \"{form.HeadText.Replace(Environment.NewLine, " / ")}\"");
        Expect(form.SetReference(pick[0].Key) && form.ReferenceIndex == 0 && form.TableText == table, "Delta to this: the reference moved, the table as the model's");
        form.SetChecked(pick[1].Key, false);
        Expect(form.Columns.Count == pick.Count - 1, "a column unticked");
        form.SetChecked(pick[1].Key, true);
        var update = Descend(form).OfType<Button>().First(b => b.Text == "Update results");
        Expect(update.Enabled, "Update results offered for the columns without results");
        form.UpdateResults();  // the button's (PerformClick does nothing in a window not shown)
        Expect(host.Asked.SequenceEqual(new[] { "Design point 4" }), "Update results asks for the one column without: " + string.Join(", ", host.Asked));
        form.Dispose();
        var shown = new CompareForm(study, host, keys, pick[0].Key, w.Outputs);
        Descend(shown).OfType<CheckBox>().First(b => b.Text == "Highlight min/max").Checked = true;
        Draw(shown, 0, 0, Path.Combine(work, "compare.png"));
        Expect(File.Exists(Path.Combine(work, "compare.png")), "Compare drawn: " + Path.Combine(work, "compare.png"));
        File.Delete(other.ResultsPath);
    }

    // 18. cut plots (cht-steady 0.19.0): results.json's plots read, the PNG shown on the
    // results window's second tab; a plane the run didn't write says so. Made-up entries
    // added to a copy of results.json (the real one put back after).
    static void CheckPlots(Study study, string work)
    {
        string path = study.ResultsPath;
        string saved = File.Exists(path) ? File.ReadAllText(path, Encoding.UTF8) : null;
        try
        {
            string png = Path.Combine(work, "plane_made.png");
            using (var bmp = new Bitmap(240, 120))
            {
                using (var g = Graphics.FromImage(bmp))
                using (var brush = new System.Drawing.Drawing2D.LinearGradientBrush(new Rectangle(0, 0, 240, 120), Color.FromArgb(0xcc, 0xe3, 0xfd), Color.FromArgb(0x0e, 0x3d, 0x7e), 0f))
                    g.FillRectangle(brush, 0, 0, 240, 120);
                bmp.Save(png, System.Drawing.Imaging.ImageFormat.Png);
            }
            var js = new System.Web.Script.Serialization.JavaScriptSerializer();
            var d = saved != null ? (Dictionary<string, object>)js.DeserializeObject(saved)
                : new Dictionary<string, object> { ["foamtools_results"] = 1, ["case"] = "made", ["outputs"] = new object[0] };
            d["plots"] = new object[]
            {
                new Dictionary<string, object> { ["name"] = "soc_z", ["normal"] = "z", ["at_m"] = 0.003501, ["png"] = png, ["T_min_K"] = 300.0, ["T_max_K"] = 350.0 },
                new Dictionary<string, object> { ["name"] = "soc_x", ["normal"] = "x", ["at_m"] = 0.05, ["png"] = null, ["T_min_K"] = null, ["T_max_K"] = null },
            };
            File.WriteAllText(path, js.Serialize(d), new UTF8Encoding(false));
            var r = Results.Load(path);
            Expect(r.Plots.Count == 2 && r.Plots[0].Png == png && r.Plots[0].Title == "soc_z (z = 3.501 mm): 26.85 to 76.85 °C"
                   && r.Plots[1].Title == "soc_x (x = 50 mm): not written by the run",
                   "cut plots read: " + string.Join(" | ", r.Plots.Select(p => p.Title)));
            var form = new ResultsForm(study);
            var tabs = Descend(form).OfType<TabControl>().Single();
            tabs.SelectedIndex = 2;
            var pic = Descend(form).OfType<PictureBox>().Single();
            var box = Descend(form).OfType<ComboBox>().Single();
            Expect(tabs.TabPages[2].Text == "Cut plots" && box.Items.Count == 2 && pic.Image != null && pic.Image.Width == 240,
                   $"cut plots tab: {box.Items.Count} planes, picture {pic.Image?.Width} px wide");
            box.SelectedIndex = 1;
            Expect(pic.Image == null, "a plane the run didn't write shows no picture");
            box.SelectedIndex = 0;
            Draw(form, 0, 0, Path.Combine(work, "results_plots.png"));
            Expect(File.Exists(Path.Combine(work, "results_plots.png")), "cut plots drawn: " + Path.Combine(work, "results_plots.png"));
            File.Delete(png);  // the window holds a copy, not the file
            Expect(!File.Exists(png), "the PNG isn't locked by the window");
        }
        finally
        {
            if (saved != null) File.WriteAllText(path, saved, new UTF8Encoding(false));
            else File.Delete(path);
        }
    }

    // 23. the report (Flow Simulation's Report: its help, Report, 6y.html): `foamtools report`
    // of the real case with the study's choices, into the study's folder: one page, nothing
    // beside it; the tab's Report command; the pane's step 8.
    static void CheckReport(string exe, Study study, string finished)
    {
        string[] args = study.Report();
        Expect(args[0] == "report" && args.Contains("--choices") && args[Array.IndexOf(args, "--choices") + 1] == study.ChoicesPath
               && args[args.Length - 1] == "report.html" && study.ReportPath == Path.Combine(study.Folder, "report.html"),
               "report arguments: " + string.Join(" ", args));
        // the stand-in study's case is the real one passed in: report that, with the study's choices
        var real = new List<string>(args) { };
        real[1] = finished;
        int code = RunSync(exe, real.ToArray(), study.Folder);
        string page = File.Exists(study.ReportPath) ? File.ReadAllText(study.ReportPath) : "";
        var c = Choices.Load(study.ChoicesPath);
        Expect(code == 0 && page.StartsWith("<!DOCTYPE html>") && page.Contains("<h2>Goals</h2>") && page.Contains("<h2>Energy balance</h2>")
               && page.Contains("<h2>Goal plots</h2>") && page.Contains("<h2>Setup</h2>") && page.Contains("<figure class=\"plot\">")
               && !System.Text.RegularExpressions.Regex.IsMatch(page, "(src|href)=\"(?!data:)"),
               $"report of the real case: {page.Length / 1024} kB, {System.Text.RegularExpressions.Regex.Matches(page, "<figure class=\"plot\">").Count} goal plots, self-contained: {study.ReportPath}");
        Expect(c.EquationGoals.Count == 0 || c.EquationGoals.All(g => page.Contains(System.Net.WebUtility.HtmlEncode(g.Name))),
               $"its equation goals listed ({c.EquationGoals.Count})");
        Expect(Commands.Items.Any(x => x.Name == "Report" && x.Callback == "CmdReport") && typeof(Addin).GetMethod("CmdReport") != null
               && typeof(StudyPane).GetMethod("MakeReport") != null,
               "tab: Report, its callback public; the pane's step 8 Report");
    }

    // 22. goal plots (Flow Simulation's goal plot: its help, Goal Plot, 5t.html; Goal Plot
    // Pane, 1w.html): `results --json` wrote the case's histories beside results.json; the
    // results window's Goal plot tab lists each with its current, averaged, minimum and
    // maximum value over the settle window, delta, criterion and progress, and draws the
    // selected ones on one axis.
    static void CheckGoalPlots(Study study, string work)
    {
        var r = Results.Load(study.ResultsPath, Choices.Load(study.ChoicesPath));
        string beside = Path.Combine(study.Folder, "results_history.json");
        Expect(File.Exists(beside) && r.History.Count > 0 && r.History.All(s => s.Iterations.Length == s.Values.Length && s.Values.Length > 0),
               $"goal histories written beside the results and read: {r.History.Count} outputs, window {r.HistoryWindow}");
        var t = r.History.FirstOrDefault(s => s.IsTemperature && s.Limit != null && s.Delta != null);
        if (r.HistoryWindow != null)
        {
            Expect(t != null && t.Min <= t.Current && t.Current <= t.Max && t.Min <= t.Averaged && t.Averaged <= t.Max
                   && t.Progress is double p && p > 0 && p <= 100
                   && t.Show(t.Current) == (t.Current - 273.15).ToString("0.000", CultureInfo.InvariantCulture)
                   && Math.Abs(double.Parse(t.Show(t.Delta, true), CultureInfo.InvariantCulture) - t.Delta.Value) <= 1e-4 * t.Delta.Value,
                   $"a temperature goal: {t?.Name} current {t?.Show(t.Current)} °C, delta {t?.Show(t?.Delta, true)} K vs criterion {t?.Show(t?.Limit, true)} K, progress {t?.Progress:0} %");
            Expect(r.History.Where(s => s.Limit != null && s.Delta != null).All(s => s.Settled == (s.Delta < s.Limit)),
                   "settled exactly where delta < criterion (the watcher's test)");
        }
        // made-up histories: a mean-judged flow, progress, a missing file
        string path = Path.Combine(work, "made_history.json");
        File.WriteAllText(path, "{\"foamtools_history\": 1, \"window\": 4, \"outputs\": [{\"name\": \"Q_open\", \"unit\": \"W\", \"limit\": 0.5, "
            + "\"mean\": true, \"delta\": 2.0, \"averaged\": 1.0, \"last_window\": [0.0, 2.0], \"iterations\": [1, 2, 3], \"values\": [0, 2, 1]}]}",
            new UTF8Encoding(false));
        var made = new Results();
        made.LoadHistory(path);
        var q = made.History.Single();
        Expect(made.HistoryWindow == 4 && q.Mean && q.Progress == 25 && !q.Settled && q.Current == 1 && q.UnitText == "W",
               "a made-up history: window 4, judged on half-window means, progress 0.5 / 2 = 25 %");
        made.LoadHistory(Path.Combine(work, "no_such_history.json"));
        Expect(made.History.Count == 0 && made.HistoryWindow == null, "no history file: no goal plots, no error");
        var ticks = GoalPlot.Ticks(0, 1, 5);
        Expect(ticks.Count == 6 && ticks[0] == 0 && Math.Abs(ticks[5] - 1) < 1e-12 && Math.Abs(ticks[1] - 0.2) < 1e-12,
               "axis ticks over 0-1: " + string.Join(" ", ticks.Select(x => x.ToString("G4", CultureInfo.InvariantCulture))));

        var form = new ResultsForm(study);
        var tabs = Descend(form).OfType<TabControl>().Single();
        tabs.SelectedIndex = 1;
        var list = Descend(tabs.TabPages[1]).OfType<ListView>().Single();
        var plot = Descend(form).OfType<GoalPlot>().Single();
        Expect(tabs.TabPages[1].Text == "Goal plot" && list.Items.Count == r.History.Count && list.Columns[1].Text == "Current Value"
               && list.Columns[7].Text == "Criterion" && list.Columns[8].Text == "Progress" && plot.Shown.Count > 0
               && (plot.Shown.All(s => Results.IsGoal(s.Name, Choices.Load(study.ChoicesPath).AllGoals))
                   || plot.Shown.Count == 1 && plot.Shown[0].Name == ((Results.Series)list.Items[0].Tag).Name),
               $"Goal plot tab: {list.Items.Count} rows; drawn at first: the goals (else the first): {string.Join(", ", plot.Shown.Select(s => s.Name))}");
        var tItem = list.Items.Cast<ListViewItem>().First(i => ((Results.Series)i.Tag).IsTemperature);
        var qItem = list.Items.Cast<ListViewItem>().FirstOrDefault(i => ((Results.Series)i.Tag).Unit == "W");
        string tName = ((Results.Series)tItem.Tag).Name;
        form.PlotGoals(new[] { tName, qItem != null ? ((Results.Series)qItem.Tag).Name : tName });
        Expect(plot.Shown.All(s => s.IsTemperature) && plot.Shown.Count == 1 && (qItem == null || plot.Note.Contains("another unit")),
               "one axis: a heat flow picked beside a temperature isn't drawn, and the note says so: " + plot.Note);
        form.PlotGoals(new[] { tName });
        plot.Dock = DockStyle.None;
        plot.Size = new Size(640, 360);
        using (var bmp = plot.Picture())
        {
            bmp.Save(Path.Combine(work, "goal_plot.png"), ImageFormat.Png);
            Expect(bmp.Width == 640 && bmp.Height == 360, $"Save as Image: {bmp.Width} x {bmp.Height} px, " + Path.Combine(work, "goal_plot.png"));
        }
        Draw(form, 0, 0, Path.Combine(work, "results_goal_plot.png"));
        Expect(File.Exists(Path.Combine(work, "results_goal_plot.png")), "goal plot window drawn: " + Path.Combine(work, "results_goal_plot.png"));
    }

    // 19. outputs of boundaries the mesh doesn't have (results.json `absent`, foamtools
    // 9 Dec 2026: bodies that don't touch gave rows of 0 W): kept out of the goal table,
    // the tree and the equation page's list; equations still count them; a goal naming
    // only such outputs says why it has no value. A made-up results.json in the work folder.
    static void CheckAbsent(Study study, Facts facts, string work)
    {
        string path = Path.Combine(work, "results_absent.json");
        var js = new System.Web.Script.Serialization.JavaScriptSerializer();
        Func<string, double, bool, Dictionary<string, object>> row = (n, v, gone) => new Dictionary<string, object>
        {
            ["name"] = n, ["value"] = v, ["change"] = 0.0, ["unit"] = "W", ["quantity"] = "heat", ["region"] = "lid",
            ["patch"] = n.Substring(2), ["absent"] = gone,
        };
        var d = new Dictionary<string, object>
        {
            ["foamtools_results"] = 1, ["case"] = "made", ["finished"] = true, ["last_time"] = "100", ["change_over"] = 50,
            ["outputs"] = new object[]
            {
                row("Q_lid_to_air", -25.0, false), row("Q_lid_to_pedestal", 24.25, false),
                row("Q_lid_to_soc", 0.0, true), row("Q_lid_to_tray", 0.0, true),
                new Dictionary<string, object> { ["name"] = "Q_ssd_to_pcb", ["value"] = 0.0, ["unit"] = "W" },  // no key: an older file
            },
            ["balance"] = new Dictionary<string, object> { ["in_W"] = 28.0, ["out_W"] = 28.0, ["stored_W"] = 0.0, ["rel_error"] = 0.0, ["limit"] = 0.005 },
        };
        File.WriteAllText(path, js.Serialize(d), new UTF8Encoding(false));
        var c = Choices.Load(study.ChoicesPath);
        c.Goals = new List<string> { "Q_lid_to_*", "Q_lid_to_soc" };
        c.EquationGoals = new List<EquationGoal>
        {
            new EquationGoal { Name = "lid_out", Expression = "sum(Q_lid_to_*)", Unit = "W" },
            new EquationGoal { Name = "soc_side", Expression = "Q_lid_to_soc + 1", Unit = "W" },
        };
        var r = Results.Load(path, c);
        Expect(r.Rows.Count(x => !x.IsEquation) == 3 && r.Absent.Select(x => x.Name).SequenceEqual(new[] { "Q_lid_to_soc", "Q_lid_to_tray" }),
               $"absent outputs kept aside: {r.Rows.Count(x => !x.IsEquation)} shown, {r.Absent.Count} aside; a row without the key shown");
        string table = r.Table(c.AllGoals);
        Expect(!table.Contains("Q_lid_to_soc	") && !table.Contains("Q_lid_to_tray") && table.Contains("Q_lid_to_pedestal	yes	"),
               "goal table: no rows for boundaries the mesh doesn't have");
        var eq = r.Rows.Where(x => x.IsEquation).ToList();
        Expect(Math.Abs(eq[0].Value - (-0.75)) < 1e-12 && eq[0].Error == null && Math.Abs(eq[1].Value - 1) < 1e-12 && eq[1].Error == null,
               $"equations still see them: sum(Q_lid_to_*) = {eq[0].ValueText}, Q_lid_to_soc + 1 = {eq[1].ValueText}");
        var tree = Outline.All(Outline.Build(c, facts, r)).First(i => i.Kind == Item.What.Goals);
        var named = tree.Children.FirstOrDefault(x => x.Key == "Q_lid_to_soc" && !x.Equation);
        Expect(!tree.Children.Any(x => x.Key == "Q_lid_to_tray") && named != null && named.Todo && named.Text.Contains("not in the mesh"),
               "tree: absent outputs not listed; a goal naming one says why: " + named?.Text);
        Expect(GoalNames.Candidates(c, facts, r).All(n => n != "Q_lid_to_soc" && n != "Q_lid_to_tray"),
               "equation page: absent outputs not offered");
        File.Delete(path);
    }

    // 9. equation goals: the expression language on made-up outputs
    // the foamtools tab: sections of buttons and flyouts, as Flow Simulation's (no SOLIDWORKS:
    // its layout and that each command is a public method SOLIDWORKS can call by name)
    static void CheckTab()
    {
        var boxes = Commands.Tab.Select(b => b.Name).ToList();
        var buttons = Commands.Tab.SelectMany(b => b.Buttons).ToList();
        var flyouts = Commands.Flyouts;
        // each flyout k is filled by CmdFlyout<k> (the help's example: made empty, filled by its callback)
        var callbacks = Commands.Items.Select(x => x.Callback)
            .Concat(new[] { "CmdEnable", "CmdFlyoutEnable", "CmdFlyoutItemEnable" })
            .Concat(Enumerable.Range(0, flyouts.Length).Select(k => "CmdFlyout" + k)).ToList();
        var missing = callbacks.Where(cb => typeof(Addin).GetMethod(cb, Type.EmptyTypes) == null).ToList();
        Expect(boxes.SequenceEqual(new[] { "Study", "Input data", "Goals", "Run", "Results" }) && buttons.Count == 20 && flyouts.Length == 5
               && Commands.Items.Length == Commands.Items.Select(x => x.Callback).Distinct().Count() && missing.Count == 0
               && typeof(Addin).GetMethod("CmdFlyout" + flyouts.Length) == null,
               $"tab: {buttons.Count} buttons in {boxes.Count} sections ({string.Join(", ", boxes)}), {flyouts.Length} flyouts, "
               + $"{Commands.Items.Length} commands each once, every callback public" + (missing.Count > 0 ? "; MISSING " + string.Join(", ", missing) : ""));
        string Fly(string name) => string.Join(", ", flyouts.First(f => f.Name == name).Items.Select(x => x.Name));
        Expect(Fly("Heat source") == "Volume source, Surface source" && Fly("Electronics") == "Two-resistor component, Heat pipe"
               && Fly("Boundary condition") == "Domain faces, Outer wall" && Fly("Parametric study") == "What If, Goal Optimization"
               && Fly("Goals") == "Volume goals, Contact goals, Surface goal, Global goals, Equation goal"
               && flyouts.All(f => f.Items.All(x => Commands.Items.Any(i => i.Callback == x.Callback))),
               "tab flyouts: " + string.Join("; ", flyouts.Select(f => f.Name + " (" + Fly(f.Name) + ")")));
    }

    static void CheckEquations()
    {
        var values = new Dictionary<string, double>
        {
            ["a"] = 2, ["b"] = 3, ["Q_x_to_1"] = 1, ["Q_x_to_2"] = 4, ["Lid Q"] = 5,
        };
        List<double> Look(string n)
        {
            if (values.TryGetValue(n, out double v)) return new List<double> { v };
            var g = new System.Text.RegularExpressions.Regex("^" + System.Text.RegularExpressions.Regex.Escape(n).Replace("\\*", ".*").Replace("\\?", ".") + "$");
            return values.Where(kv => n.IndexOfAny(new[] { '*', '?' }) >= 0 && g.IsMatch(kv.Key)).Select(kv => kv.Value).ToList();
        }
        double E(string x, out string err) => Equation.Evaluate(x, Look, out err);
        var cases = new (string Expr, double Want)[]
        {
            ("a + b * 2", 8), ("(a + b) * 2", 10), ("2^3^2", 512), ("-a^2", -4), ("2^-1", 0.5),
            ("sum(Q_x_to_*)", 5), ("sum(Q_x_to_*, a, 10)", 17), ("max(a, b, 1)", 3), ("min(a, b)", 2),
            ("abs(a - b)", 1), ("{Lid Q} / 5", 1), ("1e3 * a", 2000), ("2.5E-1 * 4", 1), ("a - - b", 5),
        };
        foreach (var t in cases)
        {
            double got = E(t.Expr, out string err);
            Expect(err == null && Math.Abs(got - t.Want) < 1e-12, $"equation {t.Expr} = {F(t.Want)} (got {F(got)}{(err != null ? ", " + err : "")})");
        }
        var bad = new (string Expr, string Says)[]
        {
            ("Q_x_to_*", "matches 2 outputs"), ("a +", "something missing"), ("nope * 2", "no output nope"),
            ("a / (b - 3)", "not a finite number"), ("(a + b", "')' missing"), ("frob(a)", "no function frob"),
            ("a b", "unexpected 'b'"), ("{Lid Q", "'}' missing"), ("a * * b", "unexpected '*'"),
        };
        foreach (var t in bad)
        {
            double got = E(t.Expr, out string err);
            Expect(double.IsNaN(got) && err != null && err.Contains(t.Says), $"equation {t.Expr}: {err}");
        }
        Expect(Equation.Names("T_max_a + 1e5 * sum(Q_lid_to_*) + {Lid Q} - max(b, 2.5e-3)")
                   .SequenceEqual(new[] { "T_max_a", "Q_lid_to_*", "Lid Q", "b" }),
               "names an expression uses: " + string.Join(", ", Equation.Names("T_max_a + 1e5 * sum(Q_lid_to_*) + {Lid Q} - max(b, 2.5e-3)")));
        Expect(Equation.Parses("max(a, b) / (c - c)", out _) && !Equation.Parses("a + ", out string perr) && perr.Contains("missing"),
               "syntax checked without values (a division by a difference isn't an error then)");
    }

    // 10. named radiative surfaces: the library, the choices, the tree, the config
    static void CheckSurfaces(string exe, Study study, Facts facts, bool full, string work)
    {
        string libPath = Path.Combine(work, "surfaces.json");
        var lib = SurfaceLibrary.Load(libPath);
        Expect(lib.User.Count == 0 && lib.All().Count == 2 && lib.All()[SurfaceLibrary.Blackbody] == 1 && lib.All()[SurfaceLibrary.Whitebody] == 0,
               "surface library: none of the user's yet; blackbody 1 and whitebody 0 pre-defined");
        lib.Save("TCP conversion coat", 0.12);
        lib.Save("Solder mask", 0.9);
        var lib2 = SurfaceLibrary.Load(libPath);
        Expect(lib2.User.Count == 2 && lib2.User["TCP conversion coat"] == 0.12 && !File.ReadAllText(libPath).Contains("\r"),
               "surface library written and read back: " + string.Join(", ", lib2.User.Select(kv => kv.Key + " " + F(kv.Value))));
        bool refused(Action a) { try { a(); return false; } catch (ArgumentException) { return true; } }
        Expect(refused(() => lib2.Save(SurfaceLibrary.Blackbody, 0.5)) && refused(() => lib2.Save("a # b", 0.5))
               && refused(() => lib2.Save("ok", 1.5)) && refused(() => lib2.Save(" padded", 0.5)),
               "surface library refuses a pre-defined name, '#', an emissivity over 1, padded names");
        File.WriteAllText(libPath + ".bad", "{\"something\": 1}");
        try { SurfaceLibrary.Load(libPath + ".bad"); Expect(false, "a file that isn't a surface library is refused"); }
        catch (InvalidDataException) { Expect(true, "a file that isn't a surface library is refused"); }

        // The page loads the library with no path: the user's real one, read only here.
        string real = Path.Combine(Environment.GetEnvironmentVariable("APPDATA") ?? "", "foamtools", "surfaces.json");
        bool existed = File.Exists(real);
        var mine = SurfaceLibrary.Load();
        Expect(string.Equals(mine.FilePath, real, StringComparison.OrdinalIgnoreCase) && File.Exists(real) == existed,
               $"the page's library is {mine.FilePath} ({(existed ? mine.User.Count + " of the user's surfaces" : "no file yet")}; not created by reading)");
        // Shared across studies: two studies' choices both list the library's surfaces, and a
        // study's own value of the same name wins in that study only.
        var studyA = Choices.Load(study.ChoicesPath);
        var studyB = Choices.Load(study.ChoicesPath);
        studyB.Surfaces["TCP conversion coat"] = 0.2;
        var inA = SurfaceLibrary.Load(libPath).All(studyA);
        var inB = SurfaceLibrary.Load(libPath).All(studyB);
        Expect(inA["Solder mask"] == 0.9 && inB["Solder mask"] == 0.9 && inA["TCP conversion coat"] == 0.12 && inB["TCP conversion coat"] == 0.2,
               "library shared by two studies: Solder mask 0.9 in both; TCP conversion coat 0.12 / 0.2 (study B's own)");

        var c = Choices.Load(study.ChoicesPath);
        string before = c.ToJson();
        var bodies = facts.Bodies.Select(b => b.Name).Take(2).ToList();
        var all = lib2.All(c);
        foreach (string b in bodies) c.SetSurface(b, "Solder mask", all["Solder mask"]);
        c.SetSurface(facts.Bodies.Last().Name, null, 0.33);
        c.Save(study.ChoicesPath);
        var back = Choices.Load(study.ChoicesPath);
        Expect(back.ToJson() == c.ToJson() && back.Surfaces.Count == 1 && back.Surfaces["Solder mask"] == 0.9
               && bodies.All(b => back.Bodies[b].Surface == "Solder mask" && back.Bodies[b].Emissivity == null && back.EmissivityOf(b) == 0.9),
               "choices: two bodies on a named surface, read back");
        var rad = Outline.All(Outline.Build(back, facts)).FirstOrDefault(i => i.Kind == Item.What.Emissivity);
        if (back.Radiation)
        {
            var named = rad.Children.FirstOrDefault(x => x.Key == "Solder mask");
            Expect(named != null && named.Bodies.SequenceEqual(bodies) && named.Text == "Solder mask (ε 0.9)" && named.Tip.StartsWith("Solder mask (ε 0.9): ") && named.CanDelete,
                   "tree: bodies grouped by surface name, the name alone, its bodies in the tooltip: " + named?.Tip);
            Expect(rad.Children.Any(x => x.Key == null && x.Text == "ε 0.33" && x.Tip.StartsWith("ε 0.33: ")), "tree: a value of a body's own beside it");
            int code = RunSync(exe, study.Apply(), study.Folder);
            string yaml = File.ReadAllText(study.Config);
            int marked = yaml.Split('\n').Count(l => l.Trim() == "emissivity: 0.9   # Solder mask");
            Expect(code == 0 && marked == bodies.Count, $"config: the named surface's emissivity, named ({marked} bodies)");
            if (full) Expect(RunSync(exe, study.Check(), study.Folder) == 0, "foamtools check passes it");
            // the same emissivities as plain numbers: the same config but the comments
            var plain = Choices.Load(study.ChoicesPath);
            foreach (string b in bodies) plain.SetSurface(b, null, 0.9);
            plain.Save(study.ChoicesPath);
            Expect(!plain.ToJson().Contains("\"surfaces\""), "a surface no body uses is dropped from the choices");
            RunSync(exe, study.Apply(), study.Folder);
            Expect(File.ReadAllText(study.Config) == yaml.Replace("   # Solder mask", ""), "a named surface renders as its emissivity");
            var d = Choices.Load(study.ChoicesPath);
            foreach (string b in bodies) d.SetSurface(b, "Solder mask", 0.9);
            Expect(Outline.Delete(Outline.All(Outline.Build(d, facts)).First(i => i.Kind == Item.What.Emissivity).Children.First(x => x.Key == "Solder mask"), d)
                   && bodies.All(b => d.EmissivityOf(b) == null) && d.Surfaces.Count == 0, "tree: deleting a named surface's item");
        }
        else Console.WriteLine("(radiation off in these choices: the tree's surfaces and the config not checked)");
        File.WriteAllText(study.ChoicesPath, before);
        RunSync(exe, study.Apply(), study.Folder);
    }

    // 15. the computational domain and its faces' conditions (choices boundaries, mounting):
    // the choices read back, the render (wall_<face> boundaries), refusals, the tree, the
    // box's slabs as DomainView draws them (the drawing itself needs SOLIDWORKS)
    static void CheckDomain(string exe, Study study, Facts facts, bool full)
    {
        var c = Choices.Load(study.ChoicesPath);
        string before = c.ToJson();
        Expect(Outline.Build(c, facts)[0].Text == "General settings", "tree: General settings named alone");
        c.Boundaries["x+"] = new BoundaryChoice { Type = "wall", TDegC = 30, Note = "chassis" };
        c.Boundaries["y+"] = new BoundaryChoice { Type = "wall", Emissivity = 0.2 };
        c.Save(study.ChoicesPath);
        var back = Choices.Load(study.ChoicesPath);
        Expect(back.ToJson() == c.ToJson() && back.ConditionOf("x+") == "wall" && back.Boundaries["x+"].TDegC == 30
               && back.ConditionOf("y-") == "open" && back.ConditionOf(c.MountingFace ?? "z-") == (c.MountingFace != null ? "mounting" : "open"),
               "choices: walls on domain faces read back (" + string.Join(", ", Choices.Faces.Select(f => f + " " + back.ConditionOf(f))) + ")");
        int code = RunSync(exe, study.Apply(), study.Folder);
        string yaml = File.ReadAllText(study.Config);
        Expect(code == 0 && yaml.Contains("  wall_x_plus:   # chosen: a still wall, at 30 degC (chassis)")
               && yaml.Contains("    where: { domain: y+ }") && yaml.Contains("T_degC: 30"),
               "config: a wall at 30 °C on x max and an adiabatic one on y max, each its own boundary");
        if (full) Expect(RunSync(exe, study.Check(), study.Folder) == 0, "foamtools check passes it");

        var tree = Outline.All(Outline.Build(back, facts)).ToList();
        var dom = tree.First(i => i.Kind == Item.What.Domain && !i.Group);
        var bc = tree.First(i => i.Kind == Item.What.Domain && i.Group);
        var xmax = bc.Children.First(x => x.Key == "x+");
        Expect(dom.Text == "Computational domain" && dom.CanDelete == (back.DomainMin != null) && bc.Text == "Domain faces"
               && tree.Any(i => i.Kind == Item.What.Folder && i.Key == Outline.BoundaryKey && i.Children.Contains(bc))
               && bc.Children.Count == 6 && xmax.Text == "x max: wall at 30 °C" && xmax.Tip.Contains("(chassis)")
               && bc.Children.First(x => x.Key == "y-").Text == "y min: open" && !bc.Children.First(x => x.Key == "y-").CanDelete
               && Addin.PageOf(xmax) == Addin.EditPage.Domain && Addin.PageOf(bc) == Addin.EditPage.Domain,
               "tree: " + string.Join("; ", bc.Children.Select(x => x.Text)));
        Expect(Outline.Delete(xmax, back) && back.ConditionOf("x+") == "open", "tree: deleting a face's condition makes it open");
        Expect(Outline.DeleteAll(bc, back) >= 1 && Choices.Faces.All(f => back.ConditionOf(f) == "open"), "tree: Delete all opens every face");

        // every face a wall: refused by foamtools, with the reason
        var shut = Choices.Load(study.ChoicesPath);
        shut.MountingFace = null;
        foreach (string f in Choices.Faces) shut.Boundaries[f] = new BoundaryChoice { Type = "wall" };
        shut.Save(study.ChoicesPath);
        var shutRun = RunCapture(exe, study.Apply(), study.Folder);
        Expect(shutRun.code != 0 && shutRun.output.Contains("no domain face is open"), "every face a wall: refused (" + shutRun.output.Trim().Split('\n').Last() + ")");

        double[] lo = { -0.1, -0.2, 0 }, hi = { 0.3, 0.2, 0.5 };
        var slabs = DomainView.Slabs(lo, hi);
        double t = 0.003 * 0.5;
        Expect(slabs.Length == 6 && Math.Abs(slabs[0][0] + 0.1 + t / 2) < 1e-12 && Math.Abs(slabs[0][3] + 0.1 - t / 2) < 1e-12
               && slabs[5][2] < 0.5 && slabs[5][5] > 0.5 && slabs[2][0] == -0.1 && slabs[2][3] == 0.3,
               "the drawn box: a slab across each face, 0.3 % of the largest side thick, as wide as the box");
        if (facts.Lo != null)
        {
            double[] l2 = (double[])lo.Clone(), h2 = (double[])hi.Clone();
            DomainPage.Effective(facts, "z-", l2, h2);
            Expect(Math.Abs(l2[2] - facts.Lo[2]) < 1e-6 && h2[2] == hi[2] && l2[0] == lo[0], "the mounting face drawn at the bodies");
        }
        File.WriteAllText(study.ChoicesPath, before);
        RunSync(exe, study.Apply(), study.Folder);
    }

    // 14. radiative surfaces on faces: the choices, the render (named solids in the STLs,
    // regions.<body>.faces), a face not found (TODO), the tree. The export's faces are made
    // here, one per triangle of two bodies (SOLIDWORKS records each CAD face as a run of
    // triangles; exports made before 9 Dec 2026 have none): the manifest is put back after.
    static void CheckFaces(string exe, Study study, Facts facts, bool full)
    {
        var js = new System.Web.Script.Serialization.JavaScriptSerializer { MaxJsonLength = int.MaxValue };
        byte[] manifestBefore = File.ReadAllBytes(study.ManifestPath);
        string choicesBefore = File.ReadAllText(study.ChoicesPath);
        try
        {
            var m = (Dictionary<string, object>)js.DeserializeObject(Encoding.UTF8.GetString(manifestBefore));
            double scale = (m.TryGetValue("units", out object u) ? u as string : "m") == "mm" ? 1e-3 : 1.0;
            var names = facts.Bodies.Select(b => b.Name).Take(2).ToList();
            var biggest = new Dictionary<string, (double Area, double[] Centre)>();
            foreach (object o in (object[])m["bodies"])
            {
                var b = (Dictionary<string, object>)o;
                string name = b["name"] as string;
                if (!names.Contains(name)) continue;
                var tris = ReadStl(Path.Combine(study.ExportDir, (string)b["file"]), scale);
                b["faces"] = tris.Select(t => (object)new Dictionary<string, object> { ["area_m2"] = Area(t), ["triangles"] = 1 }).ToArray();
                var big = tris.OrderByDescending(Area).First();
                biggest[name] = (Area(big), Enumerable.Range(0, 3).Select(i => (big[0][i] + big[1][i] + big[2][i]) / 3).ToArray());
            }
            File.WriteAllText(study.ManifestPath, js.Serialize(m), new UTF8Encoding(false));
            Expect(biggest.Count == 2, "export: faces recorded for " + string.Join(", ", biggest.Keys));

            var c = Choices.Load(study.ChoicesPath);
            c.Radiation = true;
            c.DefaultEmissivity = c.DefaultEmissivity ?? 0.85;
            FaceChoice Face(string body, double areaScale = 1) => new FaceChoice
            {
                Body = body, AreaM2 = biggest[body].Area * areaScale, PointM = biggest[body].Centre,
                PointAltM = biggest[body].Centre.Select(x => x + 5).ToArray(),  // as from another space: unused
            };
            var a = Face(names[0]);
            c.SetFaceSurface(a, "Solder mask", 0.9);
            c.SetFaceSurface(Face(names[1]), null, 0.42);
            var lost = Face(names[0], 1.5);
            c.SetFaceSurface(lost, null, 0.3);
            c.SetFaceSurface(Face(names[1]), null, 0.42);  // the same face again: replaced, not added
            c.Save(study.ChoicesPath);
            var back = Choices.Load(study.ChoicesPath);
            string json = File.ReadAllText(study.ChoicesPath);
            string diff = string.Join(" | ", back.ToJson().Split('\n').Zip(c.ToJson().Split('\n'), (x, y) => x == y ? null : x + " vs " + y)
                                                 .Where(x => x != null).Take(3));
            Expect(back.ToJson() == c.ToJson(), "choices with faces read back as written" + (diff.Length > 0 ? ": " + diff : ""));
            Expect(back.FaceChoices.Count == 3 && back.FaceChoices[0].Surface == "Solder mask"
                   && back.FaceChoices[0].Emissivity == null && back.EmissivityOf(back.FaceChoices[0]) == 0.9 && back.Surfaces.ContainsKey("Solder mask")
                   && json.Contains("\"faces\": [") && json.Contains("\"point_alt_m\": ["),
                   $"choices: three faces (one named surface; {back.FaceChoices.Count} read), the same face set twice is one entry");

            int code = RunSync(exe, study.Apply(), study.Folder);
            string yaml = File.ReadAllText(study.Config);
            string r0 = GoalNames.Region(back, names[0]), r1 = GoalNames.Region(back, names[1]);
            Expect(code == 0 && yaml.Contains("      solder_mask: { emissivity: 0.9 }   # Solder mask: 1 face")
                   && yaml.Contains("      emissivity_0_42: { emissivity: 0.42 }   # 1 face")
                   && yaml.Contains("      unmatched_1: { emissivity: TODO }"),
                   $"config: {r0} and {r1} get faces: groups; the face of another area is TODO");
            string stl0 = File.ReadAllText(Path.Combine(study.GeometryDir, names[0] + ".stl"));
            Expect(stl0.Contains("solid solder_mask\n") && stl0.Contains("endsolid rest\n") && !stl0.Contains("\r"),
                   $"geometry: {names[0]}.stl holds the named solids solder_mask and rest");
            var noLost = Choices.Load(study.ChoicesPath);
            noLost.SetFaceSurface(lost, null, null);
            noLost.Save(study.ChoicesPath);
            code = RunSync(exe, study.Apply(), study.Folder);
            Expect(code == 0 && !File.ReadAllText(study.Config).Contains("unmatched_"), "the face taken out: no TODO for it");
            if (full) Expect(RunSync(exe, study.Check(), study.Folder) == 0, "foamtools check passes the config with faces");

            var rad = Outline.All(Outline.Build(noLost, facts)).First(i => i.Kind == Item.What.Emissivity);
            var named = rad.Children.FirstOrDefault(x => x.Key == "Solder mask");
            var own = rad.Children.FirstOrDefault(x => x.Faces.Count == 1 && x.Key == null);
            Expect(named != null && named.Faces.Count == 1 && named.Bodies.Count == 0 && named.Tip.Contains(names[0] + " face ")
                   && named.CanDelete && Addin.PageOf(named) == Addin.EditPage.Emissivity,
                   "tree: the face under its surface's name: " + named?.Tip);
            Expect(own != null && own.Tip.StartsWith("ε 0.42: "), "tree: a face's own value: " + own?.Tip);
            var fresh = Choices.Load(study.ChoicesPath);  // the tree deletes from a fresh load
            Expect(Outline.Delete(named, fresh) && fresh.FaceChoices.Count == 1 && !fresh.Surfaces.ContainsKey("Solder mask"),
                   "tree: deleting a face's item drops the face (and its surface, now unused)");
            var both = Choices.Load(study.ChoicesPath);
            both.SetSurface(names[0], "Solder mask", 0.9);
            var group = Outline.All(Outline.Build(both, facts)).First(i => i.Kind == Item.What.Emissivity).Children.First(x => x.Key == "Solder mask");
            Expect(group.Bodies.SequenceEqual(new[] { names[0] }) && group.Faces.Count == 1 && group.Tip.Contains("; "),
                   "tree: a body and a face of the same surface share one item: " + group.Tip);
        }
        finally
        {
            File.WriteAllBytes(study.ManifestPath, manifestBefore);
            File.WriteAllText(study.ChoicesPath, choicesBefore);
            RunSync(exe, study.Apply(), study.Folder);
        }
    }

    // 16. surface heat sources: the choices (sources), the render (power shared by area,
    // a face with an emissivity and a source in one group), the tree's item and Delete.
    // Faces made in the manifest as in 14, one per triangle, put back after.
    static void CheckSources(string exe, Study study, Facts facts, bool full)
    {
        var js = new System.Web.Script.Serialization.JavaScriptSerializer { MaxJsonLength = int.MaxValue };
        byte[] manifestBefore = File.ReadAllBytes(study.ManifestPath);
        string choicesBefore = File.ReadAllText(study.ChoicesPath);
        try
        {
            var m = (Dictionary<string, object>)js.DeserializeObject(Encoding.UTF8.GetString(manifestBefore));
            double scale = (m.TryGetValue("units", out object u) ? u as string : "m") == "mm" ? 1e-3 : 1.0;
            var names = facts.Bodies.Select(b => b.Name).Take(2).ToList();
            var biggest = new Dictionary<string, (double Area, double[] Centre)>();
            foreach (object o in (object[])m["bodies"])
            {
                var b = (Dictionary<string, object>)o;
                string name = b["name"] as string;
                if (!names.Contains(name)) continue;
                var tris = ReadStl(Path.Combine(study.ExportDir, (string)b["file"]), scale);
                b["faces"] = tris.Select(t => (object)new Dictionary<string, object> { ["area_m2"] = Area(t), ["triangles"] = 1 }).ToArray();
                var big = tris.OrderByDescending(Area).First();
                biggest[name] = (Area(big), Enumerable.Range(0, 3).Select(i => (big[0][i] + big[1][i] + big[2][i]) / 3).ToArray());
            }
            File.WriteAllText(study.ManifestPath, js.Serialize(m), new UTF8Encoding(false));
            FaceChoice Face(string body) => new FaceChoice { Body = body, AreaM2 = biggest[body].Area, PointM = biggest[body].Centre };

            var c = Choices.Load(study.ChoicesPath);
            c.Radiation = true;
            c.DefaultEmissivity = c.DefaultEmissivity ?? 0.85;
            c.SetFaceSurface(Face(names[0]), "Solder mask", 0.9);
            c.Sources.Add(new SourceChoice { Name = "pad", PowerW = 3, Faces = { Face(names[0]), Face(names[1]) }, Note = "a heater film" });
            c.Save(study.ChoicesPath);
            var back = Choices.Load(study.ChoicesPath);
            string json = File.ReadAllText(study.ChoicesPath);
            Expect(back.ToJson() == c.ToJson() && back.Sources.Count == 1 && back.Sources[0].Faces.Count == 2 && back.Sources[0].PowerW == 3
                   && json.Contains("\"sources\": {") && json.Contains("\"pad\": {") && !json.Contains("\"emissivity\": null"),
                   "choices: a surface source read back as written");
            string zero = Path.Combine(Path.GetTempPath(), "foamtools-check-zero.choices.json");
            File.WriteAllText(zero, json.Replace("\"power_W\": 3", "\"power_W\": 0"));
            Expect(Choices.Load(zero).Sources.Count == 0 && !SourceChoice.ValidName("1pad")
                   && SourceChoice.ValidName("Pad_2"), "choices: a source of 0 W is dropped; names as config keys");

            int code = RunSync(exe, study.Apply(), study.Folder);
            string yaml = File.ReadAllText(study.Config);
            double Share(string groupName)
            {
                var hit = System.Text.RegularExpressions.Regex.Match(yaml, "      " + groupName + @": \{[^}]*power_W: ([0-9.eE+-]+) \}");
                return hit.Success ? double.Parse(hit.Groups[1].Value, System.Globalization.CultureInfo.InvariantCulture) : double.NaN;
            }
            double s0 = Share("solder_mask_source_pad"), s1 = Share("source_pad");
            double a0 = biggest[names[0]].Area, a1 = biggest[names[1]].Area;
            Expect(code == 0 && yaml.Contains("      solder_mask_source_pad: { emissivity: 0.9, power_W: ")
                   && Math.Abs(s0 - 3 * a0 / (a0 + a1)) < 1e-6 && Math.Abs(s1 - 3 * a1 / (a0 + a1)) < 1e-6,
                   $"config: pad's 3 W shared by area, {s0:G6} W on {names[0]}'s face (with its emissivity) and {s1:G6} W on {names[1]}'s");
            if (full) Expect(RunSync(exe, study.Check(), study.Folder) == 0, "foamtools check passes the config with a surface source");

            var group = Outline.All(Outline.Build(back, facts)).First(i => i.Kind == Item.What.SurfaceSource);
            var item = group.Children.SingleOrDefault();
            Expect(group.Group && group.Text == "Surface sources (3 W)" && item != null && item.Text == "pad: 3 W" && item.Key == "pad"
                   && item.Faces.Count == 2 && item.Tip.Contains("2 faces, shared by area") && item.Tip.EndsWith("a heater film")
                   && item.CanDelete && Addin.PageOf(item) == Addin.EditPage.SurfaceSource && Addin.PageOf(group) == Addin.EditPage.SurfaceSource,
                   "tree: the source by name and power; its faces in the tooltip: " + item?.Tip);
            var heat = Outline.All(Outline.Build(back, facts)).First(i => i.Kind == Item.What.HeatSource);
            Expect(!heat.Todo, "tree: Heat sources isn't TODO with only a surface source");
            var fresh = Choices.Load(study.ChoicesPath);
            Expect(Outline.Delete(item, fresh) && fresh.Sources.Count == 0 && fresh.FaceChoices.Count == 1, "tree: Delete drops the source, not the face's emissivity");
            var all = Choices.Load(study.ChoicesPath);
            all.Sources.Add(new SourceChoice { Name = "b", PowerW = 1, Faces = { Face(names[1]) } });
            Expect(Outline.DeleteAll(Outline.All(Outline.Build(all, facts)).First(i => i.Kind == Item.What.SurfaceSource), all) == 2 && all.Sources.Count == 0,
                   "Delete all: surface sources");
        }
        finally
        {
            File.WriteAllBytes(study.ManifestPath, manifestBefore);
            File.WriteAllText(study.ChoicesPath, choicesBefore);
            RunSync(exe, study.Apply(), study.Folder);
        }
    }

    /// <summary>Section 20: a two-resistor component (choices `components`, cht-steady
    /// 0.21.0): read back, rendered (junction material, top and bottom groups, theta), in the
    /// tree, its page, Delete.</summary>
    static void CheckComponents(string exe, Study study, Facts facts, bool full)
    {
        var js = new System.Web.Script.Serialization.JavaScriptSerializer { MaxJsonLength = int.MaxValue };
        byte[] manifestBefore = File.ReadAllBytes(study.ManifestPath);
        string choicesBefore = File.ReadAllText(study.ChoicesPath);
        try
        {
            var c = Choices.Load(study.ChoicesPath);
            // a body with no contact resistance (theta takes its place) and not left out
            string body = facts.Bodies.Select(b => b.Name).First(n => !c.Contacts.Any(x => x.A == n || x.B == n) && !c.Exclude.Contains(n));
            var m = (Dictionary<string, object>)js.DeserializeObject(Encoding.UTF8.GetString(manifestBefore));
            double scale = (m.TryGetValue("units", out object u) ? u as string : "m") == "mm" ? 1e-3 : 1.0;
            var faces = new List<(double Area, double[] Centre)>();
            foreach (object o in (object[])m["bodies"])
            {
                var b = (Dictionary<string, object>)o;
                if ((b["name"] as string) != body) continue;
                var tris = ReadStl(Path.Combine(study.ExportDir, (string)b["file"]), scale);
                b["faces"] = tris.Select(t => (object)new Dictionary<string, object> { ["area_m2"] = Area(t), ["triangles"] = 1 }).ToArray();
                faces = tris.OrderByDescending(Area).Take(2)
                            .Select(t => (Area(t), Enumerable.Range(0, 3).Select(i => (t[0][i] + t[1][i] + t[2][i]) / 3).ToArray())).ToList();
            }
            File.WriteAllText(study.ManifestPath, js.Serialize(m), new UTF8Encoding(false));
            FaceChoice Face(int k) => new FaceChoice { Body = body, AreaM2 = faces[k].Area, PointM = faces[k].Centre };

            c.Components.Add(new ComponentChoice { Name = "CPU", Body = body, ThetaJc = 0.5, ThetaJb = 4, PowerW = 12,
                                                   Top = { Face(0) }, Bottom = { Face(1) }, Note = "PBGA" });
            c.Save(study.ChoicesPath);
            var back = Choices.Load(study.ChoicesPath);
            string json = File.ReadAllText(study.ChoicesPath);
            Expect(back.ToJson() == c.ToJson() && back.Components.Count == 1 && back.Components[0].ThetaJb == 4
                   && back.Components[0].Top.Count == 1 && json.Contains("\"components\": {") && json.Contains("\"theta_jc_K_per_W\": 0.5"),
                   "choices: a two-resistor component read back as written");
            string bad = Path.Combine(Path.GetTempPath(), "foamtools-check-component.choices.json");
            File.WriteAllText(bad, json.Replace("\"theta_jb_K_per_W\": 4", "\"theta_jb_K_per_W\": 0"));
            Expect(Choices.Load(bad).Components.Count == 0, "choices: a component without theta_jb is dropped");

            int code = RunSync(exe, study.Apply(), study.Folder);
            string yaml = File.ReadAllText(study.Config);
            string region = c.Bodies.TryGetValue(body, out BodyChoice bc) && bc.Region != null ? bc.Region : body;
            Expect(code == 0 && yaml.Contains("two_resistor_junction: { phase: solid, k_W_per_mK: 1000")
                   && yaml.Contains("    material: two_resistor_junction")
                   && yaml.Contains("      cpu_top: {}   # the top of component cpu: 1 face")
                   && yaml.Contains("    two_resistor: { theta_jc_K_per_W: 0.5, theta_jb_K_per_W: 4, top: cpu_top, bottom: cpu_bottom }   # component CPU: PBGA")
                   && yaml.Contains("    heat_sources: [{ power_W: 12 }]"),
                   $"config: {body} rendered as the component CPU (junction, groups, theta, 12 W)");
            if (full) Expect(RunSync(exe, study.Check(), study.Folder) == 0, "foamtools check passes the config with a two-resistor component");

            var group = Outline.All(Outline.Build(back, facts)).First(i => i.Kind == Item.What.TwoResistor);
            var item = group.Children.SingleOrDefault();
            Expect(group.Group && group.Text == "Two-resistor components (12 W)" && item != null
                   && item.Text == $"CPU: {body}, 12 W, θJC 0.5, θJB 4 K/W" && item.Key == "CPU" && item.Faces.Count == 2
                   && item.Tip.Contains($"goal T_max_{region}") && item.Tip.EndsWith("PBGA") && item.CanDelete
                   && Addin.PageOf(item) == Addin.EditPage.TwoResistor && Addin.PageOf(group) == Addin.EditPage.TwoResistor,
                   "tree: the component by name, body, power and theta; its Tj goal in the tooltip: " + item?.Tip);
            var fresh = Choices.Load(study.ChoicesPath);
            Expect(Outline.Delete(item, fresh) && fresh.Components.Count == 0, "tree: Delete drops the component");
            Expect(Commands.Items.Any(x => x.Name == "Two-resistor component" && x.Callback == "CmdTwoResistor")
                   && typeof(Addin).GetMethod("CmdTwoResistor") != null, "tab: Two-resistor component, its callback public on the add-in");
        }
        finally
        {
            File.WriteAllBytes(study.ManifestPath, manifestBefore);
            File.WriteAllText(study.ChoicesPath, choicesBefore);
            RunSync(exe, study.Apply(), study.Folder);
        }
    }

    /// <summary>Section 21: outer walls with a heat transfer coefficient (choices `outer_walls`
    /// and a domain face's h, cht-steady 0.22.0): read back, rendered as a face group's h and
    /// T, `check`, the tree's item, page and Delete, the Domain page's kind and colour.</summary>
    static void CheckOuterWalls(string exe, Study study, Facts facts, bool full)
    {
        var js = new System.Web.Script.Serialization.JavaScriptSerializer { MaxJsonLength = int.MaxValue };
        byte[] manifestBefore = File.ReadAllBytes(study.ManifestPath);
        string choicesBefore = File.ReadAllText(study.ChoicesPath);
        try
        {
            var c = Choices.Load(study.ChoicesPath);
            // an isotropic body, not left out, not a component (an h there can't be reported)
            string body = facts.Bodies.Select(b => b.Name).First(n => !c.Exclude.Contains(n) && !c.Components.Any(k => k.Body == n)
                && !(c.Bodies.TryGetValue(n, out BodyChoice bc) && bc.Material != null
                     && c.Materials.TryGetValue(bc.Material, out MaterialChoice mat) && mat.Orthotropic));
            var m = (Dictionary<string, object>)js.DeserializeObject(Encoding.UTF8.GetString(manifestBefore));
            double scale = (m.TryGetValue("units", out object u) ? u as string : "m") == "mm" ? 1e-3 : 1.0;
            (double Area, double[] Centre) face = (0, null);
            foreach (object o in (object[])m["bodies"])
            {
                var b = (Dictionary<string, object>)o;
                if ((b["name"] as string) != body) continue;
                var tris = ReadStl(Path.Combine(study.ExportDir, (string)b["file"]), scale);
                b["faces"] = tris.Select(t => (object)new Dictionary<string, object> { ["area_m2"] = Area(t), ["triangles"] = 1 }).ToArray();
                var big = tris.OrderByDescending(Area).First();
                face = (Area(big), Enumerable.Range(0, 3).Select(i => (big[0][i] + big[1][i] + big[2][i]) / 3).ToArray());
            }
            File.WriteAllText(study.ManifestPath, js.Serialize(m), new UTF8Encoding(false));

            c.OuterWalls.Add(new OuterWallChoice { Name = "Cooler", HWPerM2K = 500, TDegC = 30,
                                                   Faces = { new FaceChoice { Body = body, AreaM2 = face.Area, PointM = face.Centre } }, Note = "a cold plate" });
            c.Save(study.ChoicesPath);
            var back = Choices.Load(study.ChoicesPath);
            string json = File.ReadAllText(study.ChoicesPath);
            Expect(back.ToJson() == c.ToJson() && back.OuterWalls.Count == 1 && back.OuterWalls[0].HWPerM2K == 500
                   && back.OuterWalls[0].Key == "cooler" && json.Contains("\"outer_walls\": {") && json.Contains("\"Cooler\": {"),
                   "choices: an outer wall read back as written");
            string bad = Path.Combine(Path.GetTempPath(), "foamtools-check-outer.choices.json");
            File.WriteAllText(bad, json.Replace("\"h_W_per_m2K\": 500", "\"h_W_per_m2K\": 0"));
            Expect(Choices.Load(bad).OuterWalls.Count == 0, "choices: an outer wall without h is dropped");

            int code = RunSync(exe, study.Apply(), study.Folder);
            string yaml = File.ReadAllText(study.Config);
            var hit = System.Text.RegularExpressions.Regex.Match(yaml,
                @"\n      ([a-z0-9_]*cooler): \{ [^}\n]*h_W_per_m2K: 500, T_ambient_degC: 30 \}   # [^\n]*outer wall Cooler: 1 face");
            Expect(code == 0 && hit.Success, $"config: {body}'s face rendered as a group with h 500 to 30 degC: {hit.Groups[1].Value}");
            if (full) Expect(RunSync(exe, study.Check(), study.Folder) == 0, "foamtools check passes the config with an outer wall");

            var group = Outline.All(Outline.Build(back, facts)).First(i => i.Kind == Item.What.OuterWall);
            var item = group.Children.SingleOrDefault();
            Expect(group.Group && group.Text == "Outer walls (1)" && item != null && item.Text == "Cooler: h 500 W/m²/K, 30 °C"
                   && item.Key == "Cooler" && item.Faces.Count == 1 && item.Tip.Contains("Q_<region>_…cooler") && item.Tip.EndsWith("a cold plate")
                   && item.CanDelete && Addin.PageOf(item) == Addin.EditPage.OuterWall && Addin.PageOf(group) == Addin.EditPage.OuterWall,
                   "tree: the outer wall by name, h and T; its output in the tooltip: " + item?.Tip);
            var fresh = Choices.Load(study.ChoicesPath);
            Expect(Outline.Delete(item, fresh) && fresh.OuterWalls.Count == 0, "tree: Delete drops the outer wall");
            Expect(Commands.Items.Any(x => x.Name == "Outer wall" && x.Callback == "CmdOuterWall")
                   && typeof(Addin).GetMethod("CmdOuterWall") != null, "tab: Outer wall, its callback public on the add-in");

            // a domain face's h (not rendered here: the study may have radiation, which refuses it)
            var dom = Choices.Load(study.ChoicesPath);
            dom.Boundaries["x+"] = new BoundaryChoice { Type = "wall", TDegC = 20, HWPerM2K = 15 };
            string domPath = Path.Combine(Path.GetTempPath(), "foamtools-check-domain-h.choices.json");
            dom.Save(domPath);
            var dback = Choices.Load(domPath);
            Expect(dback.Boundaries["x+"].HWPerM2K == 15 && dback.Boundaries["x+"].Text == "outer wall, h 15 W/m²/K, 20 °C"
                   && File.ReadAllText(domPath).Contains("\"h_W_per_m2K\": 15")
                   && DomainPage.Kinds[4].StartsWith("Outer wall") && DomainView.Look("outer")[1] > 0.6,
                   "domain: a face's h read back; the page's Outer wall kind, drawn teal");
            File.WriteAllText(domPath, System.Text.RegularExpressions.Regex.Replace(File.ReadAllText(domPath), "\"T_degC\": 20,\\s*", ""));
            Expect(Choices.Load(domPath).Boundaries["x+"].HWPerM2K == null, "domain: an h without the fluid's temperature is dropped");
        }
        finally
        {
            File.WriteAllBytes(study.ManifestPath, manifestBefore);
            File.WriteAllText(study.ChoicesPath, choicesBefore);
            RunSync(exe, study.Apply(), study.Folder);
        }
    }

    /// <summary>Section 24: inlets on domain faces (choices `boundaries` type inlet,
    /// cht-steady 0.23.0): Flow Simulation's Inlet Velocity and Inlet Mass Flow. Rendered
    /// with radiation off (inlets refuse it), then the study's choices put back.</summary>
    static void CheckInlets(string exe, Study study, Facts facts, bool full)
    {
        string choicesBefore = File.ReadAllText(study.ChoicesPath);
        try
        {
            var c = Choices.Load(study.ChoicesPath);
            c.Radiation = false;
            string[] free = Choices.Faces.Where(f => c.ConditionOf(f) == "open").ToArray();
            string vf = free[0], mf = free[1];
            c.Boundaries[vf] = new BoundaryChoice { Type = "inlet", VelocityMPerS = 0.5, TDegC = 20, Note = "a fan's outlet" };
            c.Boundaries[mf] = new BoundaryChoice { Type = "inlet", MassFlowKgPerS = 0.002 };
            c.Save(study.ChoicesPath);
            var back = Choices.Load(study.ChoicesPath);
            string json = File.ReadAllText(study.ChoicesPath);
            Expect(back.ToJson() == c.ToJson() && back.Boundaries[vf].VelocityMPerS == 0.5 && back.Boundaries[mf].MassFlowKgPerS == 0.002
                   && back.Boundaries[mf].TDegC == null && json.Contains("\"type\": \"inlet\"") && json.Contains("\"velocity_m_per_s\": 0.5")
                   && json.Contains("\"mass_flow_kg_per_s\": 0.002"),
                   "choices: an inlet velocity and an inlet mass flow read back as written");
            string bad = Path.Combine(Path.GetTempPath(), "foamtools-check-inlet.choices.json");
            File.WriteAllText(bad, json.Replace("\"velocity_m_per_s\": 0.5", "\"velocity_m_per_s\": 0"));
            Expect(!Choices.Load(bad).Boundaries.ContainsKey(vf), "choices: an inlet without a flow is dropped");

            int code = RunSync(exe, study.Apply(), study.Folder);
            string yaml = File.ReadAllText(study.Config);
            string v = Choices.WallName(vf).Replace("wall_", "inlet_"), m = Choices.WallName(mf).Replace("wall_", "inlet_");
            bool vHit = yaml.Contains($"\n  {v}:   # chosen: air blown in, 0.5 m/s at 20 degC (a fan's outlet)\n    where: {{ domain: {vf} }}\n"
                                      + "    condition: { type: velocity_inlet, speed_m_per_s: 0.5, T_degC: 20 }\n");
            bool mHit = yaml.Contains($"\n  {m}:   # chosen: air blown in, 0.002 kg/s at {c.AmbientDegC.ToString("0.#####", CultureInfo.InvariantCulture)} degC\n    where: {{ domain: {mf} }}\n"
                                      + $"    condition: {{ type: mass_flow_inlet, mass_flow_kg_per_s: 0.002, T_degC: {c.AmbientDegC.ToString("0.#####", CultureInfo.InvariantCulture)} }}\n");
            Expect(code == 0 && vHit && mHit, $"config: {vf} a velocity inlet at 20 degC, {mf} a mass-flow inlet at ambient");
            Expect(!System.Text.RegularExpressions.Regex.IsMatch(yaml, @"open_faces:\s*\n\s*where: \{ domain: \[[^\]]*" + System.Text.RegularExpressions.Regex.Escape(vf)),
                   "config: the inlet faces are out of open_faces");
            if (full) Expect(RunSync(exe, study.Check(), study.Folder) == 0, "foamtools check passes the config with two inlets");

            var group = Outline.All(Outline.Build(back, facts)).First(i => i.Kind == Item.What.Domain && i.Group);
            var item = group.Children.Single(i => i.Key == vf);
            Expect(item.Text == $"{Choices.FaceText(vf)}: inlet velocity 0.5 m/s, 20 °C" && item.Tip.StartsWith("Air blown in") && item.CanDelete && !item.Todo,
                   "tree: the inlet face by its velocity and temperature: " + item.Text);
            Expect(DomainPage.Kinds[5].StartsWith("Inlet Velocity") && DomainPage.Kinds[6].StartsWith("Inlet Mass Flow") && DomainView.Look("inlet")[1] > 0.7,
                   "domain: the page's Inlet Velocity and Inlet Mass Flow kinds, drawn green");
            var fresh = Choices.Load(study.ChoicesPath);
            Expect(Outline.Delete(item, fresh) && !fresh.Boundaries.ContainsKey(vf), "tree: Delete makes the inlet face open again");
            var rad = Choices.Load(study.ChoicesPath);
            rad.Radiation = true;
            rad.Save(study.ChoicesPath);
            Expect(RunSync(exe, study.Apply(), study.Folder) != 0, "import: inlets with radiation are refused");
        }
        finally
        {
            File.WriteAllText(study.ChoicesPath, choicesBefore);
            RunSync(exe, study.Apply(), study.Folder);
        }
    }

    /// <summary>Section 25: an external inlet fan on a domain face (choices `boundaries`
    /// type fan, cht-steady 0.24.0), Flow Simulation's External Inlet Fan with a fan curve.
    /// Rendered with radiation off, then the study's choices put back.</summary>
    static void CheckFans(string exe, Study study, Facts facts, bool full)
    {
        string choicesBefore = File.ReadAllText(study.ChoicesPath);
        try
        {
            Expect(FanCurve.Parse("0 30; 0.01 20; 0.02 0", out string p1)?.Count == 3 && p1 == null
                   && FanCurve.Parse("0 30", out string p2) == null && p2.Contains("two points")
                   && FanCurve.Parse("0.001 30; 0.02 0", out string p3) == null && p3.Contains("no flow")
                   && FanCurve.Parse("0 30; 0.02 0; 0.01 10", out string p4) == null && p4.Contains("rise")
                   && FanCurve.Parse("0 30; 0.01 40", out string p5) == null && p5.Contains("must not rise")
                   && FanCurve.Parse("0 30; x 0", out string p6) == null && p6.Contains("isn't a flow")
                   && FanCurve.Text(FanCurve.Parse("0 30;0.01 20 ;\n0.02 0", out string _)) == "0 30; 0.01 20; 0.02 0",
                   "fan curve: parsed, written back, and each bad curve named");
            var c = Choices.Load(study.ChoicesPath);
            c.Radiation = false;
            string ff = Choices.Faces.First(f => c.ConditionOf(f) == "open");
            c.Boundaries[ff] = new BoundaryChoice { Type = "fan", Curve = FanCurve.Parse("0 30; 0.01 20; 0.02 0", out string _), Note = "the cabinet fan" };
            c.Save(study.ChoicesPath);
            var back = Choices.Load(study.ChoicesPath);
            string json = File.ReadAllText(study.ChoicesPath);
            Expect(back.ToJson() == c.ToJson() && back.Boundaries[ff].Curve.Count == 3 && back.Boundaries[ff].Curve[1][1] == 20
                   && json.Contains("\"type\": \"fan\"") && json.Contains("\"curve_m3_per_s_Pa\": ["),
                   "choices: a fan's curve read back as written");
            string bad = Path.Combine(Path.GetTempPath(), "foamtools-check-fan.choices.json");
            File.WriteAllText(bad, System.Text.RegularExpressions.Regex.Replace(json, @"""curve_m3_per_s_Pa"": \[(\s*\[[^\]]*\],?)+\s*\]", "\"curve_m3_per_s_Pa\": [[0, 30]]"));
            Expect(!Choices.Load(bad).Boundaries.ContainsKey(ff), "choices: a fan with a one-point curve is dropped");

            int code = RunSync(exe, study.Apply(), study.Folder);
            string yaml = File.ReadAllText(study.Config);
            string name = Choices.WallName(ff).Replace("wall_", "fan_");
            bool hit = yaml.Contains($"\n  {name}:   # chosen: an external inlet fan drawing ambient air in (the cabinet fan)\n    where: {{ domain: {ff} }}\n"
                                     + "    condition: { type: fan_inlet, curve_m3_per_s_Pa: [[0, 30], [0.01, 20], [0.02, 0]] }\n");
            Expect(code == 0 && hit, $"config: {ff} an external inlet fan with its curve, as {name}");
            if (full) Expect(RunSync(exe, study.Check(), study.Folder) == 0, "foamtools check passes the config with a fan");

            var item = Outline.All(Outline.Build(back, facts)).First(i => i.Kind == Item.What.Domain && i.Group).Children.Single(i => i.Key == ff);
            Expect(item.Text == $"{Choices.FaceText(ff)}: external inlet fan, 30 Pa at no flow, free delivery 0.02 m³/s"
                   && item.Tip.Contains("0 30; 0.01 20; 0.02 0") && item.CanDelete && !item.Todo,
                   "tree: the fan face by its curve's ends: " + item.Text);
            Expect(DomainPage.Kinds[7].StartsWith("External Inlet Fan") && DomainView.Look("fan")[2] > 0.7,
                   "domain: the page's External Inlet Fan kind, drawn violet");
        }
        finally
        {
            File.WriteAllText(study.ChoicesPath, choicesBefore);
            RunSync(exe, study.Apply(), study.Folder);
        }
    }

    /// <summary>Section 26 (0.17.0): Flow Simulation's Perforated Plate (Complex holes, a loss
    /// coefficient) on an open face and on a fan: read back as written, rendered as
    /// `perforated_plate` on the face's own boundary, shown in the tree, refused elsewhere.</summary>
    // 27. Goal Optimization (Flow Simulation's Parametric Study, Goal Optimization mode,
    // help t/5s.html, t/bg.html, t/55.html, t/41.html): the secant method on made-up goal
    // functions (the range's ends first, Initial Values used instead, a step outside the
    // bracket brought back, no solution in the range, the maximum number of calculations, a
    // calculation without a result), the file read back, a step built as a sweep by
    // foamtools, its results read (K shown in °C), the window and the tree's group.
    static void CheckGoalOptimization(string exe, Study study, Facts facts)
    {
        var c = study.LoadChoices();
        var ambient = new WhatIf().Offered(c, facts).First(p => p.Kind == WhatIfParameter.Ambient);

        // runs the secant method on f until it stops; the values tried, in order
        List<double> Drive(GoalOptimization opt, Func<double, double> f, out GoalOptimization.Decision last)
        {
            var tried = new List<double>();
            for (int guard = 0; guard < 60; guard++)
            {
                last = opt.Decide();
                if (last.Stop != null) return tried;
                opt.Begin(last);
                foreach (var calc in opt.Calculations.Where(x => x.Pending)) { calc.Goal = f(calc.X); tried.Add(calc.X); }
            }
            last = opt.Decide();
            return tried;
        }

        var lin = new GoalOptimization { Name = "lin", Slug = "lin", Parameter = ambient, Min = 0, Max = 10, Goal = "T", Target = 55, Deviation = 0.01 };
        var first = lin.Decide();
        Expect(first.Next.SequenceEqual(new double[] { 0, 10 }) && first.Stop == null, "the first step: the range's minimum and maximum (" + string.Join(", ", first.Next) + ")");
        var triedLin = Drive(lin, x => 40 + 3 * x, out var dLin);
        Expect(dLin.Solved && triedLin.SequenceEqual(new double[] { 0, 10, 5 }) && lin.Calculations.Select(x => x.Step).SequenceEqual(new[] { 1, 1, 2 }),
               $"a straight line (40 + 3x to 55): solved at the first secant value, x = 5 ({string.Join(", ", triedLin)}; {dLin.Stop})");

        // a curved goal (30 + 50/(1 + x) to 45, x = 7/3): secant values stay in the bracket
        var curve = new GoalOptimization { Name = "c", Slug = "c", Parameter = ambient, Min = 0, Max = 10, Goal = "T", Target = 45, Deviation = 1e-3, MaxCalculations = 20 };
        var triedCurve = Drive(curve, x => 30 + 50 / (1 + x), out var dCurve);
        double xc = curve.Calculations[dCurve.Found >= 0 ? dCurve.Found : 0].X;
        Expect(dCurve.Solved && Math.Abs(xc - 7.0 / 3) < 0.01 && triedCurve.All(x => x >= 0 && x <= 10) && triedCurve.Count <= 10,
               $"a curve (30 + 50/(1 + x) to 45 ± 0.001): solved at x = {Json.Number(xc)} (7/3) in {triedCurve.Count} calculations, all in the range: "
               + string.Join(", ", triedCurve.Select(x => x.ToString("0.####", System.Globalization.CultureInfo.InvariantCulture))));

        var steep = new GoalOptimization { Name = "p", Slug = "p", Parameter = ambient, Min = 0.3, Max = 8, Goal = "T", Target = 35, Deviation = 0.25, MaxCalculations = 20 };
        var triedSteep = Drive(steep, x => 25 + 80 / (Math.Pow(x, 1.5) + 0.2), out var dSteep);
        Expect(dSteep.Solved && triedSteep.Count <= 6,
               $"a steep curve (25 + 80/(x^1.5 + 0.2) to 35 ± 0.25): solved in {triedSteep.Count} calculations (plain secant steps: 17), the bracket halved at least every two");

        // the Initial Values given: no calculation at the ends
        var given = new GoalOptimization { Name = "i", Slug = "i", Parameter = ambient, Min = 0, Max = 10, Goal = "T", Target = 55, Deviation = 0.01, AtMin = 40, AtMax = 70 };
        var dg = given.Decide();
        Expect(dg.Next.SequenceEqual(new double[] { 5 }), "Initial Values at both ends: the first calculation is the secant value, 5 (" + string.Join(", ", dg.Next) + ")");
        var half = new GoalOptimization { Name = "h", Slug = "h", Parameter = ambient, Min = 0, Max = 10, Goal = "T", Target = 55, Deviation = 0.01, AtMin = 40 };
        Expect(half.Decide().Next.SequenceEqual(new double[] { 10 }), "an Initial Value at the minimum only: the maximum calculated first");

        var none = new GoalOptimization { Name = "n", Slug = "n", Parameter = ambient, Min = 0, Max = 10, Goal = "T", Target = 100, Deviation = 0.5 };
        Drive(none, x => 40 + 3 * x, out var dNone);
        Expect(!dNone.Solved && dNone.Stop.Contains("no solution can be found") && none.Calculations.Count == 2,
               $"no solution in the range (the goal below the target at both ends): stopped after the two ends ({dNone.Stop})");

        var few = new GoalOptimization { Name = "f", Slug = "f", Parameter = ambient, Min = 0, Max = 10, Goal = "T", Target = 45, Deviation = 1e-9, MaxCalculations = 4 };
        Drive(few, x => 30 + 50 / (1 + x), out var dFew);
        Expect(!dFew.Solved && dFew.Stop.Contains("maximum number of calculations") && few.Calculations.Count == 4,
               $"the Maximum number of calculations (4): stopped there ({dFew.Stop})");

        var bad = new GoalOptimization { Name = "b", Slug = "b", Parameter = ambient, Min = 0, Max = 10, Goal = "T", Target = 45 };
        bad.Begin(bad.Decide());
        bad.Calculations[0].Goal = 50;
        bad.Calculations[1].Error = "no results";
        Expect(bad.Decide().Stop?.Contains("has no result") == true, "a calculation without a result stops it: " + bad.Decide().Stop);
        var wait = new GoalOptimization { Name = "w", Slug = "w", Parameter = ambient, Min = 0, Max = 10, Goal = "T", Target = 45 };
        wait.Begin(wait.Decide());
        Expect(wait.Decide().Waiting && wait.Decide().Next.Count == 0, "calculations not read yet: it waits");

        // the file, a step as a sweep, its results read
        var g = GoalOptimization.New(study, "Ambient for SoC");
        g.Parameter = ambient;
        g.Min = c.AmbientDegC;
        g.Max = c.AmbientDegC + 10;
        g.Goal = "T_check_goal";
        g.Target = 80;
        g.Deviation = 0.25;
        g.MaxCalculations = 6;
        Expect(g.Problems(c, facts, File.ReadAllText(study.Config)).Count == 0, "no problems: " + string.Join("; ", g.Problems(c, facts, File.ReadAllText(study.Config))));
        var w = g.Begin(g.Decide());
        g.Save(study);
        string text = File.ReadAllText(g.FilePath(study));
        var back = GoalOptimization.Load(g.FilePath(study));
        Expect(back.ToJson() == text && !text.Contains("\r") && back.Calculations.Count == 2 && back.Parameter.Same(ambient) && back.Goal == g.Goal
               && GoalOptimization.Find(study, g.Slug) != null && WhatIf.Find(study, g.Slug) == null,
               $"saved (LF), loaded, saved: the same file {g.FilePath(study)}; not listed as a What If");
        Expect(w.Slug == g.Slug + "_s1" && w.Points.Count == 2 && w.SweepName(study) != new WhatIf { Name = "s2", Slug = g.Slug + "_s2" }.SweepName(study)
               && w.SweepName(study).Length <= 19,
               $"step 1 as a sweep of its own: {w.SweepName(study)}, its two calculations as design points");
        w.WriteSweep(study, c, facts);
        int code = RunSync(exe, w.BuildSweep(study), study.Folder);
        bool built = code == 0 && Enumerable.Range(0, 2).All(k => File.Exists(Path.Combine(w.CaseDir(study, k), "Allrun")));
        Expect(built, "foamtools study sweep built step 1: " + w.SweepDir(study));
        var inv = System.Globalization.CultureInfo.InvariantCulture;
        for (int k = 0; k < 2; k++)
        {
            double kelvin = 273.15 + (k == 0 ? 70 : 90);
            File.WriteAllText(Path.Combine(w.CaseDir(study, k), "results.json"),
                "{\"foamtools_results\": 1, \"case\": \"x\", \"outputs\": [{\"name\": \"T_check_goal\", \"value\": " + kelvin.ToString("R", inv) + ", \"unit\": \"K\"}], "
                + "\"balance\": {\"in_W\": 1, \"out_W\": 1, \"rel_error\": 0, \"limit\": 0.005}}\n");
        }
        g.ReadStep(study, 1, c);
        var d2 = g.Decide();
        Expect(g.Calculations[0].Goal is double g0 && Math.Abs(g0 - 70) < 1e-9 && g.Calculations[1].Goal is double g1 && Math.Abs(g1 - 90) < 1e-9
               && d2.Next.Count == 1 && Math.Abs(d2.Next[0] - (c.AmbientDegC + 5)) < 1e-9,
               $"step 1's results read (343.15 K and 363.15 K as 70 and 90 °C); the next value {string.Join(", ", d2.Next)} (the middle: {Json.Number(c.AmbientDegC + 5)})");
        g.Save(study);

        // the window and the tree
        Application.EnableVisualStyles();
        using (var form = new GoalOptForm(study, g, null))
        {
            form.CreateControl();
            Expect(form.VariableBox.SelectedIndex >= 0 && form.VariableBox.Items.Count >= 2 && form.Calculations.Items.Count == 2
                   && form.NextText.StartsWith("Next (Run): " + Json.Number(c.AmbientDegC + 5)),
                   $"the window: {form.VariableBox.Items.Count} input variables offered, the ambient picked, {form.Calculations.Items.Count} calculations listed; \"{form.NextText}\"");
        }
        var group = Outline.GoalOptimizations(study);
        Expect(group.Children.Count == 1 && group.Children[0].Text.Contains("2 calculations, to go on") && group.Children[0].CanDelete
               && group.Children[0].Children.Count == 3,
               "the study tree's Goal Optimizations group: " + group.Children.FirstOrDefault()?.Text);
        g.Delete(study);
        Expect(!File.Exists(g.FilePath(study)) && !File.Exists(w.SweepFile(study)) && GoalOptimization.All(study).Count == 0,
               "Delete: its file and its steps' sweep files to the Recycle Bin");
        if (Directory.Exists(w.SweepDir(study))) Directory.Delete(w.SweepDir(study), true);
    }

    // 28. Heat pipes (Flow Simulation's: help t/5x.html, t/9c.html): a body touching two
    // others made a heat pipe, its Effective Thermal Resistance on one of the contacts: the
    // choices read back, the config's material at k 50000 and R'' = R x the contact area,
    // `foamtools check`, the tree's group and its Delete.
    static void CheckHeatPipes(string exe, Study study, Facts facts, bool full)
    {
        string choicesBefore = File.ReadAllText(study.ChoicesPath);
        try
        {
            var c = Choices.Load(study.ChoicesPath);
            // a contact of two bodies that aren't two-resistor components, preferring one
            // without a contact resistance; the pipe's chosen material and that resistance
            // are taken out first (a heat pipe's material and heat-in resistance are its own)
            var comps = new HashSet<string>(c.Components.Select(x => x.Body));
            bool Resisted(Facts.Contact x) => c.Contacts.Any(r => (r.A == x.A && r.B == x.B) || (r.A == x.B && r.B == x.A));
            var hit = facts.Contacts.Where(x => !comps.Contains(x.A) && !comps.Contains(x.B)).OrderBy(x => Resisted(x) ? 1 : 0).First();
            c.Contacts.RemoveAll(x => (x.A == hit.A && x.B == hit.B) || (x.A == hit.B && x.B == hit.A));
            string pipe = hit.A, from = hit.B;
            if (c.Bodies.TryGetValue(pipe, out BodyChoice chosen)) chosen.Material = null;
            c.HeatPipes.Add(new HeatPipeChoice { Name = "hp1", Body = pipe, HeatIn = { from }, RKPerW = 0.25, Note = "sintered wick" });
            c.Save(study.ChoicesPath);
            var back = Choices.Load(study.ChoicesPath);
            string json = File.ReadAllText(study.ChoicesPath);
            Expect(back.ToJson() == c.ToJson() && back.HeatPipes.Count == 1 && back.HeatPipes[0].HeatIn.SequenceEqual(new[] { from })
                   && back.HeatPipes[0].KWPerMK == 50000 && json.Contains("\"heat_pipes\"") && !json.Contains("\"k_W_per_mK\": 50000"),
                   $"choices: the heat pipe {pipe} (heat in from {from}, 0.25 K/W) read back as written, k 50000 left as the default");
            string bad = Path.Combine(Path.GetTempPath(), "foamtools-check-heatpipe.choices.json");
            File.WriteAllText(bad, json.Replace("\"heat_in\": [", "\"heat_in\": [\"" + pipe + "\", "));
            Expect(Choices.Load(bad).HeatPipes.Count == 0, "choices: a heat pipe taking heat from itself is dropped");

            int code = RunSync(exe, study.Apply(), study.Folder);
            string yaml = File.ReadAllText(study.Config);
            string region = c.Bodies.TryGetValue(pipe, out BodyChoice bp) && bp.Region != null ? bp.Region : pipe;
            double r2 = 0.25 * hit.AreaM2;
            var rm = System.Text.RegularExpressions.Regex.Match(yaml, @"heat pipe hp1: Effective Thermal Resistance 0\.25 K/W x [^\n]*\n\s*contact: \{ R_m2K_per_W: ([0-9.eE+-]+) \}");
            bool mat = yaml.Contains("  heat_pipe_hp1: { phase: solid, k_W_per_mK: 50000,");
            bool reg = yaml.Contains($"\n  {region}:") && yaml.Contains("    material: heat_pipe_hp1\n");
            bool res = rm.Success && Math.Abs(Num(rm.Groups[1].Value) - r2) <= 1e-5 * r2;
            Expect(code == 0 && mat && reg && res, $"config: {region} a solid of k 50000, R'' = 0.25 K/W x {hit.AreaM2 * 1e6:0.###} mm2 = {r2:G4} m2K/W "
                   + $"(material {mat}, region {reg}, resistance {res})");
            if (full) Expect(RunSync(exe, study.Check(), study.Folder) == 0, "foamtools check passes the config with a heat pipe");

            var group = Outline.All(Outline.Build(back, facts)).First(i => i.Kind == Item.What.HeatPipe && i.Group);
            var item = group.Children.Single();
            Expect(group.Text == "Heat pipes (1)" && item.Text.StartsWith($"hp1: {pipe}, heat in from {from}, 0.25 K/W") && item.CanDelete
                   && item.Bodies.SequenceEqual(new[] { pipe }) && Addin.PageOf(item) == Addin.EditPage.HeatPipe,
                   "tree: " + item.Text + " (double click: the Heat pipe page)");
            Expect(Outline.Delete(item, back) && back.HeatPipes.Count == 0, "tree: Delete takes the heat pipe out");
        }
        finally
        {
            File.WriteAllText(study.ChoicesPath, choicesBefore);
            RunSync(exe, study.Apply(), study.Folder);
        }
    }

    // 29. Compare across configurations and documents: a second configuration of the
    // document and another document's study (folders made here, each with choices and a
    // results.json, temperatures shifted), found from the document's foamtools folder, a
    // configuration's folder and a study's; this configuration's own left out; the window
    // adds them unticked, a delta read across; a folder that isn't foamtools' refused.
    static void CheckCompareElsewhere(Study study, Results res, string work)
    {
        if (res == null) { Console.WriteLine("(Compare elsewhere: no finished case given, skipped)"); return; }
        var js = new System.Web.Script.Serialization.JavaScriptSerializer { MaxJsonLength = int.MaxValue };
        string Shifted(double by)
        {
            var d = (Dictionary<string, object>)js.DeserializeObject(File.ReadAllText(study.ResultsPath));
            foreach (var o in JArr(d["outputs"]).Select(JObj))
                if (JStr(o, "unit") == "K" && JNum(o, "value") is double v) o["value"] = v + by;
            var sb = new StringBuilder();
            Json.Write(sb, d, 0);
            return sb.ToString();
        }
        Study Make(string document, string configuration, double by, string title)
        {
            var s = new Study(document, configuration);
            Directory.CreateDirectory(s.Folder);
            var c = study.LoadChoices();
            c.Title = title;
            c.Save(s.ChoicesPath);
            File.WriteAllText(s.ResultsPath, Shifted(by));
            return s;
        }
        var b = Make(study.Document, "Config B", 1.5, "Fins vertical");
        string otherDoc = Path.Combine(work, "Other Model.SLDPRT");
        var o2 = Make(otherDoc, "Default", -2.0, "Other model");
        try
        {
            string docFolder = Path.GetDirectoryName(study.ConfigurationFolder);
            var found = Compare.StudiesIn(docFolder, study);
            Expect(found.Count == 1 && found[0].Folder == b.Folder,
                   $"the document's foamtools folder: its other configuration's study ({string.Join(", ", found.Select(x => x.Folder))}); this configuration's left out");
            Expect(Compare.StudiesIn(b.ConfigurationFolder, study).Single().Folder == b.Folder
                   && Compare.StudiesIn(study.ConfigurationFolder, study).Count == 0,
                   "a configuration's folder: its studies (this one's own: none, Compare lists them already)");
            var cols = Compare.OtherColumns(Path.GetDirectoryName(o2.ConfigurationFolder), study);
            Expect(cols.Count == 1 && cols[0].Key == "folder:" + Path.GetFullPath(o2.Folder) && cols[0].Title == "Other model"
                   && cols[0].Group == "Studies of Other Model, default",
                   $"another document's folder: \"{cols.FirstOrDefault()?.Title}\" in \"{cols.FirstOrDefault()?.Group}\"");
            bool refused = false;
            try { Compare.StudiesIn(work, study); }
            catch (InvalidDataException) { refused = true; }
            Expect(refused, "a folder that isn't foamtools' is refused");

            var form = new CompareForm(study, new CompareHost(), new List<string> { "study:" + (study.Variant ?? "") });
            int n0 = form.Projects.Items.Count;
            int added = form.AddStudies(docFolder) + form.AddStudies(Path.GetDirectoryName(o2.ConfigurationFolder));
            Expect(added == 2 && form.Projects.Items.Count == n0 + 2 && form.AddStudies(docFolder) == 0
                   && !form.Projects.GetItemChecked(n0) && !form.Projects.GetItemChecked(n0 + 1),
                   "the window: Add other configurations, Add studies from a folder: 2 added unticked, none twice");
            Expect(form.SetChecked("folder:" + Path.GetFullPath(b.Folder), true) && form.SetChecked("folder:" + Path.GetFullPath(o2.Folder), true)
                   && form.Columns.Count == 3, "ticked: three columns");
            var rows = Compare.Rows(form.Columns.ToList(), new List<string> { "T_max_*" });
            var any = rows.First(r => r.IsTemperature && !r.Equation && r.Values.All(v => v != null));
            Expect(Math.Abs(Compare.Delta(any, 1, 0).Value - 1.5) < 1e-9 && Math.Abs(Compare.Delta(any, 2, 0).Value + 2.0) < 1e-9,
                   $"{any.Name}: the other configuration {Compare.DeltaText(any, 1, 0)}, the other document {Compare.DeltaText(any, 2, 0)}");
            form.Dispose();
        }
        finally
        {
            Directory.Delete(b.ConfigurationFolder, true);
            Directory.Delete(Path.GetDirectoryName(o2.ConfigurationFolder), true);
        }
    }

    static void CheckPlates(string exe, Study study, Facts facts, bool full)
    {
        string choicesBefore = File.ReadAllText(study.ChoicesPath);
        try
        {
            var c = Choices.Load(study.ChoicesPath);
            c.Radiation = false;
            var open = Choices.Faces.Where(f => c.ConditionOf(f) == "open").ToList();
            Expect(open.Count >= 3, "plates: three open faces to work with");
            string fo = open[0], ff = open[1];
            c.Boundaries[fo] = new BoundaryChoice { Type = "open", PlateK = 3.2, Note = "the vent" };
            c.Boundaries[ff] = new BoundaryChoice { Type = "fan", Curve = FanCurve.Parse("0 30; 0.02 0", out string _), PlateK = 1.5 };
            c.Save(study.ChoicesPath);
            var back = Choices.Load(study.ChoicesPath);
            string json = File.ReadAllText(study.ChoicesPath);
            Expect(back.ToJson() == c.ToJson() && back.Boundaries[fo].PlateK == 3.2 && back.Boundaries[ff].PlateK == 1.5
                   && json.Contains("\"perforated_loss_coefficient\": 3.2"),
                   "choices: a plate's loss coefficient read back as written, on an open face and a fan");
            string bad = Path.Combine(Path.GetTempPath(), "foamtools-check-plate.choices.json");
            File.WriteAllText(bad, json.Replace("\"perforated_loss_coefficient\": 3.2", "\"perforated_loss_coefficient\": -1"));
            Expect(Choices.Load(bad).Boundaries[fo].PlateK == null, "choices: a plate with a loss coefficient below 0 is dropped");
            var walled = Choices.Load(study.ChoicesPath);
            walled.Boundaries[open[2]] = new BoundaryChoice { Type = "wall", PlateK = 2 };
            walled.Save(bad);
            Expect(!File.ReadAllText(bad).Contains("\"perforated_loss_coefficient\": 2"), "choices: a wall writes no plate");

            int code = RunSync(exe, study.Apply(), study.Folder);
            string yaml = File.ReadAllText(study.Config);
            string on = Choices.WallName(fo).Replace("wall_", "open_"), fn = Choices.WallName(ff).Replace("wall_", "fan_");
            bool hitOpen = yaml.Contains($"\n  {on}:   # chosen: open, behind a perforated plate (the vent)\n    where: {{ domain: {fo} }}\n"
                                         + "    condition: { type: open, perforated_plate: { loss_coefficient: 3.2 } }\n");
            bool hitFan = yaml.Contains($"    where: {{ domain: {ff} }}\n"
                                        + "    condition: { type: fan_inlet, curve_m3_per_s_Pa: [[0, 30], [0.02, 0]], perforated_plate: { loss_coefficient: 1.5 } }\n");
            Expect(code == 0 && hitOpen && hitFan, $"config: {fo} open behind a plate as {on}, the fan on {ff} with its plate");
            if (full) Expect(RunSync(exe, study.Check(), study.Folder) == 0, "foamtools check passes the config with plates");

            var group = Outline.All(Outline.Build(back, facts)).First(i => i.Kind == Item.What.Domain && i.Group);
            var io = group.Children.Single(i => i.Key == fo);
            var iff = group.Children.Single(i => i.Key == ff);
            Expect(io.Text == $"{Choices.FaceText(fo)}: open, perforated plate K 3.2" && io.CanDelete
                   && io.Tip.Contains("loss coefficient 3.2") && iff.Text.EndsWith(", perforated plate K 1.5"),
                   "tree: the plates in the faces' items: " + io.Text);
            Expect(Outline.Delete(io, back) && back.ConditionOf(fo) == "open" && !back.Boundaries.ContainsKey(fo),
                   "tree: deleting the plate leaves the face plainly open");
        }
        finally
        {
            File.WriteAllText(study.ChoicesPath, choicesBefore);
            RunSync(exe, study.Apply(), study.Folder);
        }
    }

    /// <summary>Section 17: goals on faces (choices `surface_goals`, cht-steady 0.18.0),
    /// beside a surface source on the same face: one group with both settings.</summary>
    static void CheckSurfaceGoals(string exe, Study study, Facts facts, bool full)
    {
        var js = new System.Web.Script.Serialization.JavaScriptSerializer { MaxJsonLength = int.MaxValue };
        byte[] manifestBefore = File.ReadAllBytes(study.ManifestPath);
        string choicesBefore = File.ReadAllText(study.ChoicesPath);
        try
        {
            var m = (Dictionary<string, object>)js.DeserializeObject(Encoding.UTF8.GetString(manifestBefore));
            double scale = (m.TryGetValue("units", out object u) ? u as string : "m") == "mm" ? 1e-3 : 1.0;
            var names = facts.Bodies.Select(b => b.Name).Take(2).ToList();
            var faces = new Dictionary<string, List<FaceChoice>>();
            foreach (object o in (object[])m["bodies"])
            {
                var b = (Dictionary<string, object>)o;
                string name = b["name"] as string;
                if (!names.Contains(name)) continue;
                var tris = ReadStl(Path.Combine(study.ExportDir, (string)b["file"]), scale);
                b["faces"] = tris.Select(t => (object)new Dictionary<string, object> { ["area_m2"] = Area(t), ["triangles"] = 1 }).ToArray();
                faces[name] = tris.OrderByDescending(Area).Take(2).Select(t => new FaceChoice
                {
                    Body = name, AreaM2 = Area(t), PointM = Enumerable.Range(0, 3).Select(i => (t[0][i] + t[1][i] + t[2][i]) / 3).ToArray(),
                }).ToList();
            }
            File.WriteAllText(study.ManifestPath, js.Serialize(m), new UTF8Encoding(false));

            var c = Choices.Load(study.ChoicesPath);
            string body = names[0];
            c.Sources.Add(new SourceChoice { Name = "pad", PowerW = 2, Faces = { faces[body][0] } });
            c.SurfaceGoals.Add(new SurfaceGoalChoice { Name = "Top", Faces = faces[body].ToList(), Note = "the pad and beside it" });
            c.Save(study.ChoicesPath);
            var back = Choices.Load(study.ChoicesPath);
            string json = File.ReadAllText(study.ChoicesPath);
            Expect(back.ToJson() == c.ToJson() && back.SurfaceGoals.Count == 1 && back.SurfaceGoals[0].Faces.Count == 2
                   && json.Contains("\"surface_goals\": {") && json.Contains("\"Top\": {"),
                   "choices: a surface goal read back as written");
            Expect(back.AllGoals.Contains("T_mean_top") && back.AllGoals.Contains("T_max_top") && back.AllGoals.Contains("Q_top"),
                   "goals: a surface goal's three outputs are goals (in lower case)");
            string two = Path.Combine(Path.GetTempPath(), "foamtools-check-two.choices.json");
            var spread = Choices.Load(study.ChoicesPath);
            spread.SurfaceGoals[0].Faces.Add(faces[names[1]][0]);
            spread.Save(two);
            Expect(Choices.Load(two).SurfaceGoals.Count == 0, "choices: a surface goal over two bodies is dropped (one body per goal)");

            int code = RunSync(exe, study.Apply(), study.Folder);
            string yaml = File.ReadAllText(study.Config);
            Expect(code == 0 && System.Text.RegularExpressions.Regex.IsMatch(yaml, @"      source_pad_top: \{ power_W: 2, goal: top \}")
                   && yaml.Contains("      top: { goal: top }   # goal top: 1 face"),
                   "config: the goal's faces as groups with goal: top, one with the pad's power too");
            if (full) Expect(RunSync(exe, study.Check(), study.Folder) == 0, "foamtools check passes the config with a surface goal");

            var group = Outline.All(Outline.Build(back, facts)).First(i => i.Kind == Item.What.SurfaceGoal);
            var item = group.Children.SingleOrDefault();
            Expect(group.Group && group.Text == "Surface goals (1)" && item != null && item.Text == $"Top: 2 faces of {body}" && item.Key == "Top"
                   && item.Faces.Count == 2 && item.Tip.StartsWith("T_mean_top, T_max_top, Q_top over: ") && item.Tip.EndsWith("the pad and beside it")
                   && item.CanDelete && Addin.PageOf(item) == Addin.EditPage.SurfaceGoal && Addin.PageOf(group) == Addin.EditPage.SurfaceGoal,
                   "tree: the surface goal by name, its outputs and faces in the tooltip: " + item?.Tip);
            var fresh = Choices.Load(study.ChoicesPath);
            Expect(Outline.Delete(item, fresh) && fresh.SurfaceGoals.Count == 0 && fresh.Sources.Count == 1, "tree: Delete drops the goal, not the source");
        }
        finally
        {
            File.WriteAllBytes(study.ManifestPath, manifestBefore);
            File.WriteAllText(study.ChoicesPath, choicesBefore);
            RunSync(exe, study.Apply(), study.Folder);
        }
    }

    static double Area(double[][] t)
    {
        double[] u = Enumerable.Range(0, 3).Select(i => t[1][i] - t[0][i]).ToArray(), v = Enumerable.Range(0, 3).Select(i => t[2][i] - t[0][i]).ToArray();
        double x = u[1] * v[2] - u[2] * v[1], y = u[2] * v[0] - u[0] * v[2], z = u[0] * v[1] - u[1] * v[0];
        return 0.5 * Math.Sqrt(x * x + y * y + z * z);
    }

    /// <summary>A binary STL's triangles (the export writes binary), times <paramref name="scale"/>.</summary>
    static List<double[][]> ReadStl(string path, double scale)
    {
        var list = new List<double[][]>();
        using (var r = new BinaryReader(File.OpenRead(path)))
        {
            r.ReadBytes(80);
            uint n = r.ReadUInt32();
            for (uint k = 0; k < n; k++)
            {
                r.ReadBytes(12);
                var t = new double[3][];
                for (int j = 0; j < 3; j++) t[j] = new[] { r.ReadSingle() * scale, r.ReadSingle() * scale, r.ReadSingle() * scale };
                r.ReadUInt16();
                list.Add(t);
            }
        }
        return list;
    }

    // 11. goals: the names the pages make are the case's outputs; equation goals worked out
    static void CheckGoals(Study study, Facts facts, Results res)
    {
        var c = Choices.Load(study.ChoicesPath);
        var bodies = facts.Bodies.Select(b => b.Name).ToList();
        string b0 = bodies[0];
        var renamed = Choices.Load(study.ChoicesPath);
        renamed.Body(b0).Region = "renamed_one";
        Expect(GoalNames.MaxT(renamed, b0) == "T_max_renamed_one" && GoalNames.MeanT(c, b0) == "T_mean_" + GoalNames.Region(c, b0),
               "volume goals name the body's region (renamed or not)");
        var g = Choices.Load(study.ChoicesPath);
        g.Goals.Clear();
        GoalNames.Set(g, bodies.Take(2).Select(b => GoalNames.MaxT(g, b)), true);
        GoalNames.Set(g, bodies.Take(2).Select(b => GoalNames.MaxT(g, b)), true);
        Expect(g.Goals.Count == 2 && GoalNames.All(g, bodies.Take(2).Select(b => GoalNames.MaxT(g, b))), "goals ticked once each");
        g.Goals.Add("T_max_*");
        GoalNames.Set(g, new[] { GoalNames.MaxT(g, b0) }, false);
        Expect(g.Goals.Count == 2 && g.Goals.Contains("T_max_*") && !g.Goals.Contains(GoalNames.MaxT(g, b0)), "unticked: the name goes, a glob stays");

        var before = GoalNames.Candidates(c, facts, null);
        Expect(bodies.All(b => before.Contains(GoalNames.MaxT(c, b)) && before.Contains(GoalNames.MeanT(c, b))),
               $"equation page before a run: {before.Count} outputs listed, every body's temperatures");
        var contact = facts.Contacts.FirstOrDefault(x => bodies.Contains(x.A) && bodies.Contains(x.B));
        if (contact != null)
            Expect(before.Contains(GoalNames.HeatInto(GoalNames.Region(c, contact.A), GoalNames.Region(c, contact.B)))
                   && before.Contains(GoalNames.ContactT(GoalNames.Region(c, contact.B), GoalNames.Region(c, contact.A))),
                   $"... and each contact both ways ({contact.A} – {contact.B})");
        Expect(GoalNames.CheckEquation(c, "x", "max(", null, before, out _) != null
               && GoalNames.CheckEquation(c, "", "1", null, before, out _) != null
               && GoalNames.CheckEquation(c, "x", GoalNames.MaxT(c, b0) + " - 273.15", null, before, out string w0) == null && w0 == null
               && GoalNames.CheckEquation(c, "x", "T_max_nothing_here + 1", null, before, out string w1) == null && w1.Contains("T_max_nothing_here"),
               "equation goal checked: syntax and a name refused, an unknown output only warned of");
        if (res == null)
        {
            Console.WriteLine("(no finished case: goals against outputs not checked)");
            return;
        }
        var names = new HashSet<string>(res.Rows.Select(r => r.Name));
        var modelled = bodies.Where(b => names.Contains("T_max_" + GoalNames.Region(c, b))).ToList();
        Expect(modelled.Count == bodies.Count, $"volume goals: every body's T_max_ is an output ({modelled.Count}/{bodies.Count})");
        Expect(bodies.All(b => names.Contains(GoalNames.MeanT(c, b))), "volume goals: every body's T_mean_ is an output");
        var touching = facts.Contacts.Where(x => bodies.Contains(x.A) && bodies.Contains(x.B)).ToList();
        int found = touching.Count(x => names.Contains(GoalNames.HeatInto(GoalNames.Region(c, x.A), GoalNames.Region(c, x.B)))
                                        && names.Contains(GoalNames.ContactT(GoalNames.Region(c, x.B), GoalNames.Region(c, x.A))));
        Expect(touching.Count > 0 && found == touching.Count, $"contact goals: heat and temperature of every contact are outputs ({found}/{touching.Count})");
        Expect(bodies.Any(b => names.Contains(GoalNames.HeatInto(GoalNames.Region(c, b), GoalNames.OutsideAir))),
               "contact goals: a body's faces in the outside air are an output");
        var global = GoalNames.Global.Where(x => !x.Name.Contains("*") && !names.Contains(x.Name)).Select(x => x.Name).ToList();
        Expect(global.Count == 0, "global goals: all outputs of this case" + (global.Count > 0 ? "; missing " + string.Join(", ", global) : ""));
        Expect(GoalNames.Candidates(c, facts, res).Count == res.Rows.Count, "equation page after a run: the case's outputs listed");

        // what the surface and global goal pages save, read back as goals with values
        var sg = Choices.Load(study.ChoicesPath);
        sg.Goals.Clear();
        string sa = GoalNames.Region(sg, touching[0].A), sb = GoalNames.Region(sg, touching[0].B);
        GoalNames.Set(sg, new[] { GoalNames.HeatInto(sa, sb), GoalNames.ContactT(sa, sb) }, true);  // the surface page, both ticked
        GoalNames.Set(sg, GoalNames.Global.Select(x => x.Name), true);                              // the global page, all ticked
        var shown = res.Ordered(sg.AllGoals).Where(r => Results.IsGoal(r.Name, sg.AllGoals)).ToList();
        var heatRow = shown.FirstOrDefault(r => r.Name == GoalNames.HeatInto(sa, sb));
        var contactRow = shown.FirstOrDefault(r => r.Name == GoalNames.ContactT(sa, sb));
        var mountRow = shown.FirstOrDefault(r => r.Name == "Q_mounting");
        Expect(shown.Count >= 2 + 4 && shown[0] == heatRow && shown[1] == contactRow && contactRow.IsTemperature
               && !double.IsNaN(heatRow.Value) && !double.IsNaN(contactRow.Value),
               $"contact goals as goals: {heatRow?.Name} {heatRow?.ValueText} W, {contactRow?.Name} {contactRow?.ValueText} °C, listed first");
        Expect(mountRow != null && mountRow.Unit == "W" && shown.Any(r => r.Name == "Q_open_faces") && shown.Any(r => r.Name == "Q_rad_open_faces")
               && shown.Count(r => r.Name.StartsWith("T_max_")) == res.Rows.Count(r => r.Name.StartsWith("T_max_")),
               $"global goals as goals: Q_mounting {mountRow?.ValueText} W, Q_open_faces, Q_rad_open_faces, every T_max_ ({shown.Count} goals)");
        GoalNames.Set(sg, new[] { GoalNames.ContactT(sa, sb) }, false);                             // the surface page, temperature unticked
        Expect(sg.Goals.Contains(GoalNames.HeatInto(sa, sb)) && !sg.Goals.Contains(GoalNames.ContactT(sa, sb)), "contact goal: unticking the temperature keeps the heat");

        // equation goals worked out from the results
        var t = res.Rows.First(r => r.Name.StartsWith("T_max_"));
        string ra = GoalNames.Region(c, touching[0].A);
        var heats = res.Rows.Where(r => r.Name.StartsWith($"Q_{ra}_to_")).ToList();
        var e = Choices.Load(study.ChoicesPath);
        e.EquationGoals = new List<EquationGoal>
        {
            new EquationGoal { Name = "Eq one", Expression = t.Name + " + 0.5 * 2", Unit = "K" },
            new EquationGoal { Name = "heat_in", Expression = $"sum(Q_{ra}_to_*)", Unit = "W" },
            new EquationGoal { Name = "twice", Expression = "{Eq one} * 2" },
            new EquationGoal { Name = "broken", Expression = "no_such_output + 1" },
        };
        e.Goals = new List<string> { t.Name };
        e.Save(study.ChoicesPath);
        var back = Choices.Load(study.ChoicesPath);
        Expect(back.EquationGoals.Count == 4 && back.EquationGoals[2].Expression == "{Eq one} * 2" && back.EquationGoals[3].Unit == ""
               && back.ToJson() == e.ToJson(), "equation goals saved and read back");
        var r2 = Results.Load(study.ResultsPath, back);
        var rows = r2.Ordered(back.AllGoals);
        Expect(rows.Take(4).Select(r => r.Name).SequenceEqual(new[] { "Eq one", "heat_in", "twice", "broken" }) && rows[4].Name == t.Name,
               "equation goals first, then the goals chosen: " + string.Join(", ", rows.Take(5).Select(r => r.Name)));
        Expect(Math.Abs(rows[0].Value - (t.Value + 1)) < 1e-9 && rows[0].ValueText == (t.Value + 1 - 273.15).ToString("0.00", System.Globalization.CultureInfo.InvariantCulture),
               $"Eq one = {rows[0].ValueText} {rows[0].UnitText}");
        Expect(Math.Abs(rows[1].Value - heats.Sum(h => h.Value)) < 1e-9, $"heat_in = sum of {heats.Count} outputs = {rows[1].ValueText} W");
        Expect(Math.Abs(rows[2].Value - 2 * rows[0].Value) < 1e-9, "an equation goal using an earlier one, by its name in braces");
        Expect(double.IsNaN(rows[3].Value) && rows[3].Error.Contains("no output no_such_output") && rows[3].ValueText == "error",
               "a goal that can't be worked out says why: " + rows[3].Error);
        string table = r2.Table(back.AllGoals);
        Expect(table.Contains("Eq one\tyes\t") && table.Contains("= no_such_output + 1  (") && r2.Rows.Count == res.Rows.Count + 4,
               "goal table (Copy/CSV): equation goals with their expressions and errors");
        r2.AddEquations(back.EquationGoals);
        Expect(r2.Rows.Count == res.Rows.Count + 4, "working them out again replaces them");
        // the goals' rows: after the Surface goals group
        var tree = Outline.All(Outline.Build(back, facts, r2)).First(i => i.Kind == Item.What.Goals).Children.Where(x => x.Kind == Item.What.Goals).ToList();
        Expect(tree.Count == 5 && tree.Take(4).All(x => x.Equation && x.CanDelete) && tree[3].Todo
               && tree[0].Text.StartsWith("Eq one: ") && tree[3].Text.Contains("no output"),
               "tree: equation goals with values, a broken one flagged: " + string.Join("; ", tree.Select(x => x.Text)));
        var noRun = Outline.All(Outline.Build(back, facts)).First(i => i.Kind == Item.What.Goals).Children.Where(x => x.Kind == Item.What.Goals).ToList();
        Expect(noRun[1].Text == $"heat_in = sum(Q_{ra}_to_*)" && noRun[1].Equation, "tree before a run: the expression");
        var d = Choices.Load(study.ChoicesPath);
        Expect(Outline.Delete(tree[3], d) && d.EquationGoals.Count == 3 && d.Goals.Count == 1, "tree: an equation goal deleted");
        d.Save(study.ChoicesPath);  // kept: the goal table drawn later shows them
    }

    // 12. the tree's Delete all, on every group
    static void CheckDeleteAll(Study study, Facts facts)
    {
        var c = Choices.Load(study.ChoicesPath);
        var items = Outline.Build(c, facts);
        // General settings and Computational domain are single items (Edit), the rest groups
        Expect(items.Where(i => i.Kind != Item.What.General && i.Kind != Item.What.Info && i.Text != "Computational domain").All(i => i.Group),
               "every group of the tree is marked a group (Insert, Delete all)");
        // a surface source and a surface goal (on a modelled body's made-up face: the tree only names it)
        string body = facts.Bodies.Count > 0 ? facts.Bodies[0].Name : facts.Exported.First().Name;
        var face = new FaceChoice { Body = body, AreaM2 = 1e-4, PointM = new[] { 0.0, 0, 0 } };
        c.Sources.Add(new SourceChoice { Name = "film", PowerW = 2, Faces = { face } });
        c.SurfaceGoals.Add(new SurfaceGoalChoice { Name = "Top", Faces = { face } });
        int contacts = c.Contacts.Count, goals = c.Goals.Count + c.EquationGoals.Count, powers = c.Bodies.Values.Count(b => b.PowerW > 0);
        var all = Outline.All(Outline.Build(c, facts)).ToList();
        var groups = all.Where(i => i.Group && i.Kind != Item.What.Folder).ToDictionary(i => i.Kind);
        var folders = all.Where(i => i.Kind == Item.What.Folder).ToDictionary(i => i.Key);
        int n = Outline.DeleteAll(groups[Item.What.Contact], c);
        Expect(n == contacts && c.Contacts.Count == 0, $"Delete all: {n} contact resistances");
        n = Outline.DeleteAll(folders[Outline.HeatKey], c);
        Expect(n == powers + 1 && c.Bodies.Values.All(b => b.PowerW == null) && c.Sources.Count == 0,
               $"Delete all on the Heat sources folder: {n} volume and surface sources");
        n = Outline.DeleteAll(groups[Item.What.Goals], c);
        Expect(n == goals + 1 && c.Goals.Count == 0 && c.EquationGoals.Count == 0 && c.SurfaceGoals.Count == 0,
               $"Delete all on Goals: {n} goals, the surface goal inside too");
        Expect(Outline.DeleteAll(Outline.InputData(c, facts), c) == 0 && Outline.DeleteAll(Outline.Parametric(study), c) == 0,
               "no Delete all on Input data or Parametric studies");
        n = Outline.DeleteAll(groups[Item.What.Material], c);
        Expect(c.Bodies.Values.All(b => b.Material == null), $"Delete all: {n} materials (the CAD's from then on)");
        c.Exclude.Add("x");
        n = Outline.DeleteAll(Outline.All(Outline.Build(c, facts)).First(i => i.Kind == Item.What.LeaveOut), c);
        Expect(n >= 1 && c.Exclude.Count == 0, "Delete all: bodies left out");
        Expect(Outline.DeleteAll(Outline.Studies(study), c) == 0, "Delete all doesn't delete studies");
    }

    // 13. the tree driven as a user would: its context menu per group, a double click on an
    // equation goal (Win32 mouse messages), Delete all answered No then Yes at its question.
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    static extern IntPtr SendMessage(IntPtr h, int msg, IntPtr w, IntPtr l);
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    static extern bool PostMessage(IntPtr h, int msg, IntPtr w, IntPtr l);
    [System.Runtime.InteropServices.DllImport("user32.dll", CharSet = System.Runtime.InteropServices.CharSet.Unicode)]
    static extern int GetDlgItemText(IntPtr h, int id, System.Text.StringBuilder s, int n);
    [System.Runtime.InteropServices.DllImport("user32.dll", CharSet = System.Runtime.InteropServices.CharSet.Unicode)]
    static extern int GetClassName(IntPtr h, System.Text.StringBuilder s, int n);
    delegate bool EnumProc(IntPtr h, IntPtr l);
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    static extern bool EnumThreadWindows(int thread, EnumProc f, IntPtr l);
    [System.Runtime.InteropServices.DllImport("kernel32.dll")]
    static extern int GetCurrentThreadId();

    /// <summary>Runs <paramref name="act"/>; a message box it shows is read and answered
    /// (IDYES 6 / IDNO 7). Returns the box's text, or null if none came up.</summary>
    static string Answering(int answer, Action act)
    {
        string seen = null;
        int thread = GetCurrentThreadId();
        using (var t = new System.Windows.Forms.Timer { Interval = 100 })
        {
            t.Tick += (o, e) => EnumThreadWindows(thread, (h, l) =>
            {
                var cls = new System.Text.StringBuilder(64);
                GetClassName(h, cls, 64);
                if (cls.ToString() != "#32770") return true;
                var text = new System.Text.StringBuilder(1024);
                GetDlgItemText(h, 0xFFFF, text, 1024);  // a message box's text is its static 65535
                seen = text.ToString();
                PostMessage(h, 0x0111, (IntPtr)answer, IntPtr.Zero);  // WM_COMMAND: the button
                return false;
            }, IntPtr.Zero);
            t.Start();
            act();
            t.Stop();
        }
        return seen;
    }

    sealed class Recorder : ITreeHost
    {
        readonly Study study;
        public readonly List<Item> Edits = new List<Item>();
        public readonly List<(Choices c, string what)> Changes = new List<(Choices, string)>();
        public readonly List<GoalKind> Inserts = new List<GoalKind>();
        public Recorder(Study s) { study = s; }
        public Study StudyOf(object doc, out string problem) { problem = null; return study; }
        public void Select(object doc, Study s, Item item) { }
        public void Edit(object doc, Study s, Item item) => Edits.Add(item);
        public void Changed(Study s, Choices c, string what) => Changes.Add((c, what));
        public void InsertGoal(object doc, Study s, GoalKind kind) => Inserts.Add(kind);
        public void ShowPane() { }
        public readonly List<string> WhatIfs = new List<string>(), Compares = new List<string>();
        public void OpenWhatIf(object doc, Study s, string slug) => WhatIfs.Add(slug ?? "(new)");
        public readonly List<string> GoalOpts = new List<string>();
        public void OpenGoalOptimization(object doc, Study s, string slug) => GoalOpts.Add(slug ?? "(new)");
        public void Compare(object doc, Study s, string slug) => Compares.Add(slug ?? "(studies)");
    }

    static void CheckTreeActions(Study study)
    {
        string saved = File.ReadAllText(study.ChoicesPath);
        try
        {
            var c0 = Choices.Load(study.ChoicesPath);
            c0.EquationGoals.Add(new EquationGoal { Name = "Eq tree", Expression = "1 + 1" });
            c0.Save(study.ChoicesPath);
            int contacts = c0.Contacts.Count;

            var host = new Recorder(study);
            var st = new StudyTree(host, "doc") { Dock = DockStyle.Fill };
            using (var form = new Form { Width = 320, Height = 700, Text = "foamtools (check)", StartPosition = FormStartPosition.Manual, Location = new Point(0, 0) })
            {
                form.Controls.Add(st);
                form.Show();
                Application.DoEvents();
                var tv = st.Controls.OfType<TreeView>().Single();
                // Flow Simulation's analysis tree: the studies, Input data, Parametric studies;
                // at first the top and the folders open, the groups closed
                var topText = tv.Nodes.Cast<TreeNode>().Select(n => ((Item)n.Tag).Text).ToList();
                var firstOpen = st.OpenPaths.ToList();
                Expect(topText.Count == 3 && topText[0].StartsWith("Studies of ") && topText[1] == "Input data" && topText[2] == "Parametric studies"
                       && firstOpen.Contains("Folder|input|Input data") && firstOpen.Contains("Folder|input|Input data/Folder|heat|Heat sources")
                       && firstOpen.Contains("Folder|parametric|Parametric studies") && !firstOpen.Any(x => x.EndsWith("|Solid materials")),
                       "tree: " + string.Join(", ", topText) + "; open at first: " + firstOpen.Count + " (top and folders)");
                tv.ExpandAll();
                var nodes = new List<TreeNode>();
                void Walk(TreeNodeCollection ns) { foreach (TreeNode n in ns) { nodes.Add(n); Walk(n.Nodes); } }
                Walk(tv.Nodes);
                TreeNode Node(Func<Item, bool> f) => nodes.FirstOrDefault(n => n.Tag is Item i && f(i));

                // the context menu, as it opens on each group
                var menu = tv.ContextMenuStrip;
                List<string> MenuOn(TreeNode n)
                {
                    tv.SelectedNode = n;
                    menu.Show(tv, new Point(5, 5));
                    Application.DoEvents();
                    var shown = menu.Items.OfType<ToolStripMenuItem>().Where(x => x.Available && x.Enabled).Select(x => x.Text).ToList();
                    menu.Close();
                    Application.DoEvents();
                    return shown;
                }
                var report = new List<string>();
                bool allInsert = true;
                foreach (var n in nodes.Where(n => n.Tag is Item i && i.Group && i.Kind != Item.What.Study && i.Kind != Item.What.Goals))
                {
                    var m = MenuOn(n);
                    var ins = m.FirstOrDefault(x => x.StartsWith("Insert "));
                    var it = (Item)n.Tag;
                    bool canEmpty = it.Kind != Item.What.WhatIf && it.Kind != Item.What.GoalOpt
                                    && it.All().Any(x => x.CanDelete || (x.Kind == Item.What.LeaveOut && x.Group && x.Bodies.Count > 0));
                    allInsert &= ins != null && m.Contains("Delete all…") == canEmpty;
                    report.Add(((Item)n.Tag).Kind + ": " + ins);
                }
                Expect(allInsert && report.Count >= 6, "tree menu, Insert on every group: " + string.Join("; ", report));
                var goalsMenu = MenuOn(Node(i => i.Group && i.Kind == Item.What.Goals));
                Expect(new[] { "Insert volume goals…", "Insert contact goals…", "Insert surface goal…", "Insert global goals…", "Insert equation goal…", "Delete all…" }.All(goalsMenu.Contains)
                       && !goalsMenu.Contains("Insert…"),
                       "tree menu on Goals: " + string.Join(", ", goalsMenu.Where(x => x.StartsWith("Insert") || x.StartsWith("Delete"))));
                tv.SelectedNode = Node(i => i.Group && i.Kind == Item.What.Goals);
                foreach (var x in menu.Items.OfType<ToolStripMenuItem>().Where(x => x.Text.StartsWith("Insert ") && x.Text.Contains("goal"))) x.PerformClick();
                Expect(host.Inserts.SequenceEqual(new[] { GoalKind.Volume, GoalKind.Contact, GoalKind.Surface, GoalKind.Global, GoalKind.Equation }),
                       "Goals menu items open the five kinds: " + string.Join(", ", host.Inserts));

                // a folder's menu inserts into each of its groups; Input data none
                var folderMenus = new Dictionary<string, string[]>
                {
                    [Outline.HeatKey] = new[] { "Insert volume source…", "Insert surface source…" },
                    [Outline.BoundaryKey] = new[] { "Insert boundary condition…", "Insert outer wall…" },
                    [Outline.ElectronicsKey] = new[] { "Insert two-resistor component…", "Insert heat pipe…" },
                    [Outline.ParametricKey] = new[] { "Insert What If analysis…", "Insert Goal Optimization…" },
                };
                foreach (var fm in folderMenus)
                {
                    var m = MenuOn(Node(i => i.Kind == Item.What.Folder && i.Key == fm.Key));
                    Expect(m.Where(x => x.StartsWith("Insert")).SequenceEqual(fm.Value) && !m.Contains("Edit…"),
                           $"tree menu on the {fm.Key} folder: " + string.Join(", ", m.Where(x => x.StartsWith("Insert") || x.StartsWith("Delete"))));
                }
                var inputMenu = MenuOn(Node(i => i.Kind == Item.What.Folder && i.Key == Outline.InputKey));
                Expect(!inputMenu.Any(x => x.StartsWith("Insert") || x.StartsWith("Delete all") || x == "Edit…"),
                       "tree menu on Input data: no Insert, Delete all or Edit");
                MenuOn(Node(i => i.Kind == Item.What.Folder && i.Key == Outline.HeatKey));
                menu.Items.OfType<ToolStripMenuItem>().First(x => x.Text == "Insert surface source…").PerformClick();
                var opened = host.Edits.LastOrDefault();
                Expect(opened != null && opened.Group && opened.Kind == Item.What.SurfaceSource && Addin.PageOf(opened) == Addin.EditPage.SurfaceSource,
                       "Heat sources ▸ Insert surface source… opens the surface source page for a new one");

                // a double click on the equation goal, as mouse messages to the tree
                var eq = Node(i => i.Equation && i.Key == "Eq tree");
                eq.EnsureVisible();
                Application.DoEvents();
                var b = eq.Bounds;
                var at = (IntPtr)(((b.Top + b.Height / 2) << 16) | ((b.Left + 4) & 0xFFFF));
                // each button-up is queued first: the tree's button-down waits in a drag
                // check for the button to come up (it would read the real mouse otherwise)
                PostMessage(tv.Handle, 0x0202, IntPtr.Zero, at); // WM_LBUTTONUP
                SendMessage(tv.Handle, 0x0201, (IntPtr)1, at);  // WM_LBUTTONDOWN
                PostMessage(tv.Handle, 0x0202, IntPtr.Zero, at);
                SendMessage(tv.Handle, 0x0203, (IntPtr)1, at);  // WM_LBUTTONDBLCLK
                Application.DoEvents();
                var edited = host.Edits.LastOrDefault();
                Expect(edited != null && edited.Equation && edited.Key == "Eq tree" && Addin.PageOf(edited) == Addin.EditPage.EquationGoal,
                       $"double click on equation goal \"Eq tree\": Edit({edited?.Text}) opens {(edited == null ? "nothing" : Addin.PageOf(edited).ToString())}");
                var plain = Node(i => i.Kind == Item.What.Goals && !i.Group && !i.Equation)?.Tag as Item;
                Expect(plain == null || Addin.PageOf(plain) == Addin.EditPage.Results,
                       "a goal that isn't an equation opens the goal table" + (plain == null ? " (none in this study)" : ": " + plain.Text));

                // Delete all on contact resistances: asked first; No keeps them, Yes takes them out
                var cr = Node(i => i.Group && i.Kind == Item.What.Contact);
                tv.SelectedNode = cr;
                var delAll = menu.Items.OfType<ToolStripMenuItem>().First(x => x.Text == "Delete all…");
                string before = File.ReadAllText(study.ChoicesPath);
                string q = Answering(7, () => delAll.PerformClick());
                Expect(q != null && q.StartsWith("Delete all of \"Contact") && host.Changes.Count == 0 && File.ReadAllText(study.ChoicesPath) == before,
                       $"Delete all asks first: \"{q}\"; answered No, nothing changed");
                q = Answering(6, () => delAll.PerformClick());
                var ch = host.Changes.LastOrDefault();
                Expect(q != null && host.Changes.Count == 1 && ch.c.Contacts.Count == 0 && contacts > 0 && ch.what.StartsWith("Delete all Contact"),
                       $"answered Yes: {contacts} contact resistances out, then rendered (\"{ch.what}\")");
                // on Goals (Yes): saved straight away, nothing to render
                tv.SelectedNode = Node(i => i.Group && i.Kind == Item.What.Goals);
                q = Answering(6, () => delAll.PerformClick());
                var after = Choices.Load(study.ChoicesPath);
                Expect(q != null && after.EquationGoals.Count == 0 && after.Goals.Count == 0 && (host.Changes.Count == 1) == (c0.SurfaceGoals.Count == 0),
                       "Delete all on Goals, answered Yes: goals and equation goals out of the choices file");

                // with a surface goal inside, Delete all on Goals takes it out and renders
                var withGoal = Choices.Load(study.ChoicesPath);
                var facts = study.LoadFacts();
                string body = facts.Bodies.Count > 0 ? facts.Bodies[0].Name : facts.Exported.First().Name;
                withGoal.SurfaceGoals.Add(new SurfaceGoalChoice { Name = "TreeTop", Faces = { new FaceChoice { Body = body, AreaM2 = 1e-4, PointM = new[] { 0.0, 0, 0 } } } });
                withGoal.Save(study.ChoicesPath);
                st.Reload(true);
                nodes.Clear();
                Walk(tv.Nodes);
                int changes = host.Changes.Count;
                tv.SelectedNode = Node(i => i.Group && i.Kind == Item.What.Goals);
                q = Answering(6, () => delAll.PerformClick());
                ch = host.Changes.LastOrDefault();
                Expect(q != null && host.Changes.Count == changes + 1 && ch.c.SurfaceGoals.Count == 0,
                       $"Delete all on Goals with a surface goal: it goes too, then rendered (\"{ch.what}\")");

                // what's open survives a power changing in a group's text
                withGoal = Choices.Load(study.ChoicesPath);
                string hot = withGoal.Bodies.FirstOrDefault(kv => kv.Value.PowerW > 0).Key ?? body;
                tv.ExpandAll();
                Node(i => i.Kind == Item.What.Material && i.Group).Collapse();
                var openBefore = st.OpenPaths.ToList();
                withGoal.Body(hot).PowerW = (withGoal.Bodies.TryGetValue(hot, out BodyChoice hb) ? hb.PowerW ?? 0 : 0) + 1.5;
                withGoal.Save(study.ChoicesPath);
                string heatBefore = Node(i => i.Kind == Item.What.Folder && i.Key == Outline.HeatKey).Text;
                st.Reload(true);
                nodes.Clear();
                Walk(tv.Nodes);
                var openAfter = st.OpenPaths.ToList();
                string heatAfter = Node(i => i.Kind == Item.What.Folder && i.Key == Outline.HeatKey).Text;
                Expect(heatAfter != heatBefore && openAfter.SequenceEqual(openBefore) && !openAfter.Any(x => x.EndsWith("|Solid materials")),
                       $"open groups kept through \"{heatBefore}\" → \"{heatAfter}\" ({openAfter.Count} open, Solid materials still closed)");
                form.Close();
            }
        }
        finally { File.WriteAllText(study.ChoicesPath, saved); }
    }

    /// <summary>The tree's host without SOLIDWORKS: one study, nothing to select or edit.</summary>
    sealed class Host : ITreeHost
    {
        readonly Study study;
        public Host(Study s) { study = s; }
        public Study StudyOf(object doc, out string problem) { problem = null; return study; }
        public void Select(object doc, Study s, Item item) { }
        public void Edit(object doc, Study s, Item item) { }
        public void Changed(Study s, Choices c, string what) { }
        public void InsertGoal(object doc, Study s, GoalKind kind) { }
        public void ShowPane() { }
        public void OpenWhatIf(object doc, Study s, string slug) { }
        public void OpenGoalOptimization(object doc, Study s, string slug) { }
        public void Compare(object doc, Study s, string slug) { }
    }

    static void Draw(Control control, int width, int height, string png)
    {
        var made = control as Form;
        using (var form = made ?? new Form { Width = width, Height = height, Text = "foamtools (check)" })
        {
            if (made == null)
            {
                control.Dock = DockStyle.Fill;
                form.Controls.Add(control);
            }
            form.Shown += (o, e) =>
            {
                Application.DoEvents();
                // DrawToBitmap draws the whole window (title bar and borders too)
                using (var bmp = new Bitmap(form.Width, form.Height))
                {
                    form.DrawToBitmap(bmp, new Rectangle(Point.Empty, form.Size));
                    bmp.Save(png, ImageFormat.Png);
                }
                form.Close();
            };
            Application.Run(form);
        }
    }

    static IEnumerable<Control> Descend(Control c) =>
        new[] { c }.Concat(c.Controls.Cast<Control>().SelectMany(Descend));

    static string F(double x) => x.ToString("0.###", System.Globalization.CultureInfo.InvariantCulture);

    static int RunSync(string exe, string[] args, string folder) => RunCapture(exe, args, folder).code;

    static (int code, string output) RunCapture(string exe, string[] args, string folder)
    {
        Console.WriteLine("> foamtools " + Runner.Join(args));
        var done = new ManualResetEventSlim();
        int code = -1;
        var lines = new List<string>();
        new Runner().Start(exe, args, folder, l => { lock (lines) lines.Add(l); }, c => { code = c; done.Set(); });
        done.Wait();
        lock (lines) foreach (var l in lines) Console.WriteLine("  " + l);
        lock (lines) return (code, string.Join("\n", lines));
    }

    static void CopyTree(string from, string to)
    {
        Directory.CreateDirectory(to);
        foreach (var f in Directory.GetFiles(from)) File.Copy(f, Path.Combine(to, Path.GetFileName(f)));
    }
}
