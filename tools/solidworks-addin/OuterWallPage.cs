using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using SolidWorks.Interop.sldworks;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// Flow Simulation's Outer Wall boundary condition with a Heat Transfer Coefficient and
    /// the External Fluid Temperature (installed help UG_HTML/main/t/3z.html, "Specify Wall
    /// Parameters"; a3.html, "Create a Wall Condition"), on picked faces (choices
    /// `outer_walls`): they lose Q = h (T_f − T_w) A (ct.html) to the external fluid and touch
    /// nothing in the model; what they touch sees an adiabatic face (cht-steady 0.22.0).
    /// </summary>
    [ComVisible(true)]
    public sealed class OuterWallPage : Page
    {
        readonly OuterWallChoice original;  // null: a new one
        readonly IPropertyManagerPageTextbox name;
        readonly IPropertyManagerPageNumberbox htc, fluid;

        /// <param name="key">The wall edited, or null: a new one.</param>
        /// <param name="pickFaces">Faces selected when the page opened: they go into the box.</param>
        public OuterWallPage(ISession s, IModelDoc2 doc, Study study, string key = null, IEnumerable<object> pickFaces = null)
            : base(s, doc, study, "Outer wall")
        {
            var c = Choices;
            original = key == null ? null : c.OuterWalls.FirstOrDefault(x => x.Name == key);
            var g = Group(1, "Faces to apply the boundary condition");
            BodyBox(g, 10, "Pick faces in the graphics area: they lose heat to the external fluid and to nothing else", 1, single: false, onlyFaces: true);
            var objects = new List<object>();
            if (original != null)
            {
                objects.AddRange(Bodies.FindFaces(doc, Facts, original.Faces));
                if (objects.Count < original.Faces.Count)
                    s.Warn($"Outer wall {original.Name}: {original.Faces.Count - objects.Count} of its faces aren't in the model as it is now; OK drops them.");
            }
            objects.AddRange(pickFaces ?? Enumerable.Empty<object>());
            PrefillObjects(1, objects);

            g = Group(2, "Wall parameters");
            htc = Number(g, 20, "Heat transfer coefficient (W/m²/K)", "Q = h (T_f − T_w) A, from the faces to the external fluid",
                         0, 1e6, original?.HWPerM2K ?? 500, 10);
            fluid = Number(g, 21, "External fluid temperature (°C)", "The fluid outside the model the faces lose heat to",
                           -60, 1000, original?.TDegC ?? c.AmbientDegC, 1);
            name = Text(g, 22, "Name (letters, digits, _)", "The wall's name in the study tree; its heat is the output Q_<region>_<name>",
                        original?.Name ?? NewName(c));
        }

        static string NewName(Choices c)
        {
            int n = 1;
            while (c.OuterWalls.Any(x => x.Name == $"outer{n}")) n++;
            return $"outer{n}";
        }

        protected override bool Commit()
        {
            var c = Choices;
            string key = (name.Text ?? "").Trim();
            if (!SourceChoice.ValidName(key))
            {
                Session.Warn("Outer wall: a name of letters, digits and _ (a letter first).");
                return false;
            }
            if (c.OuterWalls.Any(x => x.Name.ToLowerInvariant() == key.ToLowerInvariant() && x != original))
            {
                Session.Warn($"Outer wall: there is already one named {key}.");
                return false;
            }
            var faces = Bodies.SelectedFaces(Session.App, Doc, 1, Facts, out List<string> unknown);
            if (unknown.Count > 0)
                Session.Warn("Faces of bodies not in the last export (run 1 Geometry, or show the body): " + string.Join(", ", unknown));
            if (faces.Count == 0)
            {
                Session.Warn("Outer wall: no faces picked; nothing changed.");
                return false;
            }
            if (!(htc.Value > 0))
            {
                Session.Warn("Outer wall: the heat transfer coefficient must be above 0 (to take a wall out, delete it in the study tree).");
                return false;
            }
            var wall = new OuterWallChoice
            {
                Name = key, HWPerM2K = htc.Value, TDegC = fluid.Value, Note = original?.Note ?? "",
                Faces = faces.Select(f => { var r = f.Copy(); r.Emissivity = null; r.Surface = null; r.Note = ""; return r; }).ToList(),
            };
            int at = original == null ? -1 : c.OuterWalls.IndexOf(original);
            if (at >= 0) c.OuterWalls[at] = wall;
            else c.OuterWalls.Add(wall);
            return true;
        }
    }
}
