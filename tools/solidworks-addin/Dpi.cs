using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// The add-in's windows drawn at SOLIDWORKS' scale. Seen 9 Dec 2026 on a display at
    /// 200 % (Remote Desktop from a Retina MacBook): SOLIDWORKS is per-monitor DPI aware and
    /// its process draws at 192 DPI, WinForms included, yet the tree's text was half the
    /// size of SOLIDWORKS'. Two causes, both fixed here:
    /// <list type="bullet">
    /// <item>WinForms' default font (Control.DefaultFont, from Windows' DEFAULT_GUI_FONT) is
    /// 11 pixels whatever the DPI: about 4 pt at 192 DPI. Fonts derived from it are given
    /// Segoe UI in points (9 pt for the default), which Windows draws at the DPI.</item>
    /// <item>Sizes in pixels (a header's height, a column's width) were written for 96 DPI
    /// and WinForms doesn't scale them here: times SOLIDWORKS' window DPI over 96.</item>
    /// </list>
    /// Fonts in points are drawn at the DC's DPI; if that isn't SOLIDWORKS' (a session that
    /// changed scale after sign-in), they get SOLIDWORKS' DPI over the DC's. Measured per
    /// window when it is made (at start-up SOLIDWORKS' frame may not exist yet), and again
    /// on the tree's and the pane's 1.5 s timers (a Remote Desktop session reconnected at
    /// another scale): they rescale by the change.
    /// </summary>
    public static class Dpi
    {
        [DllImport("user32.dll")]
        static extern uint GetDpiForWindow(IntPtr hwnd);

        /// <summary>SOLIDWORKS' main window (IFrame.GetHWndx64), or 0 while there is none.</summary>
        public static Func<long> Frame = () => 0;

        /// <summary>Set by hand (the checker): fonts and sizes both times this.</summary>
        public static float? Factor;

        /// <summary>What the last measurement saw, for the task pane.</summary>
        public static string Note = "";

        struct Scale { public float Fonts, Sizes; }

        static readonly Dictionary<Control, Scale> applied = new Dictionary<Control, Scale>();

        static Scale? Measure(Control c)
        {
            if (Factor is float f0) return new Scale { Fonts = f0, Sizes = f0 };
            IntPtr frame = IntPtr.Zero;
            try { frame = new IntPtr(Frame()); } catch (Exception) { }
            if (frame == IntPtr.Zero)
            {
                try { frame = Process.GetCurrentProcess().MainWindowHandle; } catch (Exception) { }
            }
            if (frame == IntPtr.Zero) { Note = "display: SOLIDWORKS' window not found yet"; return null; }
            uint window;
            try { window = GetDpiForWindow(frame); }
            catch (EntryPointNotFoundException) { Note = "display: GetDpiForWindow missing (Windows before 10 1607)"; return new Scale { Fonts = 1, Sizes = 1 }; }
            float drawn;
            using (var g = c.CreateGraphics()) drawn = g.DpiX;
            if (window < 96 || drawn <= 0) { Note = $"display: DPI not read ({window}, {drawn})"; return null; }
            var s = new Scale { Fonts = Snap(window / drawn), Sizes = Snap(window / 96f) };
            Note = $"display: SOLIDWORKS at {window} DPI, text drawn at {drawn:0} DPI: fonts x{s.Fonts:0.##}, sizes x{s.Sizes:0.##}";
            return s;
        }

        static float Snap(float f) => f > 0.95f && f < 1.05f ? 1f : f;

        /// <summary>Gives a window made for 96 DPI SOLIDWORKS' scale: fonts in points (the
        /// default one replaced), sizes in pixels, list columns. Called again, it rescales
        /// only by a change; a window measured too early is fitted at its next call.</summary>
        public static void Fit(Control root)
        {
            if (root.IsDisposed) return;
            Scale? measured = Measure(root);
            if (measured == null) return;
            var now = measured.Value;
            bool known = applied.TryGetValue(root, out Scale before);
            if (!known)
            {
                before = new Scale { Fonts = 1, Sizes = 1 };
                root.Disposed += (o, e) => applied.Remove(root);
                PointFonts(root);
            }
            float fonts = Snap(now.Fonts / before.Fonts), sizes = Snap(now.Sizes / before.Sizes);
            applied[root] = new Scale { Fonts = fonts == 1 ? before.Fonts : now.Fonts, Sizes = sizes == 1 ? before.Sizes : now.Sizes };
            if (fonts != 1)
                foreach (var kv in Fonts(root))
                    kv.Key.Font = new Font(kv.Value.FontFamily, kv.Value.SizeInPoints * fonts, kv.Value.Style, GraphicsUnit.Point);
            if (sizes != 1)
            {
                root.Scale(new SizeF(sizes, sizes));
                foreach (var kv in Fonts(root))
                    if (kv.Key is ListView list)
                        foreach (ColumnHeader h in list.Columns) h.Width = (int)Math.Round(h.Width * sizes);
            }
        }

        /// <summary>Every font that is WinForms' default or made from it becomes Segoe UI in
        /// points: 9 pt for the default, the same proportion for the others.</summary>
        static void PointFonts(Control root)
        {
            Font d = Control.DefaultFont;
            FontFamily ui;
            try { ui = new FontFamily("Segoe UI"); }
            catch (ArgumentException) { ui = SystemFonts.MessageBoxFont.FontFamily; }
            foreach (var kv in Fonts(root))
                if (kv.Value.Name == d.Name)
                    kv.Key.Font = new Font(ui, 9f * kv.Value.SizeInPoints / d.SizeInPoints, kv.Value.Style, GraphicsUnit.Point);
        }

        static List<KeyValuePair<Control, Font>> Fonts(Control root)
        {
            var list = new List<KeyValuePair<Control, Font>>();
            void Walk(Control c)
            {
                list.Add(new KeyValuePair<Control, Font>(c, c.Font));
                foreach (Control k in c.Controls) Walk(k);
            }
            Walk(root);
            return list;
        }
    }
}
