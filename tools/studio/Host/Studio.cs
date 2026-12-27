using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace SSStudio
{
    internal sealed partial class Studio : Form
    {
        private const string Page = "https://ssstudio.local/index.html";
        private readonly WebView2 view = new WebView2();
        private readonly Cli cli;
        private readonly bool test;
        private string project;
        private string selectedIoc;
        private string page;
        private bool dirty;
        private bool english;
        private string Localize(string zh, string en) { return english ? en : zh; }
        private bool started;
        private bool finished;
        private bool shuttingDown;
        private CoreWebView2 Browser { get { return view.CoreWebView2; } }
        private static readonly HashSet<string> Commands = new HashSet<string>(new[] {
            "source","source-read","source-edit","platform",
            "catalog","doctor","editor","draft","save","validate","configure","scaffold","driver-preview","generate",
            "build","test","analyze","verify","impact","report","clean","port-check",
            "realtime","realtime-check","realtime-matrix","realtime-matrix-check"
        });

        public Studio(Cli sdk, string directory, string initialPage, bool selfTest)
        {
            cli = sdk;
            project = directory;
            page = initialPage;
            test = selfTest;
            Text = "SSStudio · SSRTOS";
            StartPosition = FormStartPosition.CenterScreen;
            MinimumSize = new Size(710, 540);
            ClientSize = new Size(1350, 850);
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            BackColor = Color.FromArgb(243,245,247);
            if (test) {
                ShowInTaskbar = false;
                Opacity = 0;
                StartPosition = FormStartPosition.Manual;
                Location = new Point(-3500, -2400);
            }
            view.Dock = DockStyle.Fill;
            Controls.Add(view);
            cli.Output = delegate(string value) { Post(new { @event = "output", data = new { text = value } }); };
            Shown += Open;
            FormClosing += ClosingStudio;
        }

        private async void Open(object sender, EventArgs e)
        {
            try {
                string web = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "web");
                if (!File.Exists(Path.Combine(web,"index.html"))) throw new FileNotFoundException("缺少 web/index.html。 / Missing web/index.html.");
                if (test) {
                    project = Path.Combine(cli.Cache, "tmp", "ss-native-" + Guid.NewGuid().ToString("N"));
                    var created = await cli.Run(new List<string> { "new", project, "components", "--app-folders" });
                    if (!(bool)created["ok"]) throw new InvalidOperationException(cli.Json.Serialize(created));
                    page = "structure";
                }
                var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(cli.Cache, "WebView2"));
                await view.EnsureCoreWebView2Async(env);
                Browser.Settings.AreDefaultContextMenusEnabled = false;
                Browser.Settings.AreDevToolsEnabled = false;
                Browser.Settings.AreHostObjectsAllowed = false;
                Browser.Settings.AreDefaultScriptDialogsEnabled = false;
                Browser.Settings.IsStatusBarEnabled = false;
                Browser.Settings.IsWebMessageEnabled = true;
                Browser.Settings.IsPasswordAutosaveEnabled = false;
                Browser.Settings.IsGeneralAutofillEnabled = false;
                Browser.SetVirtualHostNameToFolderMapping("ssstudio.local", web, CoreWebView2HostResourceAccessKind.Deny);
                Browser.NavigationStarting += (s,a) => { a.Cancel = a.Uri != Page || started; };
                Browser.NavigationCompleted += (s,a) => { if (a.IsSuccess) started = true; };
                Browser.PermissionRequested += (s,a) => { a.State = CoreWebView2PermissionState.Deny; };
                Browser.NewWindowRequested += (s,a) => { a.Handled = true; };
                Browser.DownloadStarting += (s,a) => { a.Cancel = true; };
                Browser.WebMessageReceived += Message;
                Browser.DocumentTitleChanged += (s,a) => { Text = Browser.DocumentTitle; };
                Browser.ProcessFailed += (s,a) => { if (!shuttingDown) Fail("WebView2 " + a.ProcessFailedKind); };
                Browser.Navigate(Page);
                if (test) await SelfTest();
            } catch (Exception ex) { Fail(ex.ToString()); }
        }

        private void Post(object packet)
        {
            if (!shuttingDown && Browser != null) Browser.PostWebMessageAsJson(cli.Json.Serialize(packet));
        }
        private static string Get(Dictionary<string,object> packet, string key)
        {
            object value;
            if (!packet.TryGetValue(key, out value) || value == null) return "";
            return Convert.ToString(value, System.Globalization.CultureInfo.InvariantCulture);
        }
        private static bool Flag(Dictionary<string,object> packet, string key)
        {
            object value;
            return packet.TryGetValue(key, out value) && value is bool && (bool)value;
        }
        private static Dictionary<string,object> Result(object data)
        {
            return new Dictionary<string,object> { {"ok",true}, {"data",data} };
        }
        private void NeedProject()
        {
            if (string.IsNullOrEmpty(project)) throw new InvalidOperationException(Localize("请先打开工程。", "Open a project first."));
        }
        private static string CheckProject(string path)
        {
            path = Path.GetFullPath(path);
            if (File.Exists(path)) path = Path.GetDirectoryName(path);
            foreach (var file in new[] {"hardware.toml","system.toml"})
                if (!File.Exists(Path.Combine(path, file))) throw new InvalidDataException("缺少文件 / Missing file " + file);
            return path;
        }
        private async Task<Dictionary<string,object>> DispatchPacket(Dictionary<string,object> packet)
        {
            string op = Get(packet, "op");
            string action = Get(packet,"action");
            var data = packet.ContainsKey("data") ? packet["data"] as Dictionary<string,object> : null;
            if (data == null) data = new Dictionary<string,object>();
            if (op == "studio") return await Workbench(action, data, Flag(packet,"choose"), Flag(packet,"apply"));
            if (op == "init") {
                WatchProject();
                return Result(new { host = "SSStudio · Windows", project = project, page = page });
            }
            if (op == "appearance") {
                english = Get(data,"language") == "en";
                BackColor = Get(data,"theme") == "dark" ? Color.FromArgb(12,20,34) : Color.FromArgb(244,247,252);
                view.DefaultBackgroundColor = BackColor;
                return Result(null);
            }
            if (op == "view") return Result(null);
            if (op == "dirty") { dirty = Flag(data,"dirty"); return Result(null); }
            if (op == "failed") { Fail(Get(data, "message")); return Result(null); }
            if (op == "cancel") { cli.Cancel(); return Result(null); }
            if (op == "pick" || op == "ioc") {
                using (var picker = new OpenFileDialog()) {
                    picker.Filter = op == "pick" ? Localize("SSRTOS 工程", "SSRTOS project") + "|system.toml;hardware.toml" : "STM32CubeMX|*.ioc";
                    picker.Title = op == "pick" ? Localize("选择 SSRTOS 配置文件", "Select an SSRTOS configuration file") : Localize("选择 IOC 文件", "Select an IOC file");
                    picker.RestoreDirectory = true;
                    picker.InitialDirectory = project ?? Path.Combine(cli.Sdk, "examples");
                    if (picker.ShowDialog(this) != DialogResult.OK) return Result(null);
                    if (op == "ioc") {
                        NeedProject();
                        selectedIoc = picker.FileName;
                        return await cli.Run(new List<string> {"import-ioc",selectedIoc,project});
                    }
                    string folder = CheckProject(picker.FileName);
                    var response = await cli.Run(new List<string> {"editor", folder});
                    if (!(bool)response["ok"]) return response;
                    selectedIoc = null;
                    project = folder;
                    WatchProject();
                    return Result(new { project = project });
                }
            }
            if (op == "new") {
                string name = Get(data,"name"), template = Get(data,"template");
                if (!Regex.IsMatch(name, @"\A[A-Za-z][A-Za-z0-9_]{0,47}\z") ||
                    !Regex.IsMatch(template, @"\A[A-Za-z][A-Za-z0-9_]{0,47}\z"))
                    throw new InvalidDataException(Localize("请使用字母开头的工程名，最多 48 个字符。", "Start with a letter. Use up to 48 letters, digits and underscores."));
                string mcu = Get(data,"mcu");
                if (mcu.Length > 0 && !Regex.IsMatch(mcu, @"\A[A-Za-z][A-Za-z0-9_]{0,47}\z"))
                    throw new InvalidDataException(Localize("无效的目标芯片。", "Invalid target MCU."));
                using (var picker = new FolderBrowserDialog()) {
                    picker.Description = Localize("选择 " + name + " 的上级目录", "Choose the parent directory for " + name);
                    if (picker.ShowDialog(this) != DialogResult.OK) return Result(null);
                    string folder = Path.Combine(picker.SelectedPath,name);
                    var create = new List<string> {"new",folder,template,Flag(data,"shared") ? "--shared-sdk" : "--embed-sdk"};
                    if (Flag(data,"appFolders")) create.Add("--app-folders");
                    if (mcu.Length > 0) create.AddRange(new[] {"--mcu",mcu});
                    var result = await cli.Run(create);
                    if ((bool)result["ok"]) { selectedIoc = null; project = CheckProject(folder); WatchProject(); }
                    return result;
                }
            }
            if (op == "ioc-review" || op == "ioc-apply") {
                NeedProject();
                if (selectedIoc == null || dirty) throw new InvalidOperationException("Select an IOC after saving.");
                var args = new List<string> {"studio","reimport","--ioc",selectedIoc,"--project",project};
                if (op == "ioc-apply") args.Add("--apply");
                var result = await cli.Run(args,data);
                if (op == "ioc-apply" && (bool)result["ok"]) selectedIoc = null;
                return result;
            }
            if (op == "cli" && Commands.Contains(action)) {
                if (action == "source-read" || action == "source-edit") {
                    NeedProject();
                    if (action == "source-edit") return await cli.Run(new List<string> {"source",project,"--edit"},data);
                    string name = Get(data,"path");
                    if (name.StartsWith("--") || !Regex.IsMatch(name, @"\A[A-Za-z0-9_./-]{1,256}\z"))
                        throw new InvalidDataException("Invalid source name.");
                    return await cli.Run(new List<string> {"source",project,"--read",name});
                }
                if (action == "driver-preview") {
                    NeedProject();
                    string manifest = Get(data,"manifest"), owner = Get(data,"owner");
                    if (!Regex.IsMatch(manifest, @"\A(?:[A-Za-z0-9_][A-Za-z0-9_.-]*/)*driver\.toml\z") ||
                        !Regex.IsMatch(owner, @"\A[A-Za-z][A-Za-z0-9_]{0,47}\z"))
                        throw new InvalidDataException(Localize("需要工程内的 driver.toml 相对路径和应用名。","Enter an app name and a project-relative path to driver.toml."));
                    var preview = new List<string> {"driver","add",project,manifest,"--app",owner};
                    if (Flag(data,"grant")) preview.Add("--grant");
                    return await cli.Run(preview);
                }
                bool timing = action.StartsWith("realtime", StringComparison.Ordinal);
                var args = action == "port-check" ? new List<string> {"port","check"} : new List<string>{timing ? "realtime" : action};
                if (action == "catalog" && Flag(packet,"compactDevices")) args.Add("--compact-devices");
                if (action != "catalog" && action != "doctor") {
                    NeedProject();
                    args.Add(project);
                }
                if (timing && action.Contains("-matrix")) args.Add("--matrix");
                if (timing && action.EndsWith("-check", StringComparison.Ordinal)) args.Add("--check");
                if (Flag(packet,"sim") && new[] {"analyze","report","impact","verify"}.Contains(action)) args.Add("--simulation");
                if (action == "scaffold" && Flag(packet,"apply")) args.Add("--apply");
                return await cli.Run(args, action == "draft" || action == "save" ? data : null);
            }
            if (op == "bench" && new[] {"flash","debug","monitor","identify","observe","cycles","inspect"}.Contains(action)) {
                NeedProject();
                var args = new List<string> {action,project};
                bool live = Flag(packet,"execute");
                bool halt = action == "observe" && Flag(data, "halt");
                if (halt) args.Add("--halt-check");
                if (live) {
                    if (test) throw new InvalidOperationException("Self-test cannot open hardware.");
                    string confirmation = Get(data, "confirm");
                    string link = action == "monitor" ? Get(data,"port") : Get(data,"adapter") + " / " + Get(data,"probe");
                    string effect = action == "flash" ? Localize("将擦写程序并复位。", "The firmware will be overwritten and the board reset. ") : action == "debug" ? Localize("将复位并暂停。", "The target will reset and halt. ") :
                        halt || action == "cycles" ? Localize("将暂停处理器读取记录，随后恢复。", "The processor will halt briefly for capture and then resume. ") : "";
                    if (MessageBox.Show(this, action + "  " + confirmation + "\n" + link + "\n" + effect + Localize("确认目标型号、板卡、时钟和接口，并允许此实机操作？", "Have you checked the MCU, board, clock and interface and approved this hardware operation?"),
                        Localize("SSStudio · 实机确认","SSStudio · Confirm hardware operation"), MessageBoxButtons.YesNo, MessageBoxIcon.Warning,
                        MessageBoxDefaultButton.Button2) != DialogResult.Yes) return Result(new { output = Localize("已取消","Cancelled") });
                    args.Add("--execute");
                    args.Add("--confirm");
                    args.Add(confirmation);
                }
                string[] keys = action=="monitor" ? new[] {"port","baud","seconds","send"} :
                    action=="observe" ? new[] {"adapter","probe","seconds"} : new[] {"adapter","probe"};
                foreach (string key in keys) {
                    string value = Get(data,key);
                    if (!string.IsNullOrEmpty(value)) { args.Add("--"+key); args.Add(value); }
                }
                return await cli.Run(args,null,live && action!="inspect");
            }
            throw new InvalidDataException(Localize("拒绝未定义的编辑器请求。","Unknown editor request."));
        }

        private async void Message(object sender, CoreWebView2WebMessageReceivedEventArgs e)
        {
            if (e.Source != Page || Browser.Source != Page || shuttingDown) return;
            int id = 0;
            try {
                var packet = cli.Json.Deserialize<Dictionary<string,object>>(e.WebMessageAsJson);
                id = Convert.ToInt32(packet["id"]);
                var result = await DispatchPacket(packet);
                result["id"] = id;
                if (id > 0) Post(result);
            } catch (Exception ex) {
                if (id > 0) Post(new { id = id, ok = false, code = "SS810", message = ex.Message });
                else if (test) Fail(ex.ToString());
            }
        }

        private void ClosingStudio(object sender, FormClosingEventArgs e)
        {
            if (!test && (dirty || cli.Running) && MessageBox.Show(this, Localize("存在尚未保存的更改或正在运行的操作。确认关闭？","There are unsaved changes or an operation is running. Close SSStudio?"),
                "SSStudio", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes) {
                e.Cancel=true;
                return;
            }
            shuttingDown = true;
            WatchProject();
            cli.Cancel();
        }
        private void Fail(string error)
        {
            if (finished || shuttingDown) return;
            finished = true;
            if (test) File.WriteAllText(Path.Combine(cli.Cache,"native-check.error"),error);
            else MessageBox.Show(this,error,"SSStudio",MessageBoxButtons.OK,MessageBoxIcon.Error);
            Environment.ExitCode=1;
            Close();
        }

        private async Task WaitFor(string condition, int seconds)
        {
            DateTime end = DateTime.UtcNow.AddSeconds(seconds);
            while (DateTime.UtcNow < end && !finished) {
                if (await Browser.ExecuteScriptAsync("Boolean(" + condition + ")") == "true") return;
                await Task.Delay(100);
            }
            throw new TimeoutException(condition + "  " + await Browser.ExecuteScriptAsync("document.body.innerText.slice(0,700)"));
        }
        private async Task Screenshot(string name)
        {
            await Task.Delay(250);
            using(var stream=File.Create(Path.Combine(cli.Cache,"native-"+name+".png"))) {
                await Browser.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,stream);
            }
        }
        private async Task SelfTest()
        {
            // Exercise actual filesystem notifications inside the disposable project.
            await WaitFor("document.querySelector('.page-structure [data-node=sensor]')",30);
            await Screenshot("structure");
            string systemFile = Path.Combine(project, "system.toml");
            byte[] original = File.ReadAllBytes(systemFile);
            try {
                File.AppendAllText(systemFile,
                    "\n[[apps]]\nname = \"logger\"\nsources = [\"apps/logger/main.c\"]\n" +
                    "threads = [{entry = \"Logger_Run\", priority = 12, stack_bytes = 1024}]\n",
                    new UTF8Encoding(false));
                await WaitFor("document.querySelector('[data-node=logger]')",15);
            } finally {
                File.WriteAllBytes(systemFile, original);
            }
            await WaitFor("document.querySelectorAll('.page-structure .map-node').length===2",15);
            await Browser.ExecuteScriptAsync("document.querySelector('[data-page=hardware]').click()");
            await WaitFor("document.querySelector('.board-banner')",30);
            await Screenshot("hardware");
            await Browser.ExecuteScriptAsync("document.querySelector('[data-id=theme]').click();document.querySelector('[data-id=language]').click()");
            await WaitFor("document.documentElement.lang==='en' && document.documentElement.dataset.theme==='dark' && document.body.innerText.includes('Target board')",5);
            if (!english || BackColor != Color.FromArgb(12,20,34)) throw new InvalidDataException("Native appearance state");
            await Screenshot("english-dark");
            await Browser.ExecuteScriptAsync("document.querySelector('[data-id=theme]').click();document.querySelector('[data-id=language]').click()");
            await WaitFor("document.documentElement.lang==='zh-CN' && document.documentElement.dataset.theme==='light'",5);
            await Browser.ExecuteScriptAsync("(function(){var b=document.querySelector('[data-key=board]'); b.value='SSStudio-Test'; b.dispatchEvent(new Event('input',{bubbles:true}));})()");
            await WaitFor("document.querySelector('#status').textContent.includes('配置就绪') && !document.querySelector('[data-id=save]').disabled",10);
            await Browser.ExecuteScriptAsync("document.querySelector('[data-id=save]').click()");
            await WaitFor("document.querySelector('#busy').hidden && document.querySelector('[data-id=save]').disabled",12);
            if (!File.ReadAllText(Path.Combine(project,"hardware.toml")).Contains("SSStudio-Test")) throw new InvalidDataException("Native save failed");
            await Browser.ExecuteScriptAsync("document.querySelector('[data-page=code]').click()");
            await WaitFor("document.querySelector('#busy').hidden && document.querySelector('.file-row')",10);
            await Browser.ExecuteScriptAsync("document.querySelector('[data-file=\"apps/sensor/sensor.c\"]').click()");
            await WaitFor("document.querySelector('#busy').hidden && document.querySelector('#source').value.includes('Sensor_Run')",10);
            await Browser.ExecuteScriptAsync("(()=>{let f=document.querySelector('#source');f.value+='\\n/* native source round trip */\\n';f.dispatchEvent(new Event('input',{bubbles:true}));document.querySelector('[data-id=source-save]').click();})()");
            await WaitFor("document.querySelector('#busy').hidden && document.querySelector('[data-id=save]').disabled",12);
            if (!File.ReadAllText(Path.Combine(project,"apps","sensor","sensor.c")).Contains("native source round trip")) throw new InvalidDataException("Native source save failed");
            await Browser.ExecuteScriptAsync("document.querySelector('[data-page=apps]').click();document.querySelector('[data-subpage=connections]').click()");
            await WaitFor("document.querySelector('.wire')",5);
            await Screenshot("connections");
            await Browser.ExecuteScriptAsync("document.querySelector('[data-page=build]').click()");
            await WaitFor("document.querySelector('.tool-version') && document.querySelector('#busy').hidden",30);
            await Browser.ExecuteScriptAsync("document.querySelector('[data-id=build]').click()");
            await WaitFor("document.querySelector('#console').textContent.includes('firmware.elf') && document.querySelector('#busy').hidden",150);
            await Browser.ExecuteScriptAsync("document.querySelector('[data-subpage=analysis]').click()");
            await WaitFor("document.querySelectorAll('.meter').length===2",6);
            await Screenshot("analysis");
            await Browser.ExecuteScriptAsync("document.querySelector('[data-subpage=verify]').click();document.querySelector('[data-id=verify]').click()");
            await WaitFor("document.querySelector('#busy').hidden && document.body.innerText.includes('已复核')",40);
            await Screenshot("verification");
            await Browser.ExecuteScriptAsync("document.querySelector('[data-id=realtime]').click()");
            await WaitFor("document.querySelector('#busy').hidden && document.body.innerText.includes('条定理') && document.body.innerText.includes('尚未证明')",55);
            await Browser.ExecuteScriptAsync("document.querySelector('[data-id=realtime-check]').click()");
            await WaitFor("document.querySelector('#busy').hidden && !document.querySelector('#issue.error') && document.body.innerText.includes('尚未证明')",55);
            if (!File.Exists(Path.Combine(project,".ss","realtime","report.json"))) throw new InvalidDataException("Missing timing certificate");
            await Browser.ExecuteScriptAsync("document.querySelector('[data-page=debug]').click()");
            await WaitFor("document.querySelector('[data-key=adapter]')",5);
            await Browser.ExecuteScriptAsync("(function(){var a=document.querySelector('[data-key=adapter]'); a.value='cmsis-dap'; a.dispatchEvent(new Event('input',{bubbles:true}));a.dispatchEvent(new Event('change',{bubbles:true}));})()");
            await WaitFor("document.querySelector('[data-id=identify-plan]')",5);
            await Browser.ExecuteScriptAsync("document.querySelector('[data-id=identify-plan]').click()");
            await WaitFor("document.querySelector('#console').textContent.includes('writes') && document.querySelector('#busy').hidden",15);
            await Screenshot("dap");
            File.WriteAllText(Path.Combine(cli.Cache,"native-check.json"), cli.Json.Serialize(new {
                ok=true,cli=cli.FileName,project=project,version=Browser.Environment.BrowserVersionString,
                @checked=new[]{"new","load","structure","toml-watch","language","light-dark","modify","save","source-edit","connections","doctor","build","analysis","verify","realtime","realtime-check","identify-plan"}
            }));
            finished=true;
            Close();
        }

        [STAThread]
        public static void Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            bool test=args.Contains("--self-test");
            try {
                string sdk=null,dir=null,initial="structure";
                for(int i=0;i<args.Length;i++) {
                    switch(args[i]){
                        case "--self-test":break;
                        case "--sdk":sdk=args[++i];break;
                        case "--page":initial=args[++i];break;
                        default:dir=CheckProject(args[i]);break;
                    }
                }
                Application.Run(new Studio(new Cli(sdk),dir,initial,test));
            } catch(Exception ex) {
                if (test) File.WriteAllText(Path.Combine(Path.GetTempPath(),"ssstudio-start.error"),ex.ToString());
                else MessageBox.Show(ex.Message,"SSStudio",MessageBoxButtons.OK,MessageBoxIcon.Error);
                Environment.ExitCode=1;
            }
        }
    }
}
