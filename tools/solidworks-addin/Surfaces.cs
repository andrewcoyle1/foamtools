using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Web.Script.Serialization;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// Radiative surfaces by name (Flow Simulation's Radiative Surfaces in its Engineering
    /// Database): the two pre-defined walls and the user's own, kept in
    /// %APPDATA%\foamtools\surfaces.json across studies. A study holds the ones its bodies
    /// use (the choices' `surfaces`), so it renders the same without the library. No
    /// SOLIDWORKS here (check\ tests it).
    /// </summary>
    public sealed class SurfaceLibrary
    {
        public const string Blackbody = "Blackbody wall";
        public const string Whitebody = "Whitebody wall";

        /// <summary>Pre-defined: grey diffuse, emits as a black body (ε 1) or reflects
        /// everything (ε 0).</summary>
        public static readonly SortedDictionary<string, double> PreDefined =
            new SortedDictionary<string, double>(StringComparer.Ordinal) { { Blackbody, 1.0 }, { Whitebody, 0.0 } };

        public static string DefaultPath => Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "foamtools", "surfaces.json");

        public readonly string FilePath;
        public SortedDictionary<string, double> User = new SortedDictionary<string, double>(StringComparer.Ordinal);

        public SurfaceLibrary(string path = null) { FilePath = path ?? DefaultPath; }

        /// <summary>The library; empty if there is no file yet (a damaged one is an error).</summary>
        public static SurfaceLibrary Load(string path = null)
        {
            var lib = new SurfaceLibrary(path);
            if (!File.Exists(lib.FilePath)) return lib;
            var d = Choices.Obj(new JavaScriptSerializer().DeserializeObject(File.ReadAllText(lib.FilePath, Encoding.UTF8)));
            if (!d.ContainsKey("foamtools_surfaces")) throw new InvalidDataException(lib.FilePath + ": not a foamtools surface library");
            foreach (var kv in Choices.Obj(d.TryGetValue("surfaces", out object s) ? s : null))
                if (Choices.Num(kv.Value) is double e && e >= 0 && e <= 1 && Valid(kv.Key)) lib.User[kv.Key] = e;
            return lib;
        }

        /// <summary>A name a surface can have: not empty, one line, no '#' (it ends a YAML
        /// comment, where the config names it).</summary>
        public static bool Valid(string name) =>
            !string.IsNullOrWhiteSpace(name) && name.Trim() == name && name.IndexOfAny(new[] { '\n', '\r', '#', '\t' }) < 0;

        /// <summary>Every surface known here: pre-defined, the user's, then the study's own
        /// (a study's value wins: it is what its config gets).</summary>
        public SortedDictionary<string, double> All(Choices study = null)
        {
            var all = new SortedDictionary<string, double>(User, StringComparer.Ordinal);
            foreach (var kv in PreDefined) all[kv.Key] = kv.Value;
            if (study != null) foreach (var kv in study.Surfaces) all[kv.Key] = kv.Value;
            return all;
        }

        /// <summary>Adds (or changes) one of the user's and writes the file.</summary>
        public void Save(string name, double emissivity)
        {
            if (!Valid(name)) throw new ArgumentException($"\"{name}\": a surface's name is one line, without '#'");
            if (PreDefined.ContainsKey(name)) throw new ArgumentException($"\"{name}\" is pre-defined");
            if (!(emissivity >= 0 && emissivity <= 1)) throw new ArgumentException("an emissivity is between 0 and 1");
            User[name] = emissivity;
            var d = new List<KeyValuePair<string, object>>
            {
                Choices.P("foamtools_surfaces", 1),
                Choices.P("surfaces", User.Select(kv => Choices.P(kv.Key, (object)kv.Value)).ToList()),
            };
            var sb = new StringBuilder();
            Json.Write(sb, d, 0);
            Directory.CreateDirectory(Path.GetDirectoryName(FilePath));
            string tmp = FilePath + ".tmp";
            File.WriteAllText(tmp, sb.Append('\n').ToString(), new UTF8Encoding(false));
            if (File.Exists(FilePath)) File.Replace(tmp, FilePath, null); else File.Move(tmp, FilePath);
        }
    }
}
