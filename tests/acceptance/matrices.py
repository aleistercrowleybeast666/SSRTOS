"""Acceptance claims. Board outcomes come from the current baseline only."""
from dataclasses import dataclass
from collections import Counter
from pathlib import Path

from boards_report import BOARDS, md_table
from replay import require

VALID = {"PASS", "FAIL", "UNKNOWN", "N/A"}
VAL = "../../tests/acceptance/validation/"
LINKS = {
    "editor": ("编辑器实测", "editor.json"),
    "apps": ("应用专项", "applications.json"),
    "move": ("八项换根", "rebuild.json"),
    "raw": ("原摘要差异", "commands.json"),
    "source": ("源码清单", "source_review.json"),
    "limit": ("复杂度", "functions.csv"),
    "archive": ("回放", "replay.json"),
    "ports": ("静态移植", "check-port-sources.json"),
}
MODELS = {"meter_model", "calendar_model", "dma_model", "ram_model"}


@dataclass(frozen=True)
class Row:
    key: str
    name: str
    criterion: str
    tests: str = ""
    cases: str = ""
    demos: str = ""
    extra: str = ""
    doc: str = ""
    gap: str = ""
    targets: tuple = tuple(BOARDS)


def group_status(values):
    require(values and all(v in VALID for v in values), "invalid or empty decision")
    for value in ("FAIL", "UNKNOWN", "PASS", "N/A"):
        if value in values:
            return value


# No group or row inherits success from a neighboring test.
FUNCTIONS = {
    "启动、调度和资源": [
        Row("F01", "启动与计时", "内部时钟、复位向量、无外接引脚启动。两次完整采样之间线程有进展。", "bench compact_profiles", "boot core", "minimal"),
        Row("F02", "抢占与上下文", "多线程切换、浮点寄存器和消息传递。M4 / M7 汇编填充另有 CPU 仿真。", "frames fill_blocks", "core", "ipc", doc="ARCHITECTURE"),
        Row("F03", "就绪队列和时间片", "优先级与同级轮转按配置选择就绪线程。复查预留线程上限，不声称测得每次轮转耗时。", "rust ready_dynamic", doc="READY_QUEUE"),
        Row("F04", "睡眠与唤醒", "阻塞、通知、定时唤醒和延迟采样能区分，不把采样间隔当纯切换代价。", "rust compact_profiles", "compact latency", doc="LATENCY"),
        Row("F05", "周期与截止", "检查周期发布、完成和故意不完成作业的截止事件。", "realtime job_sampling partition_trace", "realtime jobs partition", "realtime partition", doc="JOB_TRACE"),
        Row("F06", "应用生命周期", "暂停保留现场、恢复继续、重启重建并推进代数，监督者在运行。", "bench rust", "lifecycle recovery", doc="PROTECTED"),
        Row("F07", "静态资源", "构建前核对资源表和限制，链接后复查实际区域、栈和静态容量。", "scopes guard_profiles rust", "memory", "components protected_memory"),
        Row("F08", "Standard 有界动态资源", "仅用配置预留额度，验证动态线程就绪项和 C / Rust 动态示例。无跨应用堆保证。", "rust ready_dynamic", demos="dynamic rust_dynamic", doc="READY_QUEUE"),
        Row("F09", "应用内块池", "转移所有权，覆盖耗尽、等候、释放、退出和重启回收。", "block_ipc rust_sdk", "blocks", "blocks", doc="BLOCKS"),
    ],
    "IPC 和应用连接": [
        Row("F10", "互斥锁与继承", "竞争、继承传播、移交、持有者故障和超时有界处理。", "rust lock_recovery", "lock_recovery", "ipc", doc="IPC_VERIFICATION"),
        Row("F11", "信号量、通知和队列", "构建不同 IPC 组合并检查状态、等待、唤醒、超时和满队列处理。", "ipc_matrix rust", "core", "ipc", doc="IPC_VERIFICATION"),
        Row("F12", "事件与等待集合", "校验位掩码、事件传播、声明顺序、无等待集合裁剪和跨域拒绝。", "event_ipc", "events", "events", doc="EVENTS"),
        Row("F13", "Stream 与消息", "字节环、跨界、短读和带长度消息按声明处理。", "byte_ipc frames", "frames", "frames"),
        Row("F14", "应用端口、直连与总线", "局部端口号由配置路由。检查订阅分发、拥塞、状态过期和请求应答。", "editor rust", "access records", "bus", doc="RECORD_PORTS"),
        Row("F15", "定长结构体互通", "C 与 Rust 按相同宽度和版本传递 Queue / State，检查不一致声明、表偏移、序号与代数。", "record_ports rust_sdk", "records", "protected_records", "apps", "RECORD_PORTS"),
        Row("F16", "单写多读", "以内核持有的槽和受检复制实现已配置读者的一致快照。发布结果按目的端检查。", "rust record_ports", "records", "protected_records", doc="RECORD_PORTS"),
        Row("F17", "跨应用裸共享指针", "当前接口不提供跨域任意可写映射。应用内块池不得当作跨域零拷贝。", gap="N/A", doc="RECORD_PORTS"),
    ],
    "片内外设和驱动": [
        Row("F18", "授权和资源推导", "核对控制器、端点、实例、独占权、时钟、引脚及链接表。", "device_grants stepped_io", "device", doc="DEVICE_PERMISSIONS"),
        Row("F19", "社区驱动包", "按清单推导权限，支持应用内和独立应用接入。拒绝内容变化、权限冲突和不兼容接口。", "tmp102 packages", demos="driver", doc="DRIVER_PACKAGES"),
        Row("F20", "GPIO 与片上路由", "静态引脚冲突、保留调试资源和权限检查，未驱动实际外部负载。", "device_grants editor", demos="minimal_led", doc="CONFIGURATION"),
        Row("F21", "连续 SPI 与组合 I²C", "检查多字节、片选、重复起始、长度、轮询、错误和取消状态，模板只做目标构建。", "rust stepped_io tmp102", demos="stepped_io", doc="STEPPED_IO"),
        Row("F22", "SPI / I²C 外部事务", "当前制品未接已知从机及逻辑分析仪，片选时序、ACK、读回及总线忙恢复待测。", cases="?", gap="UNKNOWN", doc="STEPPED_IO"),
        Row("F23", "UART 事务", "检查中断接收配置、空接收、分步发送、队列边界和超时。无引脚工况未测外部收发。", "console_rx stepped_stand", "stepped io_trace", doc="STEPPED_IO"),
        Row("F24", "USART2 TX DMA", "控制器完成、超时、取消、重用及缓存处理符合配置。", "rust dma_model", "dma dma_recovery", doc="DMA_MODEL"),
        Row("F25", "内部模拟量", "内部通道转换与授权、计时和超时，未作幅值校准。", "adc adc_window", "adc adc_window adc_trace", doc="ANALOG"),
        Row("F26", "定时器", "内部计数、控制、独占、对端进展和错误参数。未测输出波形。", "timer_control", "timer", doc="TIMER_CONTROL"),
        Row("F27", "FDCAN 内部回环", "G474 与 H743 内部发送及接收有进展。F407 为 bxCAN，不适用。", cases="fdcan", targets=("g474rc", "h743zi")),
        Row("F28", "外部串口与 CAN", "当前工况未建立外接对端。以往串口发送未收到预期帧，见已知问题。", cases="?", gap="UNKNOWN", doc="KNOWN_ISSUES"),
        Row("F29", "SD 只读路径", "检查控制器独占、读块范围、链接表和仿真拒绝。未接卡。", "sd_read", demos="sd_read sd_fat", doc="SD_READ"),
        Row("F30", "外接 SD 卡", "需要实卡、接线和可核对内容的介质。当前验收不包含写卡。", cases="?", gap="UNKNOWN", targets=("f407ve","h743zi"), doc="SD_READ"),
    ],
    "服务和开发界面": [
        Row("F31", "可选服务", "按需链接工作、日志、软件看门狗、参数与命令接口，验证命令交互和服务组合。", "service_matrix service_policy", "services", "services", doc="SERVICE_GUIDE"),
        Row("F32", "Shell 与调试", "C、Rust 控制台和六应用示例用 QEMU 串口逐条核对应答，主机检查编辑、溢出及重新同步。", "console_rx", demos="shell rust_console comprehensive", extra="apps", doc="SERVICE_GUIDE"),
        Row("F33", "应用控制与授权", "内存命令可按授权暂停、恢复、启停目标，未授权操作拒绝。", "service_policy", "services", "services", "apps", "SERVICE_GUIDE"),
        Row("F34", "在线观察", "只读线程、允许查看的故障和执行计数。拒绝撕裂、过期和与 Flash 不匹配的样本。", "observer", "observer", "observer", doc="INSPECTION"),
        Row("F35", "文件、网络与升级子集", "内存 FAT16、IPv4/UDP 回环、候选镜像校验和同时运行的闭环。", "loaded_control", "telemetry firmware_check service_load", "telemetry firmware_check", doc="SERVICES"),
        Row("F36", "未实现的产品功能", "未提供完整外网服务、掉电安全的写入切换和引导回滚。不能依赖候选校验器完成升级。", gap="N/A", doc="KNOWN_ISSUES"),
        Row("F37", "统一 CLI", "同一工程的校验、构建、仿真、核对、烧录计划与实际模式一致，旧命令不再决定成熟度。", "cli_help scopes", doc="VERIFICATION"),
        Row("F38", "SSStudio", "浏览器中的页面、语言、蓝色深浅主题、配置回写和诊断，以及原生 WebView2 自检。", "editor", extra="editor", doc="WINDOWS"),
        Row("F39", "VS Code", "隔离安装、受限模式、命令注册、悬停、补全、在线诊断、编辑器和烧录预览。", "editor", extra="editor", doc="WINDOWS"),
        Row("F40", "IOC 与 SVD", "检查导入、保留中断、DMA 配置、器件不符、迁移预览和重复导入。范围限已支持字段。", "editor port_contract", doc="CONFIGURATION"),
        Row("F41", "开发教程和模板", "按教程源码创建线程。39 个目标模板、35 个仿真镜像、4 次按预期拒绝和 25 个可选芯片组合。", "tutorial all_examples starters", doc="APPLICATION_DEVELOPMENT"),
        Row("F42", "C / Rust 混合", "编译、独立链接、调用、借用与析构约束，固定消息在真实分区间往返。", "rust_sdk record_ports", "records", "mixed c_app rust_app protected_records", "apps", "API"),
    ],
    "制品、复现和移植": [
        Row("F43", "裁剪与用量", "比较定时器、服务、IPC、采样与驱动移除后的目标镜像，以及 Flash 和 RAM 布局。", "compact_profiles timer_control ipc_matrix job_sampling service_matrix tmp102", doc="FOOTPRINT"),
        Row("F44", "原始命令摘要相同", "在新目录重建 8 个工程，原始命令文件都包含新根目录，严格逐字节等同条件未满足。", extra="raw"),
        Row("F45", "可复现固件", "同工具链、独立目录和相同配置重建 8 份，核对所有 ELF、输入、资源与参数。只允许 SDK 和工程根目录迁移。", extra="move"),
        Row("F46", "内核与移植源码", "检查依赖方向、能力表、类型、汇编 ABI、SVC 和定时器。覆盖两类 Thumb 目标和三个 P0 的 Standard / Protected。", "check-port-sources port_static clippy", extra="ports", doc="PORT_STATIC"),
        Row("F47", "M3 适配", "F103C8 Standard 交叉构建、CPU 代理启动、自检与拒绝不支持的 Protected。无 F103 实板数据。", "port_contract port_static adc", demos="f103 f103_adc", doc="F103"),
        Row("F48", "开发者移植入口", "运行最小模板、检查能力、SVD 和受影响组件。新平台须自行验证硬件条件。", "port_contract port_schedule", doc="PORTING"),
        Row("F49", "其他 CPU 与实板", "本轮不新增非 P0 / P1 平台工作。F103 板卡、其他 Cortex-M、Cortex-R 和 RISC-V 实板均在范围外。", gap="N/A", doc="PORTING"),
    ],
}

PROTECTION = {
    "空间、特权与访问控制": [
        Row("P01", "内核与应用", "非特权访问内核 RAM 触发 MemManage，保留可用的故障字段。", "guard_profiles", "memory", "protected_memory", doc="PROTECTED"),
        Row("P02", "应用之间", "读另一应用 RAM 产生预期异常。独立监督线程继续工作。", "guard_profiles", "memory", doc="PROTECTED"),
        Row("P03", "栈底和异常帧", "检查 32 B 守卫、异常时不可信帧、初始栈布局及边界错误。", "frames ram_model", "memory lifecycle", doc="RAM_RESTART"),
        Row("P04", "SVC 与访问权限", "核对非特权线程入口、系统调用编号、对象归属、调用者范围与无权限路径。", "check-port-sources port_static device_grants rust", "device access", extra="ports", doc="PROTECTED"),
        Row("P05", "寄存器访问", "未授权设备调用拒绝。直接读取 TIM2 时捕获异常地址，获准应用继续发布。", "device_grants", "device", "protected_device", doc="DEVICE_PERMISSIONS"),
        Row("P06", "IPC 和共享读者", "相同本地编号互不越权。核对拒绝、隔离队列、State、版本、停止后进度和代数。", "byte_ipc event_ipc record_ports", "access records", "protected_access protected_records", "apps", "RECORD_PORTS"),
        Row("P07", "应用内部错误", "共享同一地址空间的线程、合法缓冲区内的数据语义和任意用户算法不在应用间隔离承诺内。", gap="N/A", doc="SAFETY_MANUAL"),
    ],
    "设备、DMA 和可信范围": [
        Row("P08", "可信边界", "普通驱动包进入应用。检查独立应用接入、禁止不合规合并、过期权限、源码和清单冲突。", "tmp102 packages", doc="DRIVER_PACKAGES"),
        Row("P09", "片内设备与 IRQ", "检查独占、路由、中断号、优先级、保留资源、信号来源与静态设备授权。", "editor budget_timer stepped_io device_grants", "stepped adc_window", doc="DEVICE_PERMISSIONS"),
        Row("P10", "TX DMA 所有权", "限定 USART2、内核暂存、在途故障、取消、超时、跨代复用、请求及通道状态。", "dma_model", "dma dma_recovery", doc="DMA_MODEL"),
        Row("P11", "H743 缓存", "核对启用配置、实际缓存行、暂存复制和通道完成，仅覆盖此内存布局和流向。", "bench", "dma", doc="DRIVER_TIMING", targets=("h743zi",)),
        Row("P12", "分步事务", "检查 SPI / I²C 状态推进、收发权限、取消、忙与错误。实板覆盖片内 ADC 和无接线串口。", "stepped_stand stepped_io tmp102 adc_window", "stepped io_trace adc_trace", doc="STEPPED_IO"),
        Row("P13", "任意在途外设均已静止", "对挂死总线、外设持续驱动、部分写入、外部副作用和所有 DMA 主设备尚无统一静止证明。", cases="?", gap="UNKNOWN", doc="DMA_MODEL"),
        Row("P14", "任意特权扩展", "未授权第三方扩展不属于已验证的可信基。替换官方后端或引入特权插件须扩大复审范围。", gap="N/A", doc="SAFETY_MANUAL"),
    ],
    "时间与资源隔离": [
        Row("P15", "预算硬件要求", "三款 P0 强制使用 TIM5 和比较中断，拒绝占用、中断向量替换与不兼容休眠。", "budget_timer check-port-sources", "quota", doc="TIME_PROTECTION"),
        Row("P16", "线程与应用分账", "分派授权、切换按真实计数结算，一段只向实际线程及所属应用各记一次。同 tick 多次切换有记录。", "quota_trace meter_model", "quota", doc="TIME_PROTECTION"),
        Row("P17", "超额处置", "故意死循环，检查比较到期、两级预算耗尽事件、暂停、重启和其他应用进度。", "quota_trace", "quota timing", "protected_timing", doc="TIME_PROTECTION"),
        Row("P18", "固定窗与补充", "工作窗口、空隙、跨帧、延迟推进、固定相位补充和到期处置与逐步模型对照。", "calendar_model meter_model interval_trace", "lock_trace io_trace adc_trace", doc="TIME_PROTECTION"),
        Row("P19", "时钟回绕", "检查从最大值回到低数值的计费与调度模型及超出容许范围时的拒绝。实板自然回绕仅作为历史对照。", "meter_model calendar_model quota_trace", doc="TIME_PROTECTION"),
        Row("P20", "时钟配置限制", "核对 HSI、保留资源和重装值，拒绝不满足当前计费契约的配置。动态调频和任意深睡不在契约内。", "budget_timer bench_profiles realtime", doc="TIME_PROTECTION"),
        Row("P21", "分步外设与调度", "检查有负载时 SVC、异常及屏蔽区的有限样本，核对授权及超时后推进。", "interval_trace", "io_trace adc_trace lock_trace", doc="DRIVER_TIMING"),
        Row("P22", "等待与容量", "有界 IPC 组合、长事件链、阻塞超时、应用内块池耗尽、消息突发和满队列拒绝。", "rust ipc_matrix byte_ipc event_ipc block_ipc", "lock_recovery", "bus", doc="IPC_VERIFICATION"),
        Row("P23", "算法工作量", "核对继承传播步数、延期日历推进限制、RAM 重建区间和已列出的设备等待次数。分支有界不等于物理耗时已知。", "rust ram_model calendar_model", doc="RAM_RESTART"),
        Row("P24", "数值 T + Δ 保证", "末次比较到结算仍缺最大等待、总线阻塞和异常干扰的联合上界。各板的实测超额只作样本。", cases="?", gap="UNKNOWN", doc="TIME_PROTECTION"),
        Row("P25", "八项硬件时间界限", "中断、切换、不可抢占段、IPC、预算停止、窗口、故障恢复和 CPU 供应的物理界限逐项见时序报告。", cases="?", gap="UNKNOWN", doc="REALTIME"),
        Row("P26", "条件实时分析", "给定约束下逐相位核对窗口、竞争工作与时限。少一周期或一纳秒、虚报最小供应等反例被拒绝。", "realtime latency job_sampling partition_trace", doc="REALTIME"),
    ],
    "故障检测、恢复和进展": [
        Row("P27", "故障归属与保存", "核对异常类别、PC、SP、状态、可用故障地址、代数及观测顺序。未信任失效栈中的 PC。", "bench self_test", "memory device recovery", doc="PROTECTED"),
        Row("P28", "继续与重建", "暂停后按原上下文继续，重启后按新代数初始化，检查旧数据、栈、空隙和通信清理。", "ram_model fill_blocks", "lifecycle", doc="RAM_RESTART"),
        Row("P29", "重启风暴", "连续两次自动重启后，第三次异常进入停止。监督者在故障后继续。", "block_ipc", "recovery", "protected_recovery", doc="PROTECTED"),
        Row("P30", "持锁故障和移交", "故障时撤销锁与等待关系，检查下一所有者、超时和重启后使用。", "lock_recovery interval_trace", "lock_recovery lock_trace", doc="PROTECTED"),
        Row("P31", "在途故障与代数", "区分票据与代数。暂停保留、停止清理，失败时阻止复用，恢复后只有合法持有者可继续。", "dma_model rust", "dma_recovery", doc="DMA_MODEL"),
        Row("P32", "其他应用持续运行", "独立监督者及未停止的接收方必须跨采样持续推进，不能仅凭故障日志判定。", "checkpoint_replay", "access records timing lifecycle lock_recovery", doc="BENCH_RUNS"),
        Row("P33", "长时间进展", "H743 历史计数回退原因仍未知。三板本轮未做连续长测，断电或中断的片段不拼接。", cases="?", gap="UNKNOWN", doc="LONG_VERIFICATION"),
    ],
    "构建、模型和增量复查": [
        Row("P34", "强制配置", "缺少静态资源、MPU、权限、真实计费能力或必要验证时按具体约束拒绝。不以发行状态为条件。", "rust guard_profiles scopes budget_timer", doc="PROTECTED"),
        Row("P35", "构建与制品", "Protected 检查 O0、LTO 关闭、工具链、Lean 和段表。独立复核记录表、权限表与比较向量。", "incremental scopes device_grants budget_timer", extra="apps", doc="VERIFICATION"),
        Row("P36", "模型与实现对照", "Lean 库可构建。逐项对照计费、日历、DMA 及 RAM 区间模型和选定 Rust 路径。", "lake meter_model calendar_model dma_model ram_model", doc="VERIFICATION"),
        Row("P37", "独立应用与影响", "区分源码、接口变化、资源与时限耦合、未变应用和全局检查。前次制品缺失或损坏时不可借用旧结论。", "rust incremental editor", demos="incremental", doc="INCREMENTAL"),
        Row("P38", "同制品复用", "对完整目标 ID、配置、工具链、ELF、用量和硬件声明核对。匹配的失败优先于同一工况的通过。", "firmware_identity checkpoint_replay replay", extra="archive move"),
        Row("P39", "移植契约", "独立检查 Rust 类型和依赖、目标汇编、链接、特权和计时。CPU 代理与板级验证另记。", "port_static check-port-sources", extra="ports", doc="PORT_STATIC"),
        Row("P40", "F103 Protected", "没有对应的完整保护适配。当前只支持 Standard，拒绝行为已在功能表 F47 检查。", gap="N/A", doc="F103"),
        Row("P41", "机器码完全对应", "尚无从全部 Lean 语义经 Rust、汇编、工具链到最终硬件的端到端细化证明。", gap="UNKNOWN", doc="VERIFICATION"),
    ],
    "补充保证检查": [
        Row("P42", "公共源码复杂度", "本轮扫描的 core、kernel、app、comm、driver、dynamic 和 service 单个函数估计均不超过 15。", extra="source"),
        Row("P43", "移植与 SDK 复杂度", "按同一参考值 15 计算，ARM、STM32 与 SDK 仍有超限函数。属于维护指标，不能直接据此判定运行期隔离失效。", extra="limit"),
        Row("P44", "完整审查与覆盖", "unsafe 和汇编已有清单，尚缺逐项独立签审、当前制品 MC/DC 和工具链完整来源证明。", gap="UNKNOWN", doc="SAFETY_MANUAL"),
        Row("P45", "产品级要求", "第三方应用正确性、整机调度、环境、辐射和行业认证由集成方另行处理。", gap="N/A", doc="SAFETY_MANUAL"),
    ],
}

def label(command):
    if command.startswith("cargo test"):
        return "rust"
    if command.startswith("cargo clippy"):
        return "clippy"
    if command == "lake build":
        return "lake"
    return Path(command.split()[0]).stem


def short_status(counts):
    return " · ".join(f"{v} {counts.get(v, 0)}" for v in ("PASS", "FAIL", "UNKNOWN", "N/A"))


def assess(groups, board, latest, host_ids, demos, extra):
    result = []
    used = set()
    for section, items in groups.items():
        for row in items:
            require(row.key not in used and row.gap in ("", "N/A", "UNKNOWN"), "duplicate or invalid row")
            used.add(row.key)
            links, nonboard, grades = [], [], {}
            if row.key in ("P16", "P18", "P36"):
                links.append("[区间证明](TRACE.md)")
            if row.key in ("P03", "P04", "P15", "P35", "P41"):
                links.append("[制品指令](OBJECTS.md)")
            if row.key == "P44":
                links.append("[条件覆盖](COVERAGE.md)")
            for name in row.tests.split():
                entries = [cmd for cmd in host_ids if label(cmd) == name]
                require(entries, f"missing test {name}")
                for cmd in entries:
                    ident = host_ids[cmd]
                    links.append(f"[{ident}](HOST.md#{ident.lower()})")
                    nonboard.append(latest[cmd]["status"])
                if name in MODELS:
                    links.append(f"[{name.removesuffix('_model')}]({VAL}{name}.json)")
            for name in row.demos.split():
                require(name in demos, f"missing template {name}")
                nonboard.append(demos[name]["artifact"])
                links.append(f"[{name}](TEMPLATES.md#{name})")
            for name in row.extra.split():
                text, file = LINKS[name]
                links.append(f"[{text}]({VAL}{file})")
                nonboard.append(extra[name])
            if row.doc:
                links.append(f"[说明](../{row.doc}.md)")
            if row.gap:
                nonboard.append(row.gap)
            if row.cases and row.cases != "?":
                links.append("实板 " + " / ".join("`" + c + "`" for c in row.cases.split()))
            for key, (short, *_) in BOARDS.items():
                if key not in row.targets or not row.cases:
                    grades[key] = "N/A"
                elif row.cases == "?":
                    grades[key] = "UNKNOWN"
                else:
                    values = [board.status(key, c) for c in row.cases.split()]
                    require("N/A" not in values, f"missing applicable profile {row.key} {key}")
                    grades[key] = group_status(values)
            require(nonboard or row.cases, "no evidence rule for " + row.key)
            host = group_status(nonboard) if nonboard else "N/A"
            status = group_status([host, *grades.values()])
            result.append(dict(section=section, key=row.key, name=row.name, criterion=row.criterion,
                               host=host, boards=grades, status=status, links=links))
    return result


def render(rows, title):
    counts = Counter(r["status"] for r in rows)
    lines = [f"# {title}",
             "[验收导航](README.md) · [主机和模型](HOST.md) · [模板](TEMPLATES.md) · [时序](TIMING.md) · [缺口](CAPABILITIES.md)",
             f"**{len(rows)} 个判据**　{short_status(counts)}",
             "每行单独判定。主机列包括该行所列的静态、构建、工具、模型、仿真或离线复核。板卡列仅对应所列实板工况，点击板名查当前 ELF、批次、观测和原始数据。主机项不要求新烧录时，板卡列为 N/A。对硬件缺证的项目保留 UNKNOWN。",
             "同一判据需要多个结果时，先保留任何 FAIL，再检查 UNKNOWN。仅当适用项全部通过才为 PASS。全部不适用时为 N/A。行数用于定位工作，不计算综合通过率。"]
    heads = ["编号与项目", "判据或缺口", "主机", *[f"[{v[0]}]({v[0]}.md)" for v in BOARDS.values()], "结论", "依据"]
    for section in dict.fromkeys(r["section"] for r in rows):
        lines += ["## " + section, md_table(heads, [
            [f'<a id="{r["key"].lower()}"></a>**{r["key"]}** {r["name"]}', r["criterion"], r["host"],
             *r["boards"].values(), "**" + r["status"] + "**", " · ".join(r["links"]) or "按范围排除"]
            for r in rows if r["section"] == section])]
    lines.append("[功能矩阵](FUNCTIONS.md) · [保护矩阵](PROTECTION.md) · [复现方法](../../tests/acceptance/README.md)")
    return "\n\n".join(lines) + "\n"
