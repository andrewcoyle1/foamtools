using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.IO;
using System.Linq;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// The foamtools CommandManager tab (parts and assemblies) and its menu, as in the
    /// help's "Create CommandManager Tab and Tab Boxes Example (C#)": ISldWorks.
    /// SetAddinCallbackInfo2(0, add-in, cookie) so SOLIDWORKS calls the add-in's public
    /// methods by name; ICommandManager.CreateCommandGroup2(UserID, Title, ToolTip, Hint,
    /// Position -1, IgnorePreviousVersion, out Errors); ICommandGroup.AddCommandItem2(Name,
    /// Position, Hint, ToolTip, ImageListIndex, Callback, EnableMethod, UserID, MenuTBOption);
    /// IconList / MainIconList: paths of icon strips (20, 32, 40, 64, 96, 128 px; help:
    /// ICommandGroup.IconList); a tab per document type, replaced if one is left from an
    /// earlier session (GetCommandTab, RemoveCommandTab, AddCommandTab, AddCommandTabBox,
    /// AddCommands with swCommandTabButton_TextBelow).
    /// The tab's buttons in sections, as Flow Simulation's (the user's choice, 10 Dec 2026):
    /// a section starts a new tab box (ICommandTab.AddSeparator(box, the button's ID): "the
    /// tab box is split into two", the help); a category is a flyout, made as the help's
    /// "Create Flyouts in the CommandManager Example (C#)" makes its one: CreateFlyoutGroup2(
    /// UserID, Title, ToolTip = Title, Hint, the command group's MainIconList and IconList,
    /// its callback, its enable) with no items; the callback fills it (RemoveAllCommandItems,
    /// AddCommandItem(Name, Hint, ImageListIndex into the command group's icons, Callback,
    /// an enable returning 1), FlyoutType Simple); its enable is the command group's
    /// HasEnabledButton; on the tab TextBelow | swCommandTabButton_ActionFlyout. The first
    /// try (0.22.0) departed from the example (items added once at start-up, an empty
    /// callback, the simple style, icon strips of its own, CmdEnable on the items): SOLIDWORKS
    /// said "An invalid argument was encountered" at each call of the flyouts' callback, idle
    /// or on any click (its performance log, 10 Dec 2026), the cause not found.
    /// </summary>
    public sealed class Commands
    {
        const int GroupId = 47315;  // this add-in's command group
        const int FlyoutIds = 47316; // its flyouts: 47316, 47317 ...
        const string Title = "foamtools";

        public sealed class Command
        {
            public string Name, Tip, Callback, Glyph;
            public Color Color;
        }

        /// <summary>A tab button that opens a list of commands.</summary>
        public sealed class Flyout
        {
            public string Name, Tip, Glyph;
            public Color Color;
            public Command[] Items;
        }

        /// <summary>A section of the tab: commands and flyouts.</summary>
        public sealed class Box
        {
            public string Name;
            public object[] Buttons;  // Command or Flyout
        }

        static readonly Color Blue = Color.FromArgb(0, 120, 212), Heat = Color.FromArgb(214, 72, 40), Goal = Color.FromArgb(30, 90, 170),
                              Go = Color.FromArgb(30, 150, 60), Result = Color.FromArgb(200, 60, 60), Param = Color.FromArgb(150, 70, 160);

        static Command C(string name, string callback, string glyph, Color color, string tip) =>
            new Command { Name = name, Callback = callback, Glyph = glyph, Color = color, Tip = tip };

        public static readonly Box[] Tab =
        {
            new Box { Name = "Study", Buttons = new object[]
            {
                C("Study", "CmdPane", "f", Blue, "The foamtools pane: geometry, build, run, results and the log"),
                C("Study tree", "CmdTree", "≡", Color.FromArgb(40, 140, 60), "Show the foamtools study tree in the FeatureManager"),
                C("Clone study", "CmdClone", "+", Blue, "A new study of this configuration from the active one's choices (a variant to try); it becomes the active one"),
            } },
            new Box { Name = "Input data", Buttons = new object[]
            {
                C("General", "CmdGeneral", "G", Color.FromArgb(90, 90, 90), "Gravity, ambient, radiation, the air inside, mesh and run"),
                C("Domain", "CmdDomain", "□", Color.FromArgb(70, 130, 200), "The computational domain, drawn in the model, and each face's condition: open, a wall (adiabatic or at a temperature) or the mounting face"),
                new Flyout
                {
                    Name = "Boundary condition", Glyph = "B", Color = Color.FromArgb(30, 150, 140), Tip = "Boundary conditions: the domain's faces, outer walls",
                    Items = new[]
                    {
                        C("Domain faces", "CmdDomain", "□", Color.FromArgb(70, 130, 200), "Each face of the computational domain: open, a wall (adiabatic or at a temperature), the mounting face, an inlet or a fan"),
                        C("Outer wall", "CmdOuterWall", "h", Color.FromArgb(30, 150, 140), "Flow Simulation's outer wall on the picked faces: a heat transfer coefficient (W/m²/K) to an external fluid at a temperature (a cold plate, a chassis)"),
                    },
                },
                C("Leave out", "CmdLeaveOut", "−", Color.FromArgb(150, 150, 150), "Bodies not to model (picked in the model)"),
                C("Material", "CmdMaterial", "M", Color.FromArgb(120, 80, 160), "A material for the picked bodies: the CAD's, the library's or your own (k along x, y, z for a board)"),
                new Flyout
                {
                    Name = "Heat source", Glyph = "Q", Color = Heat, Tip = "Heat sources: power in bodies or on faces",
                    Items = new[]
                    {
                        C("Volume source", "CmdHeatSource", "Q", Heat, "Power generated in the picked bodies (W each)"),
                        C("Surface source", "CmdSurfaceSource", "q", Heat, "Power generated on the picked faces (W in all, shared by area): a heater film, a part's footprint"),
                    },
                },
                C("Radiative surface", "CmdEmissivity", "ε", Color.FromArgb(220, 150, 0), "Emissivity of the picked bodies' surfaces"),
                C("Contact resistance", "CmdContact", "R", Color.FromArgb(0, 140, 120), "A thermal resistance between two touching bodies (K/W)"),
                new Flyout
                {
                    Name = "Electronics", Glyph = "Θ", Color = Heat, Tip = "Electronics: two-resistor components and heat pipes",
                    Items = new[]
                    {
                        C("Two-resistor component", "CmdTwoResistor", "Θ", Heat, "A chip as Flow Simulation's two-resistor component: its top and bottom faces, θJC and θJB (K/W) and its power; the body becomes the junction"),
                        C("Heat pipe", "CmdHeatPipe", "∥", Heat, "A heat pipe as Flow Simulation's: the body becomes a solid of k 50000 W/(m K); its Effective Thermal Resistance (K/W) goes on its contacts with the bodies at its heat-in faces"),
                    },
                },
                C("Mesh level", "CmdMeshLevel", "#", Color.FromArgb(70, 110, 160), "Refinement at the picked bodies' surfaces"),
            } },
            new Box { Name = "Goals", Buttons = new object[]
            {
                new Flyout
                {
                    Name = "Goals", Glyph = "⚑", Color = Goal, Tip = "Goals: volume, contact, surface, global and equation goals",
                    Items = new[]
                    {
                        C("Volume goals", "CmdGoals", "⚑", Goal, "Volume goals: the picked bodies' maximum and mean temperatures"),
                        C("Contact goals", "CmdContactGoals", "↔", Goal, "Contact goals: the heat and temperature at the picked bodies' contacts"),
                        C("Surface goal", "CmdSurfaceGoal", "⚐", Goal, "A goal on the picked faces of one body: their mean and maximum temperature and the heat through them"),
                        C("Global goals", "CmdGlobalGoals", "Σ", Goal, "Global goals: the energy balance and the heat through the domain's faces"),
                        C("Equation goal", "CmdEquationGoal", "=", Goal, "A goal worked out from outputs, e.g. T_max_soc + 0.343 * 20.2"),
                    },
                },
            } },
            new Box { Name = "Run", Buttons = new object[]
            {
                C("Run", "CmdRun", "▶", Go, "Run the active study: where, how many processes; build, push, start from scratch, load the results when it ends"),
                C("Watch", "CmdWatch", "◷", Go, "A live view of the run on the host (Flow Simulation's Solver Monitor): step, iteration and time left, the settle check, residuals and temperatures per region"),
            } },
            new Box { Name = "Results", Buttons = new object[]
            {
                C("Results", "CmdResults", "°", Result, "The goal table of the active study (pulled from the run host first if need be)"),
                C("Report", "CmdReport", "▤", Result, "One HTML page of the active study (Flow Simulation's Report): goals, energy balance, goal plots, cut plots, setup"),
                C("Compare", "CmdCompare", "Δ", Result, "The goals of this configuration's studies (and What If design points) side by side, with differences from a reference"),
                new Flyout
                {
                    Name = "Parametric study", Glyph = "?", Color = Param, Tip = "Parametric studies: What If and Goal Optimization",
                    Items = new[]
                    {
                        C("What If", "CmdWhatIf", "?", Param, "A What If analysis of the active study (Flow Simulation's Parametric Study): input variables, design points, run as one queue"),
                        C("Goal Optimization", "CmdGoalOptimization", "◎", Param, "A Goal Optimization of the active study (Flow Simulation's Parametric Study): one input variable varied in a range until a goal reaches a target (secant method)"),
                    },
                },
            } },
        };

        /// <summary>Every command once (the menu and the command group): a flyout's too.</summary>
        public static readonly Command[] Items = Tab.SelectMany(b => b.Buttons)
            .SelectMany(x => x is Flyout f ? f.Items : new[] { (Command)x })
            .GroupBy(x => x.Callback).Select(g => g.First()).ToArray();

        public static Flyout[] Flyouts => Tab.SelectMany(b => b.Buttons).OfType<Flyout>().ToArray();

        readonly ICommandManager manager;
        ICommandGroup group;
        bool created;
        readonly System.Collections.Generic.List<int> flyouts = new System.Collections.Generic.List<int>();

        public Commands(ISldWorks app, int cookie, object callbacks)
        {
            app.SetAddinCallbackInfo2(0, callbacks, cookie);
            manager = app.GetCommandManager(cookie);
            string[] strips = Icons.Strips(Items.Select(i => (i.Glyph, i.Color)).ToArray(), "commands");
            string[] main = Icons.Strips(new[] { ("f", Blue) }, "main");

            int errors = 0;
            group = manager.CreateCommandGroup2(GroupId, Title, "OpenFOAM thermal cases from this model",
                                                    "foamtools: OpenFOAM thermal cases", -1, true, ref errors);
            if (group == null) throw new InvalidOperationException($"CreateCommandGroup2 failed (error {errors})");
            group.IconList = strips;
            group.MainIconList = main;
            int both = (int)swCommandItemType_e.swMenuItem | (int)swCommandItemType_e.swToolbarItem;
            var index = new int[Items.Length];
            for (int i = 0; i < Items.Length; i++)
                index[i] = group.AddCommandItem2(Items[i].Name, -1, Items[i].Tip, Items[i].Name, i, Items[i].Callback, "CmdEnable", i, both);
            group.HasToolbar = true;
            group.HasMenu = true;
            group.Activate();
            created = true;

            // the flyouts, as the help's example: made empty, filled by their callbacks (Fill)
            var flyoutIds = new System.Collections.Generic.Dictionary<Flyout, int>();
            Flyout[] all = Flyouts;
            for (int k = 0; k < all.Length; k++)
            {
                Flyout fo = all[k];
                var fg = manager.CreateFlyoutGroup2(FlyoutIds + k, fo.Name, fo.Name, fo.Tip, main, strips,
                                                    "CmdFlyout" + k, "CmdFlyoutEnable");
                if (fg == null) continue;
                flyouts.Add(FlyoutIds + k);
                flyoutIds[fo] = fg.CmdID;
            }

            // the tab: every button in one box, split before each section's first
            int below = (int)swCommandTabButtonTextDisplay_e.swCommandTabButton_TextBelow;
            int flyout = below | (int)swCommandTabButtonFlyoutStyle_e.swCommandTabButton_ActionFlyout;
            var ids = new System.Collections.Generic.List<int>();
            var text = new System.Collections.Generic.List<int>();
            var starts = new System.Collections.Generic.List<int>();
            foreach (Box b in Tab)
            {
                bool first = true;
                foreach (object button in b.Buttons)
                {
                    int id;
                    if (button is Flyout fo) { if (!flyoutIds.TryGetValue(fo, out id)) continue; text.Add(flyout); }
                    else { id = group.get_CommandID(index[Array.FindIndex(Items, x => x.Callback == ((Command)button).Callback)]); text.Add(below); }
                    ids.Add(id);
                    if (first && ids.Count > 1) starts.Add(id);
                    first = false;
                }
            }
            foreach (int type in new[] { (int)swDocumentTypes_e.swDocPART, (int)swDocumentTypes_e.swDocASSEMBLY })
            {
                var tab = manager.GetCommandTab(type, Title);
                if (tab != null) manager.RemoveCommandTab(tab);  // an earlier session's: its IDs are stale
                tab = manager.AddCommandTab(type, Title);
                if (tab == null) continue;
                var box = tab.AddCommandTabBox();
                box.AddCommands(ids.ToArray(), text.ToArray());
                foreach (int id in starts) box = tab.AddSeparator(box, id) ?? box;
            }
        }

        /// <summary>The flyout's callback (CmdFlyout<k>): its items, as the help's updateBtns.</summary>
        public void Fill(int k)
        {
            if (!created || k < 0 || k >= Flyouts.Length) return;
            IFlyoutGroup fg = manager.GetFlyoutGroup(FlyoutIds + k);
            if (fg == null) return;
            fg.RemoveAllCommandItems();
            foreach (Command c in Flyouts[k].Items)
                fg.AddCommandItem(c.Name, c.Tip, Array.FindIndex(Items, x => x.Callback == c.Callback), c.Callback, "CmdFlyoutItemEnable");
            fg.FlyoutType = (int)swCommandFlyoutStyle_e.swCommandFlyoutStyle_Simple;
        }

        /// <summary>The flyouts' enable, as the help's FlyoutEnable: the command group's.</summary>
        public int FlyoutEnable() => created && group != null && group.HasEnabledButton ? 1 : 0;

        public void Remove()
        {
            if (!created) return;
            created = false;
            try { manager.RemoveCommandGroup2(GroupId, false); } catch (Exception) { }
            foreach (int id in flyouts)
                try { manager.RemoveFlyoutGroup(id); } catch (Exception) { }
        }
    }

    /// <summary>Icons drawn at start-up: a coloured rounded square with a glyph, written as
    /// PNG strips to %LOCALAPPDATA%\foamtools\solidworks-addin\icons.</summary>
    public static class Icons
    {
        static readonly int[] Sizes = { 20, 32, 40, 64, 96, 128 };

        static string Folder
        {
            get
            {
                string d = Path.Combine(System.Environment.GetFolderPath(System.Environment.SpecialFolder.LocalApplicationData),
                                        "foamtools", "solidworks-addin", "icons");
                Directory.CreateDirectory(d);
                return d;
            }
        }

        public static string[] Strips((string glyph, Color color)[] icons, string name) =>
            Sizes.Select(s =>
            {
                string path = Path.Combine(Folder, $"{name}_{s}.png");
                using (var bmp = new Bitmap(s * icons.Length, s, PixelFormat.Format32bppArgb))
                {
                    using (var g = Graphics.FromImage(bmp))
                    {
                        g.Clear(Color.Transparent);
                        for (int i = 0; i < icons.Length; i++) Draw(g, new Rectangle(i * s, 0, s, s), icons[i].glyph, icons[i].color);
                    }
                    bmp.Save(path, ImageFormat.Png);
                }
                return path;
            }).ToArray();

        /// <summary>The FeatureManager tab's bitmap (size x size, BMP): 16 was drawn at 16
        /// pixels on a 200 % display, a quarter of SOLIDWORKS' own tabs.</summary>
        public static string TabBitmap(int size = 16)
        {
            string path = Path.Combine(Folder, $"tab_{size}.bmp");
            using (var bmp = new Bitmap(size, size, PixelFormat.Format24bppRgb))
            {
                using (var g = Graphics.FromImage(bmp))
                {
                    g.Clear(Color.White);
                    Draw(g, new Rectangle(0, 0, size, size), "f", Color.FromArgb(0, 120, 212));
                }
                bmp.Save(path, ImageFormat.Bmp);
            }
            return path;
        }

        static void Draw(Graphics g, Rectangle r, string glyph, Color color)
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
            int pad = Math.Max(1, r.Width / 12), rad = Math.Max(2, r.Width / 5);
            var box = new Rectangle(r.X + pad, r.Y + pad, r.Width - 2 * pad - 1, r.Height - 2 * pad - 1);
            using (var path = new GraphicsPath())
            {
                path.AddArc(box.X, box.Y, rad, rad, 180, 90);
                path.AddArc(box.Right - rad, box.Y, rad, rad, 270, 90);
                path.AddArc(box.Right - rad, box.Bottom - rad, rad, rad, 0, 90);
                path.AddArc(box.X, box.Bottom - rad, rad, rad, 90, 90);
                path.CloseFigure();
                using (var fill = new SolidBrush(color)) g.FillPath(fill, path);
            }
            using (var font = new Font("Segoe UI", r.Height * 0.5f, FontStyle.Bold, GraphicsUnit.Pixel))
            using (var fmt = new StringFormat { Alignment = StringAlignment.Center, LineAlignment = StringAlignment.Center })
                g.DrawString(glyph, font, Brushes.White, box, fmt);
        }
    }
}
