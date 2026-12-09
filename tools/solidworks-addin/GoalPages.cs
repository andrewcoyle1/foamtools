using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using SolidWorks.Interop.sldworks;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// Flow Simulation's goals as PropertyManager pages: volume goals (temperatures of the
    /// picked bodies), contact goals (heat across a contact, the contact's temperature),
    /// global goals and equation goals. Goals aren't in the config: OK saves the choices
    /// without rendering it again. What each goal is: <see cref="GoalNames"/>.
    /// </summary>
    [ComVisible(true)]
    public sealed class VolumeGoalsPage : Page
    {
        readonly IPropertyManagerPageCheckbox max, mean;

        public VolumeGoalsPage(ISession s, IModelDoc2 doc, Study study, IEnumerable<string> pick = null)
            : base(s, doc, study, "Volume goals")
        {
            var shown = (pick ?? Enumerable.Empty<string>()).ToList();
            var g = Group(1, "Bodies");
            BodyBox(g, 10, "The bodies whose temperatures are goals", 1, single: false);
            if (shown.Count > 0) Prefill(1, shown);
            g = Group(2, "Parameters");
            bool any = shown.Count > 0;
            max = Check(g, 20, "Temperature (solid): maximum", "T_max_<region>",
                        !any || GoalNames.All(Choices, shown.Select(b => GoalNames.MaxT(Choices, b))));
            mean = Check(g, 21, "Temperature (solid): mean", "T_mean_<region>",
                         any && GoalNames.All(Choices, shown.Select(b => GoalNames.MeanT(Choices, b))));
            Label(g, 22, "Unticked: no longer a goal for these bodies.");
        }

        protected override bool RendersConfig => false;

        protected override bool Commit()
        {
            var picked = Picked(1);
            if (picked.Count == 0)
            {
                Session.Warn("Volume goals: no bodies picked; nothing changed.");
                return false;
            }
            GoalNames.Set(Choices, picked.Select(b => GoalNames.MaxT(Choices, b)), max.Checked);
            GoalNames.Set(Choices, picked.Select(b => GoalNames.MeanT(Choices, b)), mean.Checked);
            return true;
        }
    }

    /// <summary>A contact's heat flow and temperature: two touching bodies, or a body and
    /// the air (outside, or inside the bodies).</summary>
    [ComVisible(true)]
    public sealed class ContactGoalsPage : Page
    {
        readonly IPropertyManagerPageCombobox other;
        readonly IPropertyManagerPageCheckbox heat, temperature;
        readonly IPropertyManagerPageLabel area;
        readonly List<string> others = new List<string>();  // per item: null (body B) or an air region

        public ContactGoalsPage(ISession s, IModelDoc2 doc, Study study, IList<string> pick = null)
            : base(s, doc, study, "Contact goals")
        {
            var g = Group(1, "The contact");
            Label(g, 9, "Body A");
            BodyBox(g, 10, "The body whose face it is", 1, single: true);
            Label(g, 11, "Body B (touching A)");
            BodyBox(g, 12, "The body on the other side", 2, single: true);
            var items = new List<string>();
            others.Add(null); items.Add("B: the body picked above");
            others.Add(GoalNames.OutsideAir); items.Add("B: the outside air (A's faces in it)");
            if (Choices.InternalAir != "void" && (!Facts.HasFacts || Facts.Spaces.Count > 0))
            {
                others.Add(GoalNames.InsideAir); items.Add("B: the air inside the bodies");
            }
            other = Combo(g, 13, null, "What A's face meets", items, 0);
            area = Label(g, 14, "Contact area: pick both bodies");
            if (pick != null && pick.Count >= 1) Prefill(1, new[] { pick[0] });
            if (pick != null && pick.Count >= 2) Prefill(2, new[] { pick[1] });
            g = Group(2, "Parameters");
            heat = Check(g, 20, "Heat flow into A from B (W)", "Q_<A>_to_<B>: positive into A", true);
            temperature = Check(g, 21, "Temperature of A's face there (mean)", "T_<A>_to_<B>", false);
        }

        protected override bool RendersConfig => false;

        public override void OnSelectionboxListChanged(int Id, int Count)
        {
            try
            {
                var a = Bodies.Selected(Doc, 1, Facts, out _).FirstOrDefault();
                var b = Bodies.Selected(Doc, 2, Facts, out _).FirstOrDefault();
                if (a == null || b == null) { area.Caption = "Contact area: pick both bodies"; return; }
                var hit = Facts.ContactOf(a, b);
                area.Caption = hit != null ? $"Contact area {F(hit.AreaM2 * 1e6)} mm² (found at the import)"
                    : Facts.HasFacts ? "These don't touch (no flat contact found)" : "Contact area: after 1 Geometry";
            }
            catch (Exception) { /* a label: not worth a failure */ }
        }

        protected override bool Commit()
        {
            string a = Picked(1).FirstOrDefault();
            if (a == null)
            {
                Session.Warn("Contact goals: pick body A.");
                return false;
            }
            string air = others[Math.Max(0, (int)other.CurrentSelection)];
            string rb;
            if (air != null) rb = air;
            else
            {
                string b = Picked(2).FirstOrDefault();
                if (b == null || b == a)
                {
                    Session.Warn("Contact goals: pick body B (or choose the air).");
                    return false;
                }
                if (Facts.HasFacts && Facts.ContactOf(a, b) == null)
                {
                    Session.Warn($"Contact goals: {a} and {b} don't touch (the import found no flat contact between them).");
                    return false;
                }
                rb = GoalNames.Region(Choices, b);
            }
            string ra = GoalNames.Region(Choices, a);
            GoalNames.Set(Choices, new[] { GoalNames.HeatInto(ra, rb) }, heat.Checked);
            GoalNames.Set(Choices, new[] { GoalNames.ContactT(ra, rb) }, temperature.Checked);
            return true;
        }
    }

    /// <summary>Totals of the whole case: every region's temperatures, the open faces',
    /// the mounting wall's.</summary>
    [ComVisible(true)]
    public sealed class GlobalGoalsPage : Page
    {
        readonly List<IPropertyManagerPageCheckbox> checks = new List<IPropertyManagerPageCheckbox>();

        public GlobalGoalsPage(ISession s, IModelDoc2 doc, Study study) : base(s, doc, study, "Global goals")
        {
            var g = Group(1, "Parameters");
            for (int i = 0; i < GoalNames.Global.Length; i++)
            {
                var (name, text) = GoalNames.Global[i];
                checks.Add(Check(g, 10 + i, $"{text}", name, Choices.Goals.Contains(name)));
            }
            Label(g, 30, "Open faces and a mounting wall: when the case has them.");
        }

        protected override bool RendersConfig => false;

        protected override bool Commit()
        {
            for (int i = 0; i < checks.Count; i++)
                GoalNames.Set(Choices, new[] { GoalNames.Global[i].Name }, checks[i].Checked);
            return true;
        }
    }

    /// <summary>A goal worked out from outputs (Flow Simulation's equation goal), with the
    /// outputs listed to insert and its value shown as it is typed (once there are results).</summary>
    [ComVisible(true)]
    public sealed class EquationGoalPage : Page
    {
        readonly string editing;  // the goal's name when editing one
        readonly IPropertyManagerPageTextbox name, expression;
        readonly IPropertyManagerPageCombobox unit;
        readonly IPropertyManagerPageLabel value;
        readonly IPropertyManagerPageListbox outputs;
        readonly List<string> candidates;
        readonly Results results;  // with the equation goals before this one, or null

        static readonly string[] Units = { "K", "W", "" };
        static readonly string[] UnitItems = { "K: a temperature (shown in °C)", "W: heat", "none" };

        public EquationGoalPage(ISession s, IModelDoc2 doc, Study study, string goal = null)
            : base(s, doc, study, "Equation goal")
        {
            EquationGoal e = goal == null ? null : Choices.EquationGoals.FirstOrDefault(x => x.Name == goal);
            editing = e?.Name;
            try
            {
                var before = new Choices();
                foreach (EquationGoal x in Choices.EquationGoals) { if (x.Name == editing) break; before.EquationGoals.Add(x); }
                results = Results.Load(study.ResultsPath, before);
            }
            catch (Exception) { results = null; }
            candidates = GoalNames.Candidates(Choices, Facts, results, editing);

            var g = Group(1, "Equation goal");
            name = Text(g, 10, "Name", "As the tree and the goal table show it", e?.Name ?? "");
            expression = Text(g, 11, "Expression", "Outputs, numbers, + - * / ^, ( ), min, max, abs, sum(Q_lid_to_*)", e?.Expression ?? "");
            unit = Combo(g, 12, "Unit", "", UnitItems, Math.Max(0, Array.IndexOf(Units, e?.Unit ?? "K")));
            value = Label(g, 13, "");
            g = Group(2, "Outputs");
            outputs = List(g, 20, results != null ? "The case's outputs" : "The outputs this setup will give", candidates, 200);
            Button(g, 21, "Insert into the expression", "Adds the output picked in the list");
            ShowValue();
        }

        protected override bool RendersConfig => false;

        public override void OnButtonPress(int Id)
        {
            if (Id != 21) return;
            try
            {
                int i = outputs.CurrentSelection;
                if (i < 0 || i >= candidates.Count) return;
                string now = expression.Text ?? "";
                expression.Text = now.Length == 0 || now.EndsWith(" ") || now.EndsWith("(") ? now + candidates[i] : now + " + " + candidates[i];
                ShowValue();
            }
            catch (Exception) { /* a convenience: no failure into SOLIDWORKS */ }
        }

        public override void OnTextboxChanged(int Id, string Text)
        {
            if (Id == 11) ShowValue();
        }

        void ShowValue()
        {
            try
            {
                string text = expression.Text ?? "";
                if (text.Trim().Length == 0) { value.Caption = ""; return; }
                if (!Equation.Parses(text, out string error)) { value.Caption = error; return; }
                if (results == null) { value.Caption = "Its value: once there are results"; return; }
                var probe = new Results { Rows = results.Rows.ToList() };
                probe.AddEquations(new[] { new EquationGoal { Name = "?", Expression = text, Unit = Units[Math.Max(0, (int)unit.CurrentSelection)] } });
                var row = probe.Rows[0];
                value.Caption = row.Error ?? $"Now: {row.ValueText} {row.UnitText}".TrimEnd();
            }
            catch (Exception) { value.Caption = ""; }
        }

        protected override bool Commit()
        {
            string n = (name.Text ?? "").Trim(), x = (expression.Text ?? "").Trim();
            string why = GoalNames.CheckEquation(Choices, n, x, editing, candidates, out string warning);
            if (why != null)
            {
                Session.Warn("Equation goal: " + why);
                return false;
            }
            var goal = new EquationGoal { Name = n, Expression = x, Unit = Units[Math.Max(0, (int)unit.CurrentSelection)] };
            int at = Choices.EquationGoals.FindIndex(g => g.Name == editing);
            if (editing != null && at >= 0) Choices.EquationGoals[at] = goal;
            else Choices.EquationGoals.Add(goal);
            if (warning != null) Session.Warn($"Equation goal \"{n}\" saved; {warning}.");
            return true;
        }
    }
}
