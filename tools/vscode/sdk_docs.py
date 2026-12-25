"""Build the editor's API index from the public SDK and its reference tables."""
import re
import tomllib
from pathlib import Path

SDK = Path(__file__).resolve().parents[2]
HEADER = re.compile(r"(?m)^((?:_Noreturn\s+)?[A-Za-z_]\w*(?:[ \t]*\*)?)(?:(?<=\*)[ \t]*|[ \t]+)(ss_\w+)\s*\(([^;{}]*)\);")
RUST = re.compile(r"(?m)^( *)(?:(?:pub )?(?:mod|impl) (\w+) \{|pub fn (\w+)([^{}]*)\{|(}))")
# Entry points without a one-to-one Rust wrapper. advance_media_try passes
# the C media adapter as a callback, rather than calling a raw block driver.
C_APP_LIBRARIES = {
    **{"ss_service_storage_" + name: "sdk/c/include/ss_storage.h"
       for name in ("advance_try", "memory_step", "serve_try", "memory")},
    "ss_service_diagnostics_take_try": "sdk/c/include/ss_diagnostics.h",
    "ss_service_store_buffer": "sdk/c/include/ss_store.h",
    "ss_service_media_step": "sdk/c/include/ss_media.h",
    "ss_service_usb_cdc_run": "sdk/c/include/ss_usb_cdc.h",
    "ss_driver_media_try": "sdk/c/include/ss_media.h",
}
INDIRECT = {
    "ss::driver::Device::i2c_start": "ss_driver_i2c_start",
    "ss::driver::Device::spi_start": "ss_driver_spi_start",
    "ss::comm::Block::acquire": "ss_comm_pool_acquire_try",
    "ss::comm::Block::receive": "ss_comm_pool_receive_try",
}
LOCAL = {
    "ss::driver::CanFrame::new": "复制至多 64 字节至本地帧。提交时另行检查 ID、DLC、标志及权限。",
    "ss::driver::CanFrame::bytes": "借用帧的有效数据前缀，不访问总线。",
    "ss::driver::CanTxState::terminal": "判断是否已离开发送、撤销或重试状态。终态也可能是超时或失败。",
    "ss::storage::Client::active": "查询本地客户端是否仍有请求在途。不读取介质或消息队列。",
    "ss::dynamic::Allocation::bytes_mut": "独占借用已分配的应用私有字节区。释放后返回 STALE，不暴露对齐填充。",
    "ss::app::Sample::timestamp": "将样本的两个 32 位时间字段拼成 64 位 tick，仅读本地数据，不触发调度。",
    "ss::app::RecordInfo::timestamp": "把定长消息元数据的高低两个 32 位时间字段拼成 64 位 tick，不读取队列。",
    "ss::driver::BusFrameReply::bytes": "借用已完成长帧中当前分段的有效数据，每段最多 64 字节。",
    "ss::driver::BusFrameReply::is_last": "检查当前分段是否已到实际接收末尾。纯发送的空回复也标记为末段。",
    "ss::driver::DriverPacket::bytes": "借用本次接收包的有效字节，不读取设备，返回切片长度最多 64 B。",
}


# Generate instance families from the host adapter. A completion is a name
# hint only; the CLI still checks package, mode, driver and actual grants.
with (SDK / "platform/stm32/silicon.toml").open("rb") as source:
    parts = tomllib.load(source)
INSTANCES = {k for v in parts.values() if isinstance(v, dict) for k in v["instances"]}


def instances(*families):
    return sorted(k for k in INSTANCES if k.startswith(families))


DEVICE_METHODS = {
    ("set_pin", "pin", "gpio_edge_try"): ["GPIO" + name for name in "ABCDEFG"],
    ("send_byte", "receive_byte", "uart_read_try", "uart_send_word", "uart_receive_word",
     "uart_dma_start","uart_irq_start","uart_tx_complete_try"): instances("USART", "UART", "LPUART"),
    ("lin_send_break_try","lin_take_break_try"): instances("USART", "UART"),
    ("transmit_async", "completion_try"): ["USART2"],
    ("dma2d_start",): ["DMA2D"],
    ("sdram_window","sdram_read_word","sdram_write_word"): ["FMC"],
    ("flash_read","flash_layout","flash_data_read","flash_erase_start","flash_program_start","flash_complete_try"): ["FLASH"],
    ("sdio_command", "sd_read_try", "card_try"): ["SDIO", "SDMMC1", "SDMMC2"],
    ("spi_byte", "spi_word", "spi_start", "spi_exchange_start"): instances("SPI"),
    ("read_register", "write_register", "i2c_start", "i2c_start_at", "i2c_recover_start"): instances("I2C"),
    ("bus_frame_start", "bus_frame_write", "bus_frame_read_try"): instances("SPI", "I2C", "USART", "UART", "LPUART"),
    ("bus_poll_try", "bus_cancel"): instances("SPI", "I2C", "USART", "UART", "LPUART", "ADC"),
    ("can_send", "can_receive", "can_submit_try", "can_status", "can_cancel", "can_read_try",
     "can_diagnostics", "can_recover"): instances("CAN", "FDCAN"),
    ("fdcan_send", "fdcan_receive"): instances("FDCAN"),
    ("qspi_identify","nor_try"): ["QUADSPI"],
    ("adc", "adc_scan_start"): instances("ADC"),
    ("rtc_read_try", "rtc_set_start", "rtc_set_status"): ["RTC"],
    ("lptim_start","lptim_sample","lptim_take","lptim_cancel"): instances("LPTIM"),
    ("watchdog_refresh_try", "watchdog_status"): ["IWDG", "WWDG"],
    ("usb_control","usb_write_try","usb_read_try"): ["USB"],
    ("dac","dac_pair"): instances("DAC"),
    ("timer", "pwm", "timer_configure", "timer_run", "timer_reset", "timer_query",
     "timer_capture_try"): instances("TIM"),
}


def plain(text):
    return re.sub(r"\[(.*?)\]\([^)]+\)", r"\1", text).replace(chr(96), "").strip()


def contracts():
    """Allow shorthand for sibling calls, and the two suffix-only tables."""
    result = {}
    prefix = None
    for line in (SDK / "docs/API.md").read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            prefix = None
            continue
        left, *right = line.strip("|").split("|")
        if "ss_driver_" in left and "后缀" in left:
            prefix = "ss_driver_"
            continue
        if left.startswith("ss_service_ 后缀"):
            prefix = "ss_service_"
            continue
        if not (prefix or left.startswith("ss_")) or left.startswith("---"):
            continue
        names = left.split(" / ")
        first = names[0].split("(")[0]
        for name in names:
            key = name.split("(")[0]
            if not key.startswith("ss_"):
                key = (prefix or first.rsplit("_", 1)[0] + "_") + key
            if key in result:
                raise ValueError(f"duplicate reference row for {key}")
            result[key] = " · ".join(plain(value) for value in right)
    return result


def c_api():
    entries, hints = {}, contracts()
    for filename in sorted((SDK / "sdk/c/include").glob("ss_*.h")):
        source = filename.read_text(encoding="utf-8")
        raw = re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.S)
        names = set(re.findall(r"\b(ss_\w+)\s*\(", raw))
        for result, name, args in HEADER.findall(raw):
            if name in entries:
                raise ValueError(f"duplicate C declaration for {name}")
            if not hints.get(name):
                raise ValueError(f"missing docs/API.md entry for {name}")
            signature = " ".join((result.strip() + ("" if result.endswith("*") else " ") + name + "(" + args + ");").split())
            entries[name] = dict(file=filename.relative_to(SDK).as_posix(),
                                 signature=signature, summary=hints[name])
            names.remove(name)
        if names:
            raise ValueError(f"unrecognized C declaration in {filename.name}: {sorted(names)}")
    unused = hints.keys() - entries.keys()
    if unused:
        raise ValueError(f"documented functions missing from C SDK: {sorted(unused)}")
    return entries


def rust_api(entries):
    """The SDK is formatted by rustfmt. Preserve module and impl qualification.

    A top-level public wrapper is indexed only after its exact C call or an
    explicitly documented local operation has been identified.
    """
    result = {}
    for filename in sorted((SDK / "sdk/rust/src").glob("*.rs")):
        raw = filename.read_text(encoding="utf-8")
        # Block is re-exported from the public comm module.
        path = [] if filename.name == "lib.rs" else ["comm" if filename.name == "block.rs" else filename.stem]
        stack = []
        total = 0
        for match in RUST.finditer(raw):
            space, scope, name, _, end = match.groups()
            if end:
                if stack and stack[-1][0] == len(space):
                    stack.pop()
                continue
            if scope:
                stack.append((len(space), scope))
                continue
            if not match[0].lstrip().startswith("pub fn "):
                continue
            key = "::".join(["ss", *path, *(s for _, s in stack), name])
            if key in result:
                raise ValueError(f"duplicate Rust entry {key}")
            close = raw.find("\n" + space + "}", match.end())
            if close < 0:
                raise ValueError(f"missing end of {key}")
            body = re.sub(r"//[^\n]*", "", raw[match.end():close])
            calls = set(re.findall(r"\b(ss_\w+)\s*\(", body))
            if key == "ss::dynamic::Allocation::allocate" and calls == {"ss_app_heap_allocate", "ss_app_heap_free"}:
                calls.remove("ss_app_heap_free")  # Only on a malformed ABI return.
            if key in INDIRECT and not calls:
                calls.add(INDIRECT[key])
            if key in LOCAL and not calls:
                target = None
                summary = LOCAL[key]
            elif len(calls) == 1:
                target = calls.pop()
                summary = target + " · " + entries[target]["summary"]
            else:
                raise ValueError(f"check SDK wrapper {key}: {sorted(calls)}")
            signature = " ".join(match[0].strip()[:-1].split())
            result[key] = dict(file=filename.relative_to(SDK).as_posix(),
                               signature=signature, summary=summary, c_api=target)
            total += 1
        public = re.findall(r"(?m)^\s*pub\s+(?:(?:const|unsafe|async)\s+)*fn\s+\w+", raw)
        if total != len(public):
            raise ValueError(f"unindexed Rust function in {filename.name}: {total}/{len(public)}")
    if (INDIRECT.keys() | LOCAL.keys()) - result.keys():
        raise ValueError("check indirect Rust wrapper mappings")
    return result


def index():
    entries = c_api()
    wrappers = rust_api(entries)
    missing = entries.keys() - {entry["c_api"] for entry in wrappers.values()}
    if {k: entries[k]["file"] for k in missing} != C_APP_LIBRARIES:
        raise ValueError(f"unexpected Rust coverage or C-only library: {sorted(missing)}")
    for name in C_APP_LIBRARIES:
        entries[name]["summary"] = "仅 C 直接入口 · " + entries[name]["summary"]
    entries.update(wrappers)
    prefix = "ss::driver::Device::"
    entries[prefix + "check"]["devices"] = sorted({name for devices in DEVICE_METHODS.values() for name in devices})
    for methods, names in DEVICE_METHODS.items():
        for method in methods:
            item = entries[prefix + method]
            if "devices" in item:
                raise ValueError(f"duplicate binding for {method}")
            item["devices"] = names
    if any("devices" not in entry for key, entry in entries.items() if key.startswith(prefix)):
        raise ValueError("missing device method binding")
    return entries


def render(api):
    c = [key for key in api if key.startswith("ss_")]
    rust = [key for key in api if key.startswith("ss::")]
    reverse = {}
    for key in rust:
        reverse.setdefault(api[key]["c_api"], []).append(key)
    covered = len(reverse.keys() & set(c))
    lines = ["# C 与 Rust 接口索引", "",
             f"SDK 头文件有 {len(c)} 个 C 入口，Rust 提供 {len(rust)} 个公开函数或方法，"
             f"对应其中 {covered} 个 C 入口。具体镜像按配置裁剪。生成的项目专属入口另计。",
             f"其中 {len(C_APP_LIBRARIES)} 个入口没有直接 Rust 包装器。具名存储可使用 [Rust 客户端和工作线程接口](STORAGE.md)。",
             "", "索引直接读取声明和 Rust 包装器。方法使用完整限定名，通常可在句点后调用。"
             "参数、配额、权限、超时和错误语义见[接口说明](API.md)。"
             "名称对应关系不能证明 ABI 或函数行为等价。", ""]
    for header in sorted({api[k]["file"] for k in c}):
        lines += [f"## [{Path(header).name}](../{header})", "",
                  "|C 声明|Rust 包装器|", "|---|---|"]
        for key in c:
            if api[key]["file"] == header:
                aliases = "<br>".join(f"[`{name}`](../{api[name]['file']})" for name in reverse.get(key, []))
                lines.append(f"|`{api[key]['signature']}`|{aliases or '仅 C 直接入口'}|")
        lines.append("")
    if None in reverse:
        lines += ["## Rust 辅助方法", ""]
        for key in reverse[None]:
            lines.append(f"- [`{key}`](../{api[key]['file']}) {api[key]['summary']}")
        lines.append("")
    lines += ["执行 `python tools/vscode/sdk_docs.py --check` 检查索引是否与源码同步。", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    import argparse
    import json
    from zipfile import ZipFile
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--vsix", type=Path)
    args = parser.parse_args()
    docs = index()
    data = render(docs)
    dest = SDK / "docs/API_INDEX.md"
    if args.check:
        if data != dest.read_text(encoding="utf-8"):
            raise SystemExit("Stale API index, run python tools/vscode/sdk_docs.py")
    else:
        dest.write_text(data, encoding="utf-8", newline="\n")
    if args.vsix:
        with ZipFile(args.vsix) as z:
            if json.loads(z.read("extension/out/api.json")) != docs:
                raise SystemExit("Packaged API index differs from SDK")
            for name in ("hardware", "driver", "system"):
                file = f"{name}.schema.json"
                schema = json.loads((SDK / "sdk/schema" / file).read_text(encoding="utf-8"))
                if json.loads(z.read(f"extension/out/{file}")) != schema:
                    raise SystemExit(f"Packaged {file} differs from SDK")
    print(f"PASS {len(docs)} documented C and Rust signatures")
