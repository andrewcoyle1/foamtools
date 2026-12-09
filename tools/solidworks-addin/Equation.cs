using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.RegularExpressions;

namespace Foamtools.SolidWorksAddin
{
    /// <summary>
    /// An equation goal's expression (Flow Simulation's equation goals), evaluated from the
    /// outputs in SI (temperatures in K, heat in W): numbers, output names, + - * / ^,
    /// parentheses, min(a, b, ...), max(...), abs(x), and sum(...) whose arguments may be
    /// globs (sum(Q_lid_to_*) adds every output the glob matches). A name with spaces (an
    /// earlier equation goal's) goes in braces: {Lid Q total}. No SOLIDWORKS here.
    /// </summary>
    public sealed class Equation
    {
        readonly string text;
        readonly Func<string, List<double>> lookup;
        bool syntaxOnly;
        int pos;

        Equation(string text, Func<string, List<double>> lookup)
        {
            this.text = text;
            this.lookup = lookup;
        }

        /// <summary>The value, or NaN with <paramref name="error"/> saying why.</summary>
        /// <param name="lookup">The values a name (or a glob) stands for.</param>
        public static double Evaluate(string expression, Func<string, List<double>> lookup, out string error)
        {
            error = null;
            var e = new Equation(expression ?? "", lookup);
            try
            {
                double v = e.Sum();
                e.Space();
                if (e.pos < e.text.Length) throw e.Fail($"unexpected '{e.text[e.pos]}'");
                if (!e.syntaxOnly && (double.IsNaN(v) || double.IsInfinity(v))) throw e.Fail("not a finite number (a division by 0?)");
                return v;
            }
            catch (FormatException ex)
            {
                error = ex.Message;
                return double.NaN;
            }
        }

        /// <summary>Whether it is an expression at all (any name stands for one value).</summary>
        public static bool Parses(string expression, out string error)
        {
            error = null;
            var e = new Equation(expression ?? "", n => new List<double> { 1.0 }) { syntaxOnly = true };
            try
            {
                e.Sum();
                e.Space();
                if (e.pos < e.text.Length) throw e.Fail($"unexpected '{e.text[e.pos]}'");
                return true;
            }
            catch (FormatException ex)
            {
                error = ex.Message;
                return false;
            }
        }

        /// <summary>The names (and globs) an expression uses, for checking it before a run.</summary>
        public static List<string> Names(string expression)
        {
            var names = new List<string>();
            foreach (Match m in Regex.Matches(expression ?? "", @"\{([^}]*)\}|(?<![A-Za-z0-9_.*?])([*?]*[A-Za-z_][A-Za-z0-9_*?]*)(\s*\()?"))
            {
                if (m.Groups[1].Success) names.Add(m.Groups[1].Value.Trim());
                else if (!m.Groups[3].Success) names.Add(m.Groups[2].Value);
            }
            return names.Distinct().ToList();
        }

        FormatException Fail(string why) => new FormatException($"{why} at {pos + 1} in \"{text}\"");

        void Space()
        {
            while (pos < text.Length && char.IsWhiteSpace(text[pos])) pos++;
        }

        bool Eat(char c)
        {
            Space();
            if (pos < text.Length && text[pos] == c) { pos++; return true; }
            return false;
        }

        double Sum()
        {
            double v = Product();
            while (true)
            {
                if (Eat('+')) v += Product();
                else if (Eat('-')) v -= Product();
                else return v;
            }
        }

        double Product()
        {
            double v = Unary();
            while (true)
            {
                if (Eat('*')) v *= Unary();
                else if (Eat('/')) v /= Unary();
                else return v;
            }
        }

        // a sign binds looser than a power: -a^2 = -(a^2); 2^-1 = 0.5
        double Unary()
        {
            if (Eat('-')) return -Unary();
            if (Eat('+')) return Unary();
            return Power();
        }

        double Power()
        {
            double v = Primary();
            return Eat('^') ? Math.Pow(v, Unary()) : v;  // right to left: 2^3^2 = 2^9
        }

        double Primary()
        {
            Space();
            if (pos >= text.Length) throw Fail("something missing");
            if (Eat('('))
            {
                double v = Sum();
                if (!Eat(')')) throw Fail("')' missing");
                return v;
            }
            char c = text[pos];
            if (char.IsDigit(c) || c == '.')
            {
                var m = Regex.Match(text.Substring(pos), @"^(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?");
                pos += m.Length;
                return double.Parse(m.Value, CultureInfo.InvariantCulture);
            }
            string name = Name();
            if (name == null) throw Fail($"unexpected '{c}'");
            if (Eat('(')) return Function(name);
            return One(name);
        }

        /// <summary>A bare name (letters, digits, _, and * ? for globs) or {any name}; null if none.</summary>
        string Name()
        {
            Space();
            if (pos < text.Length && text[pos] == '{')
            {
                int end = text.IndexOf('}', pos);
                if (end < 0) throw Fail("'}' missing");
                string n = text.Substring(pos + 1, end - pos - 1).Trim();
                pos = end + 1;
                return n;
            }
            // a letter or _ somewhere first: a lone * is the operator
            var m = Regex.Match(text.Substring(pos), @"^[*?]*[A-Za-z_][A-Za-z0-9_*?]*");
            if (!m.Success) return null;
            pos += m.Length;
            return m.Value;
        }

        double One(string name)
        {
            var values = lookup(name);
            if (values == null || values.Count == 0) throw Fail($"no output {name}");
            if (values.Count > 1) throw Fail($"{name} matches {values.Count} outputs (sum(...) adds them)");
            return values[0];
        }

        double Function(string name)
        {
            var args = new List<double>();
            string f = name.ToLowerInvariant();
            if (!Eat(')'))
            {
                do
                {
                    int start = pos;
                    if (f == "sum")
                    {
                        // a bare name or glob on its own: every output it matches
                        string n = Name();
                        if (n != null && (Peek(',') || Peek(')')))
                        {
                            var values = lookup(n);
                            if (values == null || values.Count == 0) throw Fail($"no output {n}");
                            args.AddRange(values);
                            continue;
                        }
                        pos = start;
                    }
                    args.Add(Sum());
                } while (Eat(','));
                if (!Eat(')')) throw Fail("')' missing");
            }
            switch (f)
            {
                case "sum": return args.Sum();
                case "min": if (args.Count == 0) throw Fail("min() of nothing"); return args.Min();
                case "max": if (args.Count == 0) throw Fail("max() of nothing"); return args.Max();
                case "abs": if (args.Count != 1) throw Fail("abs() takes one value"); return Math.Abs(args[0]);
                default: throw Fail($"no function {name} (sum, min, max, abs)");
            }
        }

        bool Peek(char c)
        {
            Space();
            return pos < text.Length && text[pos] == c;
        }
    }
}
