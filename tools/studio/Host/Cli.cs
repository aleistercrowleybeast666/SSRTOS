using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace SSStudio
{
    internal sealed class Cli
    {
        public readonly string Sdk;
        public readonly string FileName;
        public readonly string Cache;
        public readonly JavaScriptSerializer Json = new JavaScriptSerializer {
            MaxJsonLength = 33554432, RecursionLimit = 128
        };
        private readonly SemaphoreSlim serial = new SemaphoreSlim(1, 1);
        private readonly string tools;
        private Process active;
        public Action<string> Output;

        public Cli(string sdk)
        {
            string home = AppDomain.CurrentDomain.BaseDirectory;
            string candidate = sdk ?? Environment.GetEnvironmentVariable("SSRTOS_SDK");
            if (string.IsNullOrWhiteSpace(candidate)) {
                var dir = new DirectoryInfo(home);
                while (dir != null && !File.Exists(Path.Combine(dir.FullName, "arch/arm/entry.S"))) dir = dir.Parent;
                if (dir != null) candidate = dir.FullName;
            }
            if (string.IsNullOrWhiteSpace(candidate) || !File.Exists(Path.Combine(candidate, "arch/arm/entry.S")))
                throw new InvalidOperationException("找不到完整 SDK。请设置 SSRTOS_SDK 或将 SSStudio 放在 SDK 的 dist 目录。\nSDK missing. Set SSRTOS_SDK or place SSStudio in the SDK dist directory.");
            Sdk = Path.GetFullPath(candidate);
            foreach (string name in new[] { Path.Combine(home, "ss.exe"), Path.Combine(Sdk, "dist/ss.exe"),
                       Path.Combine(Sdk, "target/debug/ss.exe"), Path.Combine(Sdk, "target/release/ss.exe") }) {
                if (File.Exists(name)) { FileName = name; break; }
            }
            if (FileName == null) throw new FileNotFoundException("找不到 ss.exe。请先构建或安装命令行工具。\nBuild or install ss.exe first.");
            tools = Environment.GetEnvironmentVariable("SS_TOOLS") ?? @"D:\Tools\Environment";
            Cache = Environment.GetEnvironmentVariable("SSRTOS_STUDIO_DATA") ??
                    (Directory.Exists(tools) ? Path.Combine(tools, "SSRTOS-Cache") :
                     Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "SSRTOS"));
            Directory.CreateDirectory(Path.Combine(Cache, "tmp"));
        }

        // Windows argument quoting, including backslashes before closing quotes.
        private static string Quote(string value)
        {
            if (value.IndexOf('\0') >= 0) throw new InvalidDataException("Invalid argument");
            var s = new StringBuilder("\"");
            int slashes = 0;
            foreach (char c in value) {
                if (c == '\\') { slashes++; continue; }
                s.Append('\\', c == '"' ? 2 * slashes + 1 : slashes);
                s.Append(c);
                slashes = 0;
            }
            return s.Append('\\', slashes * 2).Append('"').ToString();
        }

        private void Configure(ProcessStartInfo start)
        {
            var env = start.EnvironmentVariables;
            env["SSRTOS_SDK"] = Sdk;
            env["TEMP"] = env["TMP"] = Path.Combine(Cache, "tmp");
            var bins = new List<string>();
            foreach (string sub in new[] { "Rust/cargo/bin", "Lean/4.19.0/bin", "ArmGNU/14.3-rel1/bin",
                    "OpenOCD/20250710-0.12.0/bin", "ZephyrSDK/zephyr-sdk-1.0.1/hosttools/qemu" }) {
                string path = Path.Combine(tools, sub);
                if (Directory.Exists(path)) bins.Add(Path.GetFullPath(path));
            }
            if (Directory.Exists(Path.Combine(tools, "Rust/rustup"))) {
                env["CARGO_HOME"] = Path.Combine(tools, "Rust/cargo");
                env["RUSTUP_HOME"] = Path.Combine(tools, "Rust/rustup");
            }
            bins.Add(env["PATH"] ?? "");
            env["PATH"] = string.Join(";", bins);
        }

        private async Task ReadStream(StreamReader input)
        {
            var buffer = new char[2048];
            int n;
            while ((n = await input.ReadAsync(buffer, 0, buffer.Length)) != 0) {
                if (Output != null) Output(new string(buffer, 0, n));
            }
        }

        public async Task<Dictionary<string,object>> Run(List<string> args, object input = null, bool streaming = false)
        {
            if (!streaming) args.Add("--json");
            var start = new ProcessStartInfo {
                FileName = FileName, Arguments = string.Join(" ", args.ConvertAll(Quote)),
                WorkingDirectory = Sdk, UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardInput = true, RedirectStandardError = true, RedirectStandardOutput = true,
                StandardOutputEncoding = new UTF8Encoding(false), StandardErrorEncoding = new UTF8Encoding(false)
            };
            Configure(start);
            await serial.WaitAsync();
            try {
                using (var child = new Process { StartInfo = start }) {
                    if (!child.Start()) throw new IOException("无法启动 / Failed to start ss.exe");
                    active = child;
                    var stdout = streaming ? null : child.StandardOutput.ReadToEndAsync();
                    var stderr = streaming ? null : child.StandardError.ReadToEndAsync();
                    var first = streaming ? ReadStream(child.StandardOutput) : Task.FromResult(0);
                    var second = streaming ? ReadStream(child.StandardError) : Task.FromResult(0);
                    if (input != null) {
                        byte[] body = new UTF8Encoding(false).GetBytes(Json.Serialize(input));
                        await child.StandardInput.BaseStream.WriteAsync(body, 0, body.Length);
                    }
                    child.StandardInput.Close();
                    await Task.Run(() => child.WaitForExit());
                    if (streaming) {
                        await Task.WhenAll(first, second);
                        return new Dictionary<string, object> {
                            {"ok", child.ExitCode == 0}, {"message", "会话结束 / Exit code " + child.ExitCode},
                            {"data", new { status = child.ExitCode, output = "" }}
                        };
                    }
                    string output = await stdout;
                    string error = await stderr;
                    if (string.IsNullOrWhiteSpace(output)) throw new IOException("CLI 无返回值 / No CLI output " + error);
                    var result = Json.Deserialize<Dictionary<string,object>>(output);
                    if (child.ExitCode != 0 && result.ContainsKey("ok") && (bool)result["ok"])
                        throw new IOException("CLI 返回状态不一致。 / Inconsistent CLI exit status.");
                    return result;
                }
            } finally {
                active = null;
                serial.Release();
            }
        }

        public bool Running { get { return active != null; } }
        public void Cancel()
        {
            var child = active;
            if (child == null || child.HasExited) return;
            using (var killer = Process.Start(new ProcessStartInfo {
                FileName = Path.Combine(Environment.SystemDirectory, "taskkill.exe"),
                Arguments = "/T /F /PID " + child.Id,
                CreateNoWindow = true, UseShellExecute = false
            })) { if (killer != null) killer.WaitForExit(3000); }
        }
    }
}
