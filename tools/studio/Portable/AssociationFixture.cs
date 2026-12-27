// Compiled only for the command-line regression. Never writes to Software\Classes.
using Microsoft.Win32;
using System;
using System.IO;

namespace SSStudioPortable
{
    internal static class AssociationFixture
    {
        static void Require(bool condition, string message)
        {
            if (!condition) throw new InvalidDataException(message);
        }

        static void Reject(Action test)
        {
            try { test(); } catch (InvalidOperationException) { return; }
            throw new Exception("Unexpectedly replaced a foreign association.");
        }

        static string Read(RegistryKey root, string key)
        {
            using (var item = root.OpenSubKey(key)) return item == null ? null : (string)item.GetValue("");
        }

        [STAThread]
        static int Main()
        {
            string path = @"Software\SSRTOS-Entry-Test-" + Guid.NewGuid().ToString("N");
            const string app = @"D:\测试目录 01\SSStudio.exe", moved = @"D:\Tools & Apps\SSStudio.exe";
            const string command = @"SSRTOS.Project.1\shell\open\command";
            try {
                using (var root = Registry.CurrentUser.CreateSubKey(path)) {
                    Reject(() => Association.Update(root, root, "Another.Project", app, false));
                    Require(root.SubKeyCount == 0, "wrote a handler despite UserChoice");
                    using (var alt = root.CreateSubKey(".ssrtos")) alt.SetValue("", "Other");
                    Reject(() => Association.Update(root, root, null, app, false));
                    Require(Read(root, ".ssrtos") == "Other" && root.SubKeyCount == 1, "foreign default changed");
                    root.DeleteSubKey(".ssrtos");
                    using (var other = root.CreateSubKey(".toml")) other.SetValue("", "Editor");
                    Association.Update(root, root, null, app, false);
                    Association.Update(root, root, null, app, false);
                    Require(Read(root, ".ssrtos") == "SSRTOS.Project.1" &&
                            Read(root, command) == "\"" + app + "\" \"%1\"", "incorrect file association");
                    Association.Update(root, root, "SSRTOS.Project.1", moved, false);
                    Reject(() => Association.Update(root, root, null, app, true));
                    Require(Read(root, command) == "\"" + moved + "\" \"%1\"", "relocation failed");
                    using (var key = root.OpenSubKey(command, true)) key.SetValue("", "Keep me");
                    Reject(() => Association.Update(root, root, null, moved, true));
                    Reject(() => Association.Update(root, root, null, app, false));
                    Require(Read(root, command) == "Keep me", "overwrote a modified handler");
                    using (var key = root.OpenSubKey(command, true)) key.SetValue("", "\"" + moved + "\" \"%1\"");
                    using (var key = root.OpenSubKey(".ssrtos", true)) key.SetValue("Unrelated", "Keep me");
                    Association.Update(root, root, null, moved, true);
                    Association.Update(root, root, null, moved, true);
                    Require(Read(root, ".ssrtos") == null && Read(root, ".toml") == "Editor" &&
                            root.SubKeyCount == 2, "incomplete or excessive removal");
                    using (var key = root.OpenSubKey(".ssrtos"))
                        Require((string)key.GetValue("Unrelated") == "Keep me", "deleted unrelated values");
                }
                return 0;
            } catch (Exception ex) {
                Console.Error.WriteLine(ex.Message);
                return 1;
            } finally {
                Registry.CurrentUser.DeleteSubKeyTree(path, false);
            }
        }
    }
}
