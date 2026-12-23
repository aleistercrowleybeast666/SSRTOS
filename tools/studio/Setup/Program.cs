using System;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace SSStudioSetup
{
    internal sealed class Window : Form
    {
        readonly TextBox path = new TextBox();
        readonly Button run = new Button();
        readonly Button browse = new Button();
        readonly Button language = new Button();
        readonly ProgressBar progress = new ProgressBar();
        readonly CheckBox shortcuts = new CheckBox();
        readonly Label intro = new Label();
        readonly Label action = new Label();
        readonly Label notice = new Label();
        readonly bool remove;
        bool english = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName != "zh";
        bool running;

        string Tr(string zh, string en) { return english ? en : zh; }
        void Labels()
        {
            language.Text = english ? "中文" : "English";
            intro.Text = remove
                ? Tr("卸载前将核对 SDK。若自带源码发生变化，卸载会停止，用户工程将保留。","The SDK is checked before removal. Modified files stop removal. User projects are kept.")
                : Tr("内含独立 SDK 源码、CLI、验证器、VS Code 扩展及示例。需要 WebView2。编译器可在开发环境页单独安装。",
                     "Includes SDK sources, CLI, verifier, VS Code extension and examples. Requires WebView2. Install compilers separately from Environment.");
            action.Text = remove ? Tr("已安装的位置", "Installed location") : Tr("安装到新目录", "Install into a new folder");
            notice.Text = remove ? Tr("工具链、用户首选项和额外文件保留。", "Toolchains, preferences and extra files are kept.")
                : Tr("SSRTOS 自研部分采用 MIT 许可证。第三方授权见 THIRD_PARTY.md。", "MIT for original SSRTOS code. See THIRD_PARTY.md for third-party terms.");
            shortcuts.Text = Tr("在开始菜单和设置中注册，并供 VS Code 发现此 SDK", "Register for this user in Start, Settings and VS Code");
            browse.Text = Tr("浏览…", "Browse…");
            run.Text = remove ? Tr("卸载", "Uninstall") : Tr("安装", "Install");
        }

        internal Window(string destination, bool uninstall)
        {
            remove = uninstall;
            Text = Package.Title;
            BackColor = Color.White;
            var accent = Color.FromArgb(30, 88, 202);
            Font = new Font("Microsoft YaHei UI", 9.5f);
            AutoScaleMode = AutoScaleMode.Dpi;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            StartPosition = FormStartPosition.CenterScreen;
            MaximizeBox = false;
            ClientSize = new Size(610, 352);
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            var title = new Label { Text=Text, ForeColor=accent, Font=new Font(Font.FontFamily, 15, FontStyle.Bold) };
            title.SetBounds(24, 20, 475, 39);
            language.SetBounds(504, 19, 81, 32);
            language.Click += (s, e) => { english = !english; Labels(); };
            intro.SetBounds(26, 64, 550, 51);
            action.SetBounds(26, 121, 550, 23);
            path.SetBounds(28, 145, remove ? 550 : 449, 30);
            path.ReadOnly = remove;
            path.Text = destination;
            browse.SetBounds(486, 142, 98, 31);
            browse.Visible = !remove;
            browse.Click += (s, e) => {
                using (var dialog = new FolderBrowserDialog()) {
                    dialog.Description = Tr("选择上级目录，将创建版本子目录", "Choose the parent folder for this version");
                    if (dialog.ShowDialog(this)==DialogResult.OK)
                        path.Text = Path.Combine(dialog.SelectedPath, Package.Id);
                }
            };
            shortcuts.SetBounds(28, 184, 540, 27);
            shortcuts.Visible = !remove;
            shortcuts.Checked = true;
            notice.SetBounds(26, 224, 554, 42);
            progress.SetBounds(28, 266, 556, 7);
            run.SetBounds(452, 291, 132, 39);
            run.BackColor = accent;
            run.ForeColor = Color.White;
            run.FlatStyle = FlatStyle.Flat;
            run.Click += Run;
            Controls.AddRange(new Control[] {title,language,intro,action,path,browse,shortcuts,notice,progress,run});
            FormClosing += (s, e) => { if (running) e.Cancel = true; };
            Labels();
        }

        async void Run(object sender, EventArgs args)
        {
            string dir = path.Text;
            bool integrate = shortcuts.Checked;
            try {
                running = true;
                run.Enabled = path.Enabled = shortcuts.Enabled = browse.Enabled = language.Enabled = false;
                var reporter = new Progress<int>(i => progress.Value = i);
                await Task.Run(() => Setup.Run(dir, remove, integrate, ((IProgress<int>)reporter).Report));
                progress.Value = 100;
                MessageBox.Show(this, remove ? Tr("卸载完成。", "Uninstalled.") :
                    Tr("安装完成。启动文件", "Installed. Launch") + Environment.NewLine + Path.Combine(dir, @"dist\SSStudio.exe"),
                    Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
                running = false;
                Close();
            } catch (Exception ex) {
                running = false;
                progress.Value = 0;
                run.Enabled = path.Enabled = shortcuts.Enabled = browse.Enabled = language.Enabled = true;
                MessageBox.Show(this, ex.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }
    }

    internal static class Setup
    {
        internal static void Run(string path, bool remove, bool integrate, Action<int> update)
        {
            string root = Kit.Destination(path);
            var registration = Registration.User();
            if (remove) {
                string[] names = Kit.Audit(root);
                // Catch open binaries, read-only files or insufficient access
                // before removing anything from a working installation.
                foreach (string pathToCheck in names)
                    using (File.Open(pathToCheck, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) {}
                update(60);
                Kit.Remove(root, names);
                if (integrate) registration.Remove(root);
                return;
            }
#if INSTALL
            if (integrate) registration.Prepare();
            Kit.Install(root, update);
            if (integrate) {
                try { registration.Add(root); }
                catch {
                    Kit.Remove(root, Kit.Audit(root));
                    throw;
                }
            }
#else
            throw new InvalidOperationException();
#endif
        }

        [STAThread]
        public static int Main(string[] args)
        {
            bool quiet = args.Contains("--quiet");
            try {
                string root;
                bool remove;
#if INSTALL
                if (args.Length == 1 && args[0] == "--verify-payload") {
                    Kit.VerifyPayload();
                    return 0;
                }
                if (args.Length == 3 && args[0] == "--audit" && args[1] == "--dir") {
                    Kit.Audit(Kit.Destination(args[2]));
                    return 0;
                }
                remove = args.Contains("--remove");
                string parent = Directory.Exists(@"D:\Tools") ? @"D:\Tools\SSRTOS" :
                    Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "SSRTOS");
                root = remove ? Registration.User().Location() : Path.Combine(parent, Package.Id);
                if (quiet) {
                    // Offline, unattended extraction is deliberately unregistered.
                    Kit.Require(args.Length == (remove ? 4 : 3) && args[0] == "--quiet" &&
                        args[1] == "--dir" && (!remove || args[3] == "--remove"),
                        "--quiet --dir NEW_FOLDER [--remove]");
                    if (remove) Kit.Require(!String.Equals(Registration.User().Location(), Kit.Destination(args[2]),
                        StringComparison.OrdinalIgnoreCase), "Remove registered builds from Settings.");
                    Run(args[2], remove, false, i=>{});
                    return 0;
                }
                Kit.Require(args.Length == (remove ? 1 : 0), "Unknown installer option");
#else
                remove = true;
                root = Registration.User().Location();
                Kit.Require(args.Length == 0, "Unexpected maintenance option.");
#endif
                Kit.Require(!String.IsNullOrWhiteSpace(root), "No registered installation.");
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new Window(root, remove));
                return 0;
            } catch (Exception ex) {
                if (args.Length > 0) Console.Error.WriteLine(ex.Message);
                else MessageBox.Show(ex.Message, Package.Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
        }
    }
}
