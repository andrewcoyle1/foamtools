using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using SolidWorks.Interop.sldworks;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// A goal on faces (Flow Simulation's Surface Goal; choices `surface_goals`): a name and
    /// faces of one body. The case reports the faces' mean and maximum temperature and the
    /// heat through them into the body, T_mean_/T_max_/Q_&lt;name in lower case&gt;
    /// (cht-steady 0.18.0); they show in the Goals group and the goal table.
    /// </summary>
    [ComVisible(true)]
    public sealed class SurfaceGoalPage : Page
    {
        readonly SurfaceGoalChoice original;  // null: a new goal
        readonly IPropertyManagerPageTextbox name;

        /// <param name="key">The goal edited, or null: a new one.</param>
        /// <param name="pickFaces">Faces selected when the page opened: they go into the box.</param>
        public SurfaceGoalPage(ISession s, IModelDoc2 doc, Study study, string key = null, IEnumerable<object> pickFaces = null)
            : base(s, doc, study, "Surface goal")
        {
            var c = Choices;
            original = key == null ? null : c.SurfaceGoals.FirstOrDefault(x => x.Name == key);
            var g = Group(1, "Faces");
            BodyBox(g, 10, "Pick faces of one body in the graphics area", 1, single: false, onlyFaces: true);
            var objects = new List<object>();
            if (original != null)
            {
                objects.AddRange(Bodies.FindFaces(doc, Facts, original.Faces));
                if (objects.Count < original.Faces.Count)
                    s.Warn($"Surface goal {original.Name}: {original.Faces.Count - objects.Count} of its faces aren't in the model as it is now; OK drops them.");
            }
            objects.AddRange(pickFaces ?? Enumerable.Empty<object>());
            PrefillObjects(1, objects);

            g = Group(2, "Goal");
            name = Text(g, 20, "Name (letters, digits, _)", "Its outputs: T_mean_, T_max_ and Q_<name in lower case> (Q: into the body)",
                        original?.Name ?? NewName(c));
        }

        static string NewName(Choices c)
        {
            int n = 1;
            while (c.SurfaceGoals.Any(x => x.Key == $"surface_goal{n}")) n++;
            return $"surface_goal{n}";
        }

        protected override bool Commit()
        {
            var c = Choices;
            string key = (name.Text ?? "").Trim();
            if (!SourceChoice.ValidName(key))
            {
                Session.Warn("Surface goal: a name of letters, digits and _ (a letter first).");
                return false;
            }
            if (c.SurfaceGoals.Any(x => x.Key == key.ToLowerInvariant() && x != original))
            {
                Session.Warn($"Surface goal: there is already one named {key} (names are compared in lower case: the outputs are).");
                return false;
            }
            var faces = Bodies.SelectedFaces(Session.App, Doc, 1, Facts, out List<string> unknown);
            if (unknown.Count > 0)
                Session.Warn("Faces of bodies not in the last export (run 1 Geometry, or show the body): " + string.Join(", ", unknown));
            if (faces.Count == 0)
            {
                Session.Warn("Surface goal: no faces picked; nothing changed.");
                return false;
            }
            var bodies = faces.Select(f => f.Body).Distinct().ToList();
            if (bodies.Count > 1)
            {
                Session.Warn($"Surface goal: the faces are on {string.Join(", ", bodies)}; a goal's faces are on one body (make one goal per body).");
                return false;
            }
            var goal = new SurfaceGoalChoice
            {
                Name = key, Note = original?.Note ?? "",
                Faces = faces.Select(f => { var r = f.Copy(); r.Emissivity = null; r.Surface = null; r.Note = ""; return r; }).ToList(),
            };
            int at = original == null ? -1 : c.SurfaceGoals.IndexOf(original);
            if (at >= 0) c.SurfaceGoals[at] = goal;
            else c.SurfaceGoals.Add(goal);
            return true;
        }
    }
}
