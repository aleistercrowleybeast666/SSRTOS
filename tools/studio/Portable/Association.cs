using System;
using System.Runtime.InteropServices;
using Microsoft.Win32;

namespace SSStudioPortable
{
    internal static class Association
    {
        const string Ext = ".ssrtos", Id = "SSRTOS.Project.1";
        const string Owner = "SSStudioPath";

        [DllImport("shell32.dll")]
        static extern void SHChangeNotify(int action, uint flags, IntPtr first, IntPtr second);

        static string Read(RegistryKey root, string key, string name)
        {
            using (var k = root.OpenSubKey(key)) {
                if (k == null) return null;
                var obj = k.GetValue(name, null, RegistryValueOptions.DoNotExpandEnvironmentNames);
                if (obj == null) return null;
                if (k.GetValueKind(name) != RegistryValueKind.String) throw Conflict();
                return (string)obj;
            }
        }

        static void Write(RegistryKey root, string key, string name, string value)
        {
            if (value != null) {
                using (var k = root.CreateSubKey(key)) k.SetValue(name, value, RegistryValueKind.String);
            } else {
                using (var k = root.OpenSubKey(key, true)) if (k != null) k.DeleteValue(name, false);
            }
        }

        static void Prune(RegistryKey root)
        {
            foreach (string key in new[] {Ext, Id + @"\shell\open\command", Id + @"\shell\open",
                                           Id + @"\shell", Id + @"\DefaultIcon", Id}) {
                using (var k = root.OpenSubKey(key))
                    if (k == null || k.ValueCount != 0 || k.SubKeyCount != 0) continue;
                root.DeleteSubKey(key, false);
            }
        }

        static InvalidOperationException Conflict()
        {
            return new InvalidOperationException("已有其他文件关联，请在 Windows 默认应用中检查 .ssrtos。\nAnother association is active. Check .ssrtos in Windows Default apps.");
        }

        // Register the handler before pointing the extension at it. On removal
        // withdraw the extension first. Never edit Explorer's UserChoice.
        static string[,] Values(string path)
        {
            return new[,] {
                {Id, Owner, path},
                {Id, "", "SSRTOS Project"},
                {Id + @"\DefaultIcon", "", "\"" + path + "\",0"},
                {Id + @"\shell", "", "open"},
                {Id + @"\shell\open\command", "", "\"" + path + "\" \"%1\""},
                {Ext, "", Id}
            };
        }

        internal static void Update(RegistryKey classes, RegistryKey merged, string choice, string path, bool remove)
        {
            string old = Read(classes, Id, Owner);
            if (remove && old == null) return;
            if (remove && !String.Equals(path, old, StringComparison.OrdinalIgnoreCase)) throw Conflict();
            if (!remove && !String.IsNullOrEmpty(choice) &&
                !String.Equals(choice, Id, StringComparison.OrdinalIgnoreCase)) throw Conflict();
            if (old == null) {
                using (var key = merged.OpenSubKey(Id)) if (key != null) throw Conflict();
            }
            var before = Values(old);
            var after = Values(path);
            int count = before.GetLength(0);
            for (int i = 0; i < count; i++) {
                string key = before[i, 0], name = before[i, 1];
                string expected = old == null ? null : before[i, 2];
                if (Read(classes, key, name) != expected || Read(merged, key, name) != expected) throw Conflict();
            }
            if (!remove && old == path) return;
            int done = 0;
            try {
                for (; done < count; done++) {
                    int i = remove ? count - 1 - done : done;
                    Write(classes, after[i, 0], after[i, 1], remove ? null : after[i, 2]);
                }
            } catch {
                while (done > 0) {
                    --done;
                    int i = remove ? count - 1 - done : done;
                    Write(classes, before[i, 0], before[i, 1], old == null ? null : before[i, 2]);
                }
                if (old == null) Prune(classes);
                throw;
            }
            if (remove) Prune(classes);
        }

        public static void Apply(string path, bool remove)
        {
            string choice = remove ? null : Read(Registry.CurrentUser,
                @"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.ssrtos\UserChoice", "ProgId");
            using (var classes = Registry.CurrentUser.OpenSubKey(@"Software\Classes", true))
                Update(classes, Registry.ClassesRoot, choice, path, remove);
            SHChangeNotify(0x08000000, 0, IntPtr.Zero, IntPtr.Zero);
        }
    }
}
