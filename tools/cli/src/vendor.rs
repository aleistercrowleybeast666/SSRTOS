//! A source whitelist for Standard polling code; this is integration support,
//! not a sandbox for vendor code or a privilege path for Protected.
pub(super) mod bridge;
pub(super) mod setup;
use crate::{
    build::{text, write_json, Builder},
    Fallible, Project,
};
use serde_json::json;
use ss_config::vendor::Vendor;
use std::{fs, path::Path};

fn selected(root: &Path, relative: &str, folder: bool) -> Fallible<String> {
    let file = root.join(relative);
    if file.canonicalize().ok().as_ref() != Some(&file)
        || (folder && !file.is_dir())
        || (!folder && !file.is_file())
    {
        return Err(format!("SS513 missing or redirected vendor path {relative}").into());
    }
    Ok(text(&file))
}

pub(super) fn flags(b: &Builder, vendor: Option<&Vendor>) -> Fallible<Vec<String>> {
    let Some(v) = vendor else { return Ok(vec![]) };
    let define = v
        .cpu_define_for(&b.p.hardware)
        .ok_or("SS513 unknown CMSIS part")?;
    let mut args = vec![format!("-D{define}")];
    if v.hal() {
        args.push("-DUSE_HAL_DRIVER".into());
    }
    if v.ll() {
        args.push("-DUSE_FULL_LL_DRIVER".into());
    }
    for dir in &v.includes {
        args.push(format!("-I{}", selected(&b.dir, dir, true)?));
    }
    Ok(args)
}

pub(super) fn describe(b: &Builder) -> Fallible<()> {
    let Some(v) = b.p.hardware.vendor.as_ref() else {
        return Ok(());
    };
    let tick = b.p.system.kernel.tick_hz;
    for file in &v.sources {
        selected(&b.dir, file, false)?;
    }
    let _ = flags(b, Some(v))?;
    let bridges = v.bridges(&b.p)?;
    if !bridges.is_empty() {
        fs::write(
            b.out.join("ss_vendor_bridge.c"),
            bridge::source(&b.p, &bridges)?,
        )?;
    }
    let drivers = v
        .devices
        .iter()
        .map(|s| b.p.hardware.controller(s))
        .collect::<Vec<_>>();
    write_json(
        &b.out.join("vendor.json"),
        &json!({
            "selection":v, "controllers":drivers, "managed_polling":bridges, "link":bridge::link(&b.p)?, "mode":"Standard", "polling":true,
            "trusted_application_code":true, "mcu":b.p.hardware.mcu, "system_owned":["RCC","SVC","PendSV","SysTick","vectors","NVIC"],
            "tick_hz":tick, "thread_only":true, "irq_handlers":false, "dma":false,
            "timebase":v.hal().then_some("HAL_GetTick and HAL_Delay via SSRTOS"),
            "assurance":"No isolation from direct register writes, integrator review required"
        }),
    )?;
    if v.hal() {
        let rates = b.p.rates()?;
        let mut raw = include_str!("vendor_time.c.in")
            .replace("@STEP@", &(1000 / tick).to_string())
            .replace("@CPU@", &b.p.hardware.cpu_hz.to_string());
        raw += &format!(
            "\n/* Read-only SSRTOS-owned bus clock queries for HAL peripheral init.\n\
             * RCC register writes remain strictly outside HAL. */\n\
             uint32_t HAL_RCC_GetSysClockFreq(void) {{ return {}u; }}\n\
             uint32_t HAL_RCC_GetHCLKFreq(void) {{ return {}u; }}\n\
             uint32_t HAL_RCC_GetPCLK1Freq(void) {{ return {}u; }}\n\
             uint32_t HAL_RCC_GetPCLK2Freq(void) {{ return {}u; }}\n",
            rates.sys_hz, rates.ahb_hz, rates.apb1_hz, rates.apb2_hz
        );
        fs::write(b.out.join("ss_hal_time.c"), raw)?;
    } else {
        fs::write(
            b.out.join("ss_hal_time.c"),
            format!(
                "/* Standard LL only. Provide CMSIS SystemCoreClock from SSRTOS.\n\
                 * RCC register writes remain strictly outside vendor code. */\n\
                 #include <stdint.h>\n\n\
                 uint32_t SystemCoreClock = {}u;\n",
                b.p.hardware.cpu_hz
            ),
        )?;
    }
    Ok(())
}

pub(super) fn check_input(p: &Project, app: &str, src: &str, name: &str) -> Fallible<()> {
    if let Some(v) = p.vendor(app) {
        let header = name.ends_with(".h")
            && v.includes.iter().any(|dir| {
                name.strip_prefix(dir)
                    .is_some_and(|rel| rel.starts_with('/'))
            });
        if header || (name == src && v.sources.iter().any(|s| s == src)) {
            return Ok(());
        }
    }
    Err(format!("SS513 unselected vendor dependency {name} in {app}/{src}").into())
}

pub(super) fn check_symbols(b: &mut Builder, unit: &str, src: &str) -> Fallible<()> {
    // Check each translation unit before section GC, including weak symbols.
    let data = b.run(
        "arm-none-eabi-gcc-nm",
        &[
            "--defined-only".into(),
            "--extern-only".into(),
            "--format=posix".into(),
            format!("{unit}.o"),
        ],
    )?;
    for sym in data.lines().filter_map(|s| s.split_whitespace().next()) {
        if sym == "__gnu_lto_slim" {
            return Err("SS513 cannot audit LTO object without GCC plugin".into());
        }
        if matches!(
            sym,
            "main"
                | "SystemInit"
                | "SystemClock_Config"
                | "SystemCoreClock"
                | "SystemCoreClockUpdate"
                | "PeriphCommonClock_Config"
                | "HAL_Init"
                | "HAL_DeInit"
                | "HAL_GetTick"
                | "HAL_IncTick"
                | "HAL_InitTick"
                | "HAL_SetTickFreq"
                | "HAL_SuspendTick"
                | "HAL_ResumeTick"
                | "HAL_Delay"
                | "g_pfnVectors"
                | "HAL_MspInit"
                | "HAL_MspDeInit"
                | "__Vectors"
        ) || sym.ends_with("_Handler")
            // HAL_GPIO_EXTI_IRQHandler and similar HAL_* helpers are
            // ordinary functions called by vectors, never CMSIS entries.
            || (sym.ends_with("_IRQHandler") && !sym.starts_with("HAL_"))
            || [
                "__wrap_ss_",
                "__real_ss_",
                "ss_driver_",
                "HAL_NVIC_",
                "HAL_SYSTICK_",
                "HAL_RCC_",
                "LL_RCC_",
                "ss_arch_",
                "ss_kernel_",
                "ss_platform_",
                "ss_budget_",
            ]
            .iter()
            .any(|prefix| sym.starts_with(prefix))
        {
            return Err(format!(
                "SS513 reserved startup, interrupt or clock symbol {sym} in {src}"
            )
            .into());
        }
    }
    Ok(())
}
