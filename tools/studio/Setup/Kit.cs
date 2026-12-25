// MIT. The build supplies a fixed archive and manifest digest. The same
// deletion policy runs in Setup --remove and in per-user maintenance.
using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;

namespace SSStudioSetup
{
    internal static class Kit
    {
        internal sealed class FileRecord
        {
            public string sha256 { get; set; }
            public long bytes { get; set; }
        }
        internal sealed class Manifest
        {
            public string git { get; set; }
            public Dictionary<string, FileRecord> files { get; set; }
        }

        internal static void Require(bool valid, string message)
        {
            if (!valid) throw new InvalidDataException(message);
        }

        internal static Stream Resource(string name)
        {
            Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
            Require(s != null, "Missing installer resource " + name);
            return s;
        }

        internal static string Digest(Stream stream)
        {
            using (var hash = SHA256.Create())
                return BitConverter.ToString(hash.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
        }

        internal static string HashFile(string name)
        {
            using (var stream = File.OpenRead(name)) return Digest(stream);
        }

        internal static void CheckPath(string path)
        {
            string parent = path;
            for (;;) {
                try {
                    var flags = File.GetAttributes(parent);
                    Require((flags & FileAttributes.ReparsePoint) == 0,
                        "不支持重定向目录或链接 / Link or redirected directory: " + parent);
                } catch (FileNotFoundException) {
                } catch (DirectoryNotFoundException) {}
                parent = Path.GetDirectoryName(parent);
                if (String.IsNullOrEmpty(parent)) break;
            }
        }

        internal static string Destination(string raw)
        {
            Require(!String.IsNullOrWhiteSpace(raw) && raw.Length >= 4 &&
                    Char.IsLetter(raw[0]) && raw[1] == ':' && raw[2] == '\\',
                "请选择本地绝对路径 / Choose an absolute local folder.");
            string path = Path.GetFullPath(raw.TrimEnd('\\'));
            Require(path.Length >= 4 && path.Length + Package.MaxPath + 35 < 248 &&
                    String.Equals(path, raw.TrimEnd('\\'), StringComparison.OrdinalIgnoreCase),
                "目录过长或不规范 / Choose a shorter, normalized path.");
            Require(new DriveInfo(path.Substring(0, 3)).DriveType == DriveType.Fixed,
                "请选择固定磁盘 / Choose a fixed drive.");
            CheckPath(path);
            return path;
        }

        internal static string Member(string root, string name)
        {
            Require(!String.IsNullOrEmpty(name) && name.IndexOfAny(new[]{'\\',':','\0'}) < 0 &&
                name.Split('/').All(s => s.Length > 0 && !s.EndsWith(".") && !s.EndsWith(" ")),
                "Invalid kit member " + name);
            string dest = Path.GetFullPath(Path.Combine(root, name.Replace('/', '\\')));
            Require(dest.StartsWith(root + "\\", StringComparison.OrdinalIgnoreCase),
                    "Invalid kit destination " + name);
            return dest;
        }

        internal static Dictionary<string, FileRecord> Receipt()
        {
            using (var body = Resource("receipt")) {
                Require(Digest(body) == Package.ManifestHash, "安装清单已损坏 / Damaged installation receipt.");
                body.Position = 0;
                using (var reader = new StreamReader(body, new UTF8Encoding(false, true))) {
                    var parser = new JavaScriptSerializer { MaxJsonLength = 8 * 1024 * 1024 };
                    Manifest info = parser.Deserialize<Manifest>(reader.ReadToEnd());
                    Require(info.git == Package.Revision && info.files.Count == Package.Count &&
                        info.files.ContainsKey("LICENSE") && info.files.ContainsKey("THIRD_PARTY.md") &&
                        info.files.ContainsKey("project-sdk.json") && info.files.ContainsKey("dist/SSStudio.exe") &&
                        info.files.ContainsKey("dist/ss.exe"), "Wrong SSRTOS SDK identity");
                    info.files.Add("manifest.json", new FileRecord { sha256 = Package.ManifestHash, bytes = body.Length });
                    return info.files;
                }
            }
        }

        // Reject changed or redirected SDK files before deleting any file.
        // Untracked files and nonempty directories always remain in place.
        internal static string[] Audit(string root)
        {
            var checks = Receipt();
            var paths = new List<string>();
            foreach (var file in checks) {
                string path = Member(root, file.Key);
                CheckPath(path);
                Require(File.Exists(path) && new FileInfo(path).Length == file.Value.bytes &&
                    HashFile(path) == file.Value.sha256,
                    "文件缺失或已修改，保留安装目录 / Missing or modified file, preserving installation: " + file.Key);
                paths.Add(path);
            }
            return paths.ToArray();
        }

        private static void RemoveEmpty(string path)
        {
            if (Directory.Exists(path) && !Directory.EnumerateFileSystemEntries(path).Any())
                Directory.Delete(path, false);
        }

        internal static void Remove(string root, IEnumerable<string> names)
        {
            var directories = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (string file in names) {
                Require(file.StartsWith(root + "\\", StringComparison.OrdinalIgnoreCase), "Unexpected path.");
                CheckPath(file);
                File.Delete(file);
                for (string dir = Path.GetDirectoryName(file); dir.Length > root.Length; dir = Path.GetDirectoryName(dir))
                    directories.Add(dir);
            }
            foreach (string dir in directories.OrderByDescending(d => d.Length)) RemoveEmpty(dir);
            RemoveEmpty(root);
        }

#if INSTALL
        internal static void VerifyPayload()
        {
            using (var compressed = Resource("kit")) {
                Require(Digest(compressed) == Package.ArchiveHash, "安装内容校验失败 / Corrupt installation archive.");
                Require(Receipt().Count == Package.Count + 1, "Invalid manifest size.");
            }
        }

        internal static void Install(string root, Action<int> progress)
        {
            VerifyPayload();
            Require(!Directory.Exists(root) && !File.Exists(root),
                    "请指定尚不存在的目录 / Select a new destination. No existing folders will be overwritten.");
            string parent = Path.GetDirectoryName(root);
            Directory.CreateDirectory(parent);
            string stage = Path.Combine(parent, "ss-" + Guid.NewGuid().ToString("N"));
            var written = new List<string>();
            var expected = Receipt();
            Directory.CreateDirectory(stage);
            try {
                using (var compressed = Resource("kit"))
                using (var archive = new ZipArchive(compressed, ZipArchiveMode.Read)) {
                    Require(archive.Entries.Count == expected.Count, "Unexpected archive size.");
                    foreach (var entry in archive.Entries) {
                        Require(entry.FullName.StartsWith(Package.Prefix, StringComparison.Ordinal), "Unexpected archive root.");
                        string name = entry.FullName.Substring(Package.Prefix.Length);
                        FileRecord file;
                        Require(expected.TryGetValue(name, out file) && entry.Length == file.bytes,
                            "Unexpected or changed file " + name);
                        string target = Member(stage, name);
                        Directory.CreateDirectory(Path.GetDirectoryName(target));
                        CheckPath(target);
                        using (var output = new FileStream(target, FileMode.CreateNew, FileAccess.Write))
                        using (var input = entry.Open()) {
                            written.Add(target);
                            input.CopyTo(output);
                        }
                        expected.Remove(name);
                        if ((written.Count % 24) == 0) progress(80 * written.Count / archive.Entries.Count);
                    }
                }
                Require(expected.Count == 0, "Incomplete archive.");
                progress(81);
                Audit(stage);
                progress(98);
                CheckPath(root);
                Directory.Move(stage, root);
            } finally {
                if (Directory.Exists(stage)) Remove(stage, written);
            }
        }
#endif
    }
}
