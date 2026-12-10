using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using Microsoft.Win32;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;
using SolidWorks.Interop.swpublished;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// The add-in SOLIDWORKS loads: the foamtools CommandManager tab and menu (Commands),
    /// a PropertyManager page per kind of choice (Pages), a study tree in each part's and
    /// assembly's FeatureManager (StudyTree) and a task pane tab (StudyPane) for the run.
    ///
    /// SOLIDWORKS' contract (API help, "Using SwAddin to Create a SOLIDWORKS Add-In"; the
    /// registration as in its "Add .NET Controls ... Using an Add-in Example (C#)"):
    /// a COM-creatable class implementing ISwAddin, registered with RegAsm, and the key
    /// HKLM\SOFTWARE\SOLIDWORKS\Addins\{CLSID} (default value, Description, Title) that the
    /// Add-Ins dialog lists; HKCU\Software\SOLIDWORKS\AddInsStartup\{CLSID} = 1 loads it at
    /// start-up. The task pane holds a WinForms control through
    /// ISldWorks.CreateTaskpaneView2 and ITaskpaneView.DisplayWindowFromHandlex64, as in
    /// that example; a FeatureManager tab through IModelViewManager.
    /// CreateFeatureMgrWindowFromHandlex64 (bitmap, window, tip, pane). Command callbacks
    /// are this class's public methods, named in AddCommandItem2; an enable method returns
    /// 0 (disabled) or 1 (enabled), per the help. Documents come and go by the SldWorks
    /// events ActiveDocChangeNotify and FileCloseNotify.
    /// </summary>
    [ComVisible(true)]
    [Guid("b564b244-45cf-425d-a6c6-ddc9512e1aaf")]
    [ProgId("Foamtools.SolidWorksAddin")]
    public sealed class Addin : ISwAddin, ISession, ITreeHost
    {
        const string Title = "foamtools";
        const string Description = "OpenFOAM thermal cases (foamtools) from this model";

        ISldWorks app;
        SldWorks events;
        ITaskpaneView view;
        StudyPane pane;
        Commands commands;
        Page page;  // the page on screen: SOLIDWORKS holds only a COM reference to it

        sealed class Tab
        {
            public IModelDoc2 Doc;
            public IFeatMgrView View;
            public StudyTree Tree;
        }

        readonly List<Tab> tabs = new List<Tab>();

        public ISldWorks App => app;

        public bool ConnectToSW(object ThisSW, int Cookie)
        {
            try
            {
                app = (ISldWorks)ThisSW;
                Dpi.Frame = () => app.Frame() is IFrame f ? f.GetHWndx64() : 0;
                view = app.CreateTaskpaneView2("", Title);
                pane = new StudyPane(() => Info(app.ActiveDoc as IModelDoc2));
                view.DisplayWindowFromHandlex64(pane.Handle.ToInt64());
            }
            catch (Exception ex)
            {
                // a failing add-in must not take SOLIDWORKS with it
                try { app?.SendMsgToUser2("foamtools add-in: " + ex.Message, 2, 2); } catch (Exception) { }
                return false;
            }
            // the rest adds to the pane; a part of it failing leaves the pane working
            pane.Dimensions = new Dimensions(app, pane.Append);
            pane.WhatIfSaved += s => { foreach (Tab t in tabs) t.Tree.Reload(true); };
            try { commands = new Commands(app, Cookie, this); }
            catch (Exception ex) { pane.Append("foamtools tab: " + ex.Message); }
            try
            {
                events = (SldWorks)app;
                events.ActiveDocChangeNotify += OnActiveDocChange;
                events.FileCloseNotify += OnFileClose;
                foreach (object d in (object[])app.GetDocuments() ?? new object[0])
                    if (d is IModelDoc2 doc) TreeOf(doc);
            }
            catch (Exception ex) { pane.Append("foamtools study tree: " + ex.Message); }
            return true;
        }

        public bool DisconnectFromSW()
        {
            if (events != null)
            {
                try { events.ActiveDocChangeNotify -= OnActiveDocChange; } catch (Exception) { }
                try { events.FileCloseNotify -= OnFileClose; } catch (Exception) { }
                events = null;
            }
            foreach (Tab t in tabs.ToList()) Drop(t);
            commands?.Remove();
            commands = null;
            try { view?.DeleteView(); } catch (Exception) { }
            pane?.Dispose();
            if (view != null) Marshal.ReleaseComObject(view);
            view = null;
            pane = null;
            page = null;
            app = null;
            GC.Collect();
            GC.WaitForPendingFinalizers();
            return true;
        }

        /// <summary>What a document's study is, or why it has none.</summary>
        static DocInfo Info(IModelDoc2 doc)
        {
            if (doc == null) return new DocInfo { Problem = "Open a part or assembly." };
            if (!IsModel(doc)) return new DocInfo { Problem = "Open a part or assembly (not a drawing)." };
            string path = doc.GetPathName();
            if (string.IsNullOrEmpty(path))
                return new DocInfo { Problem = "Save the document first: its study lives beside it." };
            var conf = doc.ConfigurationManager?.ActiveConfiguration;
            string name = conf?.Name ?? "";
            string variant = null;
            try { variant = Study.Active(path, name).Variant; }
            catch (Exception) { /* an unreadable active_study.txt: the first study */ }
            return new DocInfo { Path = path, Configuration = name, Variant = variant };
        }

        static bool IsModel(IModelDoc2 doc)
        {
            int type = doc.GetType();
            return type == (int)swDocumentTypes_e.swDocPART || type == (int)swDocumentTypes_e.swDocASSEMBLY;
        }

        // --- documents and their study trees ------------------------------------------

        int OnActiveDocChange()
        {
            try
            {
                Prune();
                if (app.ActiveDoc is IModelDoc2 doc) TreeOf(doc);
            }
            catch (Exception ex) { pane?.Append("foamtools study tree: " + ex.Message); }
            return 0;
        }

        int OnFileClose(string FileName, int reason)
        {
            // the document is still listed while this runs: look once SOLIDWORKS is idle
            try { pane?.BeginInvoke((Action)Prune); } catch (Exception) { }
            return 0;
        }

        bool paneNoted;

        /// <summary>The pane, made at start-up, scaled once SOLIDWORKS' window can be
        /// measured; the measurement written in it once.</summary>
        void FitPane()
        {
            if (pane == null) return;
            try
            {
                Dpi.Fit(pane);
                if (!paneNoted && Dpi.Note.Length > 0 && !Dpi.Note.Contains("not found")) { pane.Append(Dpi.Note); paneNoted = true; }
            }
            catch (Exception) { }
        }

        /// <summary>The tab bitmap's size: SOLIDWORKS' small image size for the display's DPI
        /// (ISldWorks.GetImageSize), else 16 scaled as the controls are.</summary>
        int TabSize()
        {
            try
            {
                app.GetImageSize(out int small, out int medium, out int large);
                if (small >= 16 && small <= 256) return small;
            }
            catch (Exception) { }
            return 16;
        }

        /// <summary>The document's tree, made (with its FeatureManager tab) the first time.</summary>
        Tab TreeOf(IModelDoc2 doc)
        {
            if (doc == null || !IsModel(doc)) return null;
            FitPane();
            Tab t = tabs.FirstOrDefault(x => ReferenceEquals(x.Doc, doc));
            if (t != null) return t;
            var tree = new StudyTree(this, doc);
            bool? dirtyBefore = Dirty(doc);
            var fm = doc.ModelViewManager.CreateFeatureMgrWindowFromHandlex64(
                Icons.TabBitmap(TabSize()), tree.Handle.ToInt64(), "foamtools study",
                // a tab beside the FeatureManager's own: Bottom (the API help's tab example);
                // Top puts it in the split view's upper pane, hidden until it is dragged open
                (int)swFeatMgrPane_e.swFeatMgrPaneBottom) as IFeatMgrView;
            if (fm == null)
            {
                tree.Dispose();
                return null;
            }
            t = new Tab { Doc = doc, View = fm, Tree = tree };
            tabs.Add(t);
            WatchSaveFlag(doc, dirtyBefore, Dirty(doc));
            return t;
        }

        static bool? Dirty(IModelDoc2 doc)
        {
            try { return doc.GetSaveFlag(); } catch (Exception) { return null; }
        }

        /// <summary>Says in the pane when a document got marked as needing a save (the user saw
        /// a part marked changed as soon as it opened, 9 Dec 2026): already when foamtools
        /// first saw it (SOLIDWORKS' own: an older version's file, references updated), by
        /// the study tree's tab, or later (checked every second for 30 s).</summary>
        void WatchSaveFlag(IModelDoc2 doc, bool? before, bool? after)
        {
            string name;
            try { name = System.IO.Path.GetFileName(doc.GetPathName()); } catch (Exception) { return; }
            if (string.IsNullOrEmpty(name)) return;
            void Say(string what) { try { pane?.Append($"{name}: {what}"); } catch (Exception) { } }
            if (before == true) { Say("marked as needing a save before foamtools did anything (SOLIDWORKS' own)"); return; }
            if (after == true) { Say("marked as needing a save when foamtools added its study tree's tab"); return; }
            if (before == null || after == null) return;
            var started = DateTime.Now;
            var timer = new System.Windows.Forms.Timer { Interval = 1000 };
            timer.Tick += (o, e) =>
            {
                bool? now = tabs.Any(x => ReferenceEquals(x.Doc, doc)) ? Dirty(doc) : null;
                double s = (DateTime.Now - started).TotalSeconds;
                if (now == true) Say($"marked as needing a save {s:0} s after its study tree's tab was added (not at the tab)");
                if (now != false || s > 30)
                {
                    if (now == false) Say("not marked as needing a save in its first 30 s open");
                    timer.Stop();
                    timer.Dispose();
                }
            };
            timer.Start();
        }

        /// <summary>Drops the trees of documents that are closed.</summary>
        void Prune()
        {
            if (app == null) return;
            var open = ((object[])app.GetDocuments() ?? new object[0]).ToList();
            foreach (Tab t in tabs.Where(x => !open.Any(d => ReferenceEquals(d, x.Doc))).ToList()) Drop(t);
        }

        void Drop(Tab t)
        {
            tabs.Remove(t);
            try { t.View?.DeleteView(); } catch (Exception) { /* its window went with the document */ }
            try { t.Tree.Dispose(); } catch (Exception) { }
            try { if (t.View != null) Marshal.ReleaseComObject(t.View); } catch (Exception) { }
        }

        // --- ITreeHost and ISession ----------------------------------------------------

        public Study StudyOf(object doc, out string problem)
        {
            DocInfo d = Info(doc as IModelDoc2);
            problem = d.Problem;
            if (d.Problem != null) return null;
            try { return new Study(d.Path, d.Configuration, d.Variant); }
            catch (Exception ex) { problem = ex.Message; return null; }
        }

        public void Select(object doc, Study study, Item item)
        {
            var d = (IModelDoc2)doc;
            var facts = study.LoadFacts();
            var found = Bodies.Find(d, facts, item.Bodies).Cast<object>().ToList();
            found.AddRange(Bodies.FindFaces(d, facts, item.Faces));
            Bodies.SelectObjects(d, found, 0, append: false);
        }

        public void Edit(object doc, Study study, Item item)
        {
            var d = doc as IModelDoc2;
            if (d == null || !ReferenceEquals(app.ActiveDoc, d))
            {
                Warn("Edit this document's study from its own window.");
                return;
            }
            // a group (Heat sources, Materials ...) adds to it: the page starts from the selection
            bool group = item.Children.Count > 0 || (item.Bodies.Count == 0 && item.Faces.Count == 0);
            List<string> bodies = group ? null : item.Bodies;
            List<string> pick = group ? Picked(d, study) : null;
            List<FaceChoice> faces = group ? null : item.Faces;
            List<object> pickFaces = group ? PickedFaces(d) : null;
            switch (PageOf(item))
            {
                case EditPage.General: Open(() => new GeneralPage(this, d, study)); break;
                case EditPage.Domain: Open(() => new DomainPage(this, d, study)); break;
                case EditPage.EquationGoal: Open(() => new EquationGoalPage(this, d, study, item.Key)); break;
                case EditPage.Results: pane?.ShowResults(study); break;
                case EditPage.LeaveOut: Open(() => new BodiesPage(this, d, study, BodiesPage.Kind.LeaveOut, null, null, pick)); break;
                case EditPage.Material: Open(() => new BodiesPage(this, d, study, BodiesPage.Kind.Material, bodies, item.Key, pick)); break;
                case EditPage.HeatSource: Open(() => new BodiesPage(this, d, study, BodiesPage.Kind.HeatSource, bodies, null, pick)); break;
                case EditPage.SurfaceSource: Open(() => new SourcePage(this, d, study, group ? null : item.Key, pickFaces)); break;
                case EditPage.SurfaceGoal: Open(() => new SurfaceGoalPage(this, d, study, group ? null : item.Key, pickFaces)); break;
                case EditPage.TwoResistor: Open(() => new ComponentPage(this, d, study, group ? null : item.Key, pickFaces)); break;
                case EditPage.OuterWall: Open(() => new OuterWallPage(this, d, study, group ? null : item.Key, pickFaces)); break;
                case EditPage.HeatPipe: Open(() => new HeatPipePage(this, d, study, group ? null : item.Key, pick)); break;
                case EditPage.Emissivity: Open(() => new BodiesPage(this, d, study, BodiesPage.Kind.Emissivity, bodies, null, pick, faces, pickFaces)); break;
                case EditPage.MeshLevel: Open(() => new BodiesPage(this, d, study, BodiesPage.Kind.MeshLevel, bodies, null, pick)); break;
                case EditPage.Contact: Open(() => new ContactPage(this, d, study, item.Bodies[0], item.Bodies[1])); break;
                case EditPage.NewContact: OpenContact(d, study); break;
            }
        }

        /// <summary>What a double click (or Edit) on a tree item opens.</summary>
        public enum EditPage { None, General, Domain, EquationGoal, Results, LeaveOut, Material, HeatSource, SurfaceSource, Emissivity, MeshLevel, Contact, NewContact, SurfaceGoal, TwoResistor, OuterWall, HeatPipe }

        /// <summary>The page <see cref="Edit"/> opens for an item: an equation goal its own
        /// page (to edit it), other goals the goal table, a contact pair its contact page.</summary>
        public static EditPage PageOf(Item item)
        {
            bool group = item.Children.Count > 0 || (item.Bodies.Count == 0 && item.Faces.Count == 0);
            switch (item.Kind)
            {
                case Item.What.General: return EditPage.General;
                case Item.What.Domain: return EditPage.Domain;
                case Item.What.Goals: return item.Equation ? EditPage.EquationGoal : EditPage.Results;
                case Item.What.LeaveOut: return EditPage.LeaveOut;
                case Item.What.Material: return EditPage.Material;
                case Item.What.HeatSource: return EditPage.HeatSource;
                case Item.What.SurfaceSource: return EditPage.SurfaceSource;
                case Item.What.SurfaceGoal: return EditPage.SurfaceGoal;
                case Item.What.TwoResistor: return EditPage.TwoResistor;
                case Item.What.OuterWall: return EditPage.OuterWall;
                case Item.What.HeatPipe: return EditPage.HeatPipe;
                case Item.What.Emissivity: return EditPage.Emissivity;
                case Item.What.MeshLevel: return EditPage.MeshLevel;
                case Item.What.Contact: return !group && item.Bodies.Count == 2 ? EditPage.Contact : EditPage.NewContact;
                default: return EditPage.None;
            }
        }

        /// <summary>A new goal of one kind (the tree's Goals menu), from the bodies selected.</summary>
        public void InsertGoal(object doc, Study study, GoalKind kind)
        {
            var d = doc as IModelDoc2;
            if (d == null || !ReferenceEquals(app.ActiveDoc, d))
            {
                Warn("Edit this document's study from its own window.");
                return;
            }
            var pick = Picked(d, study);
            switch (kind)
            {
                case GoalKind.Volume: Open(() => new VolumeGoalsPage(this, d, study, pick)); break;
                case GoalKind.Contact: Open(() => new ContactGoalsPage(this, d, study, pick)); break;
                case GoalKind.Surface: Open(() => new SurfaceGoalPage(this, d, study, null, PickedFaces(d))); break;
                case GoalKind.Global: Open(() => new GlobalGoalsPage(this, d, study)); break;
                case GoalKind.Equation: Open(() => new EquationGoalPage(this, d, study)); break;
            }
        }

        public void Changed(Study study, Choices choices, string what)
        {
            choices.Tidy();
            choices.Save(study.ChoicesPath);
            pane?.Append($"{what}: saved {System.IO.Path.GetFileName(study.ChoicesPath)}");
            foreach (Tab t in tabs) t.Tree.Reload(true);
            pane?.Apply(study);
        }

        public void Saved(Study study, Choices choices, string what)
        {
            choices.Tidy();
            choices.Save(study.ChoicesPath);
            pane?.Append($"{what}: saved {System.IO.Path.GetFileName(study.ChoicesPath)}");
            foreach (Tab t in tabs) t.Tree.Reload(true);
        }

        public void Warn(string text)
        {
            pane?.Append(text);
            try
            {
                app?.SendMsgToUser2(text, (int)swMessageBoxIcon_e.swMbWarning, (int)swMessageBoxBtn_e.swMbOk);
            }
            catch (Exception) { }
        }

        public void ShowPane()
        {
            try { view?.ShowView(); } catch (Exception) { }
        }

        // --- commands (named in Commands.Items) ---------------------------------------

        public int CmdEnable()
        {
            try { return app?.ActiveDoc is IModelDoc2 d && IsModel(d) ? 1 : 0; }
            catch (Exception) { return 0; }
        }

        public void CmdPane() => ShowPane();
        public void CmdGeneral() => OnActive((d, s) => Open(() => new GeneralPage(this, d, s)));
        public void CmdDomain() => OnActive((d, s) => Open(() => new DomainPage(this, d, s)));
        public void CmdLeaveOut() => OnActive((d, s) => Open(() => new BodiesPage(this, d, s, BodiesPage.Kind.LeaveOut, null, null, Picked(d, s))));
        public void CmdMaterial() => ForBodies(BodiesPage.Kind.Material);
        public void CmdHeatSource() => ForBodies(BodiesPage.Kind.HeatSource);
        public void CmdSurfaceSource() => OnActive((d, s) => Open(() => new SourcePage(this, d, s, null, PickedFaces(d))));
        public void CmdSurfaceGoal() => OnActive((d, s) => Open(() => new SurfaceGoalPage(this, d, s, null, PickedFaces(d))));
        public void CmdOuterWall() => OnActive((d, s) => Open(() => new OuterWallPage(this, d, s, null, PickedFaces(d))));
        public void CmdHeatPipe() => OnActive((d, s) => Open(() => new HeatPipePage(this, d, s, null, Picked(d, s))));
        public void CmdTwoResistor() => OnActive((d, s) => Open(() => new ComponentPage(this, d, s, null, PickedFaces(d))));
        public void CmdEmissivity() =>
            OnActive((d, s) => Open(() => new BodiesPage(this, d, s, BodiesPage.Kind.Emissivity, null, null, Picked(d, s), null, PickedFaces(d))));
        public void CmdMeshLevel() => ForBodies(BodiesPage.Kind.MeshLevel);
        public void CmdContact() => OnActive(OpenContact);

        public void CmdTree() => OnActive((d, s) =>
        {
            Tab t = TreeOf(d);
            if (t == null) { Warn("SOLIDWORKS didn't make the study tree's tab."); return; }
            t.Tree.Reload(true);
            t.View.ActivateView();
        });

        public void CmdClone() => OnActive((d, s) =>
        {
            Tab t = TreeOf(d);
            if (t == null) { Warn("SOLIDWORKS didn't make the study tree's tab."); return; }
            t.View.ActivateView();
            t.Tree.CloneStudy();
        });

        public void CmdGoals() => OnActive((d, s) => Open(() => new VolumeGoalsPage(this, d, s, Picked(d, s))));
        public void CmdEquationGoal() => OnActive((d, s) => Open(() => new EquationGoalPage(this, d, s)));
        public void CmdContactGoals() => OnActive((d, s) => InsertGoal(d, s, GoalKind.Contact));
        public void CmdGlobalGoals() => OnActive((d, s) => InsertGoal(d, s, GoalKind.Global));

        // the tab's flyouts (Commands.Flyouts, in order): each callback fills its list, its
        // enable is the command group's, its items always enabled (the help's flyout example)
        public void CmdFlyout0() => commands?.Fill(0);
        public void CmdFlyout1() => commands?.Fill(1);
        public void CmdFlyout2() => commands?.Fill(2);
        public void CmdFlyout3() => commands?.Fill(3);
        public void CmdFlyout4() => commands?.Fill(4);
        public int CmdFlyoutEnable() => commands?.FlyoutEnable() ?? 0;
        public int CmdFlyoutItemEnable() => 1;

        public void CmdRun() => OnActive((d, s) => { ShowPane(); pane?.OpenRun(); });
        public void CmdResults() => OnActive((d, s) => { ShowPane(); pane?.LoadResults(); });
        public void CmdReport() => OnActive((d, s) => { ShowPane(); pane?.MakeReport(); });
        public void CmdWatch() => OnActive((d, s) => { ShowPane(); pane?.OpenWatch(); });

        /// <summary>The active study's What If: the one there is, else a new one (more: the study tree).</summary>
        public void CmdWhatIf() => OnActive((d, s) =>
        {
            var all = WhatIf.All(s);
            pane?.OpenWhatIf(s, all.Count > 0 ? all[all.Count - 1].Slug : null);
        });

        /// <summary>The active study's Goal Optimization: the last one there is, else a new one (more: the study tree).</summary>
        public void CmdGoalOptimization() => OnActive((d, s) =>
        {
            var all = GoalOptimization.All(s);
            pane?.OpenGoalOptimization(s, all.Count > 0 ? all[all.Count - 1].Slug : null);
        });

        public void CmdCompare() => OnActive((d, s) => pane?.OpenCompare(s));

        public void OpenGoalOptimization(object doc, Study study, string slug) => pane?.OpenGoalOptimization(study, slug);

        public void OpenWhatIf(object doc, Study study, string slug) => pane?.OpenWhatIf(study, slug);

        public void Compare(object doc, Study study, string slug)
        {
            if (pane == null) return;
            WhatIf w = slug == null ? null : WhatIf.Find(study, slug);
            if (w != null) pane.CompareWhatIf(study, w);
            else pane.OpenCompare(study);
        }

        void ForBodies(BodiesPage.Kind kind) =>
            OnActive((d, s) => Open(() => new BodiesPage(this, d, s, kind, null, null, Picked(d, s))));

        /// <summary>Two bodies picked: the page opens on their contact (its resistance if set).</summary>
        void OpenContact(IModelDoc2 d, Study s)
        {
            var picked = Picked(d, s);
            if (picked.Count == 2) Open(() => new ContactPage(this, d, s, picked[0], picked[1]));
            else Open(() => new ContactPage(this, d, s));
        }

        /// <summary>The exported names of the bodies selected now.</summary>
        static List<string> Picked(IModelDoc2 d, Study s)
        {
            try { return Bodies.Selected(d, -1, s.LoadFacts(), out _); }
            catch (Exception) { return new List<string>(); }
        }

        /// <summary>The faces selected now (they go into the radiative surface page's box).</summary>
        static List<object> PickedFaces(IModelDoc2 d)
        {
            try { return Bodies.SelectedFaceObjects(d); }
            catch (Exception) { return new List<object>(); }
        }

        void OnActive(Action<IModelDoc2, Study> act)
        {
            try
            {
                var d = app.ActiveDoc as IModelDoc2;
                Study s = StudyOf(d, out string problem);
                if (s == null) { Warn("foamtools: " + problem); return; }
                act(d, s);
            }
            catch (Exception ex) { Warn($"foamtools: {ex.GetType().Name}: {ex.Message}"); }
        }

        void Open(Func<Page> make)
        {
            try
            {
                page = make();
                page.Show();
            }
            catch (Exception ex) { Warn($"foamtools: {ex.GetType().Name}: {ex.Message}"); }
        }

        // --- registration: RegAsm calls these (as administrator) ---------------------

        [ComRegisterFunction]
        public static void Register(Type t)
        {
            using (RegistryKey k = Registry.LocalMachine.CreateSubKey(AddinsKey(t)))
            {
                k.SetValue(null, 0);
                k.SetValue("Description", Description);
                k.SetValue("Title", Title);
            }
            using (RegistryKey k = Registry.CurrentUser.CreateSubKey(StartupKey(t)))
                k.SetValue(null, 1, RegistryValueKind.DWord);
        }

        [ComUnregisterFunction]
        public static void Unregister(Type t)
        {
            Registry.LocalMachine.DeleteSubKey(AddinsKey(t), false);
            Registry.CurrentUser.DeleteSubKey(StartupKey(t), false);
        }

        static string AddinsKey(Type t) => "SOFTWARE\\SOLIDWORKS\\Addins\\{" + t.GUID + "}";
        static string StartupKey(Type t) => "Software\\SOLIDWORKS\\AddInsStartup\\{" + t.GUID + "}";
    }
}
