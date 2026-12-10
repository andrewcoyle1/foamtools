using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using SolidWorks.Interop.sldworks;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// A heat pipe (Flow Simulation's Heat Pipe: its help "Heat Pipes", installed
    /// UG_HTML/main/t/5x.html, and "Create a Heat Pipe", t/9c.html): the Component to Apply
    /// Heat Pipe (one body), the Effective Thermal Resistance "applied to the Heat in Faces
    /// only", and a name. Flow Simulation picks the heat-in faces; here the bodies touching the
    /// pipe at its heat-in faces are picked, since the resistance goes on those contacts (R'' =
    /// R x their contact area in all, found at the import). Its heat-out faces are its other
    /// contacts (no resistance, as in Flow Simulation). The body becomes a solid of k 50000
    /// W/(m K), Flow Simulation's (choices `heat_pipes`).
    /// </summary>
    [ComVisible(true)]
    public sealed class HeatPipePage : Page
    {
        readonly HeatPipeChoice original;  // null: a new heat pipe
        readonly IPropertyManagerPageTextbox name;
        readonly IPropertyManagerPageNumberbox r, k;
        readonly IPropertyManagerPageLabel area;

        /// <param name="key">The heat pipe edited, or null: a new one.</param>
        /// <param name="pick">Bodies selected when the page opened: the first is the heat pipe.</param>
        public HeatPipePage(ISession s, IModelDoc2 doc, Study study, string key = null, IEnumerable<string> pick = null)
            : base(s, doc, study, "Heat pipe")
        {
            var c = Choices;
            original = key == null ? null : c.HeatPipes.FirstOrDefault(x => x.Name == key);
            var g = Group(1, "Component to Apply Heat Pipe");
            BodyBox(g, 10, "The heat pipe: one body (it becomes a solid of high conductivity)", 1, single: true);
            var first = original != null ? new[] { original.Body } : (pick ?? Enumerable.Empty<string>()).Take(1).ToArray();
            Prefill(1, first);

            g = Group(2, "Heat in");
            Label(g, 11, "The bodies at its heat-in faces");
            BodyBox(g, 12, "The bodies the pipe takes heat from (they touch it at its heat-in faces): the Effective Thermal Resistance goes on these contacts", 2, single: false);
            if (original != null) Prefill(2, original.HeatIn);
            area = Label(g, 13, "Heat-in contact area: pick the pipe and the bodies");

            g = Group(3, "Effective Thermal Resistance");
            r = Number(g, 20, "Effective Thermal Resistance (K/W)", "Applied to the heat-in faces only (Flow Simulation's); 0: none",
                       0, 1e6, original?.RKPerW ?? 0, 0.01);
            k = Number(g, 21, "Thermal conductivity (W/m/K)", "Flow Simulation's heat pipe: 50000 W/(m K)",
                       1, 1e7, original?.KWPerMK ?? HeatPipeChoice.DefaultK, 1000);
            name = Text(g, 22, "Name (letters, digits, _)", "The heat pipe's name in the study tree and the config's comments",
                        original?.Name ?? NewName(c));
            ShowArea(first.FirstOrDefault(), original?.HeatIn);
        }

        static string NewName(Choices c)
        {
            int n = 1;
            while (c.HeatPipes.Any(x => x.Name == $"heat_pipe{n}")) n++;
            return $"heat_pipe{n}";
        }

        public override void OnSelectionboxListChanged(int Id, int Count)
        {
            try { ShowArea(Bodies.Selected(Doc, 1, Facts, out _).FirstOrDefault(), Bodies.Selected(Doc, 2, Facts, out _)); }
            catch (System.Exception) { /* a label: not worth a failure */ }
        }

        void ShowArea(string pipe, IList<string> heatIn)
        {
            if (pipe == null || heatIn == null || heatIn.Count == 0) { area.Caption = "Heat-in contact area: pick the pipe and the bodies"; return; }
            if (!Facts.HasFacts) { area.Caption = "Heat-in contact area: after 1 Geometry"; return; }
            var missing = heatIn.Where(b => Facts.ContactOf(pipe, b) == null).ToList();
            if (missing.Count > 0) { area.Caption = $"Not touching the pipe: {string.Join(", ", missing)}"; return; }
            area.Caption = $"Heat-in contact area {F(heatIn.Sum(b => Facts.ContactOf(pipe, b).AreaM2) * 1e6)} mm² (found at the import)";
        }

        protected override bool Commit()
        {
            var c = Choices;
            string key = (name.Text ?? "").Trim();
            if (!SourceChoice.ValidName(key))
            {
                Session.Warn("Heat pipe: a name of letters, digits and _ (a letter first).");
                return false;
            }
            if (c.HeatPipes.Any(x => x.Key == key.ToLowerInvariant() && x != original))
            {
                Session.Warn($"Heat pipe: there is already one named {key}.");
                return false;
            }
            string pipe = Picked(1).FirstOrDefault();
            var heatIn = Picked(2).Where(b => b != pipe).Distinct().ToList();
            if (pipe == null || heatIn.Count == 0)
            {
                Session.Warn("Heat pipe: pick its body and the bodies at its heat-in faces; nothing changed.");
                return false;
            }
            if (Facts.HasFacts)
            {
                var apart = heatIn.Where(b => Facts.ContactOf(pipe, b) == null).ToList();
                if (apart.Count > 0)
                {
                    Session.Warn($"Heat pipe: {string.Join(", ", apart)} don't touch {pipe} (the import found no flat contact).");
                    return false;
                }
            }
            if (c.HeatPipes.Any(x => x.Body == pipe && x != original))
            {
                Session.Warn($"Heat pipe: {pipe} is already one.");
                return false;
            }
            if (c.Components.Any(x => x.Body == pipe))
            {
                Session.Warn($"Heat pipe: {pipe} is a two-resistor component.");
                return false;
            }
            var clash = c.Contacts.Where(x => (x.A == pipe && heatIn.Contains(x.B)) || (x.B == pipe && heatIn.Contains(x.A))).ToList();
            if (clash.Count > 0)
            {
                Session.Warn($"Heat pipe: {pipe} has a contact resistance with {string.Join(", ", clash.Select(x => x.A == pipe ? x.B : x.A))}; "
                             + "the Effective Thermal Resistance takes its place. Delete it first (Contact resistances in the study tree).");
                return false;
            }
            if (c.Bodies.TryGetValue(pipe, out BodyChoice bc) && bc.Material != null)
            {
                Session.Warn($"Heat pipe: {pipe} has a material chosen ({bc.Material}); a heat pipe's is its own. Delete it first (Solid materials).");
                return false;
            }
            var hp = new HeatPipeChoice
            {
                Name = key, Body = pipe, HeatIn = heatIn, RKPerW = r.Value, KWPerMK = k.Value, Note = original?.Note ?? "",
            };
            int at = original == null ? -1 : c.HeatPipes.IndexOf(original);
            if (at >= 0) c.HeatPipes[at] = hp;
            else c.HeatPipes.Add(hp);
            return true;
        }
    }
}
