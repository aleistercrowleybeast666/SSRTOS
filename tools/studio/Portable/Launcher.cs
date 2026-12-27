using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows.Forms;

namespace SSStudioPortable
{
    internal static class Launcher
    {
        // Normalise before switching working directories. The launch contract has
        // zero or one absolute Windows path. No shell and no option forwarding.
        internal static string Argument(string input)
        {
            if (String.IsNullOrWhiteSpace(input) || input.StartsWith("--", StringComparison.Ordinal) ||
                input.IndexOf('"') >= 0) throw new ArgumentException("SSStudio.exe [project]");
            string path = Path.GetFullPath(input);
            // Backslashes immediately preceding the closing quote must be doubled.
            return "\"" + path + new string('\\', path.Length - path.TrimEnd('\\').Length) + "\"";
        }

        private static int Run(string[] args, bool check, bool associate, bool remove)
        {
            string self = System.Reflection.Assembly.GetExecutingAssembly().Location;
            string sdk = Path.Combine(Path.GetDirectoryName(self), "sdk");
            string desktop = Path.Combine(sdk, @"dist\SSStudio.exe");
            if (remove || associate) {
                if (args.Length != 1) throw new ArgumentException("SSStudio.exe --associate | --unassociate");
            } else if (check ? args.Length != 2 : args.Length > 1) {
                throw new ArgumentException("SSStudio.exe [project]");
            }
            if (!remove) {
                foreach (string file in new[] {desktop, Path.Combine(sdk, @"dist\ss.exe"),
                           Path.Combine(sdk, @"dist\web\index.html"), Path.Combine(sdk, @"arch\arm\entry.S")})
                    if (!File.Exists(file))
                        throw new FileNotFoundException("请完整解压 SSStudio，保留同目录的 sdk 文件夹。\nExtract the complete SSStudio folder including sdk.");
            }
            if (associate || remove) {
                Association.Apply(self, remove);
                return 0;
            }
            string argument = args.Length == 0 ? "" : Argument(args[args.Length-1]);
            var start = new ProcessStartInfo {
                FileName = desktop, WorkingDirectory = Path.GetDirectoryName(desktop),
                Arguments = check ? "--check-project " + argument : argument,
                UseShellExecute = false, RedirectStandardOutput = check,
                StandardOutputEncoding = check ? new UTF8Encoding(false) : null,
                CreateNoWindow = check
            };
            using (var process = Process.Start(start)) {
                if (process == null) throw new IOException("SSStudio 启动失败。 / Failed to start SSStudio.");
                if (!check) return 0;
                string result = process.StandardOutput.ReadToEnd();
                process.WaitForExit();
                using (var writer = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)))
                    writer.Write(result);
                return process.ExitCode;
            }
        }

        [STAThread]
        public static int Main(string[] args)
        {
            string op = args.FirstOrDefault();
            bool check = op == "--check-project", add = op == "--associate", remove = op == "--unassociate";
            try {
                return Run(args, check, add, remove);
            } catch (Exception ex) {
                if (check || add || remove) {
                    using (var writer = new StreamWriter(Console.OpenStandardError(), new UTF8Encoding(false)))
                        writer.WriteLine(ex.Message);
                } else MessageBox.Show(ex.Message, "SSStudio", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
        }
    }
}
