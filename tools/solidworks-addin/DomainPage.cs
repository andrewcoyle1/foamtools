using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using SolidWorks.Interop.sldworks;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// The computational domain and the condition on each of its faces (choices `domain`,
    /// `boundaries`, `mounting`), with the box drawn in the model while the page is open
    /// (<see cref="DomainView"/>) and redrawn as the values change. A face is open (still
    /// ambient air; the default), a still wall where the domain is (adiabatic or at a
    /// temperature), an outer wall with a heat transfer coefficient to an external fluid
    /// (Flow Simulation's Outer Wall, Heat Transfer Coefficient and External Fluid
    /// Temperature: installed help UG_HTML/main/t/3z.html; 0.11.0, not with radiation), or
    /// the mounting face: an adiabatic wall moved to the bodies, which stand on it, or
    /// (0.15.0) an inlet: Flow Simulation's Flow Openings, Inlet Velocity and Inlet Mass
    /// Flow (installed help UG_HTML/main/t/a7.html; open is its Environment Pressure), or
    /// (0.16.0) its External Inlet Fan with a fan curve (t/98.html, t/16.html); an open
    /// face or a fan may carry (0.17.0) a Perforated Plate with Complex holes, its loss
    /// coefficient (t/6g.html, t/2s.html). One
    /// face at least stays open; one at most is the mounting face.
    /// </summary>
    [ComVisible(true)]
    public sealed class DomainPage : Page
    {
        IPropertyManagerPageCheckbox auto;
        readonly IPropertyManagerPageNumberbox[] box = new IPropertyManagerPageNumberbox[6];
        readonly IPropertyManagerPageCombobox[] kind = new IPropertyManagerPageCombobox[6];
        readonly IPropertyManagerPageNumberbox[] temp = new IPropertyManagerPageNumberbox[6];
        readonly IPropertyManagerPageNumberbox[] eps = new IPropertyManagerPageNumberbox[6];
        readonly IPropertyManagerPageNumberbox[] htc = new IPropertyManagerPageNumberbox[6];
        readonly IPropertyManagerPageNumberbox[] flow = new IPropertyManagerPageNumberbox[6];
        readonly IPropertyManagerPageTextbox[] curve = new IPropertyManagerPageTextbox[6];
        readonly IPropertyManagerPageNumberbox[] plate = new IPropertyManagerPageNumberbox[6];
        readonly DomainView view;

        /// <summary>The conditions a face can take, in the combo's order.</summary>
        public static readonly string[] Kinds =
        {
            "Open: still ambient air",
            "Wall, adiabatic",
            "Wall at a temperature",
            "Mounting face: adiabatic wall at the bodies",
            "Outer wall: heat transfer coefficient",
            "Inlet Velocity: air blown in",
            "Inlet Mass Flow: air blown in",
            "External Inlet Fan: a fan curve",
        };

        public DomainPage(ISession s, IModelDoc2 doc, Study study)
            : base(s, doc, study, "Computational domain")
        {
            view = new DomainView(s.App, doc);
            var c = Choices;
            var g = Group(1, "Computational domain");
            auto = Check(g, 10, "Automatic: one model length around, two above",
                         "Untick to give the box the air fills (e.g. Flow Simulation's)", c.DomainMin == null);
            double[] lo = c.DomainMin ?? AutoDomain(Facts, c.Gravity, true), hi = c.DomainMax ?? AutoDomain(Facts, c.Gravity, false);
            string[] axis = { "x", "y", "z" };
            for (int i = 0; i < 3; i++)
                box[i] = Number(g, 11 + i, $"{axis[i]} min (mm)", "", -1e5, 1e5, Math.Round(lo[i] * 1000, 3), 1);
            for (int i = 0; i < 3; i++)
                box[3 + i] = Number(g, 14 + i, $"{axis[i]} max (mm)", "", -1e5, 1e5, Math.Round(hi[i] * 1000, 3), 1);
            string epsTip = c.Radiation ? "0: the default emissivity" : "Used with radiation (off: General settings)";
            for (int k = 0; k < 6; k++)
            {
                string f = Choices.Faces[k];
                string cond = c.ConditionOf(f);
                c.Boundaries.TryGetValue(f, out BoundaryChoice b);
                g = Group(100 + k, "Face " + Choices.FaceText(f) + $" ({f})");
                int sel = cond == "mounting" ? 3 : cond == "open" ? 0 : cond == "fan" ? 7 : cond == "inlet" ? (b.VelocityMPerS != null ? 5 : 6)
                    : b.HWPerM2K != null ? 4 : b.TDegC != null ? 2 : 1;
                kind[k] = Combo(g, 200 + 10 * k, null, "What this face of the domain is", Kinds, sel);
                temp[k] = Number(g, 201 + 10 * k, "Temperature (°C; a wall at one, the external fluid's, or an inlet's air)", "", -60, 1000, b?.TDegC ?? c.AmbientDegC, 1);
                flow[k] = Number(g, 204 + 10 * k, "Velocity (m/s) or mass flow (g/s; an inlet)",
                                 "Inlet Velocity: normal to the face, into the domain. Inlet Mass Flow: through the whole face", 0, 1e6,
                                 b?.VelocityMPerS ?? (b?.MassFlowKgPerS * 1000) ?? 1, 0.1);
                curve[k] = Text(g, 205 + 10 * k, "Fan curve (an external inlet fan): m³/s Pa; ...",
                                "Volume flow rate and total pressure rise over the environment, from no flow, a point per semicolon (Flow Simulation's Total pressure increase)",
                                b?.Curve != null ? FanCurve.Text(b.Curve) : "0 30; 0.01 20; 0.02 0");
                plate[k] = Number(g, 206 + 10 * k, "Perforated plate: loss coefficient (an open face or a fan; 0: none)",
                                  "Flow Simulation's Perforated Plate with Complex holes: the loss coefficient regards the plate's resistance to incoming flow, dp = K rho U²/2",
                                  0, 1e6, b?.PlateK ?? 0, 0.5);
                htc[k] = Number(g, 203 + 10 * k, "Heat transfer coefficient (W/m²/K; an outer wall)",
                                "Q = h (T_f − T_w) A to the external fluid at the temperature above", 0, 1e6, b?.HWPerM2K ?? 10, 1);
                eps[k] = Number(g, 202 + 10 * k, "Emissivity (a wall; 0: the default)", epsTip, 0, 1,
                                (cond == "mounting" ? c.MountingEmissivity : b?.Emissivity) ?? 0, 0.05);
            }
        }

        /// <summary>The automatic box as foamtools makes it, from the bodies' box in
        /// facts.json (0.1 m around before the first import).</summary>
        public static double[] AutoDomain(Facts facts, string gravity, bool min)
        {
            double[] lo = facts.Lo ?? new[] { -0.05, -0.05, -0.05 }, hi = facts.Hi ?? new[] { 0.05, 0.05, 0.05 };
            double size = Enumerable.Range(0, 3).Max(i => hi[i] - lo[i]);
            int up = "xyz".IndexOf(gravity.TrimStart('+', '-')[0]);
            bool upPlus = gravity.StartsWith("-");  // gravity -y: up is +y
            var r = new double[3];
            for (int i = 0; i < 3; i++)
            {
                double extra = i == up && upPlus == !min ? 2 * size : size;
                r[i] = min ? Math.Floor((lo[i] - extra) * 1000) / 1000 : Math.Ceiling((hi[i] + extra) * 1000) / 1000;
            }
            return r;
        }

        /// <summary>The box the air fills: the mounting face moved to the bodies (as
        /// foamtools renders it, rounded towards them to a micrometre).</summary>
        public static void Effective(Facts facts, string mounting, double[] lo, double[] hi)
        {
            if (mounting == null || facts.Lo == null || facts.Hi == null) return;
            int a = "xyz".IndexOf(mounting[0]);
            if (mounting[1] == '-') lo[a] = Math.Ceiling(facts.Lo[a] * 1e6) / 1e6;
            else hi[a] = Math.Floor(facts.Hi[a] * 1e6) / 1e6;
        }

        int KindOf(int k) => Math.Max(0, (int)kind[k].CurrentSelection);

        double? PlateOf(int k) => plate[k].Value > 0 ? (double?)plate[k].Value : null;

        void Draw()
        {
            double[] lo, hi;
            if (auto.Checked)
            {
                lo = AutoDomain(Facts, Choices.Gravity, true);
                hi = AutoDomain(Facts, Choices.Gravity, false);
            }
            else
            {
                lo = box.Take(3).Select(n => n.Value / 1000).ToArray();
                hi = box.Skip(3).Select(n => n.Value / 1000).ToArray();
            }
            int m = Enumerable.Range(0, 6).Where(k => KindOf(k) == 3).DefaultIfEmpty(-1).First();
            Effective(Facts, m < 0 ? null : Choices.Faces[m], lo, hi);
            if (Enumerable.Range(0, 3).Any(i => lo[i] >= hi[i])) { view.Hide(); return; }
            view.Show(lo, hi, f =>
            {
                int k = Array.IndexOf(Choices.Faces, f);
                switch (KindOf(k)) { case 1: return "wall"; case 2: return "temperature"; case 3: return "mounting"; case 4: return "outer"; case 5: case 6: return "inlet"; case 7: return "fan"; default: return "open"; }
            });
            if (view.Problem != null) Message("The domain can't be drawn: " + view.Problem);
        }

        protected override void OnShown() => Draw();
        protected override void OnClosing() => view.Dispose();
        public override void OnCheckboxCheck(int Id, bool Checked) => Draw();
        public override void OnNumberboxChanged(int Id, double Value) { if (Id < 100) Draw(); }
        public override void OnComboboxSelectionChanged(int Id, int Item) => Draw();

        protected override bool Commit()
        {
            var c = Choices;
            int[] kinds = Enumerable.Range(0, 6).Select(KindOf).ToArray();
            if (kinds.Count(x => x == 3) > 1)
            {
                Session.Warn("Computational domain: one face at most is the mounting face.");
                return false;
            }
            if (kinds.Contains(4) && c.Radiation)
            {
                Session.Warn("Computational domain: an outer wall with a heat transfer coefficient isn't supported with radiation yet (General settings).");
                return false;
            }
            if (Enumerable.Range(0, 6).Any(k => kinds[k] == 4 && !(htc[k].Value > 0)))
            {
                Session.Warn("Computational domain: an outer wall's heat transfer coefficient must be above 0.");
                return false;
            }
            var curves = new List<double[]>[6];
            for (int k = 0; k < 6; k++)
            {
                if (kinds[k] != 7) continue;
                curves[k] = FanCurve.Parse(curve[k].Text, out string why);
                if (curves[k] == null)
                {
                    Session.Warn($"Computational domain: the fan curve of face {Choices.FaceText(Choices.Faces[k])}: {why}.");
                    return false;
                }
            }
            if (kinds.Any(x => x >= 5) && c.Radiation)
            {
                Session.Warn("Computational domain: inlets aren't supported with radiation yet (General settings).");
                return false;
            }
            if (Enumerable.Range(0, 6).Any(k => (kinds[k] == 5 || kinds[k] == 6) && !(flow[k].Value > 0)))
            {
                Session.Warn("Computational domain: an inlet's velocity or mass flow must be above 0.");
                return false;
            }
            if (!kinds.Contains(0))
            {
                Session.Warn("Computational domain: leave one face open; the air around the bodies needs it for its pressure.");
                return false;
            }
            if (auto.Checked) c.DomainMin = c.DomainMax = null;
            else
            {
                double[] v = box.Select(n => n.Value / 1000).ToArray();
                if (Enumerable.Range(0, 3).Any(i => v[i] >= v[3 + i]))
                {
                    Session.Warn("Computational domain: each min must be below its max.");
                    return false;
                }
                c.DomainMin = v.Take(3).ToArray();
                c.DomainMax = v.Skip(3).ToArray();
            }
            var notes = c.Boundaries.ToDictionary(kv => kv.Key, kv => kv.Value.Note);
            c.Boundaries.Clear();
            c.MountingFace = null;
            c.MountingEmissivity = null;
            for (int k = 0; k < 6; k++)
            {
                string f = Choices.Faces[k];
                double? e = eps[k].Value > 0 ? (double?)eps[k].Value : null;
                if (kinds[k] == 3)
                {
                    c.MountingFace = f;
                    c.MountingEmissivity = e;
                }
                else if (kinds[k] == 7)
                    c.Boundaries[f] = new BoundaryChoice
                    {
                        Type = "fan", Curve = curves[k], PlateK = PlateOf(k), Note = notes.TryGetValue(f, out string nf) ? nf : "",
                    };
                else if (kinds[k] == 0 && PlateOf(k) != null)  // open behind a perforated plate
                    c.Boundaries[f] = new BoundaryChoice
                    {
                        Type = "open", PlateK = PlateOf(k), Note = notes.TryGetValue(f, out string no) ? no : "",
                    };
                else if (kinds[k] >= 5)
                    c.Boundaries[f] = new BoundaryChoice
                    {
                        Type = "inlet", TDegC = temp[k].Value,
                        VelocityMPerS = kinds[k] == 5 ? (double?)flow[k].Value : null,
                        MassFlowKgPerS = kinds[k] == 6 ? (double?)(flow[k].Value / 1000) : null,
                        Note = notes.TryGetValue(f, out string ni) ? ni : "",
                    };
                else if (kinds[k] != 0)
                    c.Boundaries[f] = new BoundaryChoice
                    {
                        Type = "wall", TDegC = kinds[k] == 2 || kinds[k] == 4 ? (double?)temp[k].Value : null, Emissivity = e,
                        HWPerM2K = kinds[k] == 4 ? (double?)htc[k].Value : null,
                        Note = notes.TryGetValue(f, out string n) ? n : "",
                    };
            }
            return true;
        }
    }
}
