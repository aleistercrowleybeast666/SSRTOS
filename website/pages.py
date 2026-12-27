"""Public guide text and examples. Rendered in both languages at build time."""
from html import escape as esc
from layout import icon

INSTALL = r""". .\scripts\env.ps1
python scripts/release.py --check-installed
ss doctor"""
HELLO = r"""$p = Join-Path $HOME 'MyController'
ss new $p components --mcu STM32F407VET6
ss validate $p
ss build $p
ss verify $p
ss report $p"""
SIM = """ss test $p
ss verify $p --simulation"""
STORE = r"""$d = Join-Path $HOME 'TwinStorage'
ss new $d dual_storage
ss validate $d
ss build $d
ss verify $d
ss test $d
ss verify $d --simulation"""
DRY = """$probe = Read-Host 'CMSIS-DAP serial'
ss flash $p --adapter cmsis-dap --probe $probe"""


def selector_link(p):
    if not p.data["draft"]:
        return ""
    path = p.prefix + "manual/docs/STM32_MODES.html" + ("?lang=en" if p.lang else "")
    label = p.t("按完整料号查证据", "Look up a part number")
    return f'<a class="plain" data-selector href="{path}">{label}{icon("arrow")}</a>'


def port_scope(p):
    if not p.data["draft"]:
        return ""
    t = p.t
    data = p.data["platforms"]
    cards = []
    path = p.prefix + "manual/docs/STM32_MODES.html?lang=" + t("zh", "en") + "&amp;part="
    for row in data["rows"]:
        family, board = row["family"], row["board"]
        line, shared, subset = row["line"], row["shared"], row["same_line"]
        matched, ready, total = row["checked"], row["ready"], row["total"]
        reset = row["reset_line"]
        cards.append(f"""<article><h3>{board}</h3><p>Protected · {row["mhz"]} MHz</p>
<p>{t(f'{board[5:9]} 共 {line} 项，{subset} 项共用原生移植，{reset} 项仅复用内核配置。',
       f'{board[5:9]} has {line} entries. {subset} use the reference port and {reset} share only the core settings.')}</p>
<p>{t(f'{family} 共 {total} 项，{ready} 项可创建 Protected 工程。已比对 {matched} 个起步镜像，其中 {shared} 个与代表型号一致。',
       f'{ready} of {total} {family} entries support a Protected starter. {matched} images checked, {shared} matched the reference starter.')}</p>
<a class="plain" data-board="{board}" href="{path}{board}">{t('查看实板记录', 'See board records')}{icon('arrow')}</a></article>""")
    title = t("哪些型号做过 Protected 实板验证？", "Which parts have Protected board evidence?")
    note = t("运行能力和验证记录分别显示。实板记录对应原芯片、配置和镜像。同组可以复用共同的软件检查。换封装、存储布局、时钟或外设时，按差异复验。",
             "Capability and evidence are separate. Board records cover the original part, configuration and image. Reuse checks for shared software and retest differences in package, memory, clocks or peripherals.")
    return f"""<section id="platforms" class="guidebox">
<div class="eyebrow">{data["db"]} <i></i> {data["total"]} {t("个料号", "parts")}</div>
<h2>{title}</h2><p>{note}</p><div class="topics">{"".join(cards)}</div>
{selector_link(p)}　<a class="plain" href="{p.prefix}manual/docs/STM32_REFERENCE.md">{t("复用依据", "Scope and method")}{icon("down")}</a>
</section>"""


def matrix_heading(p):
    if not p.data["draft"]:
        return ""
    revision = esc(p.data["history"]["git"][:8])
    return f'<h2>{p.t("原 Alpha 验收记录", "Historical Alpha checks")} · {revision}</h2>'


def home(p):
    t = p.t
    first = p.data["profiles"][0]
    tag = t("公开预览候选", "Preview candidate") if not p.links or not p.links["public"] else t("预发布", "Pre-release")
    models = "".join(f'<button type="button" data-profile="{r["id"]}" aria-pressed="{str(i == 0).lower()}" '
                     f'data-part="{r["sample_mcu"]}" data-clock="{r["mhz"]}" data-value="{r["values"]["switch"]["us"]["mean"]:.2f}">'
                     f'{r["board"]}</button>' for i, r in enumerate(p.data["profiles"][:3]))
    features = [
        ("layers", t("按需选择组件", "Choose what ships"),
         t("从一个线程起步，按需加入 IPC、总线、Shell 和存储。构建报告列出最终 Flash 和 RAM 用量。",
           "Start with a thread. Add IPC, buses, a shell and storage as needed. Check Flash and RAM in the build report.")),
        ("shield", t("为应用划分边界", "Partition applications"),
         t("Protected 用 MPU、时间窗、静态预算和设备权限隔离应用。存储工作线程也遵守这些限制。",
           "Protected combines MPU regions, time windows, fixed budgets and device grants. Storage workers follow the same rules.")),
        ("pulse", t("核对每一次构建", "Inspect each build"),
         t("从工程配置追到镜像摘要，区分主机、仿真、模型和实板结果。配置有变时复查受影响的部分。",
           "Trace configuration to artifact hashes. Distinguish host tests, simulation, models and hardware, then recheck affected evidence.")),
    ]
    cards = "".join(f'<article>{icon(s)}<h3>{h}</h3><p>{d}</p></article>' for s, h, d in features)
    title = t('面向 Cortex-M 的<br><em>轻量实时内核</em>', 'A small RTOS<br>for <em>Cortex-M</em>')
    text = t("用 C 和 Rust 构建采集、控制与记录应用。通过两份配置文件管理硬件资源、调度和故障恢复。",
             "Build sensing, control and logging applications in C and Rust. Configure hardware, scheduling and recovery in two files.")
    return f"""<section class="hero">
<div class="pitch"><a class="release" href="{p.url('downloads')}"><b>{p.tag}</b>{tag} {icon('right')}</a>
<h1>{title}</h1><p class="lead">{text}</p><div class="buttons">
{p.link('quickstart',cls='button primary')}{p.link('performance',t('查看实测数据','Explore measurements'),'button outline','pulse')}</div>
<div class="tech"><code>Rust no_std</code><i></i><code>C ABI</code><i></i><code>MPU</code><i></i><code>Lean 4</code></div></div>
<div class="board">
<img src="{p.prefix}silicon.svg" alt="" width="640" height="440" fetchpriority="high">
<div class="board-top"><b><i></i> {t('实板测量','On hardware')}</b><code>Standard · PLL</code></div>
<div class="board-bottom"><div class="modelpick" aria-label="{t('选择参考板','Choose a board')}" role="group">{models}</div>
<div class="live-read" aria-live="polite"><span><b id="part">{first["sample_mcu"]}</b> · <span id="frequency">{first["mhz"]}</span> MHz</span>
<span>{t('上下文选择均值','Mean context selection')} <strong id="switch">{first["values"]["switch"]["us"]["mean"]:.2f}</strong> µs</span></div></div>
</div></section>
<div class="features">{cards}</div>{selector_link(p)}
<section class="start"><div><div class="eyebrow">01 <i></i> {t("创建第一个工程","Your first project")}</div>
<h2>{t("先在电脑上运行", "Start on your computer")}</h2>
<p>{t("在准备好工具链的 Windows 开发包中加载环境，创建一个 C 和 Rust 混合工程。验证与仿真都不需要探针。",
       "Load the Windows kit with the toolchain ready. Create a mixed C and Rust project and verify it in simulation without a probe.")}</p>
{p.link('quickstart',t("查看环境要求与操作步骤","Set up the development environment"))}</div>
{p.code(INSTALL.splitlines()[0]+chr(10)+HELLO.splitlines()[0]+chr(10)+HELLO.splitlines()[1]+chr(10)+SIM)}</section>"""


def quickstart(p):
    t = p.t
    content = [
        (t("准备开发环境", "Prepare the toolchain"),
         t("解压完整 Windows x64 包。先核对压缩包 SHA-256，再从解压根目录打开 PowerShell 7。需要 Python 3.11 以上、Rust 1.90 与 thumbv7em-none-eabihf 目标库、Arm GNU 14.3.Rel1。将工具加入 PATH，或设置 SS_TOOLS 后加载环境。",
           "Extract the complete Windows x64 kit after checking its SHA-256. Open PowerShell 7 at the kit root. Install Python 3.11+, Rust 1.90 with thumbv7em-none-eabihf and Arm GNU 14.3.Rel1. Use PATH or set SS_TOOLS before loading the environment."),
         INSTALL,
         t("若使用源码包，省略 --check-installed。加载环境后先运行 cargo build --locked -p ss-cli -p ss-verify。仿真另需 QEMU 与 Arm GDB，Protected 另需 Lean 4.19.0。",
           "For a source checkout, omit --check-installed and build the tools first with cargo build --locked -p ss-cli -p ss-verify. Simulation needs QEMU and Arm GDB. Protected also needs Lean 4.19.0.")),
        (t("创建并编译", "Create and build"),
         t("请选择尚不存在的目录。components 模板中 C 线程发布采样值，Rust 线程读取最新状态。此处选用 F407 的内部时钟配置。",
           "Use a new directory. In components a C thread publishes samples and a Rust thread reads the most recent value. This profile uses the F407 internal clock."),
         HELLO,
         t("在 .ss/build/ 中查看 firmware.elf、report.md 和 evidence.json。硬件栏显示 UNKNOWN 时，制品校验仍可独立通过。",
           "Inspect firmware.elf, report.md and evidence.json under .ss/build/. A verified artifact can still have UNKNOWN hardware status.")),
        (t("运行 CPU 仿真", "Simulate the CPU"),
         t("测试镜像独立生成在 .ss/simulation/ 中，不能烧录到目标。外设专用工程会以 SS512 拒绝缺少对应设备的仿真。",
           "Test firmware is generated separately under .ss/simulation/. Never flash this image. A board-only template refuses unsupported simulation with SS512."),
         SIM,
         t("用 SSStudio 打开工程，切换中英文和深浅主题，编辑两份 TOML、源文件或图形配置。保存后重新验证、构建，再检查差异。",
           "Open the project in SSStudio, switch language or theme, and edit the TOML files, source or graphical settings. Save, validate, build and inspect changes.")),
        (t("尝试双实例存储", "Try two storage services"),
         t("三个应用分别负责控制、文件请求和日志记录。默认只访问内存，适合没有接卡的环境。",
           "Three applications handle control, file requests and logs. The default demo uses RAM only and needs no card."),
         STORE,
         t("两个所有者各有自己的工作线程、内存、队列和 CPU 预算。物理存储的支持条件与限制见存储指南。",
           "Each owner has a worker, memory, queues and CPU budget. See the storage guide before using a physical device.")),
        (t("上板前先看计划", "Inspect the programming plan"),
         t("只有使用真实 F407 且已核对接线、供电和内部 Flash 范围时才考虑下一步。以下命令只生成目标工程的烧录计划。",
           "Proceed with a real F407 only after checking wiring, power and internal Flash limits. These commands generate a programming plan for the target build."),
         DRY,
         t("核对板型、探针、镜像和擦除范围。实际烧录会覆盖相应扇区。完整指南见 README 的“第一次上板”。",
           "Verify board, probe, image and erase range. Actual programming overwrites sectors. See the SDK README before executing any write.")),
    ]
    title = p.heading(t("从模板到可验证的固件", "From template to verified firmware"),
                      t("从一个无外设依赖的工程开始，先完成构建、核查和仿真。",
                        "Use a board-independent example to build, verify and simulate your first project."))
    sections = "".join(f'<article id="step-{i}"><span class="index">0{i}</span><h2>{h}</h2><p>{text}</p>'
                       f'{p.code(code)}<p class="fineprint">{detail}</p></article>'
                       for i, (h, text, code, detail) in enumerate(content, 1))
    nav = "".join(f'<a href="#step-{i}">0{i}　{h}</a>' for i, (h, *_) in enumerate(content, 1))
    return title + f'<div class="guide"><aside>{nav}{p.link("downloads")}</aside><div>{sections}</div></div>'


def docs(p):
    t = p.t
    intro = p.heading(t("开发文档", "Developer guides"),
                      t("从工程配置、接口与调度示例入手。下方列出的文件均随 SDK 提供。",
                        "Explore configuration, APIs and scheduling. The full guides below ship with the SDK."))
    rows = []
    for w in p.data["windows"]:
        a = w["start_ticks"]
        desc = {"control": t("控制与采样", "Control"), "card": t("文件请求", "File requests"),
                "audit": t("日志与故障", "Logs and faults")}[w["app"]]
        rows.append(f'<div class="lane"><label>{desc}<code>{w["app"]}</code></label>'
                    f'<div class="track"><div class="slot at{a}"><b>{a}–{a+w["length_ticks"]}</b></div></div>'
                    f'<code>{w["budget"]} / {w["thread"]}</code></div>')
    timing = f"""<div class="timeline"><div class="axis"><small>{t('任务','Task')}</small>
<div><span>0</span><span>20</span><span>40</span><span>60 ticks</span></div><small>{t('应用 / 线程','App / thread')}</small></div>
{''.join(rows)}</div>"""
    topics = [
        ("layers", t("两份配置", "Two configuration files"), "docs/APPLICATION_DEVELOPMENT.md",
         t("hardware.toml 描述 MCU、时钟、引脚和设备。system.toml 描述应用、线程、资源、预算、端口和连接。修改后运行 ss validate 与 ss impact。",
           "hardware.toml defines the MCU, clocks, pins and devices. system.toml sets applications, threads, resources, budgets, ports and routes. Run ss validate and ss impact after edits.")),
        ("chip", t("C 与 Rust 接口", "C and Rust APIs"), "docs/API_INDEX.md",
         t("C 函数使用 ss_ 前缀。Rust 封装位于 ss 命名空间。先核对生成的端口和设备常量。固定长度消息可跨应用传递，请勿传递指针。",
           "C calls use the ss_ prefix. Rust wrappers live under ss. Check generated port and device constants first. Send fixed-size data between applications and keep pointers private.")),
        ("terminal", t("可选服务", "Optional services"), "docs/SERVICE_GUIDE.md",
         t("bus 示例演示发布与订阅。shell 演示控制台命令。dual_storage 把故障、日志和文件请求送往独立队列。服务必须限定容量和溢出行为。",
           "Try bus for publish/subscribe, shell for console commands and dual_storage for independent queues. Define capacity and overflow behavior for every service.")),
        ("shield", t("Protected 存储", "Protected storage"), "docs/STORAGE.md",
         t("每个实例由一个软实时应用独占。关键任务只提交有界请求。设备无法安全停下时保持隔离。卡与 NOR 的部分物理操作仍是实验性能力。",
           "A dedicated soft real-time application owns each instance. Critical tasks submit bounded requests. Quarantine a device if withdrawal is uncertain. Some physical media operations remain experimental.")),
        ("pulse", t("测量和时间分析", "Timing and analysis"), "docs/acceptance/ALPHA_TIMING.md",
         t("先确定时钟、缓存、负载和打点区间。条件调度分析使用执行成本、阻塞和干扰假设。实际项目要重新核对这些输入。",
           "Choose clocks, cache policy, workload and measurement boundaries. Conditional analysis depends on cost, blocking and interference assumptions. Recheck them for each project.")),
        ("book", t("移植与复用", "Porting and reuse"), "docs/SAFETY_MANUAL.md",
         t("分别审查公共内核、CPU、具体芯片和官方驱动。社区驱动和用户应用留在授权范围。集成方负责新硬件、整机安全状态与实际任务期限。",
           "Review the shared kernel, CPU, MCU and official drivers separately. Keep community drivers and user code within their grants. Integrators own board safety, new hardware and application deadlines.")),
        ("pulse", t("性能与资源", "Performance and memory"), "docs/PERFORMANCE.md",
         t("对照三板实测周期与微秒数，区分完整镜像占用和单独的内核开销。",
           "Compare measured cycles and time on three targets. Read Flash and RAM figures as complete image sizes.")),
        ("book", t("预览版说明", "Preview notes"), "docs/ALPHA_RELEASE.md",
         t("查看开发包、已验证范围、待接线实验、当前限制和研究项目。",
           "Find the evaluation kits, evidence, pending hardware experiments, limitations and research topics.")),
    ]
    cards = ""
    for symbol, label, path, text in topics:
        cards += (f'<article>{icon(symbol)}<h3>{label}</h3><p>{text}</p>'
                  f'<a class="path" href="{p.prefix}manual/{path}" download>{icon("down")} {path}</a></article>')
    return intro + port_scope(p) + f"""<article class="guidebox">
<div class="eyebrow">dual_storage <i></i> Protected</div>
<h2>{t("三个应用怎样共享 CPU", "How three applications share the CPU")}</h2>
<p>{t("配置为 500 Hz，每帧 60 tick。每个色块是允许调度的窗口，右侧为应用和线程的预算，单位均为 tick。",
       "At 500 Hz each frame spans 60 ticks. Colored slots show scheduling windows. Application and thread budgets are in ticks.")}</p>
{timing}<p class="fineprint">{t("图表取自示例配置。实际获得的 CPU 时间还受开销、阻塞和抢占影响。","Diagram from the template. Overheads, blocking and preemption affect actual service.")}</p>
{p.link("quickstart",t("运行双存储示例", "Run the storage example"), fragment="#step-4")}</article>
<div class="sectionhead"><h2>{t("按主题阅读","Explore by topic")}</h2><span>{t("中文原文 · Markdown","Original guides in Chinese · Markdown")}</span></div>
<div class="topics">{cards}</div>"""


def performance(p):
    t = p.t
    profiles = p.data["profiles"]
    links = p.prefix
    intro = p.heading(t("三板性能数据", "Measurements on three boards"),
                      t("Standard · SSC1 · 4 个应用、5 个线程、1 kHz。四组配置各测量 14 项，每项 1,024 个样本。",
                        "Standard · SSC1 · 4 apps, 5 threads, 1 kHz. Four profiles, 14 metrics and 1,024 samples per metric."))
    select = "".join(f'<option value="{r["id"]}">{r["board"]} · {r["mhz"]} MHz'
                     + (" · I-cache" if r["cache"] else "") + "</option>" for r in profiles)
    metrics = "".join(f'<option value="{k}">{esc(v[p.lang])}</option>' for k, v in p.data["labels"].items())
    head = [t("指标","Metric"), t("配置","Profile"), t("平均值","Mean"),"P99","P99.9",t("观测最大值","Observed max")]
    rows = []
    for name, labels in p.data["labels"].items():
        for case in profiles:
            record = case["values"][name]
            cells = "".join(f'<td data-cycles="{record["cycles"][k]}" data-us="{record["us"][k]}">'
                            f'{record["us"][k]:.3f}</td>' for k in ("mean", "p99", "p999", "maximum"))
            label = case["board"] + (" · I" if case["cache"] else "")
            rows.append(f'<tr data-board="{case["id"]}" data-metric="{name}"><th scope="row">{labels[p.lang]}'
                        f'<code>{name}</code></th><td>{label}</td>{cells}</tr>')
    blocks = "".join(f'<article data-board="{r["id"]}"><b>{r["sample_mcu"]} {"· I-cache" if r["cache"] else ""}</b>'
                     f'<p>{t("构建目标", "Build target")} · {r["model"]}</p>'
                     f'<p>{r["mhz"]} MHz · AHB {r["rates"]["ahb_hz"]//1000000} MHz · WS {r["rates"]["flash_wait_states"]}</p>'
                     f'<p>Flash {r["flash"]:,} B · RAM {r["ram"]:,} B</p>'
                     f'<p>{t("不同采样块","Distinct blocks")}　{r["distinct"]} / 32</p>'
                     f'<code>ELF　{r["elf"]}</code></article>' for r in profiles)
    rows8 = "".join(f'<tr><th>{r["title"][p.lang]}</th>{"".join("<td>"+v+"</td>" for v in r["values"])}</tr>'
                    for r in p.data["timing"])
    return intro + f"""<div class="filter"><label>{t("参考配置","Profile")}
<select id="board"><option value="all">{t("全部配置","All profiles")}</option>{select}</select></label>
<label>{t('测量项','Metric')}<select id="metric"><option value="all">{t('全部指标','All metrics')}</option>{metrics}</select></label>
<div class="units" role="group" aria-label="{t('单位','Unit')}"><button data-unit="us" aria-pressed="true">µs</button>
<button data-unit="cycles" aria-pressed="false">{t("周期","Cycles")}</button></div>
<a class="plain" href="{links}data/performance.csv" download>{icon("down")} CSV</a></div>
<section class="plot"><div><h3 id="chartTitle">{p.data["labels"]["switch"][p.lang]}</h3>
<span class="key"><i></i>{t("平均值","Mean")} <i></i>{t("观测最大值","Observed max")}</span></div>
<div id="bars"></div><p id="interval" class="fineprint"></p></section>
<div class="tablehead"><h2>{t("测量明细","Measurement table")} <small id="unit">µs</small></h2>
<span id="count" aria-live="polite">{len(rows)}</span></div>
<div class="overflow metricTable" tabindex="0"><table id="measure">
<thead><tr>{"".join("<th>"+s+"</th>" for s in head)}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>
<section class="notes"><h2>{t("如何解读这些数值","Reading these numbers")}</h2>
<p>{t("四组均使用 HSI 驱动 PLL，按标称 CPU 频率换算微秒。打开 MPU，按体积优化，禁 LTO。H743 的 I 表示开启指令缓存，数据缓存始终关闭。",
       "All four use an HSI-driven PLL. Microseconds use nominal CPU rates. MPU on, size optimization, LTO off. I means H743 instruction cache on. Data cache is off.")}</p>
<p>{t("每组复位 32 次，每次记录前 32 个样本。P99 与 P99.9 取排序后第 1014 和 1023 项。重复启动的样本高度相关。观测最大值不是 WCET，分位数不能外推罕见事件概率。",
       "32 resets per profile with 32 samples each. P99 and P99.9 use ranks 1,014 and 1,023. Repeated startup creates correlated data. Peaks do not establish WCET or rare-event probabilities.")}</p>
<p>{t("G474 的实物为 STM32G474RET6，使用 RCT6 配置。尚无独立的 RCT6 实板复验。",
       "The G474 sample was a STM32G474RET6 running the RCT6 build. No separate RCT6 board was tested.")}</p>
<div class="profilegrid">{blocks}</div></section>
<section class="notes"><h2>{t("八项实时性观测","Eight engineering observations")}</h2>
<p>{t("每格为原始计数 / µs。最后一行取最小值，其他行取最大值。计数源和镜像随行变化。不能将各行直接相加。",
       "Cells show counts / µs. The last row is a minimum. Other rows show maxima. Clocks and images vary by row. Do not sum the rows.")}</p>
<div class="overflow" tabindex="0"><table><thead><tr><th>{t("区间","Interval")}</th><th>F407</th><th>G474</th><th>H743</th></tr></thead>
<tbody>{rows8}</tbody></table></div>
<p class="fineprint">{t("原始计量批次","Original measurement series")} · SDK <code>{p.data["timing_sdk"][:12]}</code></p>
<p>{t("C03、C12 仍为 UNKNOWN。包含局部切换、定时器响应、有限观测与不同分辨率的数据。应用时限需要单独的假设和余量分析。",
       "C03 and C12 remain UNKNOWN. These are partial paths and finite observations at different resolutions. Analyze assumptions and slack for each deadline.")}</p>
{p.link("docs",t("查阅计量边界与条件分析","See boundaries and assumptions"))}</section>"""


GROUPS = {
    "A": ("操作系统功能", "Functionality"), "B": ("系统保护", "Protection"),
    "C": ("实时与稳定性", "Timing & stability"), "D": ("工程质量", "Engineering"),
    "E": ("集成方责任", "Integration"), "R": ("研究扩展", "Research"),
}
STATES = ("PASS", "FAIL", "UNKNOWN", "N/A")


def hardware(p):
    t, data = p.t, p.data["bench"]
    uart, can, tf, dual, adc = (data[k] for k in ("serial", "can", "card", "dual", "adc"))
    follow = data["followup"]
    counts, relay, card, errors = (follow[k] for k in ("can", "relay", "card", "adc"))
    a, b = counts["F4-A"], counts["F4-B"]
    def markers(site):
        record = follow["withdraw"][site]["observed"]
        return " / ".join(str(record[k]["count"]) for k in ("cancel", "timeout", "fault"))
    ram = {key: errors["reference"][key] + errors["copy"][key] for key in ("words", "wrong")}
    rows = [
        ("A28", "UART · F4-B ↔ F4-C", "Standard · 115200 8N1",
         t(f'C → B {uart["to_b"]:,} B，B → C {uart["to_c"]:,} B。逐字节校验，分两次换向。C 为专用对端。',
           f'C → B {uart["to_b"]:,} B and B → C {uart["to_c"]:,} B. Bytes checked in separate runs. C used a dedicated peer.')),
        ("A28", "CAN · F4-A ↔ F4-B", "Standard · 500 kbit/s",
         t(f'{can["rounds"]:,} 轮请求与应答，中途重启 A 应用。另测对端静默 {can["silent"]} 次。拥塞段提交 {can["accepted"]} 次，取到 {can["received"]} 帧，{can["blocked"]} 次返回 WOULD_BLOCK。',
           f'{can["rounds"]:,} exchanges with an A application restart. {can["silent"]} unanswered attempts with the peer offline. Under pressure, {can["accepted"]} accepted, {can["received"]} received, {can["blocked"]} WOULD_BLOCK.')),
        ("A30", "TF · H743 + F4-A", "Standard · SDMMC1 / SDIO",
         t(f'H743 读 {tf["size"]:,} B 用时 {tf["ticks"]} ms，F4-A 读 {card["size"]:,} B 用时 {card["ticks"]} ms。重复读 LBA0，匹配裸机对照。',
           f'H743 read {tf["size"]:,} B in {tf["ticks"]} ms. F4-A read {card["size"]:,} B in {card["ticks"]} ms. Repeated LBA0 reads matched bare-metal references.')),
        ("B13h", "TF · F4-C", "Protected · SDIO",
         t(f'{tf["requests"]} 个 32 B 读取，重组后匹配裸机参考。同期完成 {tf["audit"]} 次审计记录。',
           f'{tf["requests"]} reads of 32 B matched the bare-metal reference after assembly. {tf["audit"]} audit records in parallel.')),
        ("B13h", "TF + NOR · H743", "Protected · SDMMC1 + QUADSPI",
         t(f'{dual["rounds"]} 轮，只读 TF {dual["card"]} 次、NOR {dual["nor"]} 次。卡应用暂停 {dual["stopped"]} 轮，期间 NOR 完成 {dual["isolated"]} 次。控制最大间隔 {dual["gap"]} ms，漏期 {dual["missed"]}。',
           f'{dual["rounds"]} rounds, {dual["card"]} TF and {dual["nor"]} NOR reads. NOR completed {dual["isolated"]} while the card app stopped for {dual["stopped"]} rounds. Largest control gap {dual["gap"]} ms, {dual["missed"]} missed.')),
        ("C09", "ADC · F4-A", "Protected · WFI",
         t(f'第 {adc["vcp_round"]} 轮串口快照通过。固件 {adc["comparisons"]} 次内部比对一致。SWD 在线读取的 {adc["online"]} 组固定参考均不符。',
           f'Serial frame verified at round {adc["vcp_round"]}. All {adc["comparisons"]} firmware comparisons matched. Live SWD missed the fixed reference in all {adc["online"]} groups.')),
        ("A28", t("CAN · 逐帧确认", "CAN · Per-frame checks"), "Standard · 500 kbit/s",
         t(f'A 成功发送 {a["sent"]:,} 帧。B 成功发送 {b["sent"]:,} 帧，另有 {b["lost"]} 次仲裁失败。双方发送成功位图均与对端接收一致。',
           f'A sent {a["sent"]:,} frames. B sent {b["sent"]:,} and lost arbitration {b["lost"]} times. Both TX success maps matched peer reception.')),
        ("A28", "CAN ↔ UART · 3 × F407", "A / B Protected · C Standard",
         t(f'三端各收发 {relay["F4-A"]["exchanges"]} 轮。A 同期读卡，B 完成 {relay["F4-B"]["auxiliary"]} 次 OLED 更新。首轮屏幕超时后拆分初始化，保留失败和重测记录。',
           f'{relay["F4-A"]["exchanges"]} exchanges per site. A read the card while B sent {relay["F4-B"]["auxiliary"]} OLED updates. Setup was split after a timeout. The first run is preserved.')),
        ("B13h", t("TF · 撤销与重启", "TF · Cancellation and restart"), "Protected · F4-A + H743",
         t(f'取消、超时、应用故障前的读命令样本数为 A {markers("F4-A")}，H7 {markers("H7")}。两板均恢复读取。未覆盖移除和在途写入。',
           f'CMD17 samples before cancel, timeout and fault. A {markers("F4-A")}, H7 {markers("H7")}. Reads resumed on both. Removal and active writes remain open.'))
    ]
    cards = "".join(f'<article><a class="plain" href="#{code}">{code} {icon("right")}</a>'
                    f'<h3>{name}</h3><small>{setup}</small><p>{text}</p></article>'
                    for code, name, setup, text in rows)
    return f"""<section class="notes" id="bench"><h2>{t("四板短测","Four-board trials")}</h2>
<p>{t("F4-A、B、C 为三块独立的 F407。时间按板上 1 ms tick 计。下面是分项实验，B 板卡槽异常单列。每张卡片可回到相应验收项。",
      "F4-A, B and C are separate F407 boards. Times use nominal 1 ms ticks. These are separate trials. The B slot fault is tracked separately. Follow an ID to its criterion.")}</p>
<div class="topics">{cards}</div>
<p class="fineprint">{t(f'ADC 卡片保留首次串口实验。后续对照中，在线读取的 Flash 错字 {errors["flash"]["wrong"]}/{errors["flash"]["words"]}，SRAM 错字 {ram["wrong"]:,}/{ram["words"]:,}。详见验证包 tests/alpha/ 下的 FIELD30、LINKS 和 MONITOR。',
                        f'The ADC card shows the first serial trial. Follow-up live reads found {errors["flash"]["wrong"]}/{errors["flash"]["words"]} wrong Flash words and {ram["wrong"]:,}/{ram["words"]:,} wrong SRAM words. See FIELD30, LINKS and MONITOR under tests/alpha/ in the verification kit.')}</p></section>"""


def duration(p):
    t, data = p.t, p.data["overnight"]
    head = f'<section class="notes" id="duration"><h2>{t("四板持续运行", "Four-board endurance")}</h2>'
    jump = f'<a class="plain" href="#C06">C06 {icon("right")}</a>'
    if data is None:
        return head + "<p>" + t("当前草稿未包含完整长测记录。", "This draft has no complete endurance record.") + " " + jump + "</p></section>"
    rows = []
    for r in data["sites"]:
        rows.append(f'<tr><th scope="row">{esc(r["name"])}</th>'
                    f'<td><b class="state {r["status"]}">{r["status"]}</b></td>'
                    f'<td>{r["elapsed"]/1000:,.3f}</td><td>{r["usable"]}/{r["groups"]}</td>'
                    f'<td>{r["loops"]:,}</td><td>{r["restarts"]:,}</td><td>{r["missed"]}</td>'
                    f'<td>{r["start"]} → {r["end"]}</td></tr>')
    can = "" if data["can_complete"] else t("外部 CAN 存在采集缺口，连续性为 UNKNOWN。",
                                             "External CAN continuity is UNKNOWN due to incomplete observations.")
    columns = [t("站点","Site"), "CPU", t("主机秒","Host s"), t("有效组","Groups"), t("轮数","Rounds"),
               t("应用重启","App restarts"), t("漏期","Misses"), t("启动计数","Boot count")]
    return head + f"""
<p>{t("Protected 混合负载。F407 使用 96 MHz，H743 使用 128 MHz。每板独立检查 12 小时、144 组采样、至少 539,988 轮、启动记录与目标读回。",
      "Protected mixed load at 96 MHz on F407 and 128 MHz on H743. Each board is assessed over 12 hours, with 144 groups, at least 539,988 rounds, a boot record and image readback.")}</p>
<div class="overflow" tabindex="0"><table><thead><tr>{"".join(f"<th>{h}</th>" for h in columns)}</tr></thead>
<tbody>{"".join(rows)}</tbody></table></div>
<p class="fineprint">{t("应用重启由故障和超预算注入触发。轮数是起止差，采样缺口不作补齐。", "Injected faults and budget stops trigger app restarts. Round counts are endpoint differences. Observation gaps remain open.")}
{can} {t("H743 历史回退原因仍待查。逐板记录见验证包 tests/alpha/NIGHT.md。", "The earlier H743 regression remains unexplained. See tests/alpha/NIGHT.md in the verification kit.")}
{jump}</p></section>"""


def verification(p):
    t = p.t
    rows = p.data["criteria"]
    intro = p.heading(t("验收与证据", "Verification and evidence"),
                      t("按编号、状态或能力查找验收项。展开查看历史映射、证据文件及其 SHA-256。",
                        "Filter by ID, status or scope. Expand a row to see earlier decisions, evidence files and SHA-256."))
    statuses = "".join(f'<option value="{s}">{s}</option>' for s in STATES)
    groups = "".join(f'<option value="{s}">{s} · {v[p.lang]}</option>' for s,v in GROUPS.items())
    modes = "".join(f'<article><h3>{k}</h3><strong class="state {v["status"]}">{v["status"]}</strong>'
                    f'<p>{t("公共参考检查", "Core checks")} · {v["total"]}</p></article>'
                    for k, v in p.data["modes"].items())
    other = sum(r["status"] == "UNKNOWN" and r["section"] != "R" for r in rows)
    modes += f"""<article><h3>{t('待补证据','Open evidence')}</h3><strong>{other}</strong>
<p>{t('不含独立研究扩展','Excludes research')}</p></article>"""
    items = []
    for r in rows:
        code, section, status = r["id"], r["section"], r["status"]
        details = ""
        for key, result in r["evidence"]:
            item = p.data["records"][key]
            details += (f'<li><div><b>{esc(key)}</b><small class="state {result.replace("/", "")}">{result}</small></div>'
                        f'<code>{esc(item["path"])}</code><code class="hash">SHA-256 {esc(item["sha"])}</code></li>')
        if not details:
            reason = t("受适用性规则约束。新增支持或相关源码变化时必须重新评估。",
                       "Conditional applicability. Reopen on new support or changes to watched inputs.")
            details = f'<li>{reason}<code>tests/acceptance/applicability.json</code></li>'
        earlier = " · ".join(f'{x["id"]} {x["grade"]}' for x in r["history"])
        before = (f'<p>{t("历史映射","History")} 　{esc(earlier)}</p>' if earlier else "")
        subset = " + ".join(r["modes"]) or t("单独评估","Separate scope")
        links = " · ".join(r["boards"]) or t("无关联样例","No linked sample")
        items.append(f"""<details data-mcu="{' '.join(r["boards"])}" id="{code}" data-group="{section}" data-grade="{status}" data-mode="{' '.join(r["modes"])}">
<summary><code>{code}</code><span>{esc(r["title"][p.lang])}</span><small>{GROUPS[section][p.lang]}</small>
<b class="state {status.replace('/', '')}">{status}</b>{icon('right')}</summary>
<div class="sources"><p>{t("公共参考范围","Core scope")}　{subset}　 {t("关联样例","Related targets")}　{links}</p>{before}<ul>{details}</ul>
<a class="plain" href="#{code}">{icon('external')} {t("此项链接","Direct link")}</a></div></details>""")
    return intro + port_scope(p) + matrix_heading(p) + f"""<div class="totals">{modes}</div>
<p class="boundary">{t("公共参考检查不包含每种可选外设。Protected 原生存储 B13h 仍为 UNKNOWN。选择实物介质、DMA 或具体时限时还须核查相关依赖。",
"Core checks exclude optional devices. Native Protected storage B13h remains UNKNOWN. Include the relevant dependencies for physical media, DMA and declared deadlines.")}</p>
<a class="plain" href="#bench">{icon("pulse")} {t("查看四板短测","See four-board trials")}</a> ·
<a class="plain" href="#duration">{t("持续运行","Endurance")}</a>
<div class="filter"><label class="search">{t("关键词","Search")}<span>{icon("search")}<input type="search" id="search" placeholder="B13h, DMA, C03…"></span></label>
<label>{t("范围","Scope")}<select id="group"><option value="all">{t("全部范围","All scopes")}</option>{groups}</select></label>
<label>{t("状态","Status")}<select id="grade"><option value="all">{t("全部状态","All results")}</option>{statuses}</select></label>
<label>{t("公共参考","Core subset")}<select id="mode"><option value="all">{t("所有条目","All criteria")}</option>
<option>Standard</option><option>Protected</option></select></label>
<label>{t("关联板卡","Related board")}<select id="mcu"><option value="all">{t("所有条目","All criteria")}</option>
<option>F407</option><option>G474</option><option>H743</option></select></label><button class="plain" id="clear">{t("重置","Reset")}</button></div>
<p class="boundary">{t("按板卡查找相关样例。状态适用于该项的证据范围，不能推断每块板均符合全部判据。",
"Board filters show related samples. Status applies to the recorded scope and does not imply every case ran on that board.")}</p>
<div class="tablehead"><div><b id="count" aria-live="polite">{len(rows)}</b> / {len(rows)}</div>
<a class="plain" href="{p.prefix}data/verification.csv" download>{icon("down")} CSV</a></div>
<div class="matrix">{"".join(items)}<p id="empty" hidden>{t("没有匹配项，试试重置筛选条件。","No matches. Reset the filters to start over.")}</p></div>
{hardware(p)}
{duration(p)}
<section class="notes"><h2>{t("如何复核","How to review")}</h2>
<p>{t("PASS 只覆盖记录的条件。UNKNOWN 表示尚未取得充分证据，N/A 为当前条件下不适用。历史结论保留原来的要求。研究项独立统计。",
"PASS covers only the recorded conditions. UNKNOWN means insufficient evidence. N/A is conditional. Previous decisions retain their original scope. Research is tracked separately.")}</p>
{p.code("python tests/acceptance/scope.py --check --negative\npython tests/acceptance/engineering.py --find B13h")}</section>"""


def downloads(p):
    t = p.t
    meta, links = p.meta, p.links
    local = not links or not links["public"]
    titles = {
        "windows-x64": ("Windows x64", t("SSStudio、CLI、校验器、VSIX 和源码。需单独安装编译工具。","SSStudio, CLI, verifier, VSIX and source. Install compilers separately.")),
        "sdk": (t("源码 SDK", "Source SDK"), t("内核、移植、工具源码、接口和完整文档。","Kernel, ports, tool sources, interfaces and full documentation.")),
        "examples": (t("示例工程", "Examples"), t("工程源文件与两份配置。配合同版本 SDK 使用。","Source projects and both configuration files. Use with the matching SDK.")),
        "verification": (t("验证资料", "Verification"), t("验收矩阵、实测结果和复核材料。","Acceptance matrix, measurements and review material.")),
    }
    items = []
    for key, (label, desc) in titles.items():
        name = "SSRTOS-" + meta["tag"] + "-" + key + ".zip"
        action = f'<span class="pending">{t("待发布","Pending release")}</span>'
        checksum = ""
        if links:
            item = links["files"][name]
            action = (f'<a class="button outline" href="{esc(links["urls"][name])}" download>'
                      f'{icon("down")}{item["bytes"] / 1048576:.2f} MiB</a>')
            checksum = f'<code class="hash">SHA-256 {item["sha256"]}</code>'
        items.append(f'<article><div>{icon("folder")}<h3>{label}</h3><p>{desc}</p>'
                     f'<code>{name}</code>{checksum}</div>{action}</article>')
    note = t("本地候选版尚未正式发布。自研部分采用 MIT 许可，第三方组件保留原条款。用户应用可自行选择许可。",
             "Local candidate awaiting publication. Original work is MIT licensed. Third-party terms remain in force. You choose your application license.")
    if links and not local:
        note = t("以下文件来自绑定的 GitHub Release。使用前请核对摘要。","Assets are bound to the GitHub Release. Check hashes before use.")
    intro = p.heading(t("获取 SSRTOS", "Get SSRTOS"), note)
    checks = ""
    if links:
        checks = "".join(f'<a class="plain" href="{esc(links["urls"][key])}" download>{icon("down")}{key}</a>'
                         for key in ("SHA256SUMS.txt", "release.json"))
    origin = esc(p.data["git"] or t("未绑定","Unbound"))
    verify = 'Get-FileHash -Algorithm SHA256 .\\SSRTOS-' + meta["tag"] + '-windows-x64.zip'
    return intro + f"""<section class="packages"><div class="tablehead"><h2>{p.tag}</h2>{checks}</div>
{''.join(items)}</section><section class="notes"><h2>{t("核对版本与文件", "Verify files and revision")}</h2>
<p>{t("对照校验表核查压缩包，解压后再核对包内清单。CLI 与 VSIX 的组件版本为 0.1.0，预发布身份以本页版本、Git 提交和清单为准。",
       "Compare each archive with the checksum file. Verify the installed manifest after extraction. CLI and VSIX use component version 0.1.0. The preview is identified by tag, commit and manifest.")}</p>
{p.code(verify)}
<div class="ids"><code>Git　{origin}</code><code>SDK　{esc(p.data["firmware"])}</code></div>
<a class="plain" href="{p.prefix}data/snapshot.json" download>{icon("down")} {t("本站数据快照","Site data snapshot")} · JSON</a></section>"""
