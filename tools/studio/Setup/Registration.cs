using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32;

namespace SSStudioSetup
{
    // Each build registers a separate per-user installation. The CLI and
    // VS Code pointer changes only after all payload checks have succeeded.
    internal sealed class Registration
    {
        readonly string key, shortcut, active, maintenance;
        static readonly UTF8Encoding Text = new UTF8Encoding(false);

        internal Registration(string local, string menu, string uninstall)
        {
            string state = Path.Combine(local, "SSRTOS");
            active = Path.Combine(state, "active-sdk.txt");
#if INSTALL
            using (var expected = Kit.Resource("maintenance"))
                maintenance = Path.Combine(state, "Maintenance", Package.Id + "-" + Kit.Digest(expected).Substring(0,12) + ".exe");
#else
            maintenance = System.Reflection.Assembly.GetExecutingAssembly().Location;
#endif
            key = uninstall + "\\" + Package.Id;
            shortcut = Path.Combine(menu, Package.Id + ".lnk");
        }

        internal static Registration User()
        {
            return new Registration(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                Environment.GetFolderPath(Environment.SpecialFolder.Programs),
                @"Software\Microsoft\Windows\CurrentVersion\Uninstall");
        }

        void SetPointer(string value)
        {
            string temp = active + "." + Guid.NewGuid().ToString("N");
            try {
                File.WriteAllText(temp, value + "\n", Text);
                if (File.Exists(active)) File.Replace(temp, active, null);
                else File.Move(temp, active);
            } finally {
                File.Delete(temp);
            }
        }

        internal string Location()
        {
            using (var app = Registry.CurrentUser.OpenSubKey(key))
                return app == null ? "" : app.GetValue("InstallLocation", "").ToString();
        }

#if INSTALL
        internal void Prepare()
        {
            foreach (string path in new [] { shortcut, active, maintenance }) Kit.CheckPath(path);
            using (var app = Registry.CurrentUser.OpenSubKey(key))
                Kit.Require(app == null && !File.Exists(shortcut),
                    "此版本已注册，请先卸载或改用便携包。 / This build is already registered. Use the portable kit or remove the previous installation.");
        }

        internal void Add(string root)
        {
            Prepare();
            string editor = Path.Combine(root, @"dist\SSStudio.exe");
            string prior = File.Exists(active) ? File.ReadAllText(active, Text).Trim() : "";
            Directory.CreateDirectory(Path.GetDirectoryName(maintenance));
            Directory.CreateDirectory(Path.GetDirectoryName(shortcut));
            // A maintenance executable can remain after self-uninstallation.
            // Reuse it only when it matches the exact embedded resource.
            using (var body = Kit.Resource("maintenance")) {
                if (!File.Exists(maintenance)) {
                    using (var target = new FileStream(maintenance, FileMode.CreateNew, FileAccess.Write))
                        body.CopyTo(target);
                    body.Position = 0;
                }
                Kit.Require(Kit.HashFile(maintenance) == Kit.Digest(body), "Different maintenance binary already exists.");
            }
            bool created = false;
            try {
                dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell", true));
                dynamic link = shell.CreateShortcut(shortcut);
                try {
                    link.TargetPath = editor;
                    link.WorkingDirectory = Path.GetDirectoryName(editor);
                    link.Description = Package.Title;
                    link.IconLocation = editor + ",0";
                    link.Save();
                } finally {
                    Marshal.FinalReleaseComObject(link);
                    Marshal.FinalReleaseComObject(shell);
                }
                using (var app = Registry.CurrentUser.CreateSubKey(key)) {
                    created = true;
                    app.SetValue("DisplayName", Package.Title);
                    app.SetValue("DisplayVersion", Package.Version);
                    app.SetValue("DisplayIcon", "\"" + editor + "\",0");
                    app.SetValue("Publisher", "SSRTOS Contributors");
                    app.SetValue("InstallLocation", root);
                    app.SetValue("UninstallString", "\"" + maintenance + "\"");
                    app.SetValue("NoModify", 1);
                    app.SetValue("NoRepair", 1);
                    app.SetValue("EstimatedSize", Package.KiB);
                    app.SetValue("LinkHash", Kit.HashFile(shortcut));
                    app.SetValue("PreviousSDK", prior);
                }
                SetPointer(root);
            } catch {
                if (created) Registry.CurrentUser.DeleteSubKey(key, false);
                if (File.Exists(shortcut)) File.Delete(shortcut);
                throw;
            }
        }
#endif

        internal void Remove(string root)
        {
            if (!String.Equals(Location(), root, StringComparison.OrdinalIgnoreCase)) return;
            Kit.CheckPath(active);
            Kit.CheckPath(shortcut);
            using (var app = Registry.CurrentUser.OpenSubKey(key)) {
                string prior = app.GetValue("PreviousSDK", "").ToString();
                if (File.Exists(active) && File.ReadAllText(active, Text).Trim() == root) {
                    if (prior.Length != 0 && File.Exists(Path.Combine(prior, "dist", "ss.exe"))) SetPointer(prior);
                    else File.Delete(active);
                }
                if (File.Exists(shortcut) && Kit.HashFile(shortcut) == app.GetValue("LinkHash", "").ToString())
                    File.Delete(shortcut);
            }
            Registry.CurrentUser.DeleteSubKey(key, false);
            if (!String.Equals(System.Reflection.Assembly.GetExecutingAssembly().Location, maintenance,
                                StringComparison.OrdinalIgnoreCase) && File.Exists(maintenance)) {
                Kit.CheckPath(maintenance);
                using (var expected = Kit.Resource("maintenance"))
                    if (Kit.Digest(expected) == Kit.HashFile(maintenance)) File.Delete(maintenance);
            }
        }
    }
}
