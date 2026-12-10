using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>What the tree asks of the add-in, for its own document.</summary>
    public interface ITreeHost
    {
        /// <summary>The document's study (its active configuration's), or null and why not.</summary>
        Study StudyOf(object doc, out string problem);
        /// <summary>Selects the item's bodies and faces in the model.</summary>
        void Select(object doc, Study study, Item item);
        void Edit(object doc, Study study, Item item);
        void Changed(Study study, Choices choices, string what);
        void InsertGoal(object doc, Study study, GoalKind kind);
        void ShowPane();
        /// <summary>The What If window of the study's What If named <paramref name="slug"/> (null: a new one).</summary>
        void OpenWhatIf(object doc, Study study, string slug);
        /// <summary>The Goal Optimization window of the one named <paramref name="slug"/> (null: a new one).</summary>
        void OpenGoalOptimization(object doc, Study study, string slug);
        /// <summary>The Compare window: the configuration's studies, or a What If's design points (<paramref name="slug"/>).</summary>
        void Compare(object doc, Study study, string slug);
    }

    /// <summary>Flow Simulation's kinds of goal.</summary>
    public enum GoalKind { Volume, Contact, Surface, Global, Equation }

    /// <summary>
    /// The study tree, in a FeatureManager tab of its document (Flow Simulation's analysis
    /// tree): the choices as items. A click selects an item's bodies in the model, a
    /// double click (or Edit) opens its PropertyManager page, Delete takes the setting out.
    /// It reloads when the choices, the facts or the configuration change.
    /// </summary>
    public sealed class StudyTree : UserControl
    {
        readonly ITreeHost host;
        readonly object doc;
        readonly Label header = new Label { Dock = DockStyle.Top, AutoSize = false, Height = 38, Padding = new Padding(3) };
        readonly TreeView tree = new TreeView { Dock = DockStyle.Fill, HideSelection = false, ShowNodeToolTips = true, BorderStyle = BorderStyle.None };
        readonly ContextMenuStrip menu = new ContextMenuStrip();
        readonly Timer poll = new Timer { Interval = 1500 };
        Study study;
        string stamp;

        public StudyTree(ITreeHost host, object doc)
        {
            this.host = host;
            this.doc = doc;
            BackColor = SystemColors.Window;
            header.Font = new Font(Font, FontStyle.Bold);
            var insert = menu.Items.Add("Insert…", null, (o, e) => EditSelected());
            var inserts = new List<ToolStripItem>();  // a folder's: one per group in it
            var goals = new[]
            {
                menu.Items.Add("Insert volume goals…", null, (o, e) => InsertGoal(GoalKind.Volume)),
                menu.Items.Add("Insert contact goals…", null, (o, e) => InsertGoal(GoalKind.Contact)),
                menu.Items.Add("Insert surface goal…", null, (o, e) => InsertGoal(GoalKind.Surface)),
                menu.Items.Add("Insert global goals…", null, (o, e) => InsertGoal(GoalKind.Global)),
                menu.Items.Add("Insert equation goal…", null, (o, e) => InsertGoal(GoalKind.Equation)),
            };
            var deleteAll = menu.Items.Add("Delete all…", null, (o, e) => DeleteAllSelected());
            var groupLine = new ToolStripSeparator();
            menu.Items.Add(groupLine);
            var edit = menu.Items.Add("Edit…", null, (o, e) => EditSelected());
            var select = menu.Items.Add("Select in the model", null, (o, e) => SelectSelected());
            var delete = menu.Items.Add("Delete", null, (o, e) => DeleteSelected());
            menu.Items.Add(new ToolStripSeparator());
            var activate = menu.Items.Add("Make this the active study", null, (o, e) => ActivateSelected());
            var clone = menu.Items.Add("Clone study…", null, (o, e) => CloneStudy());
            var rename = menu.Items.Add("Rename study…", null, (o, e) => RenameSelected());
            var compare = menu.Items.Add("Compare studies…", null, (o, e) => CompareSelected());
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("Open the study folder", null, (o, e) => { if (study != null) OpenFolder(study.Folder); });
            menu.Items.Add("Show the foamtools pane", null, (o, e) => host.ShowPane());
            menu.Opening += (o, e) =>
            {
                var item = tree.SelectedNode?.Tag as Item;
                bool isStudy = item != null && item.Kind == Item.What.Study && item.Key != null;
                bool group = item != null && item.Group;
                bool folder = item != null && item.Kind == Item.What.Folder;
                // Visible reads false until the menu is on screen: decide with locals
                bool canInsert = group && CanInsert(item);
                bool whatIf = item != null && item.Kind == Item.What.WhatIf && item.Key != null;
                bool isGoals = item != null && item.Kind == Item.What.Goals;
                bool canEmpty = group && item.Kind != Item.What.Study && item.Kind != Item.What.WhatIf && item.Kind != Item.What.GoalOpt;
                foreach (var x in inserts) { menu.Items.Remove(x); x.Dispose(); }
                inserts.Clear();
                // a folder inserts into each of its groups (Input data: too many, from the groups themselves)
                if (folder && item.Key != Outline.InputKey)
                    foreach (Item child in item.Children.Where(x => x.Group && CanInsert(x)))
                    {
                        Item target = child;
                        var add = new ToolStripMenuItem("Insert " + Noun(child.Kind) + "…", null, (o2, e2) => Edit(target));
                        menu.Items.Insert(inserts.Count, add);
                        inserts.Add(add);
                    }
                insert.Visible = canInsert;
                if (canInsert) insert.Text = "Insert " + Noun(item.Kind) + "…";
                foreach (var g in goals) g.Visible = isGoals;
                deleteAll.Visible = canEmpty;
                deleteAll.Enabled = canEmpty && item.All().Any(x => x.CanDelete || (x.Kind == Item.What.LeaveOut && x.Group && x.Bodies.Count > 0));
                groupLine.Visible = canInsert || canEmpty || isGoals || inserts.Count > 0;
                edit.Visible = !group && !folder;
                edit.Enabled = item != null && item.Kind != Item.What.Info && item.Kind != Item.What.Study;
                select.Enabled = item != null && (item.Bodies.Count > 0 || item.Faces.Count > 0);
                delete.Enabled = item != null && item.CanDelete;
                activate.Enabled = isStudy;
                rename.Enabled = isStudy;
                clone.Enabled = study != null;
                compare.Text = whatIf ? "Compare design points…" : "Compare studies…";
                compare.Enabled = study != null;
            };
            tree.ContextMenuStrip = menu;
            tree.NodeMouseClick += (o, e) =>
            {
                tree.SelectedNode = e.Node;
                if (e.Button == MouseButtons.Left) SelectSelected();
            };
            tree.NodeMouseDoubleClick += (o, e) => EditSelected();
            tree.KeyDown += (o, e) => { if (e.KeyCode == Keys.Delete) DeleteSelected(); };
            Controls.Add(tree);
            Controls.Add(header);
            poll.Tick += (o, e) => { Dpi.Fit(this); Reload(false); };
            Dpi.Fit(this);
            poll.Start();
            Reload(true);
        }

        /// <summary>Rebuilds the tree when the study or its files changed (or always).</summary>
        public void Reload(bool force)
        {
            if (!force && !Visible) return;
            Study s;
            string problem;
            try { s = host.StudyOf(doc, out problem); }
            catch (Exception ex) { s = null; problem = ex.Message; }
            string now = s == null ? "none:" + problem : string.Join("|", s.Folder, Stamp(s.ChoicesPath), Stamp(s.FactsPath), Stamp(s.ManifestPath), Stamp(s.Config), Stamp(s.ResultsPath), StudiesStamp(s), WhatIfStamp(s), GoalOptStamp(s));
            if (!force && now == stamp) return;
            stamp = now;
            study = s;
            tree.BeginUpdate();
            try
            {
                // what's open, by who the items are (a count or a value in a text changes)
                var open = new HashSet<string>(Nodes(tree.Nodes).Where(n => n.IsExpanded).Select(PathOf));
                bool shown = tree.Nodes.Count > 0;  // else the first look: the top and the folders open
                tree.Nodes.Clear();
                if (s == null)
                {
                    header.Text = "foamtools: " + problem;
                    return;
                }
                Choices c;
                Facts f;
                Results r;
                try
                {
                    c = s.LoadChoices(Settings.Load());
                    f = s.LoadFacts();
                    r = Results.Load(s.ResultsPath, c);
                }
                catch (Exception ex)
                {
                    header.Text = "foamtools: can't read the study: " + ex.Message;
                    return;
                }
                int todo = TodoCount(s.Config);
                header.Text = $"foamtools: {s.Title()}" + (s.Variant != null || s.Title() != s.Configuration ? $" ({s.Configuration})" : "") + Environment.NewLine
                    + (File.Exists(s.Config) ? (todo == 0 ? "config ready (0 TODO)" : $"config: {todo} TODO") : "no config yet: 1 Geometry");
                // Flow Simulation's analysis tree: the projects, Input Data, Parametric Studies
                tree.Nodes.Add(Node(Outline.Studies(s)));
                tree.Nodes.Add(Node(Outline.InputData(c, f, r)));
                tree.Nodes.Add(Node(Outline.Parametric(s)));
                foreach (TreeNode n in Nodes(tree.Nodes))
                    if (shown ? open.Contains(PathOf(n)) : n.Level == 0 || ((Item)n.Tag).Folder) n.Expand();
            }
            finally { tree.EndUpdate(); }
        }

        static TreeNode Node(Item item)
        {
            var n = new TreeNode((item.Todo ? "⚠ " : "") + item.Text) { Tag = item, ToolTipText = item.Tip ?? item.Text };
            if (item.Todo) n.ForeColor = Color.Firebrick;
            foreach (Item child in item.Children) n.Nodes.Add(Node(child));
            return n;
        }

        /// <summary>A node's place in the tree by its items' ids, not their texts.</summary>
        static string PathOf(TreeNode n) => (n.Parent == null ? "" : PathOf(n.Parent) + "/") + ((Item)n.Tag).Id;

        /// <summary>The open nodes' places (check\ reads it).</summary>
        public IEnumerable<string> OpenPaths => Nodes(tree.Nodes).Where(n => n.IsExpanded).Select(PathOf).ToList();

        static bool CanInsert(Item group) =>
            group.Kind != Item.What.Goals && group.Kind != Item.What.Study && group.Kind != Item.What.Folder && group.Kind != Item.What.Info;

        static IEnumerable<TreeNode> Nodes(TreeNodeCollection nodes)
        {
            foreach (TreeNode n in nodes)
            {
                yield return n;
                foreach (TreeNode m in Nodes(n.Nodes)) yield return m;
            }
        }

        static string Stamp(string path) => File.Exists(path) ? File.GetLastWriteTimeUtc(path).Ticks.ToString() : "-";

        /// <summary>The other studies of the configuration, for the Studies group.</summary>
        static string StudiesStamp(Study s)
        {
            try { return string.Join(",", s.All().Select(x => x.Variant + ":" + Stamp(x.ChoicesPath) + Stamp(x.Config) + Stamp(x.ResultsPath))); }
            catch (Exception) { return "?"; }
        }

        /// <summary>The Goal Optimization files (each step's results are read into its file).</summary>
        static string GoalOptStamp(Study s)
        {
            try
            {
                string dir = GoalOptimization.Dir(s);
                return Directory.Exists(dir)
                    ? string.Join(",", Directory.GetFiles(dir, "*" + GoalOptimization.Ext).OrderBy(x => x, StringComparer.OrdinalIgnoreCase).Select(Stamp))
                    : "-";
            }
            catch (Exception) { return "?"; }
        }

        /// <summary>The What If files and their sweep folders (built, pulled, results read).</summary>
        static string WhatIfStamp(Study s)
        {
            try
            {
                string dir = WhatIf.Dir(s);
                if (!Directory.Exists(dir)) return "-";
                return string.Join(",", Directory.GetFiles(dir, "*.whatif.json").OrderBy(x => x, StringComparer.OrdinalIgnoreCase).Select(f =>
                {
                    string sweep = Path.Combine(s.CasesDir, WhatIf.Load(f).SweepName(s));
                    string cases = Directory.Exists(sweep)
                        ? string.Join("", Directory.GetDirectories(sweep).Select(c => Stamp(Path.Combine(c, "results.json")) + (Directory.Exists(Path.Combine(c, "postProcessing")) ? "p" : "")))
                        : "-";
                    return Stamp(f) + ":" + Stamp(Path.Combine(sweep, "study.json")) + cases;
                }));
            }
            catch (Exception) { return "?"; }
        }

        /// <summary>TODO left in the config (outside comments).</summary>
        public static int TodoCount(string config)
        {
            if (!File.Exists(config)) return 0;
            return File.ReadAllLines(config).Count(l =>
            {
                int hash = l.IndexOf('#');
                return (hash < 0 ? l : l.Substring(0, hash)).Contains("TODO");
            });
        }

        static string Noun(Item.What kind) =>
            kind == Item.What.LeaveOut ? "bodies to leave out" : kind == Item.What.Material ? "solid material"
            : kind == Item.What.HeatSource ? "volume source" : kind == Item.What.SurfaceSource ? "surface source" : kind == Item.What.Emissivity ? "radiative surface"
            : kind == Item.What.Contact ? "contact resistance" : kind == Item.What.MeshLevel ? "mesh level"
            : kind == Item.What.Domain ? "boundary condition" : kind == Item.What.SurfaceGoal ? "surface goal"
            : kind == Item.What.TwoResistor ? "two-resistor component" : kind == Item.What.OuterWall ? "outer wall"
            : kind == Item.What.HeatPipe ? "heat pipe"
            : kind == Item.What.WhatIf ? "What If analysis" : kind == Item.What.GoalOpt ? "Goal Optimization" : "item";

        void InsertGoal(GoalKind kind)
        {
            if (study == null) return;
            try { host.InsertGoal(doc, study, kind); }
            catch (Exception ex) { MessageBox.Show(this, "Can't open the page: " + ex.Message, "foamtools"); }
        }

        /// <summary>Takes every setting of the group out, once asked (Flow Simulation's Delete All).</summary>
        void DeleteAllSelected()
        {
            if (study == null || !(tree.SelectedNode?.Tag is Item item) || !item.Group || item.Kind == Item.What.Study) return;
            string label = item.Text.Split('(')[0].Trim();
            if (MessageBox.Show(this, $"Delete all of \"{label}\" from the study \"{study.Title()}\"?", "foamtools",
                                MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes)
                return;
            var c = study.LoadChoices(Settings.Load());
            bool rendered = item.Kind != Item.What.Goals || c.SurfaceGoals.Count > 0;  // surface goals are in the config
            if (Outline.DeleteAll(item, c) == 0) return;
            if (!rendered)
            {
                c.Save(study.ChoicesPath);  // goals aren't in the config: nothing to render
                Reload(true);
            }
            else host.Changed(study, c, "Delete all " + label);
        }

        void SelectSelected()
        {
            if (study == null || !(tree.SelectedNode?.Tag is Item item) || (item.Bodies.Count == 0 && item.Faces.Count == 0)) return;
            try { host.Select(doc, study, item); } catch (Exception) { /* a click: no dialog */ }
        }

        void EditSelected()
        {
            if (tree.SelectedNode?.Tag is Item item) Edit(item);
        }

        /// <summary>Opens an item's page (a group's: a new one), its window or its study.</summary>
        void Edit(Item item)
        {
            if (study == null || item.Kind == Item.What.Info || item.Kind == Item.What.Folder) return;
            if (item.Kind == Item.What.Study) { ActivateSelected(); return; }
            if (item.Kind == Item.What.WhatIf) { OpenWhatIf(item.Key); return; }
            if (item.Kind == Item.What.GoalOpt) { OpenGoalOptimization(item.Key); return; }
            host.Edit(doc, study, item);
        }

        void OpenWhatIf(string slug)
        {
            try { host.OpenWhatIf(doc, study, slug); }
            catch (Exception ex) { MessageBox.Show(this, "Can't open the What If: " + ex.Message, "foamtools"); }
        }

        void OpenGoalOptimization(string slug)
        {
            try { host.OpenGoalOptimization(doc, study, slug); }
            catch (Exception ex) { MessageBox.Show(this, "Can't open the Goal Optimization: " + ex.Message, "foamtools"); }
        }

        void DeleteGoalOptimization(string slug)
        {
            GoalOptimization g = GoalOptimization.Find(study, slug);
            if (g == null) return;
            var answer = MessageBox.Show(this,
                $"Send the Goal Optimization \"{g.Name}\" to the Recycle Bin?\n\n(its definition and its steps' sweep files; built cases stay)",
                "foamtools", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2);
            if (answer != DialogResult.Yes) return;
            try { g.Delete(study); }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException || ex is InvalidOperationException || ex is OperationCanceledException)
            {
                MessageBox.Show(this, "Can't delete it: " + ex.Message, "foamtools");
            }
            Reload(true);
        }

        void CompareSelected()
        {
            if (study == null) return;
            string slug = tree.SelectedNode?.Tag is Item item && item.Kind == Item.What.WhatIf ? item.Key : null;
            try { host.Compare(doc, study, slug); }
            catch (Exception ex) { MessageBox.Show(this, "Can't open Compare: " + ex.Message, "foamtools"); }
        }

        void DeleteWhatIf(string slug)
        {
            WhatIf w = WhatIf.Find(study, slug);
            if (w == null) return;
            var answer = MessageBox.Show(this,
                $"Send the What If \"{w.Name}\" to the Recycle Bin?\n\n(its definition and its design points' geometry; built cases in cases\\{w.SweepName(study)} stay)",
                "foamtools", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2);
            if (answer != DialogResult.Yes) return;
            try { w.Delete(study); }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException || ex is InvalidOperationException || ex is OperationCanceledException)
            {
                MessageBox.Show(this, "Can't delete it: " + ex.Message, "foamtools");
            }
            Reload(true);
        }

        // --- studies (Flow Simulation's projects) ------------------------------------

        Study SelectedStudy() =>
            study != null && tree.SelectedNode?.Tag is Item item && item.Kind == Item.What.Study && item.Key != null
                ? new Study(study.Document, study.Configuration, item.Key) : null;

        void ActivateSelected()
        {
            Study s = SelectedStudy();
            if (s == null || s.Folder == study.Folder) return;
            try { s.MakeActive(); }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException)
            {
                MessageBox.Show(this, "Can't make it active: " + ex.Message, "foamtools");
                return;
            }
            Reload(true);
            host.ShowPane();
        }

        /// <summary>A new study of this configuration from the active one's choices (or the
        /// selected study's), made active and rendered: the place to try a variant.</summary>
        public void CloneStudy()
        {
            if (study == null) return;
            Study from = SelectedStudy() ?? study;
            string title = Ask("Clone study", $"A new study of \"{from.Configuration}\" with the choices of \"{from.Title()}\".\n\nName:", from.Title() + " (copy)");
            if (title == null) return;
            Study made;
            try
            {
                made = from.Clone(title);
                made.MakeActive();
            }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException || ex is ArgumentException || ex is InvalidDataException)
            {
                MessageBox.Show(this, "Can't clone it: " + ex.Message, "foamtools");
                return;
            }
            Reload(true);
            host.Changed(made, made.LoadChoices(), $"Cloned \"{from.Title()}\" as \"{made.Title()}\"");
        }

        void RenameSelected()
        {
            Study s = SelectedStudy();
            if (s == null) return;
            string title = Ask("Rename study", "Name:", s.Title());
            if (title == null) return;
            try { s.Rename(title); }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException || ex is ArgumentException || ex is InvalidDataException)
            {
                MessageBox.Show(this, "Can't rename it: " + ex.Message, "foamtools");
                return;
            }
            Reload(true);
        }

        void DeleteStudy(Study s)
        {
            var answer = MessageBox.Show(this,
                $"Send the study \"{s.Title()}\" to the Recycle Bin?\n\n{s.Folder}\n(its choices, config, geometry and cases, with any results pulled)",
                "foamtools", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2);
            if (answer != DialogResult.Yes) return;
            try { s.Delete(); }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException || ex is InvalidOperationException || ex is OperationCanceledException)
            {
                MessageBox.Show(this, "Can't delete it: " + ex.Message, "foamtools");
            }
            Reload(true);
        }

        /// <summary>A line of text from the user, or null (cancelled, or empty).</summary>
        string Ask(string title, string prompt, string value)
        {
            string answer = Microsoft.VisualBasic.Interaction.InputBox(prompt, title, value);
            return string.IsNullOrWhiteSpace(answer) ? null : answer.Trim();
        }

        void DeleteSelected()
        {
            if (study == null || !(tree.SelectedNode?.Tag is Item item) || !item.CanDelete) return;
            if (item.Kind == Item.What.Study)
            {
                Study s = SelectedStudy();
                if (s != null) DeleteStudy(s);
                return;
            }
            if (item.Kind == Item.What.WhatIf) { DeleteWhatIf(item.Key); return; }
            if (item.Kind == Item.What.GoalOpt) { DeleteGoalOptimization(item.Key); return; }
            var c = study.LoadChoices(Settings.Load());
            if (!Outline.Delete(item, c)) return;
            if (item.Kind == Item.What.Goals)
            {
                c.Save(study.ChoicesPath);  // goals aren't in the config: nothing to render
                Reload(true);
            }
            else host.Changed(study, c, "Delete " + item.Text);
        }

        static void OpenFolder(string folder)
        {
            Directory.CreateDirectory(folder);
            System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("explorer.exe", Runner.Quote(folder)) { UseShellExecute = true });
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing) { poll.Dispose(); menu.Dispose(); }
            base.Dispose(disposing);
        }
    }
}
