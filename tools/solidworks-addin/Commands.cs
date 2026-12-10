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
    /// </summary>
    public sealed class Commands
    {
        const int GroupId = 47315;  // this add-in's command group
        const string Title = "foamtools";

        public sealed class Command
        {
            public string Name, Tip, Callback, Glyph;
            public Color Color;
        }

        public static readonly Command[] Items =
        {
            new Command { Name = "Study", Tip = "The foamtools pane: geometry, build, run, results and the log", Callback = "CmdPane", Glyph = "f", Color = Color.FromArgb(0, 120, 212) },
            new Command { Name = "Clone study", Tip = "A new study of this configuration from the active one's choices (a variant to try); it becomes the active one", Callback = "CmdClone", Glyph = "+", Color = Color.FromArgb(0, 120, 212) },
            new Command { Name = "General", Tip = "Gravity, ambient, radiation, the air inside, mesh and run", Callback = "CmdGeneral", Glyph = "G", Color = Color.FromArgb(90, 90, 90) },
            new Command { Name = "Domain", Tip = "The computational domain, drawn in the model, and each face's condition: open, a wall (adiabatic or at a temperature) or the mounting face", Callback = "CmdDomain", Glyph = "□", Color = Color.FromArgb(70, 130, 200) },
            new Command { Name = "Leave out", Tip = "Bodies not to model (picked in the model)", Callback = "CmdLeaveOut", Glyph = "−", Color = Color.FromArgb(150, 150, 150) },
            new Command { Name = "Material", Tip = "A material for the picked bodies: the CAD's, the library's or your own (k along x, y, z for a board)", Callback = "CmdMaterial", Glyph = "M", Color = Color.FromArgb(120, 80, 160) },
            new Command { Name = "Heat source", Tip = "Power generated in the picked bodies (W each)", Callback = "CmdHeatSource", Glyph = "Q", Color = Color.FromArgb(214, 72, 40) },
            new Command { Name = "Surface source", Tip = "Power generated on the picked faces (W in all, shared by area): a heater film, a part's footprint", Callback = "CmdSurfaceSource", Glyph = "q", Color = Color.FromArgb(214, 72, 40) },
            new Command { Name = "Outer wall", Tip = "Flow Simulation's outer wall on the picked faces: a heat transfer coefficient (W/m²/K) to an external fluid at a temperature (a cold plate, a chassis)", Callback = "CmdOuterWall", Glyph = "h", Color = Color.FromArgb(30, 150, 140) },
            new Command { Name = "Two-resistor component", Tip = "A chip as Flow Simulation's two-resistor component: its top and bottom faces, θJC and θJB (K/W) and its power; the body becomes the junction", Callback = "CmdTwoResistor", Glyph = "Θ", Color = Color.FromArgb(214, 72, 40) },
            new Command { Name = "Heat pipe", Tip = "A heat pipe as Flow Simulation's: the body becomes a solid of k 50000 W/(m K); its Effective Thermal Resistance (K/W) goes on its contacts with the bodies at its heat-in faces", Callback = "CmdHeatPipe", Glyph = "∥", Color = Color.FromArgb(214, 72, 40) },
            new Command { Name = "Radiative surface", Tip = "Emissivity of the picked bodies' surfaces", Callback = "CmdEmissivity", Glyph = "ε", Color = Color.FromArgb(220, 150, 0) },
            new Command { Name = "Contact resistance", Tip = "A thermal resistance between two touching bodies (K/W)", Callback = "CmdContact", Glyph = "R", Color = Color.FromArgb(0, 140, 120) },
            new Command { Name = "Mesh level", Tip = "Refinement at the picked bodies' surfaces", Callback = "CmdMeshLevel", Glyph = "#", Color = Color.FromArgb(70, 110, 160) },
            new Command { Name = "Goals", Tip = "Volume goals: the picked bodies' maximum and mean temperatures (contact, surface, global and equation goals: right click Goals in the study tree)", Callback = "CmdGoals", Glyph = "⚑", Color = Color.FromArgb(30, 90, 170) },
            new Command { Name = "Surface goal", Tip = "A goal on the picked faces of one body: their mean and maximum temperature and the heat through them", Callback = "CmdSurfaceGoal", Glyph = "⚐", Color = Color.FromArgb(30, 90, 170) },
            new Command { Name = "Equation goal", Tip = "A goal worked out from outputs, e.g. T_max_soc + 0.343 * 20.2", Callback = "CmdEquationGoal", Glyph = "=", Color = Color.FromArgb(30, 90, 170) },
            new Command { Name = "Study tree", Tip = "Show the foamtools study tree in the FeatureManager", Callback = "CmdTree", Glyph = "≡", Color = Color.FromArgb(40, 140, 60) },
            new Command { Name = "Run", Tip = "Run the active study: where, how many processes; build, push, start from scratch, load the results when it ends", Callback = "CmdRun", Glyph = "▶", Color = Color.FromArgb(30, 150, 60) },
            new Command { Name = "Watch", Tip = "A live view of the run on the host (Flow Simulation's Solver Monitor): step, iteration and time left, the settle check, residuals and temperatures per region", Callback = "CmdWatch", Glyph = "◷", Color = Color.FromArgb(30, 150, 60) },
            new Command { Name = "Results", Tip = "The goal table of the active study (pulled from the run host first if need be)", Callback = "CmdResults", Glyph = "°", Color = Color.FromArgb(200, 60, 60) },
            new Command { Name = "Report", Tip = "One HTML page of the active study (Flow Simulation's Report): goals, energy balance, goal plots, cut plots, setup", Callback = "CmdReport", Glyph = "▤", Color = Color.FromArgb(200, 60, 60) },
            new Command { Name = "What If", Tip = "A What If analysis of the active study (Flow Simulation's Parametric Study): input variables, design points, run as one queue", Callback = "CmdWhatIf", Glyph = "?", Color = Color.FromArgb(150, 70, 160) },
            new Command { Name = "Goal Optimization", Tip = "A Goal Optimization of the active study (Flow Simulation's Parametric Study): one input variable varied in a range until a goal reaches a target (secant method)", Callback = "CmdGoalOptimization", Glyph = "◎", Color = Color.FromArgb(150, 70, 160) },
            new Command { Name = "Compare", Tip = "The goals of this configuration's studies (and What If design points) side by side, with differences from a reference", Callback = "CmdCompare", Glyph = "Δ", Color = Color.FromArgb(200, 60, 60) },
        };

        readonly ICommandManager manager;
        bool created;

        public Commands(ISldWorks app, int cookie, object callbacks)
        {
            app.SetAddinCallbackInfo2(0, callbacks, cookie);
            manager = app.GetCommandManager(cookie);
            string[] strips = Icons.Strips(Items.Select(i => (i.Glyph, i.Color)).ToArray(), "commands");
            string[] main = Icons.Strips(new[] { ("f", Color.FromArgb(0, 120, 212)) }, "main");

            int errors = 0;
            var group = manager.CreateCommandGroup2(GroupId, Title, "OpenFOAM thermal cases from this model",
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

            int[] ids = index.Select(i => group.get_CommandID(i)).ToArray();
            int[] text = ids.Select(_ => (int)swCommandTabButtonTextDisplay_e.swCommandTabButton_TextBelow).ToArray();
            foreach (int type in new[] { (int)swDocumentTypes_e.swDocPART, (int)swDocumentTypes_e.swDocASSEMBLY })
            {
                var tab = manager.GetCommandTab(type, Title);
                if (tab != null) manager.RemoveCommandTab(tab);  // an earlier session's: its IDs are stale
                tab = manager.AddCommandTab(type, Title);
                if (tab == null) continue;
                var box = tab.AddCommandTabBox();
                box.AddCommands(ids, text);
            }
        }

        public void Remove()
        {
            if (!created) return;
            created = false;
            try { manager.RemoveCommandGroup2(GroupId, false); } catch (Exception) { }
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
