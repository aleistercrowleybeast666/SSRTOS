using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;

namespace SSStudio
{
    internal static class ProjectEntry
    {
        public const string StartPage = "structure";

        // A marker is data, never a file to execute or a link to another folder.
        private static void CheckMarker(string path)
        {
            var file = new FileInfo(path);
            if ((file.Attributes & FileAttributes.ReparsePoint) == 0 && file.Length <= 64) {
                byte[] bytes = File.ReadAllBytes(path);
                foreach (string ending in new[] {"\n", "\r\n", ""})
                    if (bytes.SequenceEqual(Encoding.ASCII.GetBytes("SSRTOS project v1" + ending))) return;
            }
            throw new InvalidDataException("无效的 .ssrtos 工程文件。请检查文件，或直接选择同目录的 system.toml。\nInvalid .ssrtos file. Check the marker or open system.toml in the project folder.");
        }

        public static string Resolve(string path)
        {
            if (string.IsNullOrWhiteSpace(path)) throw new ArgumentException("请选择工程。 / Select a project.");
            path = Path.GetFullPath(path);
            if (!Directory.Exists(path)) {
                if (!File.Exists(path)) throw new FileNotFoundException("找不到工程文件。 / Project file not found.", path);
                var name = Path.GetFileName(path);
                var ignoreCase = StringComparison.OrdinalIgnoreCase;
                if (Path.GetExtension(path).Equals(".ssrtos", ignoreCase)) CheckMarker(path);
                else if (!name.Equals("hardware.toml", ignoreCase) && !name.Equals("system.toml", ignoreCase))
                    throw new InvalidDataException("请选择 .ssrtos、hardware.toml 或 system.toml。\nSelect .ssrtos, hardware.toml or system.toml.");
                path = Path.GetDirectoryName(path);
            }
            foreach (var file in new[] {"hardware.toml", "system.toml"})
                if (!File.Exists(Path.Combine(path, file))) throw new InvalidDataException("缺少文件 / Missing file " + file);
            return path;
        }

        // Run the real editor read without creating WinForms or a WebView.
        public static int Check(string[] args)
        {
            using (var output = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false))) {
                try {
                    if (args.Length != 2) throw new ArgumentException("--check-project <project>");
                    string project = Resolve(args[1]);
                    var cli = new Cli(null);
                    var result = cli.Run(new List<string> {"editor", project}).GetAwaiter().GetResult();
                    if (!(bool)result["ok"]) {
                        output.WriteLine(cli.Json.Serialize(result));
                        return 1;
                    }
                    var snapshot = (Dictionary<string, object>)result["data"];
                    if (!snapshot.ContainsKey("model") || snapshot["model"] == null) {
                        object diagnostic;
                        snapshot.TryGetValue("diagnostic", out diagnostic);
                        output.WriteLine(cli.Json.Serialize(new {ok=false, page="toml", diagnostic=diagnostic}));
                        return 1;
                    }
                    output.WriteLine(cli.Json.Serialize(new {
                        ok=true, project=project, page=StartPage, sdk=cli.Sdk, revision=snapshot["revision"]
                    }));
                    return 0;
                } catch (Exception ex) {
                    output.WriteLine(new System.Web.Script.Serialization.JavaScriptSerializer().Serialize(
                        new {ok=false, message=ex.Message}));
                    return 1;
                }
            }
        }
    }
}
