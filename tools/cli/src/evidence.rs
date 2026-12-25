//! Build provenance, post-link reports and conservative baseline selection.
use crate::{
    analysis,
    build::{text, write_json, Builder},
    impact,
    inputs::{self, Digests, Inputs},
    output, policy, proof, Fallible, Project,
};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use ss_config::Mode;
use std::{collections::BTreeMap, fs, path::Path};
const SCHEMA: u32 = 2;

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Manifest {
    schema: u32,
    pub project: Project,
    pub inputs: Inputs,
    pub dependencies: BTreeMap<String, Digests>,
    pub toolchain: String,
    pub command_digest: String,
    pub images: Digests,
    pub simulation: bool,
    pub kernel: String,
    pub files: Digests,
}

impl Manifest {
    // A digest over the manifest detects an interrupted write. Independently
    // check its internal references before trusting a component comparison.
    fn dependency(&self, label: &str) -> Option<&String> {
        let (kind, path) = label.split_once('/')?;
        match kind {
            "project" => self.inputs.project.get(path),
            "sdk" => self.inputs.sdk.get(path),
            "generated" => self.files.get(path),
            _ => None,
        }
    }

    fn check_components(&self) -> Fallible<()> {
        let system = &self.project.system;
        if self.files.get("toolchain.json") != Some(&self.toolchain)
            || self.files.get("commands.json") != Some(&self.command_digest)
            || self.dependencies.len() != system.apps.len()
            || (system.kernel.mpu && self.images.len() != system.apps.len())
        {
            return Err("SS452 incomplete component manifest".into());
        }
        for (index, app) in system.apps.iter().enumerate() {
            let deps = self
                .dependencies
                .get(&app.name)
                .ok_or("SS452 missing application dependencies")?;
            if self
                .project
                .build_sources(app)
                .any(|s| !deps.contains_key(&format!("project/{s}")))
                || deps
                    .iter()
                    .any(|(key, digest)| self.dependency(key) != Some(digest))
            {
                return Err(format!("SS452 inconsistent dependencies for {}", app.name).into());
            }
            if system.kernel.mpu {
                let file = self
                    .files
                    .get(&format!("app_{index}/app.bin"))
                    .ok_or("SS452 missing application binary digest")?;
                if self.images.get(&app.name) != Some(file)
                    || !self.files.contains_key(&format!("app_{index}/app.elf"))
                {
                    return Err(format!("SS452 inconsistent image for {}", app.name).into());
                }
            }
        }
        Ok(())
    }
}

fn read_json(file: &Path) -> Fallible<Value> {
    Ok(serde_json::from_slice(&fs::read(file)?)?)
}
fn baseline(out: &Path, simulation: bool) -> Fallible<Manifest> {
    if !output::managed(out)? {
        return Err("SS452 no build baseline".into());
    }
    let data =
        fs::read(inputs::local(out, "evidence.json")?).map_err(|_| "SS452 no build evidence")?;
    if fs::read_to_string(inputs::local(out, ".complete")?)?.trim() != ss_verify::hash(&data) {
        return Err("SS452 incomplete or altered evidence".into());
    }
    let record: Manifest = serde_json::from_slice(&data)?;
    if record.schema != SCHEMA
        || record.simulation != simulation
        || record.project.validate().is_err()
    {
        return Err("SS452 invalid baseline version or project".into());
    }
    for required in [
        "firmware.elf",
        "firmware.bin",
        "firmware.hex",
        "resolved.json",
        "image.json",
        "report.json",
        "impact.json",
        "commands.json",
        "toolchain.json",
    ] {
        if !record.files.contains_key(required) {
            return Err(format!("SS452 missing {required} fingerprint").into());
        }
    }
    if record.simulation
        && record.project.system.kernel.schedule_trace
        && !record.files.contains_key("schedule.bin")
    {
        return Err("SS452 missing schedule.bin fingerprint".into());
    }
    record.check_components()?;
    for (name, digest) in &record.files {
        let file =
            inputs::local(out, name).map_err(|_| format!("SS452 missing or redirected {name}"))?;
        if &inputs::sha(&file)? != digest {
            return Err(format!("SS452 evidence differs: {name}").into());
        }
    }
    impact::check_record(out, &record)?;
    Ok(record)
}
fn output_hashes(out: &Path) -> Fallible<Digests> {
    let mut result = Digests::new();
    let mut dirs = vec![out.to_owned()];
    while let Some(dir) = dirs.pop() {
        for item in fs::read_dir(&dir)? {
            let item = item?;
            let path = item.path();
            let label = item.file_name().to_string_lossy().to_string();
            if item.file_type()?.is_dir() && label.starts_with("app_") && dir == out {
                dirs.push(path);
                continue;
            }
            if !item.file_type()?.is_file() {
                continue;
            }
            if matches!(
                path.extension().and_then(|x| x.to_str()),
                Some(
                    "json"
                        | "log"
                        | "lean"
                        | "ld"
                        | "bin"
                        | "hex"
                        | "elf"
                        | "map"
                        | "d"
                        | "i"
                        | "gdb"
                        | "rs"
                        | "S"
                        | "c"
                        | "h"
                        | "md"
                )
            ) && label != "evidence.json"
            {
                result.insert(inputs::relative(out, &path)?, inputs::sha(&path)?);
            }
        }
    }
    Ok(result)
}
fn contracts(p: &Project) -> Value {
    let mut result = Vec::new();
    for a in &p.system.apps {
        let edges = p
            .system
            .connections
            .iter()
            .filter(|c| {
                p.source(&c.from)
                    .and_then(|v| p.port(v))
                    .is_some_and(|(app, _)| app.name == a.name)
                    || p.port(&c.to).is_some_and(|(app, _)| app.name == a.name)
            })
            .collect::<Vec<_>>();
        let supply = p
            .system
            .windows
            .iter()
            .filter(|w| w.app == a.name)
            .map(|w| u64::from(w.length_ticks))
            .sum::<u64>();
        result.push(json!({"name":a.name,"cpu":a.cpu,"flash_ceiling":a.flash_bytes,"ram_ceiling":a.ram_bytes,
            "ports":a.ports,"channels":edges,"threads":a.threads,"device_permissions":a.permissions,
            "inputs_require":a.inputs_require,"outputs_ensure":a.outputs_ensure,
            "recovery":a.recovery,"restart_safe":a.restart_safe,"max_block_ticks":a.max_block_ticks,
            "budget":a.budget_ticks,"replenishment":a.replenish_ticks,
            "gross_window_ticks_per_frame":supply,"supervises":a.supervises,"shell_control":a.shell_control,
            "ipc":a.ipc,"private_dynamic":a.dynamic,"libraries":a.libraries,
            "project_validation":"UNKNOWN"}));
    }
    json!(result)
}

fn markdown(report: &Value) -> String {
    let image = &report["image"];
    let flash = &image["flash"];
    let ram = &image["ram"];
    let status = report["status"].as_str().unwrap_or("");
    let mut md = format!(
        "# SSRTOS · {}\n\n**{status}** · {} · {}\n\n",
        report["project"].as_str().unwrap_or(""),
        report["mcu"].as_str().unwrap_or(""),
        if report["simulation"] == true {
            "仿真专用"
        } else {
            "目标固件"
        }
    );
    md += "## 按范围检查\n\n|范围|项目|结果|判据|\n|---|---|---|---|\n";
    for row in report["verification"]["checks"].as_array().unwrap() {
        md += &format!(
            "|{}|{}|{}|{}|\n",
            row["scope"].as_str().unwrap(),
            row["id"].as_str().unwrap(),
            row["status"].as_str().unwrap(),
            row["detail"].as_str().unwrap()
        );
    }
    md += "\n本次结论仅汇总构建制品。实板观测和用户项目的时限另列。\n\n";
    md+=&format!("|资源|字节|\n|---|---:|\n|Flash 编程内容|{}|\n|BIN（包含填充）|{}|\n|RAM 装载与预留|{}|\n|异常栈|{}|\n|应用线程栈合计|{}|\n|运行时结构体|{}|\n|其中系统服务|{}|\n\n",flash["programmed_bytes"],flash["raw_bin_bytes"],ram["loaded_or_reserved"],ram["msp"],ram["thread_stacks"],ram["compiler_layout"]["runtime"],ram["compiler_layout"]["services"]);
    if let Some(n) = ram["dedicated_sram4_bytes"].as_u64().filter(|&n|n>0) {
        md = md.replace("|RAM 装载与预留|","|主 RAM 装载与预留|");
        md += &format!("BDMA 在 SRAM4 独立预留 {n} 字节。含主 RAM 合计 {} 字节。\n\n",ram["all_banks_bytes"]);
    }
    if let Some(load) = flash["elf_load_bytes"].as_u64() {
        md = md.replace("Flash 编程内容", "Flash 有效内容（HEX）");
        md += &format!(
            "ELF 装载共 {load} 字节，含段内填充 {} 字节。BIN 另外包含 {} 字节的段间空洞。以上均为文件布局，不计擦除和编程粒度。\n\n",
            flash["segment_padding_bytes"], flash["bin_gap_bytes"]
        );
    }
    if flash["simulated_code_memory"] == true {
        md = md
            .replace("Flash 编程内容", "仿真代码与常量")
            .replace("运行时结构体", "栈以外的可写段");
    }
    if flash["rom_boot_image"] == true {
        md = md.replace("运行时结构体", "数据段扣除栈区");
        md += &format!("ROM 启动镜像使用两段装载。IRAM 基址 `0x{:08X}`，代码占 {} / {} 字节。DRAM 容量 {} 字节。HEX 对应 RAM 地址，BIN 使用带校验的 ROM 格式。\n\n",
            ram["iram_base"].as_u64().unwrap_or_default(),ram["iram_loaded"],ram["iram_capacity"],ram["dram_capacity"]);
        md += "仅支持可信 Standard 线程。未集成无线协议栈，未检查外部 Flash、引脚、启动配置、看门狗和实际时钟。禁止据此推断实板可用性。\n\n";
    }
    let cache = &image["cache"];
    md += &format!(
        "处理器 {}，外部中断向量 {} 个。Flash 基址 `0x{:08X}`，RAM 基址 `0x{:08X}`，硬件选区 {}。\n\n",
        image["cpu"].as_str().unwrap_or("unknown"), image["interrupts"],
        flash["base"].as_u64().unwrap_or_default(), ram["base"].as_u64().unwrap_or_default(),
        image["ram_bank"].as_str().unwrap_or("unknown")
    );
    if image["cores"].as_u64().unwrap_or_default() > 1 {
        if flash["simulated_code_memory"] == true {
            md = md.replace("Flash 基址", "代码基址");
        }
        md += "## 静态分核\n\n|应用|CPU|线程|栈起点|\n|---|---:|---|---|\n";
        for a in image["applications"].as_array().unwrap() {
            for t in a["threads"].as_array().unwrap() {
                md += &format!(
                    "|{}|{}|{}|`0x{:08X}`|\n",
                    a["name"].as_str().unwrap(),
                    a["cpu"],
                    t["name"].as_str().unwrap(),
                    t["base"].as_u64().unwrap()
                );
            }
        }
        if image["xtensa_windowed_abi"] == true {
            md+="\n静态分核，禁止迁移。使用片内 DRAM、TIMG0/1 和 CPU 间中断。ELF 仿真额外指定 CPU1 入口，ROM 启动经控制寄存器发布地址。未启用 PIE 向量扩展。未建立物理总线、原子重试、核间中断与 DMA 干扰上界。\n\n";
        } else {
            md+="\n静态分核，禁止迁移。该代理使用共享一致内存与 CLINT。未启用无线组件。未建立物理总线、原子重试、核间中断与 DMA 干扰上界。\n\n";
        }
    }
    if cache["instruction_requested"] == true || cache["data_requested"] == true {
        md += &format!(
            "配置 I-Cache {}，D-Cache {}。{}。\n\n",
            cache["instruction_requested"],
            cache["data_requested"],
            if cache["compiled"] == true {
                "已编入冷启动初始化，尚待硬件验证"
            } else {
                "代理机关闭缓存，以上地址属于仿真映射"
            }
        );
    }
    if let Some(address) = image["dma_staging"]["address"].as_u64() {
        let dma = &image["dma_staging"];
        md += &format!(
            "DMA 独占缓冲区 `0x{address:08X}`，长度 {} B，对齐 {} B，需要缓存维护 {}。\n\n",
            dma["bytes"], dma["alignment"], dma["coherency_required"]
        );
    }
    if let Some(start)=image["internal_data"]["start"].as_u64(){
        let f=&image["internal_data"];
        let scope=if f["rww"]==true {"另一个 Bank，待实测并发访问"}else{"维护模式，同 Bank 擦写可能阻塞取指"};
        md+=&format!("片内数据区 0x{start:08X} 起 {} B，擦除单元 {} B，编程单位 {} B。{scope}。\n\n",f["bytes"],f["erase_bytes"],f["program_bytes"]);
    }
    if let Some(capacity) = image["sdram"]["bytes"].as_u64() {
        let state=if image["sdram"]["startup_enabled"]==true {
            "镜像包含 FMC 启动与授权窗口，板上访问和刷新待测"
        }else{"仅试算，未启用 FMC"};
        md += &format!("外部 SDRAM 容量 {capacity} B，刷新计数 {}，计入链接 0 B。{state}。\n\n",
            image["sdram"]["sdrtr_count"]);
    }
    md += "|应用|线程预留|独立映像|私有数据及 BSS|\n|---|---:|---:|---:|\n";
    for a in image["applications"].as_array().unwrap() {
        let amount = |v: &Value| {
            v.as_u64()
                .map_or_else(|| "未分离".into(), |x| x.to_string())
        };
        md += &format!(
            "|{}|{}|{}|{}|\n",
            a["name"].as_str().unwrap(),
            a["stack_reservation"],
            amount(&a["flash_image_bytes"]),
            amount(&a["private_data_bss"])
        );
    }
    if let Some(size) = image["debug_snapshot"]["bytes"].as_u64() {
        md+=&format!("\n## 调试快照 SSD1\n\n控制台显式发布，内核预留 {size} B。栈统计只表示采样时观察到的深度。\n\n");
        let snap = &report["inspection"];
        if snap["available"] == true {
            md+=&format!("仿真节拍 {}，可见故障 {} 条。\n\n| 线程 | 状态 | 观测栈深 / 分配 B | 调入 | CPU 节拍 | 超期 |\n|---|---|---:|---:|---:|---:|\n",snap["ticks"].as_str().unwrap_or("?"),snap["faults"].as_array().map_or(0, Vec::len));
            for t in snap["threads"].as_array().into_iter().flatten() {
                md += &format!(
                    "| {} | {} | {} / {} | {} | {} | {} |\n",
                    t["entry"].as_str().unwrap_or("?"),
                    t["state"].as_str().unwrap_or("?"),
                    t["observed_bytes"],
                    t["stack_bytes"],
                    t["switches"],
                    t["cpu_ticks"],
                    t["missed"]
                );
            }
        } else if snap["available"] == false {
            md += "仿真停止时还没有发布记录。\n\n";
        }
    }
    if let Some(size) = image["job_trace"]["bytes"].as_u64() {
        let pending = image["job_trace"]["pending_bytes"].as_u64().unwrap_or(0);
        md += &format!("\n## 周期任务实板采样\n\n记录区 {size} B，线程状态 {pending} B。最多采集 64 次完成请求，包含中断与抢占。实测值不能证明 WCET。\n\n");
    }
    if let Some(size) = image["schedule_trace"]["bytes"].as_u64() {
        md += &format!("\n## 逐节拍调度记录\n\n内核预留 {size} B，最多记录 1024 个节拍。\n\n");
        let log = &report["schedule_capture"];
        if !log.is_null() {
            md += &format!("仿真提交 {} 条，节拍后切换 {} 次。线程计费 {}，空闲或未计费 {}。\n\n超期 {}，预算耗尽 {}，周期释放 {}。仿真未测量硬件时间。\n\n",
                log["count"],log["tick_switches"],log["thread_charges"],log["idle_or_uncharged"],
                log["deadline_events"],log["exhaustion_events"],log["released_jobs"]);
        } else {
            md += "实板采样需要独立执行 ss cycles 并核对板上固件。\n\n";
        }
    }
    if let Some(stacks) = report["lean"]["mpu_stacks"]
        .as_array()
        .filter(|rows| !rows.is_empty())
    {
        md += "\n## 线程栈与异常现场\n\n|应用|线程|栈下界|栈上界|保护区|最大现场|用户栈上限|\n|---|---|---|---|---:|---:|---:|\n";
        for row in stacks {
            let app = &image["applications"][row["app"].as_u64().unwrap() as usize];
            let thread = &app["threads"][row["thread"].as_u64().unwrap() as usize];
            md += &format!(
                "|{}|{}|`0x{:08X}`|`0x{:08X}`|{}|{}|{}|\n",
                app["name"].as_str().unwrap(),
                thread["name"].as_str().unwrap(),
                row["low"].as_u64().unwrap(),
                row["high"].as_u64().unwrap(),
                row["guard_bytes"],
                row["max_context_bytes"],
                row["max_user_bytes"]
            );
        }
        md += "\n栈上界为开区间。单位为字节。用户栈上限已扣除保护区与含填充的异常现场，程序实际栈深仍需核验。\n";
    }
    md += "\n## 条件时间分析\n\n|线程|已知需求 tick|窗口最差供给 tick|判定|\n|---|---:|---:|---|\n";
    for t in report["timing"]["rows"].as_array().unwrap() {
        md += &format!(
            "|{}|{}|{}|{}|\n",
            t["entry"].as_str().unwrap(),
            t["known_demand_ticks"],
            t["gross_supply_ticks"],
            t["status"].as_str().unwrap()
        );
    }
    let impact = &report["impact"];
    md += &format!(
        "\n## 检查证据\n\n影响范围 `{}`。受影响应用 `{}`。\n\n直接变化 `{}`，接口复查 `{}`，资源或时间复查 `{}`。\n\n",
        impact["review"].as_str().unwrap(), impact["affected"], impact["direct"],
        impact["interface_affected"], impact["resource_time_affected"],
    );
    md += &format!(
        "BIN 未变 `{}`。构建时已复核并带入上版装载记录的应用 `{}`。\n\n本次未跳过任何强制检查。导出后请运行 `ss verify` 查看当前可复用范围，详见 docs/INCREMENTAL.md。\n\n固件 SHA-256 `{}`。\n\n",
        impact["unchanged_component_images"], impact["reuse"]["reused"], image["bin_sha256"].as_str().unwrap(),
    );
    if let Some(n) = report["lean"]["theorems"].as_u64() {
        md += &format!("Lean 通过 {n} 条数学模型和配置检查。\n\n");
        if let Some(slots) = report["lean"]["ready_queue"]["thread_slots"].as_u64() {
            md += &format!("调度器共预留 {slots} 个线程槽。在轮转后的就绪链表无重复、位图一致且资格掩码正确的条件下，一次选择至多进入 {slots} 个非空优先级队列，检查 {slots} 个就绪线程。SS.cfgReadyCost 只给出条件费用公式，未测量周期或证明最坏执行时间。\n\n");
        }
    }
    md+="真实硬件时间、实际栈峰值、编译器和实现精化尚未证明。Protected 指运行机制，集成验证和第三方认证独立进行。报告字段含义见 SDK 的 docs/VERIFICATION.md。\n";
    md
}

fn read_inspection(p: &Project, out: &Path, sim: bool) -> Fallible<Value> {
    if !sim || !p.system.services.debug_snapshot {
        return Ok(Value::Null);
    }
    let file = inputs::local(out, "inspection.bin")?;
    if file.metadata()?.len() != u64::from(ss_verify::inspection_bytes(p)) {
        return Err("SS456 simulation SSD1 dump length".into());
    }
    ss_verify::decode_inspection(p, &fs::read(file)?, true)
}
fn read_schedule(p: &Project, out: &Path, sim: bool) -> Fallible<Value> {
    if !sim || !p.system.kernel.schedule_trace {
        return Ok(Value::Null);
    }
    let file = inputs::local(out, "schedule.bin")?;
    if file.metadata()?.len() != 28704 {
        return Err("SS456 simulation schedule dump length".into());
    }
    ss_verify::simulated_schedule(p, &fs::read(file)?)
}

pub(super) fn complete(
    b: &Builder,
    before: Inputs,
    summary: &mut Value,
    test: Option<&str>,
) -> Fallible<()> {
    let mut inputs = inputs::capture(&b.root, &b.dir, b.sim, &b.p)?;
    if before != inputs || json!(Project::read(&b.dir)?) != json!(b.p) {
        return Err("SS453 source or configuration changed during build".into());
    }
    let dependencies = inputs::includes(b, &mut inputs)?;
    let out = &b.out;
    let image = read_json(&out.join("image.json"))?;
    let toolchain = read_json(&out.join("toolchain.json"))?;
    let bin = fs::read(out.join("firmware.bin"))?;
    let limit =
        image["flash"]["kernel_limit"].as_u64().unwrap() - image["flash"]["base"].as_u64().unwrap();
    let mut record = Manifest {
        schema: SCHEMA,
        project: b.p.clone(),
        inputs,
        dependencies,
        toolchain: inputs::sha(&out.join("toolchain.json"))?,
        command_digest: inputs::sha(&out.join("commands.json"))?,
        simulation: b.sim,
        kernel: ss_verify::hash(&bin[..bin.len().min(limit as usize)]),
        images: image["applications"]
            .as_array()
            .unwrap()
            .iter()
            .filter_map(|a| {
                Some((
                    a["name"].as_str()?.to_owned(),
                    a["bin_sha256"].as_str()?.to_owned(),
                ))
            })
            .collect(),
        // Include generated tables and isolated ELF identities before
        // comparing. The completed ledger is sealed after publication data.
        files: output_hashes(out)?,
    };
    let old = baseline(&b.destination, b.sim);
    let why = old
        .as_ref()
        .err()
        .map(|e| format!("no usable baseline ({e})"));
    let changes = impact::post_link(
        &b.root,
        &b.dir,
        out,
        &b.destination,
        &record,
        old.as_ref().ok(),
        why.as_deref(),
    );
    write_json(&out.join("impact.json"), &changes)?;
    let proof = if out.join("proof.json").exists() {
        read_json(&out.join("proof.json"))?
    } else {
        Value::Null
    };
    let schedule = read_schedule(&b.p, out, b.sim)?;
    let inspection = read_inspection(&b.p, out, b.sim)?;
    summary["verification"] = crate::verdict::Evidence {
        image: &image,
        tools: &toolchain,
        proof: &proof,
        impact: &changes,
        simulation: b.sim,
        simulation_log: test,
    }
    .require(&b.p)?;
    let report = json!({"inspection":inspection,"schedule_capture":schedule,"project":b.p.system.name,"mcu":b.p.hardware.mcu,"mode":b.p.system.mode,"status":summary["status"],
        "image":image,"timing":analysis::timing(&b.p),"toolchain":toolchain,"lean":proof,
        "contracts":contracts(&b.p),"impact":changes,"simulation":b.sim,"simulation_log":test,
        "verification":summary["verification"],"services":b.p.system.services,
        "windows":b.p.system.windows,"connections":b.p.system.connections,"topics":b.p.system.topics,
        "devices":b.p.hardware.devices,"firmware":"firmware.elf","commands":"commands.json"});
    write_json(&out.join("report.json"), &report)?;
    fs::write(out.join("report.md"), markdown(&report))?;
    record.files = impact::checked_files(&record.files, output_hashes(out)?)?;
    record.check_components()?;
    write_json(&out.join("evidence.json"), &record)?;
    fs::write(
        out.join(".complete"),
        format!("{}\n", inputs::sha(&out.join("evidence.json"))?),
    )?;
    summary["impact"] = changes["review"].clone();
    summary["affected"] = changes["affected"].clone();
    summary["report"] = text(&b.destination.join("report.md")).into();
    Ok(())
}

pub(super) fn query(root: &Path, dir: &Path, action: &str, sim: bool) -> Fallible<Value> {
    let dir = dir.canonicalize()?;
    let _lock = output::inspect(&dir)?;
    let root=&crate::sdk_link::resolve(root,&dir)?;
    let project = Project::read(&dir)?;
    let protected = project.system.mode == Mode::Protected;
    let out = dir
        .join(".ss")
        .join(if sim { "simulation" } else { "build" });
    let prior = baseline(&out, sim);
    let mut current = inputs::capture(root, &dir, sim, &project)?;
    if let Ok(old) = &prior {
        for path in old.inputs.project.keys() {
            if !current.project.contains_key(path) {
                if let Ok(f) = inputs::local(&dir, path) {
                    current.project.insert(path.clone(), inputs::sha(&f)?);
                }
            }
        }
    }
    let fresh = prior
        .as_ref()
        .is_ok_and(|old| old.inputs == current && json!(old.project) == json!(project));
    let live_impact = |record: &Manifest| {
        let previous = baseline(&out.with_extension("previous"), sim);
        impact::replay(root, &dir, &out, record, previous.as_ref().ok())
    };
    if action == "impact" {
        if let Ok(old) = &prior {
            if fresh {
                return Ok(
                    live_impact(old).unwrap_or_else(|e| impact::standalone(old, &e.to_string()))
                );
            }
        }
        let why = prior.as_ref().err().map(ToString::to_string);
        return Ok(impact::estimate(
            root,
            &dir,
            &out,
            &project,
            &current,
            prior.as_ref().ok(),
            why.as_deref(),
        ));
    }
    if action == "analyze" {
        let mut value = analysis::timing(&project);
        value["image_current"] = fresh.into();
        if fresh {
            value["image"] = read_json(&out.join("image.json"))?;
        }
        return Ok(value);
    }
    let old = prior.map_err(|e| format!("SS452 no consistent build for this profile: {e}"))?;
    if !fresh {
        return Err("SS454 build is stale, inputs changed".into());
    }
    if action == "report" {
        let mut report = read_json(&out.join("report.json"))?;
        report["impact"] = live_impact(&old)?;
        return Ok(report);
    }
    let tools = policy::inspect(root, &dir, &project, sim)?;
    if tools != read_json(&out.join("toolchain.json"))? {
        return Err("SS455 current toolchain differs from evidence".into());
    }
    let cmds = serde_json::from_slice::<Vec<Vec<String>>>(&fs::read(out.join("commands.json"))?)?;
    if matches!(project.chip()?.driver, "f103" | "f407" | "g474" | "h743") {
        crate::gen::selection::audit(&project, sim, &cmds)?;
    }
    if protected {
        policy::audit(&out, &cmds, &project.chip()?)?;
    }
    let image = ss_verify::inspect(&dir, &out, sim)?;
    let image_report = fs::read(out.join("image.json"))?;
    if image != serde_json::from_slice::<serde_json::Value>(&image_report)? {
        return Err("SS456 post-link report differs from independent decode".into());
    }
    let inspection = read_inspection(&project, &out, sim)?;
    let primary = read_json(&out.join("report.json"))?;
    if primary["inspection"] != inspection {
        return Err("SS456 SSD1 report differs from independent decode".into());
    }
    let capture = read_schedule(&project, &out, sim)?;
    if primary["schedule_capture"] != capture {
        return Err("SS456 schedule report differs from independent decode".into());
    }
    let theorems = if protected || project.system.build.lean {
        Some(proof::recheck(root, &out, &project, sim)?)
    } else {
        None
    };
    let replay_proof = if theorems.is_some() {
        read_json(&out.join("proof.json"))?
    } else {
        Value::Null
    };
    let changes = live_impact(&old)?;
    let verification = crate::verdict::Evidence {
        image: &image,
        tools: &tools,
        proof: &replay_proof,
        impact: &changes,
        simulation: sim,
        simulation_log: primary["simulation_log"].as_str(),
    }
    .require(&project)?;
    let status = if protected {
        "PROTECTED"
    } else if project.chip()?.bare() {
        "STANDARD_EXPERIMENTAL"
    } else {
        "STANDARD"
    };
    if primary["verification"] != verification
        || primary["status"] != status
        || primary["mode"] != json!(project.system.mode)
        || primary["simulation"] != sim
        || primary["image"] != image
        || primary["impact"] != read_json(&out.join("impact.json"))?
        || primary["lean"] != replay_proof
        || primary["toolchain"] != tools
        || primary["timing"] != analysis::timing(&project)
        || primary["contracts"] != contracts(&project)
        || old.project.system.mode != project.system.mode
    {
        return Err("SS456 recorded assessment differs from checked inputs".into());
    }
    Ok(
        json!({"project":project.system.name,"mode":project.system.mode,"status":status,"verification":verification,
        "image":image["outcome"],"image_sha256":ss_verify::hash(&image_report),"bin_sha256":image["bin_sha256"],"elf_sha256":image["elf_sha256"],"files_checked":old.files.len(),"lean_theorems":theorems,
        "simulation":sim,"impact":changes}),
    )
}
