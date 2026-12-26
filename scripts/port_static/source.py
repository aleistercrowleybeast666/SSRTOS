"""Syntax-aware checks, independent of the CLI profile generator and execution."""
import json
import operator
import re
import tomllib

from . import FLASH, REFERENCES, Violation, paths, require
from .abi import FEATURES, GROUPS, calls


def field(node, name):
    result = node.child_by_field_name(name)
    require(result is not None, f"missing {name} at line {node.start_point.row + 1}")
    return result


def text(node):
    return node.text.decode("utf-8")


def compact(node):
    return "".join(text(node).split())


def walk(node, *types):
    work = [node]
    while work:
        node = work.pop()
        if not types or node.type in types:
            yield node
        work.extend(reversed(node.named_children))


def single(nodes, label):
    rows = list(nodes)
    require(len(rows) == 1, f"{label}: expected one, found {len(rows)}")
    return rows[0]


def item(root, name, kind="function_item"):
    return single((n for n in walk(root, kind) if text(field(n, "name")) == name), name)


def attrs(node):
    out = []
    node = node.prev_named_sibling
    while node is not None and node.type in {"attribute_item", "line_comment", "block_comment"}:
        if node.type == "attribute_item":
            out.append(compact(node))
        node = node.prev_named_sibling
    return out


class Trees:
    def __init__(self, root):
        from tree_sitter import Language, Parser
        import tree_sitter_rust
        self.parser = Parser(Language(tree_sitter_rust.language()))
        self.root = root
        self.cache = {}

    def __call__(self, name):
        if name not in self.cache:
            tree = self.parser.parse((self.root / name).read_bytes())
            require(not tree.root_node.has_error, f"Rust parser error: {name}")
            self.cache[name] = tree
        return self.cache[name].root_node

    def syntax(self):
        names = sorted(name for name in paths(self.root) if name.endswith(".rs"))
        for name in names:
            self(name)
        return {"rust_files": len(names)}


def manifest(root, name):
    return tomllib.loads((root / name).read_text(encoding="utf-8"))


def boundary(tree):
    root = tree.root
    workspace = manifest(root, "Cargo.toml")["workspace"]
    require(workspace["dependencies"]["ss-core"] == {"path": "core"}, "ss-core path substituted")
    for package in ("kernel", "core"):
        spec = manifest(root, f"{package}/Cargo.toml")
        allowed = {"ss-core": {"workspace": True}} if package == "kernel" else {}
        require(spec.get("dependencies", {}) == allowed and spec["package"]["name"] == f"ss-{package}",
                f"{package}: unexpected direct dependency")
        require(not (set(spec) & {"target", "build-dependencies", "bin", "lib"}) and
                not (root / package / "build.rs").exists() and "build" not in spec["package"],
                f"{package}: unexpected target, override or build script")
        lib = tree(f"{package}/src/lib.rs")
        active = {compact(n) for n in lib.named_children if n.type == "inner_attribute_item"}
        require({"#![no_std]", "#![forbid(unsafe_code)]"} <= active, f"{package}: crate policy")
        for path in sorted((root / package / "src").rglob("*.rs")):
            name = path.relative_to(root).as_posix()
            portable(name, tree(name))
    return {"kernel_dependencies": ["ss-core"], "core_dependencies": []}


def portable(name, source):
    rejected = {"foreign_mod_item", "extern_crate_declaration", "unsafe_block"}
    platforms = re.compile(r"(?i)^(?:ss_(?:stm32|arm|esp|platform|driver|f407|f103|h743|g474)|"
                           r"cmsis|cortex_m|stm32\w*|(?:thumb|xtensa|riscv)\w*|target_\w+|"
                           r"asm|global_asm|include|include_bytes|include_str|link_section|"
                           r"read_volatile|write_volatile|nvic|systick|vtor|primask|basepri)$")
    for n in walk(source):
        why = f"{name}:{n.start_point.row + 1}"
        require(n.type not in rejected, f"{why}: forbidden {n.type}")
        if n.type in ("identifier", "type_identifier"):
            require(not platforms.fullmatch(text(n)), f"{why}: target-specific identifier {text(n)}")
        if n.type == "attribute_item":
            attr = compact(n)
            require(not attr.startswith("#[cfg_attr("), f"{why}: conditional source redirection")
            if attr.startswith("#[path="):
                require(re.fullmatch(r'\#\[path="\w+\.rs"\]', attr), f"{why}: source redirection")
        if n.type == "scoped_identifier":
            require(not compact(n).startswith("core::arch"), f"{why}: architecture import")


OPS = {"+": operator.add, "-": operator.sub, "*": operator.mul, "&": operator.and_,
       "|": operator.or_, "<<": operator.lshift, ">>": operator.rshift}


def number(n, names=None):
    if n.type == "integer_literal":
        return int(text(n).replace("_", ""), 0)
    if n.type == "parenthesized_expression":
        return number(n.named_children[0], names)
    if n.type == "binary_expression":
        op = text(field(n, "operator"))
        require(op in OPS, f"unsupported operator {op}")
        left, right = [number(field(n, side), names) for side in ("left", "right")]
        if op in ("<<", ">>"):
            require(0 <= right <= 31, "unsupported shift")
        return OPS[op](left, right)
    if names is not None and compact(n) in names:
        return names[compact(n)]
    raise Violation(f"expected audited constant, got {text(n)}")


def literal(n):
    if n.type in ("string_literal", "boolean_literal"):
        return json.loads(text(n))
    if text(n) == "None":
        return None
    if n.type == "call_expression" and text(field(n, "function")) == "Some":
        return literal(single(field(n, "arguments").named_children, "Some payload"))
    return number(n)


def chip_fields(n, parents):
    if n.type == "identifier":
        return parents[text(n)].copy()
    require(n.type == "struct_expression" and text(field(n, "name")) == "Chip", "expected Chip profile")
    body = field(n, "body")
    fields = {}
    for base in walk(body, "base_field_initializer"):
        fields.update(parents[text(base.named_children[0])])
    updates = [f for f in body.named_children if f.type == "field_initializer"]
    for f in updates:
        key = text(field(f, "field"))
        if key not in ("gpio", "simulation", "simulation_scope", "package"):
            fields[key] = literal(field(f, "value"))
    return fields


def profiles(tree):
    src = tree("tools/config/src/chip.rs")
    parents = {name: chip_fields(field(item(src, name, "const_item"), "value"), {})
               for name in ("F407_VG", "G474_RE")}
    require(compact(field(item(src,"PROFILES","const_item"),"value"))=="&assemble()", "expected merged static catalog")
    array = field(item(src, "BASE_PROFILES", "const_item"), "value").named_children[0]
    require(array.type == "array_expression", "expected static PROFILES")
    for mcu, ref in REFERENCES.items():
        profile = single((p for p in array.named_children if p.type == "struct_expression"
                          and any(text(s) == json.dumps(mcu) for s in walk(p, "string_literal"))), mcu)
        got = chip_fields(profile, parents)
        expected = {**vars(ref), "target": ref.target, "flash": FLASH, "mcu": mcu,
                    "protected": ref.protected, "mpu": ref.protected}
        for name, value in expected.items():
            require(name in got and got[name] == value, f"{mcu}.{name}: expected {value}, found {got.get(name)}")
    require("protected:base.protected&&row.budget_timer!=0" in compact(item(src,"assemble")),
            "derived profile must declare a budget timer")
    timer = item(src, "budget_timer")
    arms = [compact(n).rstrip(",") for n in walk(timer, "match_arm")]
    require('match(self.driver,variant(self.mcu)?.budget_timer)' in compact(timer) and arms==[
        '("f407"|"g474"|"h743",5)ifself.protected&&self.irq_count>50=>Some(("TIM5",50))',
        '("g474",2)ifself.protected&&self.irq_count>28=>Some(("TIM2",28))',
        '("c071"|"g071",2)ifself.protected&&self.irq_count>15=>Some(("TIM2",15))','_=>None'],
        "unexpected TIM5 or TIM2 compare source or vector")
    # Independent of the CLI and the metadata renderer. Confirm each derived
    # order code's timer against the reviewed die family, even if idle.
    table = tree("tools/config/src/chip/variants.rs")
    rows = list(walk(item(table,"GROUPS","const_item"),"struct_expression"))
    require(bool(rows), "missing variant timer data")
    for entry in rows:
        fields = {text(field(f,"field")):field(f,"value") for f in field(entry,"body").named_children
                  if f.type=="field_initializer"}
        code = literal(fields["mcu"])
        key = code[5:9]
        timer_id = literal(fields["budget_timer"])
        expected_id = 2 if key in ("C071","G071","G431","G441","G471","G491","G4A1") else (5 if
            key in ("F401","F405","F407","F411","F415","F417","G473","G474","G483","G484",
                    "H742","H743","H750","H753") else 0)
        require(expected_id==timer_id, code+" wrong budget timer")
    selector=compact(item(tree("tools/cli/src/gen/selection.rs"),"features"))
    require('(mode==Mode::Protected&&matches!(p.chip()?.budget_timer(),Some(("TIM2",15|27|28|41|45))),"budget-tim2")' in selector
            and 'Some(("TIM2",n@(15|27|41|45))|("TIM5",n@(46|54)))=>flags.push(format!("ss_budget_irq=\\"{n}\\""))' in selector,
            "TIM2 or alternate IRQ binding not derived from the protected timer")
    reset = tree("tools/config/src/chip/reset.rs")
    require('returnreset::timer(self);' in compact(timer)
            and 'letreviewed=reset::approved(self,mcu,package);' in compact(item(src,"resolve"))
            and '*t==expected' in compact(item(reset,"approved"))
            and 'c.protected&&c.supports_mpu()&&c.irq_count>h.irq&&h.clock.binding(selected).is_some()' in compact(item(reset,"timer")),
            "unreviewed reset-clock target")
    arm = compact(tree("arch/arm/mpu.rs"))
    require(arm.count("cfg!(any(ss_h743,ss_reset_m7))") == 2 and
            '(chip.cubemx_standard()&&chip.cpu=="cortex-m7"&&self.p.system.kernel.mpu,"ss_reset_m7")' in compact(tree("tools/cli/src/build.rs")),
            "Cortex-M7 memory attribute selection drift")
    admission(tree("tools/config/src/validate.rs"))
    return {mcu: ref.driver for mcu, ref in REFERENCES.items()}


def admission(src):
    checks = {"protected&&(!chip.protected||!chip.mpu||chip.budget_timer().is_none())": "SS407",
              "protected&&k.tickless": "SS407",
              "protected&&chip.budget_timer().is_some_and(|(name,irq)|d.name==name||d.irq==Some(irq))": "SS205"}
    for branch in walk(src, "if_expression"):
        cond = compact(field(branch, "condition"))
        if cond in checks:
            code = checks.pop(cond)
            require(compact(field(branch, "consequence")).startswith('{returnErr(error("' + code + '",'),
                    f"Protected must reject {cond}")
    require(not checks, f"missing Protected guard: {list(checks)}")


def c_function(src, name, args, result):
    fn = item(src, name)
    modifiers = [compact(n) for n in fn.named_children if n.type == "function_modifiers"]
    require("#[no_mangle]" in attrs(fn) and modifiers == ['extern"C"'], f"{name}: ARM export")
    ret = fn.child_by_field_name("return_type")
    require(compact(field(fn, "parameters")) == "(" + args + ")" and
            (compact(ret) if ret else "") == result, f"{name}: AAPCS32 signature")


def require_sequence(node, operations):
    """Check syntax order, not reachability. The link tests inspect the ARM paths separately."""
    rows = [compact(n) for n in walk(node, "call_expression")]
    after = 0
    for op in operations:
        require(op in rows[after:], f"line {node.start_point.row + 1}: missing or reordered {op}")
        after = rows.index(op, after) + 1


def exports(tree):
    rt = tree("arch/arm/runtime.rs")
    c_function(rt, "ss_arch_init", "", "")
    c_function(rt, "ss_arch_first", "", "Restore")
    c_function(rt, "ss_arch_check_stack", "psp:usize,exc:u32", "u32")
    c_function(rt, "ss_arch_switch", "sp:usize,#[cfg(ss_mpu)]exc:u32", "Restore")
    c_function(rt, "ss_arch_svc", "psp:usize,exc:u32", "Restore")
    c_function(rt, "ss_arch_tick", "#[cfg(ss_direct_tick)]psp:usize,#[cfg(ss_direct_tick)]exc:u32", "")
    c_function(rt, "ss_arch_fault", "_psp:usize,_exc:u32,kind:u32", "!")
    c_function(rt, "ss_platform_irq", "irq:u32", "!")
    c_function(tree("arch/arm/mpu.rs"), "ss_arch_fault", "sp:usize,exc:u32,kind:u32", "Restore")
    c_function(tree("arch/arm/driver.rs"), "ss_platform_irq", "irq:u32", "")
    c_function(tree("arch/arm/quota.rs"), "ss_arch_budget", "", "")
    c_function(tree("arch/arm/quota_trace.rs"), "ss_arch_mask_enter", "metric:u32", "")
    c_function(tree("arch/arm/quota_trace.rs"), "ss_arch_mask_leave", "", "")
    modes = [(attrs(n), compact(field(n, "type"))) for n in walk(rt, "type_item")
             if text(field(n, "name")) == "Restore"]
    frames(tree)
    require(modes == [(["#[cfg(ss_mpu)]"], "u64"), (["#[cfg(not(ss_mpu))]"], "usize")],
            "Restore must carry kernel EXC_RETURN when MPU is active")
    return {"exports": 13, "restore_mpu_bits": 64, "restore_plain_bits": 32}


def frames(tree):
    src = tree("arch/arm/frame.rs")
    for key, value in [("BASIC", 0xfffffffd), ("EXTENDED", 0xffffffed)]:
        require(number(field(item(src, key, "const_item"), "value")) == value, f"invalid EXC_RETURN {key}")
    layouts = {}
    for arm in walk(item(src, "decode"), "match_arm"):
        mode = compact(field(arm, "pattern"))
        if mode == "_":
            require(compact(field(arm, "value")) == "None", "invalid EXC_RETURN accepted")
        else:
            layouts[mode] = {compact(field(n, "field")): number(field(n, "value"))
                             for n in walk(arm, "field_initializer")}
    # r4-r11+lr in software; 8-word hardware frame. FP adds s16-s31 in
    # software and s0-s15, FPSCR and reserved word on exception entry.
    require(layouts == {"BASIC": {"software": 9 * 4, "hardware": 8 * 4},
                        "EXTENDED": {"software": 25 * 4, "hardware": 26 * 4}}, "ARM frame sizes")


def dispatch(tree):
    rt = tree("arch/arm/runtime.rs")
    svc = item(rt, "ss_arch_svc")
    guard = single((n for n in walk(svc, "if_expression")
                    if compact(field(n, "condition")) == "!rt.saved[rt.actual].check(psp,exc)"), "SVC frame guard")
    require_sequence(field(guard, "consequence"), ["rt.isolate(psp,exc,0)", "fatal(0x102)"])
    require_sequence(svc, ["rt.saved[rt.actual].check(psp,exc)", "read(psp+16)", "read(psp)",
                           "rt.syscall(psp,op,arg,read(psp+4))", "write(psp,r.unwrap_or_else(|e|easu32))"])
    bindings = {compact(field(n, "pattern")): compact(field(n, "value"))
                for n in walk(svc, "let_declaration") if n.child_by_field_name("value")}
    require(bindings.get("op") == "read(psp+16)" and bindings.get("arg") == "read(psp)",
            "R12 opcode or R0 argument offset")
    media_routes(tree)
    return routes(item(rt, "syscall"))


def media_routes(tree):
    # Both optional opcodes share one outer gate, but each leaf is
    # independently compiled. Neither a card nor NOR grants the legacy API.
    driver = compact(item(tree("arch/arm/driver.rs"), "driver_call"))
    require("#[cfg(any(ss_sd_read,ss_media))]126|155=>returnself.storage_call(frame,op,device,b,c,d)" in driver,
            "storage dispatch or argument routing changed")
    require("#[cfg(any(ss_sd_read,ss_media))]ifcfg!(ss_media_only){returnself.storage_call(frame,op,device,b,read(frame+8),read(frame+12));}" in driver,
            "storage-only SVC routing or argument order")
    media = tree("arch/arm/driver/media.rs")
    leaf = compact(item(media, "storage_call"))
    policy = compact(item(media, "CARD_POLICY", "const_item"))
    for bit in ["(CARD_BYTES/512-1)asu16", "((cfg!(ss_card_idma)asu16)<<8)", "((cfg!(ss_card_wide)asu16)<<9)"]:
        require(bit in policy, "storage policy bit mismatch: " + bit)
    require("d.mask==CARD_POLICY" in compact(media), "missing storage policy assertion")
    require("letcard=card.four_bit();" in compact(item(media,"card_port")), "missing wide card adapter")
    policy2=compact(item(media,"CARD2_POLICY","const_item"))
    require(policy2==policy.replace("CARD_","CARD2_").replace("ss_card_","ss_card2_")
            and "d.mask==CARD2_POLICY" in compact(media)
            and "letcard=card.four_bit();" in compact(item(media,"card2_port"))
            and "with_host_window(ss_stm32::sd::Host::H743Second,Io,Window2)" in compact(item(media,"card2_port"))
            and "Card2::new(ss_stm32::sd::Host::H743Second,Io)" in compact(item(media,"card2_port"))
            and "staticLINES2:SingleCore<Lines<CARD2_BYTES>>" in compact(media)
            and "Some(LINES2.0.get()asu32)" in compact(media)
            and "ifdevice_info.mask!=CARD2_POLICY{returnErr(SsResult::State);}" in leaf
            and "Kind::Sdmmc2=>io.run(&mutself.driver.storage.card2,m)?" in leaf
            and "ports.card2.tick(m,now)" in compact(media)
            and "self.card2.revoke(m,id,thread)" in compact(media),
            "SDMMC2 policy, host, dispatch or independent lifetime changed")
    for branch in ("#[cfg(ss_sd_read)]ifop==126{returnself.sd_read(frame,device,code,addrasusize);}",
                   "#[cfg(ss_media)]ifop==155{", "!device_info.enabled||device_info.dma",
                   "p<frame+32||p<ctx.user_sp||!ctx.contains(p,bytes)",
                   "ifdevice_info.mask!=CARD_POLICY{returnErr(SsResult::State);}",
                   "writable:device_info.parameter==2"):
        require(branch in leaf, "storage leaf guard changed: " + branch)
    require(leaf.endswith("Err(SsResult::Unsupported)}"), "missing storage fallback")


def destination(gate):
    if gate in {"ss_semaphore", "ss_mutex", "ss_queue", "ss_event", "ss_stream", "ss_message", "ss_waitset"}:
        gate = "ss_ipc"
    elif gate in {"ss_shell", "ss_log", "ss_trace", "ss_watchdog", "ss_work", "ss_parameters", "ss_commands"}:
        gate = "ss_service"
    elif gate in {"ss_dma", "ss_fdcan"}:
        gate = "ss_driver"
    if gate in ("ss_debug_snapshot", "ss_simulation"):
        return gate, ("self.publish_inspection" if gate == "ss_debug_snapshot" else "ss_arch_test_finish")
    receiver = {"ss_pool": "ipc", "ss_records": "record", "ss_ports": "port", "ss_lifecycle": "control",
                "ss_can_tx": "driver", "ss_exti": "driver", "ss_capture": "driver", "ss_uart_burst": "driver", "ss_adc_scan": "driver", "ss_bus_recover": "driver", "ss_hw_watchdog": "driver", "ss_rtc": "driver", "ss_dac_pair": "driver", "ss_lin": "driver", "ss_line": "driver", "ss_usb": "driver", "ss_fmc": "driver", "ss_iflash": "driver", "ss_lptim": "driver", "ss_uart_events": "driver", "ss_dma2d": "driver", "ss_frame": "driver", "ss_bus": "driver", "ss_timer_control": "driver", "ss_uart_rx": "driver",
                "ss_sd_read": "driver", "ss_qspi": "driver"}.get(gate, gate[3:])
    return gate, "self." + receiver + "_call"


def check_receiver(arm, target):
    gate, receiver = target
    cfg = [compact(n) for n in arm.named_children if n.type == "attribute_item"]
    callee = single(walk(field(arm, "value"), "call_expression"), receiver)
    require(cfg == ["#[cfg(" + gate + ")]"] and compact(field(callee, "function")) == receiver,
            f"SVC route requires {gate} and {receiver}")


def routes(syscall):
    expected = {op: destination(gate.lower()) for gate, first, names in GROUPS if gate
                for op in range(first, first + len(names.split())) if op != 66}
    expected[126] = expected[155] = ("any(ss_sd_read,ss_media)", "self.driver_call")
    arms = [n for n in walk(syscall, "match_arm")
            if compact(field(n.parent.parent, "value")) == "op"]
    require(arms and compact(field(arms[-1], "pattern")) == "_", "missing SVC fallback")
    seen = set()
    counts = {}
    for arm in arms:
        pattern = compact(field(arm, "pattern"))
        if pattern == "_":
            require(compact(field(arm, "value")) == "returnErr(SsResult::Unsupported)", "SVC fallback")
            continue
        for clause in pattern.split("|"):
            ends = [int(n) for n in clause.split("..=")]
            require(0 <= ends[0] <= ends[-1] <= 255, "SVC range")
            for op in range(ends[0], ends[-1] + 1):
                if op in expected:
                    check_receiver(arm, expected[op])
                seen.add(op)
                counts[op] = counts.get(op, 0) + 1
    return validate_routes(arms, seen, counts)


def validate_routes(arms, seen, counts):
    wanted = {n for n, _ in calls(FEATURES)} | {155}
    # Dispatcher 100..=119 delegates the unassigned 109 to service_call.
    require(seen == wanted | {109}, f"SVC routing mismatch: {sorted(seen ^ (wanted | {109}))}")
    require({n: v for n, v in counts.items() if v != 1} == {66: 2}, "ambiguous SVC routing")
    meter = {compact(n).rstrip(",") for n in arms if compact(field(n, "pattern")) == "66"}
    require(meter == {"#[cfg(ss_cycle_budget)]66=>returnself.meter_call(frame,a)",
                      "#[cfg(all(ss_time,not(ss_cycle_budget)))]66=>returnErr(SsResult::Unsupported)"},
            "unavailable physical meter must not return success")
    return {"opcode": "stacked R12", "offset": 16, "declared": len(wanted)}


def entry_flags(build):
    selection = single((n for n in walk(build, "let_declaration") if compact(field(n, "pattern")) == "reset"),
                       "assembly choice")
    require(compact(field(selection, "value")) == 'ifchip.thumb1(){"entry_v6m"}else{"entry"}',
            "unexpected reset assembly")
    flags = [compact(n) for n in walk(build, "macro_invocation") if "SS_IRQ_COUNT" in text(n)]
    require(flags == ['format!("-DSS_IRQ_COUNT={}",chip.irq_count)'], "assembly IRQ count")


def build_flags(tree):
    build = tree("tools/cli/src/build.rs")
    entry_flags(build)
    irq = [compact(n) for n in walk(build, "macro_invocation") if "SS_BUDGET_IRQ" in text(n)]
    require(irq == ['format!("-DSS_BUDGET_IRQ={irq}")'] and
            'let(_,irq)=chip.budget_timer().ok_or("SS407missingcomparesource")?' in compact(build),
            "budget IRQ must originate in the platform descriptor")
    keys = ("ss_cycle_budget", "ss_mpu", "ss_direct_tick", "ss_budget_trace")
    pairs = {}
    for row in walk(build, "tuple_expression"):
        if len(row.named_children) == 2:
            cond, key = row.named_children
            if key.type == "string_literal" and text(key).strip('"') in keys:
                pairs[literal(key)] = compact(cond)
    protected = "!self.sim&&self.p.system.mode==Mode::Protected"
    require(pairs == {"ss_mpu": "self.p.system.kernel.mpu", "ss_cycle_budget": protected,
                      "ss_direct_tick": "super::gen::direct_tick(&self.p)",
                      "ss_budget_trace": "!self.sim&&self.p.system.kernel.budget_trace"},
            "Rust execution flags differ from reviewed gates")
    for key in keys:
        target = f'"-D{key.upper()}"'
        flag = single((n for n in walk(build, "string_literal") if text(n) == target), target)
        gates = []
        parent = flag.parent
        while parent and parent.type != "function_item":
            if parent.type == "if_expression":
                gates.append(compact(field(parent, "condition")))
            parent = parent.parent
        want = [pairs[key]]
        if key in ("ss_cycle_budget", "ss_budget_trace"):
            want = (["self.p.system.kernel.budget_trace"] if key == "ss_budget_trace" else [])
            want += [protected, "super::gen::timed(&self.p)"]
        require(gates == want, f"assembly gate drift: {key}")
    return {"paired_flags": list(keys)}

def transactions(tree):
    """All stop, restart, exit and risk paths must include every transfer family."""
    thread = "ss_dma,ss_sd_read,ss_media,ss_bus,ss_uart_rx,ss_adc_step,ss_lptim,ss_iflash,ss_usb,ss_rtc,ss_can_tx"
    app = thread + ",ss_exti,ss_own_can,ss_own_tim,ss_own_dac,ss_line"
    for file, keys, count in [("runtime", thread, 1), ("dynamic", thread, 1), ("timing", thread, 2),
                              ("driver", app, 1), ("apps", app, 2)]:
        nodes = tree("arch/arm/" + file + ".rs")
        actual = [compact(n) for n in walk(nodes, "attribute_item") if "ss_adc_step" in text(n) and "ss_sd_read" in text(n)]
        expected = [f"#[cfg(any({keys}))]"] * count
        if file == "apps":
            expected.append(f"#[cfg(not(any({keys})))]")
        require(sorted(actual) == sorted(expected), f"{file} cancellation gate does not cover all owners")
    return {"thread": thread.split(","), "application": app.split(",")}
