// Compiled only by the offline host test. No entries in the real Programs,
// Uninstall, active SDK or SSStudio Settings folders are ever requested.
using Microsoft.Win32;
using System;
using System.IO;

namespace SSStudioSetup
{
    internal static class RegistrationFixture
    {
        [STAThread]
        static int Main(string[] args)
        {
            string key = @"Software\SSRTOS-Installer-Test-" + Guid.NewGuid().ToString("N");
            try {
                Kit.Require(args.Length == 3, "usage: fixture local SDK previous");
                string root = Kit.Destination(args[1]);
                string local = Kit.Destination(args[0]);
                string prior = Kit.Destination(args[2]);
                Kit.Require(!Directory.Exists(local), "test folder already exists");
                string menu = Path.Combine(local, "Programs");
                string active = Path.Combine(local, "SSRTOS", "active-sdk.txt");
                Directory.CreateDirectory(Path.GetDirectoryName(active));
                File.WriteAllText(active, prior + "\n");
                var registration = new Registration(local, menu, key);
                registration.Add(root);
                string link = Path.Combine(menu, Package.Id + ".lnk");
                Kit.Require(registration.Location() == root && File.Exists(link)
                    && File.ReadAllText(active).Trim() == root, "registration not active");
                using (var entry = Registry.CurrentUser.OpenSubKey(key + "\\" + Package.Id)) {
                    string maintenance = entry.GetValue("UninstallString").ToString().Trim('"');
                    Kit.Require(File.Exists(maintenance) && maintenance.StartsWith(local + "\\", StringComparison.Ordinal),
                                "maintenance location");
                }
                try {
                    registration.Prepare();
                    throw new Exception("duplicate registration accepted");
                } catch (InvalidDataException) {}
                registration.Remove(prior);
                Kit.Require(registration.Location() == root, "wrong build removed");
                registration.Remove(root);
                Kit.Require(registration.Location() == "" && !File.Exists(link)
                    && File.ReadAllText(active).Trim() == prior, "registration cleanup");
                registration.Add(root);
                File.WriteAllText(active, prior + "\n");
                registration.Remove(root);
                Kit.Require(File.ReadAllText(active).Trim() == prior, "later pointer changed");
                return 0;
            } catch (Exception ex) {
                Console.Error.WriteLine(ex.ToString());
                return 1;
            } finally {
                Registry.CurrentUser.DeleteSubKey(key + "\\" + Package.Id, false);
                Registry.CurrentUser.DeleteSubKey(key, false);
            }
        }
    }
}
