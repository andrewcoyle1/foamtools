using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using SolidWorks.Interop.sldworks;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// A surface heat source (Flow Simulation's Surface Source; choices `sources`): a name,
    /// the faces picked and the power in all, shared among them by area at the import. The
    /// case generates it in the solid's cells beside the faces (cht-steady 0.17.0).
    /// </summary>
    [ComVisible(true)]
    public sealed class SourcePage : Page
    {
        readonly SourceChoice original;  // null: a new source
        readonly IPropertyManagerPageTextbox name;
        readonly IPropertyManagerPageNumberbox power;

        /// <param name="key">The source edited, or null: a new one.</param>
        /// <param name="pickFaces">Faces selected when the page opened: they go into the box.</param>
        public SourcePage(ISession s, IModelDoc2 doc, Study study, string key = null, IEnumerable<object> pickFaces = null)
            : base(s, doc, study, "Surface source")
        {
            var c = Choices;
            original = key == null ? null : c.Sources.FirstOrDefault(x => x.Name == key);
            var g = Group(1, "Faces");
            BodyBox(g, 10, "Pick faces in the graphics area: the power is shared among them by area", 1, single: false, onlyFaces: true);
            var objects = new List<object>();
            if (original != null)
            {
                objects.AddRange(Bodies.FindFaces(doc, Facts, original.Faces));
                if (objects.Count < original.Faces.Count)
                    s.Warn($"Surface source {original.Name}: {original.Faces.Count - objects.Count} of its faces aren't in the model as it is now; OK drops them.");
            }
            objects.AddRange(pickFaces ?? Enumerable.Empty<object>());
            PrefillObjects(1, objects);

            g = Group(2, "Heat");
            power = Number(g, 20, "Power in all (W)", "Generated on the faces, as much per mm² on each; put into the solid beside them",
                           0, 10000, original?.PowerW ?? 1, 0.1);
            name = Text(g, 21, "Name (letters, digits, _)", "The source's name in the study tree and the config's comments",
                        original?.Name ?? NewName(c));
        }

        static string NewName(Choices c)
        {
            int n = 1;
            while (c.Sources.Any(x => x.Name == $"heater{n}")) n++;
            return $"heater{n}";
        }

        protected override bool Commit()
        {
            var c = Choices;
            string key = (name.Text ?? "").Trim();
            if (!SourceChoice.ValidName(key))
            {
                Session.Warn("Surface source: a name of letters, digits and _ (a letter first).");
                return false;
            }
            if (c.Sources.Any(x => x.Name == key && x != original))
            {
                Session.Warn($"Surface source: there is already one named {key}.");
                return false;
            }
            var faces = Bodies.SelectedFaces(Session.App, Doc, 1, Facts, out List<string> unknown);
            if (unknown.Count > 0)
                Session.Warn("Faces of bodies not in the last export (run 1 Geometry, or show the body): " + string.Join(", ", unknown));
            if (faces.Count == 0)
            {
                Session.Warn("Surface source: no faces picked; nothing changed.");
                return false;
            }
            if (!(power.Value > 0))
            {
                Session.Warn("Surface source: the power must be above 0 W (to take a source out, delete it in the study tree).");
                return false;
            }
            var source = new SourceChoice
            {
                Name = key, PowerW = power.Value, Note = original?.Note ?? "",
                Faces = faces.Select(f => { var r = f.Copy(); r.Emissivity = null; r.Surface = null; r.Note = ""; return r; }).ToList(),
            };
            int at = original == null ? -1 : c.Sources.IndexOf(original);
            if (at >= 0) c.Sources[at] = source;
            else c.Sources.Add(source);
            return true;
        }
    }
}
