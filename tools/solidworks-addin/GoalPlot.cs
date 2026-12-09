using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Globalization;
using System.Linq;
using System.Windows.Forms;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// Flow Simulation's goal plot ("observe how parameters, which you specified as goals, are
    /// changed during the calculation": its help, Goal Plot, UG_HTML/main/t/5t.html): the
    /// chosen goals' values against the iteration, on one axis (so one unit at a time;
    /// temperatures in °C). The last settle window is shaded; with one goal shown, the band its
    /// values must stay within (the settle limit, centred on the window's mean) is drawn too.
    /// Drawn with GDI+: no chart library to install.
    /// </summary>
    public sealed class GoalPlot : Control
    {
        static readonly Color[] Hues =  // categorical, in a fixed order (never cycled past 8)
        {
            Color.FromArgb(0x25, 0x7d, 0xe0), Color.FromArgb(0xf4, 0x72, 0x30), Color.FromArgb(0x00, 0xb8, 0x94),
            Color.FromArgb(0xf2, 0xa6, 0x00), Color.FromArgb(0xee, 0x7f, 0xac), Color.FromArgb(0x00, 0x8a, 0x17),
            Color.FromArgb(0x6a, 0x4c, 0xe2), Color.FromArgb(0xec, 0x46, 0x47),
        };
        public const int MaxSeries = 8;

        List<Results.Series> shown = new List<Results.Series>();
        int? window;
        string note = "";

        public GoalPlot()
        {
            DoubleBuffered = true;
            ResizeRedraw = true;
            BackColor = Color.White;
        }

        /// <summary>What is drawn, for the checker: the series, and why some were left out.</summary>
        public IReadOnlyList<Results.Series> Shown => shown;
        public string Note => note;

        public static Color Hue(int i) => Hues[i % Hues.Length];

        /// <summary>Shows <paramref name="series"/> (in their order): those in the first
        /// one's unit, at most eight; the rest are named in <see cref="Note"/>.</summary>
        public void Show(IEnumerable<Results.Series> series, int? settleWindow)
        {
            var all = series.ToList();
            string unit = all.FirstOrDefault()?.Unit;
            shown = all.Where(s => s.Unit == unit).Take(MaxSeries).ToList();
            int otherUnit = all.Count(s => s.Unit != unit), over = all.Count(s => s.Unit == unit) - shown.Count;
            note = (otherUnit > 0 ? $"{otherUnit} in another unit not drawn (one axis: tick goals of one unit). " : "")
                 + (over > 0 ? $"{over} more not drawn (at most {MaxSeries})." : "");
            window = settleWindow;
            Invalidate();
        }

        static double Y(Results.Series s, double v) => s.IsTemperature ? v - 273.15 : v;

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            Render(e.Graphics, Width, Height);
        }

        /// <summary>The plot as a picture (Save as Image, Copy), drawn afresh at the control's size.</summary>
        public Bitmap Picture()
        {
            var bmp = new Bitmap(Math.Max(1, Width), Math.Max(1, Height));
            using (var g = Graphics.FromImage(bmp))
            {
                g.Clear(BackColor);
                Render(g, bmp.Width, bmp.Height);
            }
            return bmp;
        }

        void Render(Graphics g, int Width, int Height)
        {
            var ClientRectangle = new Rectangle(0, 0, Width, Height);
            g.SmoothingMode = SmoothingMode.AntiAlias;
            var text = SystemColors.ControlText;
            var muted = Color.FromArgb(0x6b, 0x6b, 0x6b);
            using (var font = new Font(Font.FontFamily, Font.Size))
            using (var small = new Font(Font.FontFamily, Font.Size * 0.9f))
            using (var mutedBrush = new SolidBrush(muted))
            {
                if (shown.Count == 0)
                {
                    TextRenderer.DrawText(g, "Select goals in the list to plot them.", font, ClientRectangle, muted,
                                          TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
                    return;
                }
                float lineH = font.GetHeight(g);
                // legend (always: the series' names, never colour alone)
                float legendTop = 4, x0 = 6;
                var legendRows = new List<(string, Color)>();
                for (int i = 0; i < shown.Count; i++) legendRows.Add((shown[i].Name, Hue(i)));
                float lx = x0, ly = legendTop;
                foreach (var (name, hue) in legendRows)
                {
                    float w = g.MeasureString(name, small).Width + 26;
                    if (lx + w > Width - 6 && lx > x0) { lx = x0; ly += lineH; }
                    using (var pen = new Pen(hue, 2)) g.DrawLine(pen, lx, ly + lineH / 2, lx + 16, ly + lineH / 2);
                    g.DrawString(name, small, SystemBrushes.ControlText, lx + 20, ly);
                    lx += w;
                }
                float unitTop = ly + lineH + 4, top = unitTop + lineH + 4;

                var first = shown[0];
                double xmin = shown.Min(s => s.Iterations[0]), xmax = shown.Max(s => s.Iterations[s.Iterations.Length - 1]);
                double ymin = shown.Min(s => s.Values.Min(v => Y(s, v))), ymax = shown.Max(s => s.Values.Max(v => Y(s, v)));
                if (shown.Count == 1 && first.Averaged is double avg && first.Limit is double lim)
                {
                    ymin = Math.Min(ymin, Y(first, avg) - lim / 2);
                    ymax = Math.Max(ymax, Y(first, avg) + lim / 2);
                }
                if (xmax <= xmin) xmax = xmin + 1;
                if (ymax - ymin < 1e-12 * Math.Max(1, Math.Abs(ymax))) { ymin -= 0.5; ymax += 0.5; }
                var yTicks = Ticks(ymin, ymax, 5);
                ymin = Math.Min(ymin, yTicks.First());
                ymax = Math.Max(ymax, yTicks.Last());
                string Fmt(double v) => v.ToString(Math.Abs(ymax - ymin) >= 10 ? "0" : Math.Abs(ymax - ymin) >= 0.1 ? "0.##" : "G4", CultureInfo.InvariantCulture);
                float left = yTicks.Max(t => g.MeasureString(Fmt(t), small).Width) + 10;
                float bottom = Height - 2 * lineH - 6, right = Width - 12;
                if (bottom - top < 30 || right - left < 60) return;
                float PX(double x) => (float)(left + (x - xmin) / (xmax - xmin) * (right - left));
                float PY(double y) => (float)(bottom - (y - ymin) / (ymax - ymin) * (bottom - top));

                // the last settle window, and (one goal) the band the watcher holds it to
                if (window is int w0 && w0 > 0)
                {
                    float wx = Math.Max(left, PX(xmax - w0));
                    using (var b = new SolidBrush(Color.FromArgb(0xf1, 0xf1, 0xf1))) g.FillRectangle(b, wx, top, right - wx, bottom - top);
                    if (shown.Count == 1 && first.Averaged is double a && first.Limit is double l)
                    {
                        float y1 = PY(Y(first, a) + l / 2), y2 = PY(Y(first, a) - l / 2);
                        using (var b = new SolidBrush(Color.FromArgb(60, Hue(0)))) g.FillRectangle(b, wx, y1, right - wx, Math.Max(1, y2 - y1));
                    }
                }
                using (var grid = new Pen(Color.FromArgb(0xe7, 0xe7, 0xe7)))
                using (var axis = new Pen(Color.FromArgb(0xc2, 0xc2, 0xc2)))
                {
                    foreach (double t in yTicks)
                    {
                        float y = PY(t);
                        g.DrawLine(grid, left, y, right, y);
                        string s = Fmt(t);
                        g.DrawString(s, small, mutedBrush, left - 6 - g.MeasureString(s, small).Width, y - lineH / 2);
                    }
                    foreach (double t in Ticks(xmin, xmax, 6).Where(t => t >= xmin && t <= xmax))
                    {
                        string s = t.ToString("0", CultureInfo.InvariantCulture);
                        g.DrawString(s, small, mutedBrush, PX(t) - g.MeasureString(s, small).Width / 2, bottom + 3);
                    }
                    g.DrawLine(axis, left, bottom, right, bottom);
                }
                string xLabel = "Iteration" + (window is int ww ? $"   (shaded: the last settle window, {ww} iterations)" : "");
                g.DrawString(xLabel, small, mutedBrush, left, bottom + lineH + 2);
                string yUnit = first.UnitText;
                g.DrawString(yUnit, small, mutedBrush, 2, unitTop);

                for (int i = shown.Count - 1; i >= 0; i--)
                {
                    var s = shown[i];
                    var pts = new PointF[s.Values.Length];
                    for (int k = 0; k < pts.Length; k++) pts[k] = new PointF(PX(s.Iterations[k]), PY(Y(s, s.Values[k])));
                    using (var pen = new Pen(Hue(i), 2) { LineJoin = LineJoin.Round })
                    {
                        if (pts.Length > 1) g.DrawLines(pen, pts);
                        else using (var dot = new SolidBrush(Hue(i))) g.FillEllipse(dot, pts[0].X - 4, pts[0].Y - 4, 8, 8);
                    }
                }
            }
        }

        /// <summary>About <paramref name="n"/> round tick values covering [lo, hi].</summary>
        public static List<double> Ticks(double lo, double hi, int n)
        {
            double span = hi - lo;
            if (!(span > 0)) return new List<double> { lo };
            double raw = span / n, mag = Math.Pow(10, Math.Floor(Math.Log10(raw))), f = raw / mag;
            double step = (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * mag;
            var list = new List<double>();
            for (int k = 0; k < 1000; k++)
            {
                double t = (Math.Floor(lo / step) + k) * step;
                list.Add(Math.Abs(t) < step * 1e-9 ? 0 : t);
                if (t >= hi - span * 1e-9) break;  // the last tick at or above the data
            }
            return list;
        }
    }
}
