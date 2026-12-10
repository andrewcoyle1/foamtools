using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// Where a document's studies live and the foamtools commands for each step, beside the
    /// document: <c>&lt;folder&gt;\&lt;document&gt;.foamtools\&lt;configuration&gt;\</c> holds
    /// export\ (geometry solidworks: the configuration's bodies, shared by its studies) and
    /// the configuration's first study: geometry\ (checked STLs, metres, facts.json), the
    /// choices, the config, cases\ and results.json. More studies of the configuration (as
    /// Flow Simulation's projects: a variant, cloned from one) each have the same files in
    /// studies\&lt;variant&gt;\ (their own geometry\: the bodies left out differ). The one the
    /// tab, the tree and the pane work on is the active one (<c>active_study.txt</c>).
    /// Nothing here talks to SOLIDWORKS, so it can be checked without it (check\).
    /// </summary>
    public sealed class Study
    {
        public string Document { get; }       // full path of the part or assembly
        public string Configuration { get; }  // SOLIDWORKS configuration name
        public string Variant { get; }        // null: the configuration's first study
        public string ConfigurationFolder { get; }
        public string Folder { get; }
        public string Name { get; }            // case name: document_configuration[_variant]

        public Study(string document, string configuration, string variant = null)
        {
            if (string.IsNullOrEmpty(document))
                throw new ArgumentException("save the document first: a study lives beside it");
            Document = document;
            Configuration = configuration ?? "";
            Variant = string.IsNullOrEmpty(variant) ? null : Slug(variant);
            string stem = Path.GetFileNameWithoutExtension(document);
            string conf = Slug(Configuration.Length > 0 ? Configuration : "default");
            ConfigurationFolder = Path.Combine(Path.GetDirectoryName(document), stem + ".foamtools", conf);
            Folder = Variant == null ? ConfigurationFolder : Path.Combine(ConfigurationFolder, StudiesDir, Variant);
            Name = Slug(stem + "_" + conf + (Variant == null ? "" : "_" + Variant));
        }

        const string StudiesDir = "studies";
        const string ActiveFile = "active_study.txt";

        public string ExportDir => Path.Combine(ConfigurationFolder, "export");
        /// <summary>The export folder as the commands (run in <see cref="Folder"/>) give it.</summary>
        string ExportArg => Variant == null ? "export" : Path.Combine("..", "..", "export");
        public string GeometryDir => Path.Combine(Folder, "geometry");
        public string Config => Path.Combine(Folder, Name + ".yaml");
        public string CasesDir => Path.Combine(Folder, "cases");

        /// <summary>The case folder build writes: cases\&lt;name: in the config&gt;.</summary>
        public string Case => Path.Combine(CasesDir, ConfigName() ?? Name);

        /// <summary>A case name foam-remote.sh accepts ([A-Za-z0-9_.-]), lower case.</summary>
        public static string Slug(string s)
        {
            string t = Regex.Replace((s ?? "").ToLowerInvariant(), "[^a-z0-9_.-]+", "_").Trim('_', '.', '-');
            return t.Length > 0 ? t : "study";
        }

        /// <summary>The config's top-level <c>name:</c>, if the file has one.</summary>
        public string ConfigName()
        {
            if (!File.Exists(Config)) return null;
            foreach (string line in File.ReadAllLines(Config, Encoding.UTF8))
            {
                Match m = Regex.Match(line, @"^name:\s*['""]?([A-Za-z0-9_.-]+)");
                if (m.Success) return m.Groups[1].Value;
            }
            return null;
        }

        // --- the configuration's studies ---------------------------------------------

        /// <summary>The study the tab, the tree and the pane work on: the one
        /// active_study.txt names, if it's there, else the first.</summary>
        public static Study Active(string document, string configuration)
        {
            var first = new Study(document, configuration);
            string file = Path.Combine(first.ConfigurationFolder, ActiveFile);
            if (!File.Exists(file)) return first;
            string v = Slug(File.ReadAllText(file, Encoding.UTF8).Trim());
            if (v.Length == 0) return first;
            var s = new Study(document, configuration, v);
            return Directory.Exists(s.Folder) ? s : first;
        }

        /// <summary>The configuration's studies: the first, then the variants by name.</summary>
        public List<Study> All()
        {
            var list = new List<Study> { new Study(Document, Configuration) };
            string dir = Path.Combine(ConfigurationFolder, StudiesDir);
            if (Directory.Exists(dir))
                foreach (string d in Directory.GetDirectories(dir).OrderBy(x => x, StringComparer.OrdinalIgnoreCase))
                {
                    string v = Path.GetFileName(d);
                    if (v == Slug(v)) list.Add(new Study(Document, Configuration, v));
                }
            return list;
        }

        public bool IsActive => Active(Document, Configuration).Folder == Folder;

        public void MakeActive()
        {
            Directory.CreateDirectory(ConfigurationFolder);
            File.WriteAllText(Path.Combine(ConfigurationFolder, ActiveFile), (Variant ?? "") + "\n", new UTF8Encoding(false));
        }

        /// <summary>The study's name as the tree shows it: its title, else its folder's
        /// (the first study: the configuration's).</summary>
        public string Title()
        {
            try
            {
                string t = File.Exists(ChoicesPath) ? Choices.Load(ChoicesPath).Title : null;
                if (!string.IsNullOrWhiteSpace(t)) return t.Trim();
            }
            catch (Exception) { /* a damaged file: the folder's name will do */ }
            return Variant ?? (Configuration.Length > 0 ? Configuration : "default");
        }

        /// <summary>A new study of the configuration with this one's choices (Flow
        /// Simulation's Clone Project), titled <paramref name="title"/>; no config yet: it
        /// is rendered from the shared export (Apply). Its folder name comes from the title
        /// (numbered if taken).</summary>
        public Study Clone(string title)
        {
            if (string.IsNullOrWhiteSpace(title)) throw new ArgumentException("give the new study a name");
            string v = Slug(title);
            var taken = new HashSet<string>(All().Select(x => x.Variant ?? ""), StringComparer.OrdinalIgnoreCase);
            string pick = v;
            for (int i = 2; taken.Contains(pick) || Directory.Exists(new Study(Document, Configuration, pick).Folder); i++)
                pick = v + "_" + i;
            var s = new Study(Document, Configuration, pick);
            Directory.CreateDirectory(s.Folder);
            var c = LoadChoices();
            c.Title = title.Trim();
            c.Save(s.ChoicesPath);
            return s;
        }

        /// <summary>Renames the study as the tree shows it (its folder and case keep their
        /// names: a case on the run host is found by them).</summary>
        public void Rename(string title)
        {
            if (string.IsNullOrWhiteSpace(title)) throw new ArgumentException("give the study a name");
            var c = LoadChoices();
            c.Title = title.Trim();
            c.Save(ChoicesPath);
        }

        /// <summary>A variant's folder, to the Recycle Bin (the first study stays: the
        /// configuration's export lives beside it). The first study becomes active if this
        /// one was.</summary>
        public void Delete()
        {
            if (Variant == null) throw new InvalidOperationException("the configuration's first study can't be deleted");
            bool wasActive = IsActive;
            if (Directory.Exists(Folder))
                Microsoft.VisualBasic.FileIO.FileSystem.DeleteDirectory(Folder,
                    Microsoft.VisualBasic.FileIO.UIOption.OnlyErrorDialogs,
                    Microsoft.VisualBasic.FileIO.RecycleOption.SendToRecycleBin);
            if (wasActive) new Study(Document, Configuration).MakeActive();
        }

        // --- the commands, run with the study folder as the working folder ----------

        /// <summary>geometry solidworks wants an empty folder: an earlier export is kept
        /// as export.previous (the one before that is dropped), as push and pull do.</summary>
        public void SetAsidePreviousExport()
        {
            if (!Directory.Exists(ExportDir)) return;
            string previous = ExportDir + ".previous";
            if (Directory.Exists(previous)) DeleteTree(previous);
            Directory.Move(ExportDir, previous);
        }

        /// <summary>Directory.Delete(path, true), after clearing ReadOnly: OneDrive marks its
        /// folders ReadOnly, and RemoveDirectory refuses those ("Access to the path ... is
        /// denied" once the files inside were gone).</summary>
        public static void DeleteTree(string path)
        {
            var root = new DirectoryInfo(path);
            foreach (FileSystemInfo f in root.EnumerateFileSystemInfos("*", SearchOption.AllDirectories).Concat(new[] { root }))
            {
                if ((f.Attributes & FileAttributes.ReadOnly) != 0) f.Attributes &= ~FileAttributes.ReadOnly;
            }
            Directory.Delete(path, true);
        }

        public string[] Export() =>
            Configuration.Length > 0
                ? new[] { "geometry", "solidworks", ExportArg, "--configuration", Configuration }
                : new[] { "geometry", "solidworks", ExportArg };

        /// <summary>Checked STLs into geometry\ and the config rendered from the choices
        /// (import replaces the config, keeping the old one as .yaml.previous). Bodies left
        /// out are in the choices; so are gravity and ambient.</summary>
        public string[] Apply() => new[]
        {
            "geometry", "import", ExportArg, "--out", "geometry",
            "--config", Name + ".yaml", "--choices", Name + ".choices.json",
        };

        public string ChoicesPath => Path.Combine(Folder, Name + ".choices.json");
        public string FactsPath => Path.Combine(GeometryDir, "facts.json");
        public string ManifestPath => Path.Combine(ExportDir, "cad_export.json");

        /// <summary>The choices, or new ones: gravity, ambient and the bodies left out as the
        /// 0.1 pane kept them in its settings (<paramref name="old"/>: key -> value).</summary>
        public Choices LoadChoices(IDictionary<string, string> old = null)
        {
            if (File.Exists(ChoicesPath)) return Choices.Load(ChoicesPath);
            var c = new Choices();
            if (old != null)
            {
                if (old.TryGetValue("gravity", out string g) && IsGravity(g)) c.Gravity = g.Trim().ToLowerInvariant();
                if (old.TryGetValue("ambient_degc", out string a)
                    && double.TryParse(a, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out double t))
                    c.AmbientDegC = t;
                if (old.TryGetValue("skip:" + Folder, out string skip)) c.Exclude = Names(skip).ToList();
            }
            return c;
        }

        public Facts LoadFacts() => Facts.Load(FactsPath, ManifestPath);

        /// <summary>For a new draft: the config becomes &lt;name&gt;.yaml.previous (the one
        /// before that is dropped).</summary>
        public void SetAsideConfig()
        {
            if (!File.Exists(Config)) return;
            string previous = Config + ".previous";
            if (File.Exists(previous))
            {
                File.SetAttributes(previous, File.GetAttributes(previous) & ~FileAttributes.ReadOnly);
                File.Delete(previous);
            }
            File.Move(Config, previous);
        }

        /// <summary>Body names from "a, b c": commas or spaces between them.</summary>
        public static string[] Names(string text) =>
            (text ?? "").Split(new[] { ',', ' ', ';' }, StringSplitOptions.RemoveEmptyEntries);

        public string[] Check() => new[] { "check", Name + ".yaml" };
        public string[] Build() => new[] { "build", Name + ".yaml", "--out", "cases", "--overwrite" };
        /// <summary>The run host (a name in ~/.foamtools.yaml), or null: its default.</summary>
        public string Host { get; set; }

        public string[] Push() => OnHost("push", CaseArg);
        public string[] Run(bool clean) => clean ? OnHost("run", CaseArg, "--clean") : OnHost("run", CaseArg);
        public string[] Status() => OnHost("status", CaseArg);
        public string[] Pull() => OnHost("pull", CaseArg);

        string[] OnHost(params string[] args) =>
            string.IsNullOrEmpty(Host) ? args : args.Concat(new[] { "--host", Host }).ToArray();
        public string[] Results() => new[] { "results", CaseArg, "--json", "results.json" };
        /// <summary>The pulled case in ParaView (0.9.0): every region, last time, T in °C.</summary>
        public string[] Paraview() => new[] { "paraview", CaseArg };

        /// <summary>The study's HTML report (Flow Simulation's Report), into the study's folder.</summary>
        public string[] Report() => new[] { "report", CaseArg, "--choices", ChoicesPath, "--out", "report.html" };

        public string ReportPath => Path.Combine(Folder, "report.html");
        public string ResultsPath => Path.Combine(Folder, "results.json");

        public string CaseArg => Path.Combine("cases", ConfigName() ?? Name);

        /// <summary>A gravity direction as the draft takes it: -y, +z, ...</summary>
        public static bool IsGravity(string g) => Regex.IsMatch(g ?? "", "^[+-]?[xyz]$");
    }
}
