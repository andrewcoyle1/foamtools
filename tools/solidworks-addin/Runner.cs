using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// Runs one foamtools command at a time as a separate process (the CLI does the work;
    /// the add-in only shows it), streaming its output lines. No SOLIDWORKS here.
    /// </summary>
    public sealed class Runner
    {
        Process process;

        public bool Busy => process != null && !process.HasExited;

        /// <summary>Starts <paramref name="exe"/> <paramref name="args"/> in
        /// <paramref name="folder"/>. <paramref name="line"/> gets each output line (on a
        /// worker thread), <paramref name="done"/> the exit code.</summary>
        public void Start(string exe, IEnumerable<string> args, string folder,
                          Action<string> line, Action<int> done)
        {
            if (Busy) throw new InvalidOperationException("a command is still running");
            var info = new ProcessStartInfo(exe, Join(args))
            {
                WorkingDirectory = folder,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8,
            };
            // Plain output for a text box: UTF-8, no colours, a fixed width for tables.
            info.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            info.EnvironmentVariables["PYTHONUTF8"] = "1";
            info.EnvironmentVariables["NO_COLOR"] = "1";
            info.EnvironmentVariables["COLUMNS"] = "110";
            var p = new Process { StartInfo = info, EnableRaisingEvents = true };
            p.OutputDataReceived += (s, e) => { if (e.Data != null) line(e.Data); };
            p.ErrorDataReceived += (s, e) => { if (e.Data != null) line(e.Data); };
            p.Exited += (s, e) =>
            {
                p.WaitForExit();  // the output events have all fired after this
                done(p.ExitCode);
            };
            p.Start();
            p.BeginOutputReadLine();
            p.BeginErrorReadLine();
            process = p;
        }

        /// <summary>Stops the command and what it started (the venv's foamtools.exe starts
        /// python, which may start ssh): taskkill /T, as Process.Kill on .NET Framework
        /// stops only the one process. A job already started on the run host carries on.</summary>
        public void Stop()
        {
            if (!Busy) return;
            try
            {
                using (var k = Process.Start(new ProcessStartInfo("taskkill", $"/T /F /PID {process.Id}")
                       { UseShellExecute = false, CreateNoWindow = true }))
                    k.WaitForExit(10000);
            }
            catch (Exception) { /* gone already */ }
        }

        /// <summary>Runs a short command to its end (at most <paramref name="timeoutMs"/>) and
        /// returns its exit code (-1: timed out) and output lines.</summary>
        public static int Capture(string exe, IEnumerable<string> args, string folder, int timeoutMs, out List<string> lines)
        {
            var got = new List<string>();
            var info = new ProcessStartInfo(exe, Join(args))
            {
                WorkingDirectory = folder, UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardOutput = true, RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
            };
            info.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            info.EnvironmentVariables["PYTHONUTF8"] = "1";
            info.EnvironmentVariables["NO_COLOR"] = "1";
            using (var p = new Process { StartInfo = info })
            {
                p.OutputDataReceived += (s, e) => { if (e.Data != null) lock (got) got.Add(e.Data); };
                p.ErrorDataReceived += (s, e) => { if (e.Data != null) lock (got) got.Add(e.Data); };
                p.Start();
                p.BeginOutputReadLine();
                p.BeginErrorReadLine();
                if (!p.WaitForExit(timeoutMs))
                {
                    try { p.Kill(); } catch (Exception) { }
                    lines = got;
                    return -1;
                }
                p.WaitForExit();
                lines = got;
                return p.ExitCode;
            }
        }

        /// <summary>A command line as the C runtime splits it (CommandLineToArgvW rules):
        /// quotes around arguments with spaces or quotes; backslashes before a quote doubled.</summary>
        public static string Join(IEnumerable<string> args) => string.Join(" ", args.Select(Quote));

        public static string Quote(string a)
        {
            if (a.Length > 0 && a.IndexOfAny(new[] { ' ', '\t', '"' }) < 0) return a;
            var sb = new StringBuilder("\"");
            int slashes = 0;
            foreach (char c in a)
            {
                if (c == '\\') { slashes++; continue; }
                if (c == '"') { sb.Append('\\', 2 * slashes + 1); slashes = 0; sb.Append('"'); continue; }
                sb.Append('\\', slashes); slashes = 0; sb.Append(c);
            }
            sb.Append('\\', 2 * slashes).Append('"');
            return sb.ToString();
        }

        /// <summary>foamtools.exe: the one set in the pane, else the first on PATH.</summary>
        public static string FindFoamtools(string configured)
        {
            if (!string.IsNullOrWhiteSpace(configured) && File.Exists(configured)) return configured;
            foreach (string dir in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';'))
            {
                try
                {
                    string exe = Path.Combine(dir.Trim().Trim('"'), "foamtools.exe");
                    if (File.Exists(exe)) return exe;
                }
                catch (ArgumentException) { /* a malformed PATH entry */ }
            }
            return null;
        }
    }

    /// <summary>The pane's settings, one <c>key=value</c> per line in
    /// %APPDATA%\foamtools\solidworks-addin.txt.</summary>
    public static class Settings
    {
        static string FilePath => Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
            "foamtools", "solidworks-addin.txt");

        public static Dictionary<string, string> Load()
        {
            var d = new Dictionary<string, string>();
            try
            {
                foreach (string line in File.ReadAllLines(FilePath, Encoding.UTF8))
                {
                    int i = line.IndexOf('=');
                    if (i > 0) d[line.Substring(0, i).Trim()] = line.Substring(i + 1).Trim();
                }
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            return d;
        }

        public static void Save(Dictionary<string, string> d)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(FilePath));
            File.WriteAllText(FilePath,
                string.Concat(d.OrderBy(kv => kv.Key).Select(kv => kv.Key + "=" + kv.Value + "\n")),
                new UTF8Encoding(false));
        }
    }
}
