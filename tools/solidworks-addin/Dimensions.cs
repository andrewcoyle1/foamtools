using System;
using System.Collections.Generic;
using System.Linq;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// Dimension parameters of a What If (Flow Simulation's Add Dimension Parameter), in
    /// SOLIDWORKS. UNTRIED in SOLIDWORKS (written 10 Dec 2026 without it running); every name
    /// below is from the installed interop (34.4.1.1011, by reflection) and its help:
    /// picking: ISelectionMgr.GetSelectedObjectCount2(Mark -1), GetSelectedObjectType3(1, -1)
    /// = swSelectType_e.swSelDIMENSIONS, GetSelectedObject6(1, -1) as IDisplayDimension,
    /// IDisplayDimension.GetDimension2(0) (the help's "Get Dimension Tolerance Example (C#)");
    /// IDimension.FullName ("D1@Sketch1@Part4.Part"), GetType() (swDimensionParamType_e:
    /// DoubleLinear, DoubleAngular), ReadOnly (a driven dimension), GetSystemValue3(
    /// swInConfigurationOpts_e.swThisConfiguration, null) (an array: metres or radians);
    /// setting: IModelDoc2.Parameter("D1@Sketch1") (the help: the fully qualified name,
    /// dimension@feature), IDimension.SetSystemValue3(value, swSetValueInConfiguration_e.
    /// swSetValue_InThisConfiguration, null) returning swSetValueReturnStatus_e, then
    /// IModelDoc2.EditRebuild3 (the help's "Change Dimension Example (C#)"; it rebuilds only
    /// the active document). Every value set is put back by <see cref="Restore"/>; nothing is
    /// saved (the document's save flag is set by the change, as by any edit).
    /// </summary>
    public sealed class Dimensions : IDimensions
    {
        readonly ISldWorks app;
        readonly Action<string> log;
        // the values before the first Set, per dimension: put back by Restore
        readonly Dictionary<string, double> original = new Dictionary<string, double>(StringComparer.Ordinal);
        readonly Dictionary<string, string> units = new Dictionary<string, string>(StringComparer.Ordinal);  // mm or deg
        string originalDoc;

        public Dimensions(ISldWorks app, Action<string> log)
        {
            this.app = app;
            this.log = log;
        }

        IModelDoc2 Active(out string problem)
        {
            problem = null;
            var doc = app.ActiveDoc as IModelDoc2;
            if (doc == null) problem = "no document is active";
            return doc;
        }

        public WhatIfParameter Picked(out string problem)
        {
            var doc = Active(out problem);
            if (doc == null) return null;
            var sm = doc.SelectionManager as ISelectionMgr;
            if (sm == null || sm.GetSelectedObjectCount2(-1) < 1)
            {
                problem = "Select a dimension in the graphics area first (double click a feature to show its dimensions, then click one).";
                return null;
            }
            if (sm.GetSelectedObjectType3(1, -1) != (int)swSelectType_e.swSelDIMENSIONS)
            {
                problem = "The selection isn't a dimension: click a dimension in the graphics area.";
                return null;
            }
            var display = sm.GetSelectedObject6(1, -1) as IDisplayDimension;
            var dim = display?.GetDimension2(0) as IDimension;
            if (dim == null) { problem = "SOLIDWORKS gave no dimension for the selection."; return null; }
            int type = dim.GetType();
            if (type != (int)swDimensionParamType_e.swDimensionParamTypeDoubleLinear && type != (int)swDimensionParamType_e.swDimensionParamTypeDoubleAngular)
            {
                problem = "Only lengths and angles can vary.";
                return null;
            }
            if (dim.ReadOnly) { problem = $"{dim.FullName} is a driven dimension: it can't be set."; return null; }
            bool angle = type == (int)swDimensionParamType_e.swDimensionParamTypeDoubleAngular;
            double? now = Value(dim);
            return new WhatIfParameter
            {
                Kind = WhatIfParameter.Dimension, Target = dim.FullName, Label = dim.FullName, DimUnit = angle ? "deg" : "mm",
                Current = now is double v ? (angle ? v * 180 / Math.PI : v * 1000) : (double?)null,
            };
        }

        /// <summary>The dimension's value in the active configuration, in system units (m, rad).</summary>
        static double? Value(IDimension dim)
        {
            object v = dim.GetSystemValue3((int)swInConfigurationOpts_e.swThisConfiguration, null);
            if (v is double[] a && a.Length > 0) return a[0];
            if (v is object[] o && o.Length > 0 && o[0] is double d) return d;
            return null;
        }

        /// <summary>The document's dimension of that full name: by dimension@feature (the help's
        /// form), else the full name; checked against the full name either way.</summary>
        static IDimension Find(IModelDoc2 doc, string fullName)
        {
            var parts = fullName.Split('@');
            var tries = new List<string>();
            if (parts.Length >= 2) tries.Add(parts[0] + "@" + parts[1]);
            tries.Add(fullName);
            foreach (string name in tries)
            {
                if (doc.Parameter(name) is IDimension d && d.FullName == fullName) return d;
            }
            return null;
        }

        public string Set(string document, IList<WhatIfParameter> dims, IList<double> values)
        {
            var doc = Active(out string problem);
            if (doc == null) return problem;
            if (!string.Equals(doc.GetPathName(), document, StringComparison.OrdinalIgnoreCase))
                return "the study's document isn't the active one: make it active and build again";
            if (originalDoc != null && !string.Equals(originalDoc, document, StringComparison.OrdinalIgnoreCase))
                return "dimensions of another document weren't put back yet";
            for (int i = 0; i < dims.Count; i++)
            {
                var p = dims[i];
                var dim = Find(doc, p.Target);
                if (dim == null) return $"no dimension {p.Target} in the document";
                if (!original.ContainsKey(p.Target))
                {
                    if (!(Value(dim) is double before)) return $"can't read {p.Target}";
                    original[p.Target] = before;
                    units[p.Target] = p.DimUnit;
                    originalDoc = document;
                }
                double system = p.DimUnit == "deg" ? values[i] * Math.PI / 180 : values[i] / 1000;
                int status = dim.SetSystemValue3(system, (int)swSetValueInConfiguration_e.swSetValue_InThisConfiguration, null);
                if (status != (int)swSetValueReturnStatus_e.swSetValue_Successful)
                    return $"{p.Target} = {Json.Number(values[i])} {p.UnitFor(null)}: SOLIDWORKS said {(swSetValueReturnStatus_e)status}";
            }
            if (!doc.EditRebuild3()) return "the model didn't rebuild with these values";
            return null;
        }

        /// <summary>A value to set by hand, in the dimension's own unit.</summary>
        string ByHand(string fullName)
        {
            double v = original[fullName];
            return units.TryGetValue(fullName, out string u) && u == "deg"
                ? $"{fullName} = {Json.Number(v * 180 / Math.PI)} deg"
                : $"{fullName} = {Json.Number(v * 1000)} mm";
        }

        /// <summary>Every dimension Set changed put back, each on its own: one that fails (a
        /// COM error, a status other than success) doesn't stop the others; the message lists
        /// those to set by hand. The ones put back are forgotten, the others kept for a retry.</summary>
        public string Restore()
        {
            if (original.Count == 0) return null;
            IModelDoc2 doc;
            string problem, path;
            try
            {
                doc = Active(out problem);
                path = doc?.GetPathName();
            }
            catch (Exception ex) { doc = null; path = null; problem = "SOLIDWORKS: " + ex.Message; }
            string all = string.Join(", ", original.Keys.Select(ByHand));
            if (doc == null) return $"{problem}; set them by hand: {all}";
            if (!string.Equals(path, originalDoc, StringComparison.OrdinalIgnoreCase))
                return $"the study's document isn't the active one; make it active and build again, or set them by hand: {all}";
            var failed = new List<string>();
            foreach (string name in original.Keys.ToList())
            {
                string why = null;
                try
                {
                    var dim = Find(doc, name);
                    if (dim == null) why = "not found";
                    else
                    {
                        int status = dim.SetSystemValue3(original[name], (int)swSetValueInConfiguration_e.swSetValue_InThisConfiguration, null);
                        if (status != (int)swSetValueReturnStatus_e.swSetValue_Successful) why = ((swSetValueReturnStatus_e)status).ToString();
                    }
                }
                catch (Exception ex) { why = ex.Message; }
                if (why != null) failed.Add($"{ByHand(name)} ({why})");
                else { original.Remove(name); units.Remove(name); }
            }
            bool rebuilt;
            try { rebuilt = doc.EditRebuild3(); }
            catch (Exception ex) { rebuilt = false; log?.Invoke("rebuild: " + ex.Message); }
            if (original.Count == 0) originalDoc = null;
            if (failed.Count > 0) return "not put back, set them by hand: " + string.Join(", ", failed) + (rebuilt ? "" : "; the model didn't rebuild");
            return rebuilt ? null : "put back, but the model didn't rebuild (Ctrl+Q)";
        }
    }
}
