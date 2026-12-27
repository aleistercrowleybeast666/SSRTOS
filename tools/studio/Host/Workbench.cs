using System;
using System.Collections.Generic;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace SSStudio
{
    internal sealed partial class Studio
    {
        private string starterIoc;
        private string starterParent;
        private string vendorPack;
        private string fatSource, fatParent;
        private string upgradeSdk;

        private string Folder(string description)
        {
            using (var picker = new FolderBrowserDialog()) {
                picker.Description = description;
                return picker.ShowDialog(this) == DialogResult.OK ? picker.SelectedPath : null;
            }
        }

        // Only explicit, local host selections supply paths. No shell or
        // arbitrary command/flag arrays are accepted from web content.
        private async Task<Dictionary<string,object>> Workbench(string action,
                Dictionary<string,object> data, bool choose, bool apply)
        {
            var args = new List<string> {"studio",action};
            bool current = false;
            bool writable = false;
            string asset = null;
            switch (action) {
                case "tools": case "sdk-list": case "assess-chip":
                case "solve": case "check": case "chip-list": case "chip-inspect":
                    break;
                case "sdk-status": case "assess-project":
                    current = true;
                    break;
                case "install":
                    writable = true;
                    break;
                case "assess-ioc":
                    if (choose) {
                        using (var picker = new OpenFileDialog()) {
                            picker.Title = Localize("导入 STM32CubeMX 配置", "Import an STM32CubeMX project");
                            picker.Filter = "STM32CubeMX|*.ioc";
                            picker.RestoreDirectory = true;
                            if (picker.ShowDialog(this) != DialogResult.OK) return Result(null);
                            starterIoc = picker.FileName;
                            starterParent = null;
                        }
                    }
                    if (starterIoc == null) throw new InvalidOperationException(Localize("请先选择 IOC。","Choose an IOC file first."));
                    args.AddRange(new[] {"--ioc",starterIoc});
                    break;
                case "create":
                    writable = true;
                    if (starterIoc == null) throw new InvalidOperationException("Select the IOC first.");
                    if (!apply) starterParent = Folder(Localize("选择新工程的上级目录", "Choose a parent directory for the new project"));
                    if (starterParent == null) return Result(null);
                    args.AddRange(new[] {"--parent",starterParent,"--ioc",starterIoc});
                    break;
                case "create-card":
                    writable = true;
                    if (!apply) {
                        fatParent = null;
                        fatSource = Folder(Localize("选择 FatFs R0.12c 的 src 目录", "Choose the FatFs R0.12c src folder"));
                        if (fatSource != null)
                            fatParent = Folder(Localize("选择新工程的上级目录", "Choose a parent directory for the new project"));
                    }
                    if (fatSource == null || fatParent == null) return Result(null);
                    asset = fatSource;
                    args.AddRange(new[] {"--parent", fatParent});
                    break;
                case "vendor":
                    current = writable = true;
                    if (!apply) vendorPack = Folder(Localize("选择包含 Drivers 的 STM32Cube 固件包或工程目录", "Select the STM32Cube package or project containing Drivers"));
                    if (vendorPack == null) return Result(null);
                    asset = vendorPack;
                    break;
                case "sdk-upgrade":
                    current = writable = true;
                    if (!apply) upgradeSdk = Folder(Localize("选择目标 SDK 根目录", "Choose the target SDK root"));
                    if (upgradeSdk == null) return Result(null);
                    asset = upgradeSdk;
                    break;
                case "vendor-clear": case "sdk-rollback":
                    current = writable = true;
                    break;
                case "sdk-register": case "chip-generate": case "chip-select":
                    asset = Folder(action == "sdk-register" ?
                            Localize("选择要注册的 SDK 根目录", "Choose the SDK root to register") :
                            Localize("选择芯片描述的版本库目录", "Select a directory for versioned MCU data"));
                    if (asset == null) return Result(null);
                    break;
                default: throw new InvalidDataException("Unknown workbench operation.");
            }
            if (current) {
                NeedProject();
                if (dirty) throw new InvalidOperationException(Localize("请先保存当前工程。","Save the current project first."));
                args.AddRange(new[] {"--project",project});
            }
            if (asset != null) args.AddRange(new[] {"--asset",asset});
            if (apply) {
                if (!writable) throw new InvalidDataException("This operation does not accept --apply.");
                args.Add("--apply");
            }
            var response = await cli.Run(args,data);
            if (apply && (bool)response["ok"]) {
                if (action == "create" || action == "create-card") {
                    project = ProjectEntry.Resolve(Get((Dictionary<string,object>)response["data"],"project"));
                    WatchProject();
                    starterIoc = starterParent = selectedIoc = fatSource = fatParent = null;
                }
                vendorPack = upgradeSdk = null;
            }
            return response;
        }
    }
}
