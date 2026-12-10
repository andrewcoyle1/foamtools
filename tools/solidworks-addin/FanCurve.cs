using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// A fan curve as Flow Simulation's Engineering Database holds one (help "Define a
    /// Fan", UG_HTML/main/t/16.html): the volume flow rate against the pressure
    /// difference, here the total pressure rise over the environment (its Total pressure
    /// increase), points in order of flow, linear between them. Written on the Domain page
    /// as "0 30; 0.01 20; 0.02 0" (m³/s and Pa, a point per semicolon).
    /// </summary>
    public static class FanCurve
    {
        /// <summary>The points of a curve typed as "Q dp; Q dp; ...", or null with the
        /// reason in <paramref name="problem"/>: two points at least, the first at no flow
        /// and above 0 Pa, flows rising, pressures not below 0 and not rising (as foamtools'
        /// fan_inlet).</summary>
        public static List<double[]> Parse(string text, out string problem)
        {
            problem = null;
            var pts = new List<double[]>();
            foreach (string part in (text ?? "").Split(new[] { ';', '\n' }, StringSplitOptions.RemoveEmptyEntries))
            {
                string[] xy = part.Trim().Split(new[] { ' ', '\t', ',' }, StringSplitOptions.RemoveEmptyEntries);
                if (xy.Length == 0) continue;
                if (xy.Length != 2
                    || !double.TryParse(xy[0], NumberStyles.Float, CultureInfo.InvariantCulture, out double q)
                    || !double.TryParse(xy[1], NumberStyles.Float, CultureInfo.InvariantCulture, out double dp))
                {
                    problem = $"\"{part.Trim()}\" isn't a flow and a pressure";
                    return null;
                }
                pts.Add(new[] { q, dp });
            }
            if (pts.Count < 2) problem = "give two points at least";
            else if (pts[0][0] != 0) problem = "the first point is at no flow (0)";
            else if (pts.Zip(pts.Skip(1), (a, b) => b[0] > a[0]).Any(ok => !ok)) problem = "the flows must rise from point to point";
            else if (pts.Any(p => p[1] < 0)) problem = "pressures can't be below 0";
            else if (pts[0][1] <= 0) problem = "the fan must raise the pressure at no flow";
            else if (pts.Zip(pts.Skip(1), (a, b) => b[1] <= a[1]).Any(ok => !ok)) problem = "the pressure must not rise with the flow";
            return problem == null ? pts : null;
        }

        /// <summary>The curve as the Domain page writes it.</summary>
        public static string Text(IEnumerable<double[]> pts) =>
            string.Join("; ", pts.Select(p => G(p[0]) + " " + G(p[1])));

        static string G(double x) => x.ToString("G6", CultureInfo.InvariantCulture);
    }
}
