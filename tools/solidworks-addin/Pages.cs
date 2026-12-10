using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;
using SolidWorks.Interop.swpublished;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>What a page works on and how it hands its result back (the add-in).</summary>
    public interface ISession
    {
        ISldWorks App { get; }
        /// <summary>Saves the choices and renders the config again (import --choices).</summary>
        void Changed(Study study, Choices choices, string what);
        /// <summary>Saves the choices without rendering the config (goals aren't in it).</summary>
        void Saved(Study study, Choices choices, string what);
        void Warn(string text);
    }

    /// <summary>
    /// A PropertyManager page on the study's choices. As in the help's "Create
    /// PropertyManager Page" and "Select Multiple Objects for Selection Boxes" examples:
    /// ISldWorks.CreatePropertyManagerPage(Title, Options, Handler, out Errors) with this
    /// object as the IPropertyManagerPage2Handler9; group boxes and controls by
    /// AddGroupBox / AddControl2; selection boxes filtered to solid bodies
    /// (swSelSOLIDBODIES) with a mark each, read from the selection manager by that mark
    /// when OK closes the page. Every handler is a no-op unless a page needs it: an
    /// exception thrown into SOLIDWORKS from a handler is not an option.
    /// </summary>
    [ComVisible(true)]
    public abstract class Page : IPropertyManagerPage2Handler9
    {
        protected readonly ISession Session;
        protected readonly IModelDoc2 Doc;
        protected readonly Study Study;
        protected readonly Facts Facts;
        protected readonly Choices Choices;
        protected readonly IPropertyManagerPage2 PM;
        readonly string title;
        readonly Dictionary<int, List<string>> prefill = new Dictionary<int, List<string>>();
        readonly Dictionary<int, List<object>> prefillObjects = new Dictionary<int, List<object>>();
        bool committed, closing;
        readonly List<string> pending = new List<string>();  // warnings while closing
        readonly Dictionary<int, TextField> texts = new Dictionary<int, TextField>();
        readonly Dictionary<int, NumberField> numbers = new Dictionary<int, NumberField>();
        readonly Dictionary<int, CheckField> checks = new Dictionary<int, CheckField>();
        readonly Dictionary<int, ComboField> combos = new Dictionary<int, ComboField>();

        /// <summary>The page on screen, held from Show to AfterClose so nothing of it is
        /// collected while SOLIDWORKS still calls it (the help's OnClose remark).</summary>
        internal static Page Open;

        const int Visible = (int)swAddControlOptions_e.swControlOptions_Visible
                            | (int)swAddControlOptions_e.swControlOptions_Enabled;

        protected Page(ISession session, IModelDoc2 doc, Study study, string title)
        {
            Session = session;
            Doc = doc;
            Study = study;
            this.title = title;
            Facts = study.LoadFacts();
            Choices = study.LoadChoices(Settings.Load());
            int options = (int)swPropertyManagerPageOptions_e.swPropertyManagerOptions_OkayButton
                          | (int)swPropertyManagerPageOptions_e.swPropertyManagerOptions_CancelButton;
            int errors = 0;
            PM = session.App.CreatePropertyManagerPage("foamtools: " + title, options, this, ref errors) as IPropertyManagerPage2;
            if (PM == null || errors != (int)swPropertyManagerPageStatus_e.swPropertyManagerPage_Okay)
                throw new InvalidOperationException($"SOLIDWORKS couldn't make the page (status {errors})");
        }

        public void Show()
        {
            // the objects first: selecting the page's own bodies must not drop them
            var objects = prefillObjects.ToDictionary(kv => kv.Key, kv => kv.Value.ToList());
            Open = this;
            PM.Show2(0);
            try { OnShown(); } catch (Exception ex) { Session.Warn($"{title}: {ex.Message}"); }
            if (prefill.Count == 0 && objects.Count == 0) return;
            Doc.ClearSelection2(true);
            foreach (var kv in prefill)
                Bodies.Select(Doc, Bodies.Find(Doc, Facts, kv.Value), kv.Key, append: true);
            foreach (var kv in objects)
                Bodies.SelectObjects(Doc, kv.Value, kv.Key, append: true);
        }

        /// <summary>Puts these bodies into the box with <paramref name="mark"/> once shown.</summary>
        protected void Prefill(int mark, IEnumerable<string> names) => prefill[mark] = names.ToList();

        /// <summary>Puts these SOLIDWORKS objects (faces) into the box with <paramref name="mark"/> once shown.</summary>
        protected void PrefillObjects(int mark, IEnumerable<object> objects)
        {
            var list = objects.ToList();
            if (list.Count > 0) prefillObjects[mark] = list;
        }

        /// <summary>After the page is shown (the domain page draws the box).</summary>
        protected virtual void OnShown() { }

        /// <summary>As the page closes, OK or not (the domain page takes the box away).</summary>
        protected virtual void OnClosing() { }

        /// <summary>Reads the controls into the choices; false keeps them unsaved (it said why).</summary>
        protected abstract bool Commit();

        /// <summary>Whether OK changes the config (else the choices are only saved).</summary>
        protected virtual bool RendersConfig => true;

        // --- controls ------------------------------------------------------------------

        protected IPropertyManagerPageGroup Group(int id, string caption) =>
            (IPropertyManagerPageGroup)PM.AddGroupBox(id, caption,
                (int)swAddGroupBoxOptions_e.swGroupBoxOptions_Visible | (int)swAddGroupBoxOptions_e.swGroupBoxOptions_Expanded);

        static object Add(IPropertyManagerPageGroup g, int id, swPropertyManagerPageControlType_e type, string caption, string tip) =>
            g.AddControl2(id, (short)type, caption, (short)swPropertyManagerPageControlLeftAlign_e.swControlAlign_LeftEdge, Visible, tip);

        protected IPropertyManagerPageSelectionbox BodyBox(IPropertyManagerPageGroup g, int id, string tip, int mark, bool single,
                                                           bool faces = false, bool onlyFaces = false)
        {
            var box = (IPropertyManagerPageSelectionbox)Add(g, id, swPropertyManagerPageControlType_e.swControlType_Selectionbox, "", tip);
            box.SetSelectionFilters(onlyFaces ? new[] { swSelectType_e.swSelFACES }
                                  : faces ? new[] { swSelectType_e.swSelSOLIDBODIES, swSelectType_e.swSelFACES }
                                  : new[] { swSelectType_e.swSelSOLIDBODIES });
            box.SingleEntityOnly = single;
            box.AllowMultipleSelectOfSameEntity = false;
            box.Height = (short)(single ? 20 : 90);
            box.Mark = mark;
            return box;
        }

        protected NumberField Number(IPropertyManagerPageGroup g, int id, string caption, string tip,
                                     double min, double max, double value, double step, bool integer = false)
        {
            Label(g, id + 1000, caption);
            var n = (IPropertyManagerPageNumberbox)Add(g, id, swPropertyManagerPageControlType_e.swControlType_Numberbox, "", tip);
            int units = (int)(integer ? swNumberboxUnitType_e.swNumberBox_UnitlessInteger : swNumberboxUnitType_e.swNumberBox_UnitlessDouble);
            n.SetRange2(units, min, max, true, step, step * 10, step / 10);
            var f = new NumberField(n, value);
            numbers[id] = f;
            return f;
        }

        protected ComboField Combo(IPropertyManagerPageGroup g, int id, string caption, string tip,
                                   IList<string> items, int selected)
        {
            if (caption != null) Label(g, id + 1000, caption);
            var c = (IPropertyManagerPageCombobox)Add(g, id, swPropertyManagerPageControlType_e.swControlType_Combobox, "", tip);
            c.AddItems(items.ToArray());
            c.Height = (short)Math.Min(300, 20 * items.Count + 20);
            var f = new ComboField(c, (short)Math.Max(0, selected));
            combos[id] = f;
            return f;
        }

        protected CheckField Check(IPropertyManagerPageGroup g, int id, string caption, string tip, bool on)
        {
            var c = (IPropertyManagerPageCheckbox)Add(g, id, swPropertyManagerPageControlType_e.swControlType_Checkbox, caption, tip);
            var f = new CheckField(c, on);
            checks[id] = f;
            return f;
        }

        protected TextField Text(IPropertyManagerPageGroup g, int id, string caption, string tip, string text)
        {
            if (caption != null) Label(g, id + 1000, caption);
            var t = (IPropertyManagerPageTextbox)Add(g, id, swPropertyManagerPageControlType_e.swControlType_Textbox, "", tip);
            var f = new TextField(t, text);
            texts[id] = f;
            return f;
        }

        protected IPropertyManagerPageListbox List(IPropertyManagerPageGroup g, int id, string tip, IList<string> items, int height)
        {
            var l = (IPropertyManagerPageListbox)Add(g, id, swPropertyManagerPageControlType_e.swControlType_Listbox, "", tip);
            l.Height = (short)height;
            if (items.Count > 0) l.AddItems(items.ToArray());
            return l;
        }

        protected IPropertyManagerPageButton Button(IPropertyManagerPageGroup g, int id, string caption, string tip) =>
            (IPropertyManagerPageButton)Add(g, id, swPropertyManagerPageControlType_e.swControlType_Button, caption, tip);

        protected IPropertyManagerPageLabel Label(IPropertyManagerPageGroup g, int id, string caption) =>
            (IPropertyManagerPageLabel)Add(g, id, swPropertyManagerPageControlType_e.swControlType_Label, caption, "");

        protected void Message(string text) =>
            PM.SetMessage3(text, (int)swPropertyManagerPageMessageVisibility.swMessageBoxVisible,
                           (int)swPropertyManagerPageMessageExpanded.swMessageBoxExpand, "foamtools");

        /// <summary>The exported names in the box with <paramref name="mark"/>; bodies the
        /// export doesn't hold are named in a warning.</summary>
        protected List<string> Picked(int mark)
        {
            var names = Bodies.Selected(Doc, mark, Facts, out List<string> unknown);
            if (unknown.Count > 0)
                Warn("Not in the last export (run 1 Geometry, or show the body): " + string.Join(", ", unknown));
            return names;
        }

        /// <summary>Says <paramref name="text"/> in the task pane and a message box; while
        /// the page closes, once it has closed (a message box inside OnClose runs SOLIDWORKS'
        /// message loop while the page is half gone).</summary>
        protected void Warn(string text)
        {
            if (closing) pending.Add(text);
            else Session.Warn(text);
        }

        // --- the handler ---------------------------------------------------------------

        /// <summary>
        /// OK or Cancel. Nothing here reads a control: SOLIDWORKS crashed (10 Dec 2026, its own
        /// performance log and crash dump) in IPropertyManagerPageTextbox.get_Text called from
        /// OnClose, which ran the command's close and idle notifications inside the read and
        /// freed the control under it. The controls' values are kept as they change
        /// (<see cref="TextField"/> etc.); OnClose reads only those and the selection boxes,
        /// as the help's examples do.
        /// </summary>
        /// <remarks>OK on values the page refuses (Commit false: it said why) keeps the page
        /// open with its picks, as the help's "Trap Error When Closing PropertyManager Page"
        /// example (VB.NET) does: OnClose raises a COMException with HRESULT 1 (S_FALSE),
        /// which leaves an unpinned page on screen without AfterClose (the OnClose remarks).
        /// Why it refused is shown once OnClose has returned (<see cref="Later"/>): in the
        /// page's message box and as a warning.</remarks>
        public void OnClose(int Reason)
        {
            closing = true;
            pending.Clear();
            if (Reason != (int)swPropertyManagerPageCloseReasons_e.swPropertyManagerPageClose_Okay)
            {
                try { OnClosing(); } catch (Exception) { }
                return;
            }
            bool refused = false;
            try { committed = Commit(); refused = !committed; }
            catch (Exception ex) { Warn($"{title}: {ex.GetType().Name}: {ex.Message}"); }
            if (refused)
            {
                closing = false;
                var said = pending.Count > 0 ? pending.ToList() : new List<string> { title + ": not saved." };
                pending.Clear();
                Later(() =>
                {
                    if (Open != this) return;
                    try { Message(string.Join("\n", said)); } catch (Exception) { }
                    foreach (string text in said) Session.Warn(text);
                });
                throw new COMException(title + ": kept open (" + said[0] + ")", 1);
            }
            try { OnClosing(); } catch (Exception) { }
        }

        /// <summary>Runs <paramref name="action"/> on this (SOLIDWORKS') thread once the
        /// handler running now has returned: a one-shot WinForms timer, which needs no window
        /// of ours.</summary>
        static void Later(Action action)
        {
            var timer = new System.Windows.Forms.Timer { Interval = 50 };
            timer.Tick += (o, e) =>
            {
                timer.Stop();
                timer.Dispose();
                try { action(); } catch (Exception) { }
            };
            timer.Start();
        }

        public void AfterClose()
        {
            closing = false;
            if (Open == this) Open = null;
            var said = pending.ToList();
            pending.Clear();
            foreach (string text in said) Session.Warn(text);
            if (!committed) return;
            committed = false;
            try
            {
                if (RendersConfig) Session.Changed(Study, Choices, title);
                else Session.Saved(Study, Choices, title);
            }
            catch (Exception ex) { Session.Warn($"{title}: {ex.GetType().Name}: {ex.Message}"); }
        }

        // The value handlers keep the controls' values first, then tell the page.
        public void OnCheckboxCheck(int Id, bool Checked)
        {
            if (checks.TryGetValue(Id, out CheckField f)) f.Changed(Checked);
            try { CheckChanged(Id, Checked); } catch (Exception) { }
        }

        public void OnComboboxSelectionChanged(int Id, int Item)
        {
            // the help: CurrentSelection may not hold the new item yet; Item does
            if (combos.TryGetValue(Id, out ComboField f)) f.Changed(Item);
            try { ComboChanged(Id, Item); } catch (Exception) { }
        }

        public void OnNumberboxChanged(int Id, double Value)
        {
            if (numbers.TryGetValue(Id, out NumberField f)) f.Changed(Value);
            try { NumberChanged(Id, Value); } catch (Exception) { }
        }

        public void OnNumberBoxTrackingCompleted(int Id, double Value)
        {
            if (numbers.TryGetValue(Id, out NumberField f)) f.Changed(Value);
        }

        public void OnTextboxChanged(int Id, string Text)
        {
            if (texts.TryGetValue(Id, out TextField f)) f.Changed(Text);
            try { TextChanged(Id, Text); } catch (Exception) { }
        }

        protected virtual void CheckChanged(int id, bool on) { }
        protected virtual void ComboChanged(int id, int item) { }
        protected virtual void NumberChanged(int id, double value) { }
        protected virtual void TextChanged(int id, string text) { }

        public virtual void OnSelectionboxListChanged(int Id, int Count) { }

        public void AfterActivation() { }
        public bool OnHelp() => true;
        public bool OnPreviousPage() => true;
        public bool OnNextPage() => true;
        public bool OnPreview() => true;
        public void OnWhatsNew() { }
        public void OnUndo() { }
        public void OnRedo() { }
        public bool OnTabClicked(int Id) => true;
        public void OnGroupExpand(int Id, bool Expanded) { }
        public void OnGroupCheck(int Id, bool Checked) { }
        public void OnOptionCheck(int Id) { }
        public virtual void OnButtonPress(int Id) { }
        public void OnComboboxEditChanged(int Id, string Text) { }
        public void OnListboxSelectionChanged(int Id, int Item) { }
        public void OnSelectionboxFocusChanged(int Id) { }
        public void OnSelectionboxCalloutCreated(int Id) { }
        public void OnSelectionboxCalloutDestroyed(int Id) { }
        public bool OnSubmitSelection(int Id, object Selection, int SelType, ref string ItemText) => true;
        public int OnActiveXControlCreated(int Id, bool Status) => 0;
        public void OnSliderPositionChanged(int Id, double Value) { }
        public void OnSliderTrackingCompleted(int Id, double Value) { }
        public bool OnKeystroke(int Wparam, int Message, int Lparam, int Id) => false;
        public void OnPopupMenuItem(int Id) { }
        public void OnPopupMenuItemUpdate(int Id, ref int retval) { }
        public void OnGainedFocus(int Id) { }
        public void OnLostFocus(int Id) { }
        public int OnWindowFromHandleControlCreated(int Id, bool Status) => 0;
        public void OnListboxRMBUp(int Id, int PosX, int PosY) { }

        protected static string F(double x) => x.ToString("0.###", CultureInfo.InvariantCulture);
    }

    /// <summary>Gravity, ambient, radiation, the air inside, mesh and run (the domain and its
    /// faces: <see cref="DomainPage"/>).</summary>
    [ComVisible(true)]
    public sealed class GeneralPage : Page
    {
        ComboField gravity, air;
        readonly int gravityWas;
        NumberField ambient, emissivity, cell, maxCells, iterations, processes;
        CheckField radiation;
        TextField description;

        static readonly string[] AirItems =
        {
            "a fluid: convection + radiation inside (as Flow Simulation)",
            "a solid: conduction only (no flow inside)",
            "left out: a void, adiabatic walls",
        };

        public GeneralPage(ISession s, IModelDoc2 doc, Study study) : base(s, doc, study, "General settings")
        {
            var c = Choices;
            var g = Group(1, "Gravity and surroundings");
            gravityWas = Choices.GravityIndex(c.Gravity);
            gravity = Combo(g, 10, "Gravity points along", "The way down, in the model's axes", Choices.Gravities,
                            gravityWas);
            ambient = Number(g, 11, "Ambient temperature (°C)", "Air far away and the surroundings", -60, 300, c.AmbientDegC, 1);
            g = Group(2, "Radiation");
            radiation = Check(g, 20, "Radiation between surfaces (fvDOM)", "Grey diffuse surfaces; open faces black at ambient", c.Radiation);
            emissivity = Number(g, 21, "Emissivity of bodies without their own (0: none)", "Flow Simulation's default wall surface", 0, 1, c.DefaultEmissivity ?? 0, 0.05);
            g = Group(3, "Air inside the bodies");
            air = Combo(g, 30, null, "The spaces the bodies enclose", AirItems, Array.IndexOf(Choices.Airs, c.InternalAir));
            g = Group(5, "Mesh and run");
            cell = Number(g, 50, "Background cell (mm; 0: model size / 15)", "snappyHexMesh's background mesh", 0, 1000, 1000 * (c.BackgroundCellSizeM ?? 0), 0.5);
            maxCells = Number(g, 51, "Cell limit (millions)", "snappyHexMesh stops refining here", 0.1, 100, c.MaxCells / 1e6, 0.5);
            iterations = Number(g, 52, "Iterations at most", "It stops once settled", 100, 100000, c.Iterations, 500, integer: true);
            processes = Number(g, 53, "Processes (1: serial)", "Solving in parallel on the run host", 1, 64, c.Processes ?? 1, 1, integer: true);
            g = Group(6, "Description");
            description = Text(g, 60, null, "One line: what this case is", c.Description);
        }

        protected override bool Commit()
        {
            var c = Choices;
            int gi = gravity.CurrentSelection;
            // A value the list doesn't hold is kept unless another is picked (the import
            // then says what's wrong), never replaced by the list's first item.
            if (gi >= 0 && gi < Choices.Gravities.Length && (gravityWas >= 0 || gi != 0))
                c.Gravity = Choices.Gravities[gi];
            c.AmbientDegC = ambient.Value;
            c.Radiation = radiation.Checked;
            c.DefaultEmissivity = emissivity.Value > 0 ? (double?)emissivity.Value : null;
            c.InternalAir = Choices.Airs[Math.Max(0, (int)air.CurrentSelection)];
            c.BackgroundCellSizeM = cell.Value > 0 ? (double?)(cell.Value / 1000) : null;
            c.MaxCells = (int)Math.Round(maxCells.Value * 1e6);
            c.Iterations = (int)Math.Round(iterations.Value);
            c.Processes = processes.Value >= 2 ? (int?)Math.Round(processes.Value) : null;
            string d = description.Text.Trim();
            c.Description = d.Length > 0 ? d : null;
            return true;
        }
    }

    /// <summary>One property for the picked bodies: left out, material, heat source,
    /// emissivity or mesh level. Opened on an existing item, bodies taken out of the box
    /// lose the property. A radiative surface goes on bodies (all their faces) or on
    /// single faces (as Flow Simulation's): a face's setting wins over its body's.</summary>
    [ComVisible(true)]
    public sealed class BodiesPage : Page
    {
        public enum Kind { LeaveOut, Material, HeatSource, Emissivity, MeshLevel }

        public static string TitleOf(Kind k) =>
            k == Kind.LeaveOut ? "Bodies left out" : k == Kind.Material ? "Material" :
            k == Kind.HeatSource ? "Volume source" : k == Kind.Emissivity ? "Radiative surface" : "Mesh level";

        readonly Kind kind;
        readonly List<string> original;
        readonly List<FaceChoice> originalFaces;
        NumberField value;
        CheckField clear;
        ComboField material;
        TextField newName, newK;
        NumberField newRho, newCp;
        readonly List<string> materialKeys = new List<string>();  // per combo item; null: the CAD's
        ComboField surface;
        TextField saveAs;
        CheckField goalMax, goalMean;
        SurfaceLibrary library;
        // per surface combo item: a named surface, the default (Name null, E null) or Own
        readonly List<(string Name, double? E)> surfaceItems = new List<(string, double?)>();
        const string Own = "\u0001own";

        /// <param name="bodies">The bodies the item holds (editing it), or null: what is
        /// selected now goes into the box.</param>
        /// <param name="materialKey">Material: the one to show first.</param>
        /// <param name="pick">Bodies selected when the page opened: they go into the box
        /// too, without being the item's (leaving one out of the box changes nothing).</param>
        /// <param name="faces">Radiative surface: the faces the item holds.</param>
        /// <param name="pickFaces">Radiative surface: faces selected when the page opened.</param>
        public BodiesPage(ISession s, IModelDoc2 doc, Study study, Kind kind, IEnumerable<string> bodies = null,
                          string materialKey = null, IEnumerable<string> pick = null,
                          IEnumerable<FaceChoice> faces = null, IEnumerable<object> pickFaces = null)
            : base(s, doc, study, TitleOf(kind))
        {
            this.kind = kind;
            if (kind == Kind.LeaveOut) bodies = Choices.Exclude;
            original = bodies?.ToList() ?? new List<string>();
            originalFaces = kind == Kind.Emissivity ? faces?.ToList() ?? new List<FaceChoice>() : new List<FaceChoice>();
            var shown = original.Union(pick ?? Enumerable.Empty<string>()).ToList();
            var c = Choices;
            string first = shown.FirstOrDefault();
            BodyChoice bc = first != null && c.Bodies.TryGetValue(first, out BodyChoice b) ? b : null;

            bool faceToo = kind == Kind.Emissivity;
            var g = Group(1, kind == Kind.LeaveOut ? "Bodies not to model" : faceToo ? "Bodies and faces" : "Bodies");
            BodyBox(g, 10, faceToo ? "Pick bodies (all their faces) or single faces in the graphics area"
                                   : "Pick bodies in the graphics area or the Solid Bodies folder", 1, single: false, faces: faceToo);
            if (shown.Count > 0) Prefill(1, shown);
            if (faceToo)
            {
                var objects = Bodies.FindFaces(doc, Facts, originalFaces).Cast<object>().ToList();
                if (objects.Count < originalFaces.Count)
                    s.Warn($"Radiative surface: {originalFaces.Count - objects.Count} of the item's faces aren't in the model as it is now; OK drops them.");
                objects.AddRange(pickFaces ?? Enumerable.Empty<object>());
                PrefillObjects(1, objects);
            }

            switch (kind)
            {
                case Kind.LeaveOut:
                    Label(g, 11, "Left out at the import: no region, no mesh (e.g. a wall only Flow Simulation needed).");
                    break;
                case Kind.HeatSource:
                    g = Group(2, "Heat");
                    value = Number(g, 20, "Power per body (W; 0: none)", "Generated evenly in the body's volume", 0, 10000, bc?.PowerW ?? 0, 0.1);
                    g = Group(3, "Goals");
                    bool any = shown.Count > 0;
                    goalMax = Check(g, 30, "Temperature (solid): maximum", "A goal: listed first in the results (T_max_<region>)",
                                    !any || GoalNames.All(c, shown.Select(x => GoalNames.MaxT(c, x))));
                    goalMean = Check(g, 31, "Temperature (solid): mean", "A goal (T_mean_<region>)",
                                     any && GoalNames.All(c, shown.Select(x => GoalNames.MeanT(c, x))));
                    break;
                case Kind.Emissivity:
                    g = Group(2, "Type");
                    try { library = SurfaceLibrary.Load(); }
                    catch (Exception ex)
                    {
                        library = new SurfaceLibrary();
                        s.Warn("The surface library can't be read (" + ex.Message + "): only this study's surfaces are listed.");
                    }
                    var texts = new List<string>();
                    void Surf(string name, double? e, string text) { surfaceItems.Add((name, e)); texts.Add(text); }
                    foreach (var kv in SurfaceLibrary.PreDefined) Surf(kv.Key, kv.Value, $"{kv.Key}: ε {F(kv.Value)} (pre-defined)");
                    foreach (var kv in library.All(c).Where(kv => !SurfaceLibrary.PreDefined.ContainsKey(kv.Key)))
                        Surf(kv.Key, kv.Value, $"{kv.Key}: ε {F(kv.Value)}" + (c.Surfaces.ContainsKey(kv.Key) ? "" : " (library)"));
                    Surf(null, null, c.DefaultEmissivity is double d ? $"the default: ε {F(d)} (General settings)" : "the default (none set in General settings)");
                    Surf(Own, null, "a value of my own (below)");
                    int at = bc?.Surface != null ? surfaceItems.FindIndex(x => x.Name == bc.Surface)
                           : bc?.Emissivity != null ? surfaceItems.Count - 1 : surfaceItems.Count - 2;
                    if (bc == null && originalFaces.Count > 0)
                    {
                        var f0 = originalFaces[0];
                        at = f0.Surface != null ? surfaceItems.FindIndex(x => x.Name == f0.Surface) : surfaceItems.Count - 1;
                    }
                    surface = Combo(g, 22, null, "Grey and diffuse: on the bodies' faces, or the faces picked", texts, Math.Max(0, at));
                    g = Group(3, "A value of my own");
                    value = Number(g, 20, "Emissivity", "Grey, diffuse", 0, 1,
                                   (bc == null && originalFaces.Count > 0 ? c.EmissivityOf(originalFaces[0]) : c.EmissivityOf(first ?? ""))
                                   ?? c.DefaultEmissivity ?? 0.85, 0.05);
                    saveAs = Text(g, 23, "Save it as (a name; empty: not named)", "Named surfaces go into your library (%APPDATA%\\foamtools\\surfaces.json) for other studies", "");
                    break;
                case Kind.MeshLevel:
                    g = Group(2, "Mesh");
                    int auto = Facts.Bodies.FirstOrDefault(x => x.Name == first)?.Level ?? 3;
                    value = Number(g, 20, "Surface refinement level", "Cells at the body: background / 2^level", 0, 7, bc?.Level ?? auto, 1, integer: true);
                    clear = Check(g, 21, "From the wall thickness (automatic)", "", false);
                    break;
                case Kind.Material:
                    g = Group(2, "Material");
                    var items = new List<string>();
                    void Item(string key, string text) { materialKeys.Add(key); items.Add(text); }
                    Item(null, "as in the CAD (its database's k)");
                    foreach (var m in c.Materials) Item(m.Key, $"{m.Key}: k {m.Value.KText}");
                    foreach (var m in Facts.Library) Item(m.Key, $"{m.Key}: k {F(m.Value)} (library)");
                    string current = materialKey ?? bc?.Material;
                    material = Combo(g, 20, "Use", "", items, Math.Max(0, materialKeys.IndexOf(current)));
                    g = Group(3, "Or a new material");
                    newName = Text(g, 30, "Name (letters, digits, _)", "Leave empty to use the one above", "");
                    newK = Text(g, 31, "k (W/m K): one value, or kx, ky, kz", "Three for a board: 55, 55, 2 with its thickness along z", "");
                    newRho = Number(g, 32, "Density (kg/m³)", "Unused by steady runs", 1, 30000, 1000, 100);
                    newCp = Number(g, 33, "Specific heat (J/kg K)", "Unused by steady runs", 1, 10000, 1000, 100);
                    break;
            }
        }

        protected override bool Commit()
        {
            var c = Choices;
            var picked = Picked(1);
            if (kind == Kind.LeaveOut)
            {
                c.Exclude = picked;
                return true;
            }
            var pickedFaces = new List<FaceChoice>();
            if (kind == Kind.Emissivity)
            {
                pickedFaces = Bodies.SelectedFaces(Session.App, Doc, 1, Facts, out List<string> unknown);
                if (unknown.Count > 0)
                    Warn("Faces of bodies not in the last export (run 1 Geometry, or show the body): " + string.Join(", ", unknown));
                if (picked.Count == 0 && original.Count == 0 && pickedFaces.Count == 0 && originalFaces.Count == 0)
                {
                    Warn(TitleOf(kind) + ": no bodies or faces picked; nothing changed.");
                    return false;
                }
                return CommitSurface(picked, pickedFaces);
            }
            if (picked.Count == 0 && original.Count == 0)
            {
                Warn(TitleOf(kind) + ": no bodies picked; nothing changed.");
                return false;
            }
            string mat = null;
            if (kind == Kind.Material)
            {
                string name = newName.Text.Trim();
                if (name.Length > 0)
                {
                    double[] k = MaterialChoice.ParseK(newK.Text);
                    if (!Regex.IsMatch(name, "^[A-Za-z][A-Za-z0-9_]*$") || k == null)
                    {
                        Warn("New material: a name of letters, digits and _ (a letter first), and k as one positive value or three (kx, ky, kz).");
                        return false;
                    }
                    c.Materials[name] = new MaterialChoice { K = k, Rho = newRho.Value, Cp = newCp.Value };
                    mat = name;
                }
                else mat = materialKeys[Math.Max(0, (int)material.CurrentSelection)];
            }
            foreach (string b in original.Except(picked)) Clear(c.Body(b));
            foreach (string b in picked) Apply(c.Body(b), mat);
            if (kind == Kind.HeatSource)
            {
                GoalNames.Set(c, picked.Select(b => GoalNames.MaxT(c, b)), goalMax.Checked);
                GoalNames.Set(c, picked.Select(b => GoalNames.MeanT(c, b)), goalMean.Checked);
            }
            return true;
        }

        protected override void ComboChanged(int id, int item)
        {
            // a named surface shows its emissivity below
            if (id != 22 || item < 0 || item >= surfaceItems.Count) return;
            if (surfaceItems[item].E is double e) value.Value = e;
        }

        /// <summary>A named surface, the default, or a value of one's own (named: into the
        /// library too) for the picked bodies and faces; bodies taken out of the box get the
        /// default, faces taken out their body's emissivity.</summary>
        bool CommitSurface(List<string> picked, List<FaceChoice> pickedFaces)
        {
            var c = Choices;
            var it = surfaceItems[Math.Max(0, Math.Min(surfaceItems.Count - 1, (int)surface.CurrentSelection))];
            string name = it.Name;
            double? e = it.E;
            if (name == Own)
            {
                e = value.Value;
                name = (saveAs.Text ?? "").Trim();
                if (name.Length == 0) name = null;
                else
                {
                    if (!SurfaceLibrary.Valid(name) || SurfaceLibrary.PreDefined.ContainsKey(name))
                    {
                        Warn($"Radiative surface: \"{name}\" can't be a surface's name (one line, no '#', not a pre-defined one).");
                        return false;
                    }
                    try { library.Save(name, e.Value); }
                    catch (Exception ex) when (ex is System.IO.IOException || ex is UnauthorizedAccessException || ex is ArgumentException)
                    {
                        Warn($"Radiative surface: \"{name}\" kept in this study, but not in the library: {ex.Message}");
                    }
                }
            }
            foreach (string b in original.Except(picked)) c.SetSurface(b, null, null);
            foreach (string b in picked) c.SetSurface(b, name, e);
            foreach (FaceChoice f in originalFaces.Where(o => !pickedFaces.Any(p => p.Same(o)))) c.SetFaceSurface(f, null, null);
            foreach (FaceChoice f in pickedFaces) c.SetFaceSurface(f, name, e);
            return true;
        }

        /// <summary>Sets this page's property on a body.</summary>
        void Apply(BodyChoice b, string mat)
        {
            switch (kind)
            {
                case Kind.Material: b.Material = mat; break;
                case Kind.HeatSource: b.PowerW = value.Value > 0 ? (double?)value.Value : null; break;
                case Kind.MeshLevel: b.Level = clear.Checked ? null : (int?)Math.Round(value.Value); break;
            }
        }

        /// <summary>A body taken out of the box: back to nothing.</summary>
        void Clear(BodyChoice b)
        {
            switch (kind)
            {
                case Kind.Material: b.Material = null; break;
                case Kind.HeatSource: b.PowerW = null; break;
                case Kind.MeshLevel: b.Level = null; break;
            }
        }
    }

    /// <summary>A thermal resistance between two touching bodies, in K/W across the contact
    /// (Flow Simulation's form; the config gets R times the area found) or m²K/W.</summary>
    [ComVisible(true)]
    public sealed class ContactPage : Page
    {
        NumberField r;
        ComboField unit;
        TextField note;
        IPropertyManagerPageLabel area;
        readonly ContactChoice editing;

        static readonly string[] Units = { "K/W across the contact", "m²K/W" };

        public ContactPage(ISession s, IModelDoc2 doc, Study study, string a = null, string b = null)
            : base(s, doc, study, "Contact resistance")
        {
            editing = a != null && b != null ? Choices.ContactOf(a, b) : null;
            var g = Group(1, "Bodies that touch");
            Label(g, 9, "Body A");
            BodyBox(g, 10, "One body", 1, single: true);
            Label(g, 11, "Body B");
            BodyBox(g, 12, "The body it touches", 2, single: true);
            area = Label(g, 13, "Contact area: pick both bodies");
            if (a != null && b != null) { Prefill(1, new[] { a }); Prefill(2, new[] { b }); }
            g = Group(2, "Resistance");
            r = Number(g, 20, "R (0: perfect contact)", "Rjc, a TIM, a gap pad ...", 0, 1e6,
                       editing?.RKPerW ?? editing?.RM2KPerW ?? 0, 0.01);
            unit = Combo(g, 21, null, "", Units, editing != null && editing.RKPerW == null ? 1 : 0);
            note = Text(g, 22, "Note", "What it is, e.g. Rjc + TIM1", editing?.Note ?? "");
            ShowArea(a, b);
        }

        public override void OnSelectionboxListChanged(int Id, int Count)
        {
            try
            {
                var a = Bodies.Selected(Doc, 1, Facts, out _).FirstOrDefault();
                var b = Bodies.Selected(Doc, 2, Facts, out _).FirstOrDefault();
                ShowArea(a, b);
            }
            catch (Exception) { /* a label: not worth a failure */ }
        }

        void ShowArea(string a, string b)
        {
            if (a == null || b == null) { area.Caption = "Contact area: pick both bodies"; return; }
            var hit = Facts.ContactOf(a, b);
            area.Caption = hit != null
                ? $"Contact area {F(hit.AreaM2 * 1e6)} mm² (found at the import)"
                : Facts.HasFacts ? "These don't touch (no flat contact found)" : "Contact area: after 1 Geometry";
        }

        protected override bool Commit()
        {
            var a = Picked(1).FirstOrDefault();
            var b = Picked(2).FirstOrDefault();
            if (a == null || b == null || a == b)
            {
                Warn("Contact resistance: pick two different bodies.");
                return false;
            }
            if (Facts.HasFacts && Facts.ContactOf(a, b) == null)
            {
                Warn($"Contact resistance: {a} and {b} don't touch (the import found no flat contact between them).");
                return false;
            }
            var c = Choices;
            if (editing != null) c.Contacts.Remove(editing);
            var old = c.ContactOf(a, b);
            if (old != null) c.Contacts.Remove(old);
            if (r.Value > 0)
            {
                var x = new ContactChoice { A = a, B = b, Note = note.Text.Trim() };
                if (unit.CurrentSelection == 1) x.RM2KPerW = r.Value; else x.RKPerW = r.Value;
                c.Contacts.Add(x);
            }
            return true;
        }
    }
}
