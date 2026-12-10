using System;
using System.Collections.Generic;
using System.Linq;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// The computational domain drawn in the graphics area while its page is open: each
    /// face a thin see-through slab coloured by its condition (open: blue; adiabatic wall:
    /// grey; wall at a temperature: orange; outer wall with h: teal; mounting face, at the
    /// bodies: dark grey). The
    /// slabs are temporary bodies: shown, never added to the part, so it isn't changed.
    ///
    /// API (checked in the installed interop 34.4.1.1011 and help): ISldWorks.GetModeler;
    /// IModeler.CreateBodyFromBox3([face centre xyz, axis xyz, width (x), length (y),
    /// height along the axis]), so every slab is a box along +z with its sides along x and y;
    /// IBody2.MaterialPropertyValues2 ([R, G, B, ambient, diffuse, specular, shininess,
    /// transparency, emission], each 0-1), Display3(part, COLORREF, swTempBodySelectOptionNone)
    /// (0: shown), Hide(part) before the body is let go (the help: a displayed temporary body
    /// must not be released); IModelDoc2.GraphicsRedraw2.
    /// </summary>
    public sealed class DomainView : IDisposable
    {
        readonly ISldWorks app;
        readonly IModelDoc2 doc;
        readonly List<IBody2> shown = new List<IBody2>();

        /// <summary>Why the last Show drew nothing, or null.</summary>
        public string Problem { get; private set; }

        public int Shown => shown.Count;

        public DomainView(ISldWorks app, IModelDoc2 doc)
        {
            this.app = app;
            this.doc = doc;
        }

        /// <summary>Colour and transparency of a face by its condition
        /// (<see cref="Choices.ConditionOf"/>; "temperature" for a wall at one).</summary>
        public static double[] Look(string condition)
        {
            switch (condition)
            {
                case "mounting": return new[] { 0.35, 0.35, 0.35, 0.3 };
                case "wall": return new[] { 0.6, 0.6, 0.6, 0.55 };
                case "temperature": return new[] { 1.0, 0.55, 0.1, 0.5 };
                case "outer": return new[] { 0.1, 0.7, 0.6, 0.5 };  // outer wall, h (0.11.0): teal
                case "inlet": return new[] { 0.3, 0.75, 0.3, 0.6 };  // inlet (0.15.0): green
                case "fan": return new[] { 0.55, 0.35, 0.8, 0.6 };   // external inlet fan (0.16.0): violet
                default: return new[] { 0.45, 0.7, 1.0, 0.8 };  // open
            }
        }

        /// <summary>The six slabs (x-, x+, y-, y+, z-, z+) of the box, as [x0, y0, z0, x1, y1, z1]:
        /// each straddles its face, 0.3 % of the box's largest side thick.</summary>
        public static double[][] Slabs(double[] lo, double[] hi)
        {
            double t = 0.003 * Enumerable.Range(0, 3).Max(i => hi[i] - lo[i]);
            var r = new double[6][];
            for (int f = 0; f < 6; f++)
            {
                int axis = f / 2;
                double at = f % 2 == 0 ? lo[axis] : hi[axis];
                var s = new[] { lo[0], lo[1], lo[2], hi[0], hi[1], hi[2] };
                s[axis] = at - t / 2;
                s[3 + axis] = at + t / 2;
                r[f] = s;
            }
            return r;
        }

        /// <summary>Draws the box; <paramref name="condition"/> gives each face's look
        /// (by <see cref="Choices.Faces"/> order).</summary>
        public void Show(double[] lo, double[] hi, Func<string, string> condition)
        {
            Hide();
            Problem = null;
            try
            {
                if (!(app.GetModeler() is IModeler modeler)) { Problem = "no modeler"; return; }
                var slabs = Slabs(lo, hi);
                for (int f = 0; f < 6; f++)
                {
                    double[] s = slabs[f];
                    var dims = new[]
                    {
                        (s[0] + s[3]) / 2, (s[1] + s[4]) / 2, s[2],  // the centre of the bottom face
                        0.0, 0.0, 1.0,                                 // along +z
                        s[3] - s[0], s[4] - s[1], s[5] - s[2],         // x, y, z sizes
                    };
                    if (!(modeler.CreateBodyFromBox3(dims) is IBody2 body)) { Problem = "no box made"; continue; }
                    double[] look = Look(condition(Choices.Faces[f]));
                    body.MaterialPropertyValues2 = new[] { look[0], look[1], look[2], 0.5, 0.8, 0.2, 0.3, look[3], 0.0 };
                    int colour = (int)(look[0] * 255) | (int)(look[1] * 255) << 8 | (int)(look[2] * 255) << 16;
                    int r = body.Display3(doc, colour, (int)swTempBodySelectOptions_e.swTempBodySelectOptionNone);
                    if (r != 0) { Problem = $"not shown ({r})"; continue; }
                    shown.Add(body);
                }
                doc.GraphicsRedraw2();
            }
            catch (Exception ex) { Problem = ex.Message; }
        }

        public void Hide()
        {
            foreach (IBody2 b in shown)
                try { b.Hide(doc); } catch (Exception) { }
            bool any = shown.Count > 0;
            shown.Clear();
            if (any) try { doc.GraphicsRedraw2(); } catch (Exception) { }
        }

        public void Dispose() => Hide();
    }
}
