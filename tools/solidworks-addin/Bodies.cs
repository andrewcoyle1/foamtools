using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// SOLIDWORKS bodies and their exported names. The export (foamtools geometry
    /// solidworks) recorded each body's SOLIDWORKS name (IBody2.Name) and its component's
    /// (IComponent2.Name2, empty in a part) beside the name it gave the body, so a picked
    /// body maps back without guessing (Facts.NameOf).
    ///
    /// API (checked in the installed interop 34.4.1.1011 and help): IPartDoc.GetBodies2(
    /// swSolidBody 0, VisibleOnly); IAssemblyDoc.GetComponents(TopLevelOnly);
    /// IComponent2.GetBodies3(BodyType, out BodiesInfo), Name2; ISelectionMgr
    /// GetSelectedObjectCount2(Mark), GetSelectedObject6(Index, Mark),
    /// GetSelectedObjectsComponent4(Index, Mark), CreateSelectData; ISelectData.Mark;
    /// IModelDocExtension.MultiSelect2(Objects, Append, Data), as the help's "Select
    /// Multiple Objects for Selection Boxes" example fills a box by its mark. The array is of
    /// DispatchWrapper: an object[] reaches SOLIDWORKS as variants it ignores (0 selected,
    /// bodies and faces alike; tried against SOLIDWORKS 2026 SP4.1, 9 Dec 2026), the help's
    /// C# example passes a typed Face2[], and one array here mixes bodies and faces.
    ///
    /// Faces (radiative surfaces per face): IFace2 GetBody, GetArea (m²), GetBox (6
    /// doubles), GetTessTriangles(NoConversion) (9 floats a triangle, metres),
    /// GetClosestPointOn(X, Y, Z) (x, y, z, u, v); a component's point into assembly space
    /// as the help's "Transform Point from Component Space to Assembly Space" example:
    /// ISldWorks.GetMathUtility, IMathUtility.CreatePoint, IMathPoint.MultiplyTransform(
    /// IComponent2.Transform2), ArrayData. All checked in interop 34.4.1.1011 and the help.
    /// </summary>
    public static class Bodies
    {
        public struct Found
        {
            public IBody2 Body;
            public string Occurrence;  // the component's Name2; "" in a part
        }

        /// <summary>Every solid body of the document, with its component.</summary>
        public static List<Found> All(IModelDoc2 doc)
        {
            var list = new List<Found>();
            int type = doc.GetType();
            if (type == (int)swDocumentTypes_e.swDocPART)
            {
                if (((IPartDoc)doc).GetBodies2((int)swBodyType_e.swSolidBody, false) is object[] bodies)
                    list.AddRange(bodies.OfType<IBody2>().Select(b => new Found { Body = b, Occurrence = "" }));
            }
            else if (type == (int)swDocumentTypes_e.swDocASSEMBLY)
            {
                if (((IAssemblyDoc)doc).GetComponents(false) is object[] comps)
                {
                    foreach (IComponent2 comp in comps.OfType<IComponent2>())
                    {
                        object got = comp.GetBodies3((int)swBodyType_e.swSolidBody, out object info);
                        if (got is object[] bodies)
                            list.AddRange(bodies.OfType<IBody2>().Select(b => new Found { Body = b, Occurrence = comp.Name2 ?? "" }));
                    }
                }
            }
            return list;
        }

        /// <summary>The bodies whose exported names are <paramref name="names"/>.</summary>
        public static List<IBody2> Find(IModelDoc2 doc, Facts facts, IEnumerable<string> names)
        {
            var wanted = new HashSet<string>(names);
            var found = new List<IBody2>();
            foreach (Found f in All(doc))
            {
                string name = facts.NameOf(f.Body.Name, f.Occurrence);
                if (name != null && wanted.Contains(name)) found.Add(f.Body);
            }
            return found;
        }

        /// <summary>Selects <paramref name="bodies"/>, marked for a selection box (mark 0:
        /// a plain selection, as a click in the tree makes).</summary>
        public static void Select(IModelDoc2 doc, IList<IBody2> bodies, int mark, bool append)
        {
            if (!append) doc.ClearSelection2(true);
            if (bodies.Count == 0) return;
            var sm = (ISelectionMgr)doc.SelectionManager;
            var data = sm.CreateSelectData();
            data.Mark = mark;
            doc.Extension.MultiSelect2(Wrapped(bodies.Cast<object>()), true, data);
        }

        /// <summary>A point inside the face: the middle of its largest display triangle,
        /// put onto the face (a point on an edge would sit on two faces).</summary>
        static double[] PointOn(IFace2 face)
        {
            double[] p = null;
            var t = Doubles(face.GetTessTriangles(true));
            double best = -1;
            for (int k = 0; t != null && k + 9 <= t.Length; k += 9)
            {
                double ux = t[k + 3] - t[k], uy = t[k + 4] - t[k + 1], uz = t[k + 5] - t[k + 2];
                double vx = t[k + 6] - t[k], vy = t[k + 7] - t[k + 1], vz = t[k + 8] - t[k + 2];
                double cx = uy * vz - uz * vy, cy = uz * vx - ux * vz, cz = ux * vy - uy * vx;
                double a = cx * cx + cy * cy + cz * cz;
                if (a > best)
                {
                    best = a;
                    p = new[] { (t[k] + t[k + 3] + t[k + 6]) / 3, (t[k + 1] + t[k + 4] + t[k + 7]) / 3, (t[k + 2] + t[k + 5] + t[k + 8]) / 3 };
                }
            }
            if (p == null)
            {
                var box = Doubles(face.GetBox());
                if (box == null || box.Length < 6) return null;
                p = new[] { (box[0] + box[3]) / 2, (box[1] + box[4]) / 2, (box[2] + box[5]) / 2 };
            }
            var on = Doubles(face.GetClosestPointOn(p[0], p[1], p[2]));
            return on != null && on.Length >= 3 ? new[] { on[0], on[1], on[2] } : p;
        }

        static double[] Doubles(object v)
        {
            if (v is double[] d) return d;
            if (v is float[] f) return f.Select(x => (double)x).ToArray();
            if (v is object[] o) return o.Select(x => Convert.ToDouble(x, System.Globalization.CultureInfo.InvariantCulture)).ToArray();
            return null;
        }

        /// <summary>The face as the choices record it (see <see cref="FaceChoice"/>), or null
        /// with the body's SOLIDWORKS name in <paramref name="unknown"/> if the export
        /// doesn't hold its body.</summary>
        public static FaceChoice Describe(ISldWorks app, IFace2 face, IComponent2 comp, Facts facts, out string unknown)
        {
            unknown = null;
            var body = face.GetBody() as IBody2;
            string occ = comp?.Name2 ?? "";
            string name = body == null ? null : facts.NameOf(body.Name, occ);
            double[] p = name == null ? null : PointOn(face);
            if (name == null || p == null)
            {
                unknown = (occ.Length > 0 ? occ + "/" : "") + (body?.Name ?? "a face");
                return null;
            }
            var fc = new FaceChoice { Body = name, AreaM2 = face.GetArea(), PointM = p };
            if (comp != null && comp.Transform2 is MathTransform xf && app?.GetMathUtility() is IMathUtility mu
                && mu.CreatePoint(p) is IMathPoint mp && mp.MultiplyTransform(xf) is IMathPoint moved
                && Doubles(moved.ArrayData) is double[] q && q.Length >= 3)
                fc.PointAltM = new[] { q[0], q[1], q[2] };
            return fc;
        }

        /// <summary>The SOLIDWORKS faces the choices name: on the body with that exported
        /// name, the face nearest the point (either one) with the same area to 1 %.</summary>
        public static List<IFace2> FindFaces(IModelDoc2 doc, Facts facts, IEnumerable<FaceChoice> faces)
        {
            var found = new List<IFace2>();
            var all = All(doc);
            foreach (FaceChoice fc in faces)
            {
                IFace2 best = null;
                double bestD = double.MaxValue;
                foreach (Found f in all.Where(x => facts.NameOf(x.Body.Name, x.Occurrence) == fc.Body))
                {
                    if (!(f.Body.GetFaces() is object[] fs)) continue;
                    foreach (IFace2 face in fs.OfType<IFace2>())
                    {
                        if (Math.Abs(face.GetArea() / fc.AreaM2 - 1) > 0.01) continue;
                        foreach (double[] p in new[] { fc.PointM, fc.PointAltM }.Where(x => x != null))
                        {
                            var on = Doubles(face.GetClosestPointOn(p[0], p[1], p[2]));
                            if (on == null || on.Length < 3) continue;
                            double d = Math.Sqrt(Enumerable.Range(0, 3).Sum(i => (on[i] - p[i]) * (on[i] - p[i])));
                            if (d < bestD) { bestD = d; best = face; }
                        }
                    }
                }
                if (best != null && bestD < 1e-4) found.Add(best);
            }
            return found;
        }

        /// <summary>Selects objects (bodies, faces), marked for a selection box.</summary>
        public static void SelectObjects(IModelDoc2 doc, IList<object> objects, int mark, bool append)
        {
            if (!append) doc.ClearSelection2(true);
            if (objects.Count == 0) return;
            var sm = (ISelectionMgr)doc.SelectionManager;
            var data = sm.CreateSelectData();
            data.Mark = mark;
            doc.Extension.MultiSelect2(Wrapped(objects), true, data);
        }

        /// <summary>COM objects as MultiSelect2 takes them (see the class notes).</summary>
        public static DispatchWrapper[] Wrapped(IEnumerable<object> objects) =>
            objects.Where(x => x != null).Select(x => new DispatchWrapper(x)).ToArray();

        /// <summary>The selected faces with <paramref name="mark"/> (-1: every selection),
        /// as the choices record them; faces of bodies the export doesn't hold in
        /// <paramref name="unknown"/>.</summary>
        public static List<FaceChoice> SelectedFaces(ISldWorks app, IModelDoc2 doc, int mark, Facts facts, out List<string> unknown)
        {
            var list = new List<FaceChoice>();
            unknown = new List<string>();
            var sm = (ISelectionMgr)doc.SelectionManager;
            int n = sm.GetSelectedObjectCount2(mark);
            for (int i = 1; i <= n; i++)
            {
                if (!(sm.GetSelectedObject6(i, mark) is IFace2 face)) continue;
                var fc = Describe(app, face, sm.GetSelectedObjectsComponent4(i, mark) as IComponent2, facts, out string u);
                if (fc == null) { if (!unknown.Contains(u)) unknown.Add(u); }
                else if (!list.Any(x => x.Same(fc))) list.Add(fc);
            }
            return list;
        }

        /// <summary>The selected faces themselves (to put back into a page's box).</summary>
        public static List<object> SelectedFaceObjects(IModelDoc2 doc)
        {
            var list = new List<object>();
            var sm = (ISelectionMgr)doc.SelectionManager;
            int n = sm.GetSelectedObjectCount2(-1);
            for (int i = 1; i <= n; i++)
                if (sm.GetSelectedObject6(i, -1) is IFace2 face) list.Add(face);
            return list;
        }

        /// <summary>The exported names of the selected bodies with <paramref name="mark"/>
        /// (-1: every selection), and the SOLIDWORKS names of bodies the export doesn't hold.</summary>
        public static List<string> Selected(IModelDoc2 doc, int mark, Facts facts, out List<string> unknown)
        {
            var names = new List<string>();
            unknown = new List<string>();
            var sm = (ISelectionMgr)doc.SelectionManager;
            int n = sm.GetSelectedObjectCount2(mark);
            for (int i = 1; i <= n; i++)
            {
                if (!(sm.GetSelectedObject6(i, mark) is IBody2 body)) continue;
                string occ = (sm.GetSelectedObjectsComponent4(i, mark) as IComponent2)?.Name2 ?? "";
                string name = facts.NameOf(body.Name, occ);
                if (name == null) unknown.Add(occ.Length > 0 ? occ + "/" + body.Name : body.Name);
                else if (!names.Contains(name)) names.Add(name);
            }
            return names;
        }
    }
}
