using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using SolidWorks.Interop.sldworks;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// A two-resistor component (Flow Simulation's Two-Resistor Component, Tutorial
    /// "Specifying Two-Resistor Components", installed help T_HTML/main/t/7o.html; Technical
    /// Reference "Two-resistor Components", TR_HTML/main/t/1x.html): the package's top face(s)
    /// (θJC, junction to case) and bottom face(s) (θJB, junction to board), its power and a
    /// name. Flow Simulation asks only for the top face and takes the opposite one; here both
    /// are picked. The body becomes the junction, its other faces adiabatic (choices
    /// `components`; cht-steady 0.21.0).
    /// </summary>
    [ComVisible(true)]
    public sealed class ComponentPage : Page
    {
        readonly ComponentChoice original;  // null: a new component
        readonly TextField name;
        readonly NumberField power, thetaJc, thetaJb;
        bool powerTyped, filling;  // the power changed by hand; being set from the body

        /// <param name="key">The component edited, or null: a new one.</param>
        /// <param name="pickFaces">Faces selected when the page opened: they go into the top box.</param>
        public ComponentPage(ISession s, IModelDoc2 doc, Study study, string key = null, IEnumerable<object> pickFaces = null)
            : base(s, doc, study, "Two-resistor component")
        {
            var c = Choices;
            original = key == null ? null : c.Components.FirstOrDefault(x => x.Name == key);
            var g = Group(1, "Top face (case)");
            BodyBox(g, 10, "The package's top face(s): θJC, junction to case", 1, single: false, onlyFaces: true);
            var top = new List<object>();
            var bottom = new List<object>();
            if (original != null)
            {
                top.AddRange(Bodies.FindFaces(doc, Facts, original.Top));
                bottom.AddRange(Bodies.FindFaces(doc, Facts, original.Bottom));
                int lost = original.Top.Count + original.Bottom.Count - top.Count - bottom.Count;
                if (lost > 0)
                    s.Warn($"Two-resistor component {original.Name}: {lost} of its faces aren't in the model as it is now; pick them again.");
            }
            top.AddRange(pickFaces ?? Enumerable.Empty<object>());
            PrefillObjects(1, top);

            g = Group(2, "Bottom face (board)");
            BodyBox(g, 11, "The package's bottom face(s), on the board: θJB, junction to board", 2, single: false, onlyFaces: true);
            PrefillObjects(2, bottom);

            g = Group(3, "Component");
            thetaJc = Number(g, 20, "θJC, junction to case (K/W)", "From the package's data sheet (Flow Simulation's two-resistor items)",
                             1e-6, 1e6, original?.ThetaJc ?? 1, 0.1);
            thetaJb = Number(g, 21, "θJB, junction to board (K/W)", "From the package's data sheet",
                             1e-6, 1e6, original?.ThetaJb ?? 10, 0.1);
            power = Number(g, 22, "Heat generation rate (W)", "Generated at the junction (the whole body)",
                           0, 10000, original?.PowerW ?? 1, 0.1);
            name = Text(g, 23, "Name (letters, digits, _)", "The component's name in the study tree and the config's comments",
                        original?.Name ?? NewName(c));
        }

        /// <summary>A new component takes its body's heat source as its power, until the
        /// power is typed: Flow Simulation's component power replaces the body's.</summary>
        public override void OnSelectionboxListChanged(int Id, int Count)
        {
            if (original != null || powerTyped) return;
            try
            {
                string body = Bodies.SelectedFaces(Session.App, Doc, Id == 10 ? 1 : 2, Facts, out _).Select(f => f.Body).FirstOrDefault();
                if (body != null && Choices.Bodies.TryGetValue(body, out BodyChoice b) && b.PowerW is double p)
                {
                    filling = true;
                    try { power.Value = p; } finally { filling = false; }
                }
            }
            catch (Exception) { /* a convenience: no failure into SOLIDWORKS */ }
        }

        protected override void NumberChanged(int id, double value)
        {
            if (id == 22 && !filling) powerTyped = true;
        }

        static string NewName(Choices c)
        {
            int n = 1;
            while (c.Components.Any(x => x.Name == $"chip{n}")) n++;
            return $"chip{n}";
        }

        protected override bool Commit()
        {
            var c = Choices;
            string key = (name.Text ?? "").Trim();
            if (!SourceChoice.ValidName(key))
            {
                Warn("Two-resistor component: a name of letters, digits and _ (a letter first).");
                return false;
            }
            if (c.Components.Any(x => x.Key == key.ToLowerInvariant() && x != original))
            {
                Warn($"Two-resistor component: there is already one named {key}.");
                return false;
            }
            var top = Bodies.SelectedFaces(Session.App, Doc, 1, Facts, out List<string> unknown);
            var bottom = Bodies.SelectedFaces(Session.App, Doc, 2, Facts, out List<string> unknown2);
            unknown.AddRange(unknown2);
            if (unknown.Count > 0)
                Warn("Faces of bodies not in the last export (run 1 Geometry, or show the body): " + string.Join(", ", unknown.Distinct()));
            if (top.Count == 0 || bottom.Count == 0)
            {
                Warn("Two-resistor component: pick its top face and its bottom face; nothing changed.");
                return false;
            }
            var bodies = top.Concat(bottom).Select(f => f.Body).Distinct().ToList();
            if (bodies.Count > 1)
            {
                Warn("Two-resistor component: its top and bottom faces are on one body (the package), not "
                             + string.Join(", ", bodies) + ".");
                return false;
            }
            string body = bodies[0];
            if (c.Components.Any(x => x.Body == body && x != original))
            {
                Warn($"Two-resistor component: {body} is already one.");
                return false;
            }
            if (c.Contacts.Any(x => x.A == body || x.B == body))
            {
                Warn($"Two-resistor component: {body} has a contact resistance; θJC and θJB take its place. Delete it first (Contact resistances in the study tree).");
                return false;
            }
            if (!(thetaJc.Value > 0) || !(thetaJb.Value > 0))
            {
                Warn("Two-resistor component: θJC and θJB must be above 0 K/W.");
                return false;
            }
            // the body's own heat source: the component's power takes its place (the render
            // counts only that), so it moves into the component or the page says so
            c.Bodies.TryGetValue(body, out BodyChoice bc);
            if (bc?.PowerW is double p && Math.Abs(p - power.Value) > 1e-9 * Math.Max(1, p))
            {
                Warn($"Two-resistor component: {body} has a volume source of {F(p)} W (Heat sources, Volume sources); the component's power takes its place. "
                     + $"Set the heat generation rate here to {F(p)} W to move it into the component, or delete that heat source first.");
                return false;
            }
            if (bc != null) bc.PowerW = null;
            FaceChoice Plain(FaceChoice f) { var r = f.Copy(); r.Emissivity = null; r.Surface = null; r.Note = ""; return r; }
            var comp = new ComponentChoice
            {
                Name = key, Body = body, ThetaJc = thetaJc.Value, ThetaJb = thetaJb.Value, PowerW = power.Value,
                Note = original?.Note ?? "", Top = top.Select(Plain).ToList(), Bottom = bottom.Select(Plain).ToList(),
            };
            int at = original == null ? -1 : c.Components.IndexOf(original);
            if (at >= 0) c.Components[at] = comp;
            else c.Components.Add(comp);
            return true;
        }
    }
}
