using System;
using System.IO;

namespace SSStudio
{
    internal sealed partial class Studio
    {
        private FileSystemWatcher configWatcher;

        private static bool ConfigName(string name)
        {
            return String.Equals(name, "system.toml", StringComparison.OrdinalIgnoreCase) ||
                   String.Equals(name, "hardware.toml", StringComparison.OrdinalIgnoreCase);
        }

        // The browser asks the CLI to read both files together. Do not read an
        // editor's temporary files, recurse into the SDK, or touch hardware.
        private void WatchProject()
        {
            if (configWatcher != null) {
                configWatcher.Dispose();
                configWatcher = null;
            }
            if (String.IsNullOrEmpty(project) || shuttingDown) return;
            try {
                var watcher = new FileSystemWatcher(project);
                configWatcher = watcher;
                watcher.SynchronizingObject = this;
                watcher.NotifyFilter = NotifyFilters.LastWrite | NotifyFilters.FileName | NotifyFilters.Size;
                FileSystemEventHandler change = (sender, e) => {
                    if (configWatcher == watcher && ConfigName(e.Name)) Post(new { @event = "changed" });
                };
                watcher.Created += change;
                watcher.Deleted += change;
                watcher.Changed += change;
                watcher.Renamed += (sender, e) => {
                    if (configWatcher == watcher && (ConfigName(e.Name) || ConfigName(e.OldName)))
                        Post(new { @event = "changed" });
                };
                watcher.Error += (sender, e) => {
                    if (configWatcher == watcher) Post(new { @event = "watch-unavailable" });
                };
                watcher.EnableRaisingEvents = true;
            } catch (Exception e) {
                if (!(e is IOException || e is UnauthorizedAccessException || e is ArgumentException ||
                      e is System.ComponentModel.Win32Exception || e is NotSupportedException)) throw;
                if (configWatcher != null) configWatcher.Dispose();
                configWatcher = null;
                Post(new { @event = "watch-unavailable" });
            }
        }
    }
}
