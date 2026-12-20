"""Relate the two-job demo's linked Thumb instructions to a finite Lean path model.

No SWD access. Capture reads three previously built firmware ELFs. Check
replays the archived application bytes, optionally binding them to physical
observation records or comparing them to an independent rebuild.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "tests/performance/results/job-paths.json"
DOC = ROOT / "docs/JOB_PATHS.md"
INPUTS = ["proof/SSJob.lean", "examples/realtime/control.c", "examples/realtime/system.toml",
          "tests/performance/job_report.py"]
BOARDS = {"f407ve": ("STM32F407VET6", 16_000_000), "g474rc": ("STM32G474RCT6", 16_000_000),
          "h743zi": ("STM32H743ZIT6", 64_000_000)}
ENTRIES = ("Sample_Run", "Adjust_Run")
ALLOWED = {"propext", "Classical.choice", "Quot.sound"}
PROOF = {"jobBoundSound", "jobPathBound", "jobPathExists", "jobCycleBound", "jobWithinDeclared",
         "jobNoLongPrefix", "jobNoUnknownStart", "jobAtLeastOneService"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def hashes():
    return {p: digest((ROOT / p).read_bytes()) for p in INPUTS}


def command(*cmd, **env):
    result = subprocess.run(cmd, cwd=ROOT, env={**os.environ, **env}, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", timeout=180)
    if result.returncode:
        raise ValueError(result.stdout[-1600:])
    return result.stdout


def read_config(project, board):
    hardware = tomllib.loads((project / "hardware.toml").read_text(encoding="utf-8"))
    system = tomllib.loads((project / "system.toml").read_text(encoding="utf-8"))
    src = ROOT / "examples/realtime"
    base = tomllib.loads((src / "system.toml").read_text(encoding="utf-8"))
    require((hardware["mcu"], hardware["cpu_hz"]) == BOARDS[board], "wrong board")
    require(system["name"] == "bench_realtime" and system["mode"] == "Standard", "wrong fixture")
    require(system["kernel"]["tick_hz"] == base["kernel"]["tick_hz"] == 500, "wrong tick")
    require(system["apps"] == base["apps"] and system["build"] == base["build"], "different workload")
    require((src / "control.c").read_bytes() == (project / "control.c").read_bytes(), "source mismatch")
    threads = system["apps"][0]["threads"]
    require([t["entry"] for t in threads] == list(ENTRIES), "wrong thread order")
    return {t["entry"]: t["wcet_ticks"] for t in threads}


def app_bytes(raw, base):
    """Extract the single RX LOAD at the partition base, in either ELF."""
    require(raw[:7] == b"\x7fELF\x01\x01\x01" and len(raw) >= 52 and
            struct.unpack_from("<HH", raw, 16) == (2, 40), "expected Arm ELF32 executable")
    offset, = struct.unpack_from("<I", raw, 28)
    size, count = struct.unpack_from("<HH", raw, 42)
    require(size == 32 and offset + size * count <= len(raw), "invalid ELF program headers")
    matches = []
    for i in range(count):
        kind, start, vma, lma, n, mem, flags, _ = struct.unpack_from("<8I", raw, offset + i * size)
        if kind == 1 and lma == base:
            require(flags == 5 and vma == lma and n == mem and 0 < n <= 8192 and n % 2 == 0
                    and start + n <= len(raw), "unexpected application RX layout")
            matches.append(raw[start:start+n])
    require(len(matches) == 1, "ambiguous application segment")
    return matches[0]


def capture(projects, verifier, board):
    project = (projects / (board + "-realtime")).resolve(strict=True)
    folder = project / ".ss/build"
    wcet = read_config(project, board)
    checked = json.loads(command(verifier, project, "build"))
    require(checked["outcome"] == "IMAGE_CONSISTENT" and not checked["simulation"],
            "standalone verification failed")
    app, = checked["applications"]
    require(app["name"] == "control", "wrong application")
    firmware = (folder / "firmware.elf").read_bytes()
    executable = folder / "app_0/app.elf"
    elf = executable.read_bytes()
    base = app["partition"]["flash"]
    code = app_bytes(elf, base)
    require(digest(firmware) == checked["elf_sha256"] and digest(elf) == app["elf_sha256"]
            and digest(code) == app["bin_sha256"] and len(code) == app["flash_image_bytes"]
            and app_bytes(firmware, base) == code == (folder / "app_0/app.bin").read_bytes(),
            "ELF and application bytes disagree")
    names = command("arm-none-eabi-nm", "-S", "--defined-only", executable)
    entries = {}
    for name in ENTRIES:
        match, = re.findall(r"^([0-9a-f]+) [0-9a-f]+ T " + name + "$", names, re.MULTILINE)
        entries[name] = int(match, 16) - base
    require(executable.read_bytes() == elf and read_config(project, board) == wcet,
            "application changed during review")
    return dict(model=BOARDS[board][0], frequency_hz=BOARDS[board][1], wcet_ticks=wcet,
                firmware_elf=digest(firmware), application_elf=digest(elf), code_sha256=digest(code),
                flash_base=base, entries=entries, little_endian_hex=code.hex())


def parse_disassembly(text, code):
    """GNU binutils decodes the raw bytes independently from the Lean decoder."""
    result = {}
    for line in text.splitlines():
        match = re.fullmatch(r"\s*([0-9a-f]+):\t([0-9a-f]{4}(?: [0-9a-f]{4})?)\s*\t([.\w]+)\s*(.*)", line)
        if match:
            address, encoded, op, args = match.groups()
            address = int(address, 16)
            data = b"".join(int(h, 16).to_bytes(2, "little") for h in encoded.split())
            require(code[address:address+len(data)] == data and address not in result, "wrong instruction bytes")
            result[address] = (op, args.partition("@")[0].strip(), address + len(data))
    return result


def service(ins, pc):
    mov, operand, here = ins[pc]
    trap, number, ret = ins[here]
    require(mov == "mov.w" and re.fullmatch(r"ip, #\d+", operand)
            and trap == "svc" and number == "1" and ins[ret][:2] == ("bx", "lr"),
            "unexpected syscall ABI")
    return int(operand.split("#")[1]), ret


def walk(ins, start, stack=()):
    # Count instructions until the first job_complete or failure-path sleep,
    # including the MOV into IP. Account for SVC separately, never as a 1-cycle op.
    reached = set()
    completions = set()
    paths = []
    ordinary = {"add", "add.w", "adds", "cmp", "dmb", "ldr", "ldr.w", "mla", "mov", "movs",
                "mvn.w", "orrs", "push", "stmdb", "str", "sub"}
    conditional = {"beq.n", "bne.n", "bcs.n", "bhi.n", "bls.n", "bcc.n", "cbnz", "cbz"}

    def visit(pc, stack, path, calls):
        state = (pc, stack)
        require(state not in path and len(path) < 96 and len(stack) <= 4, "unbounded path or deep call")
        require(pc in ins, "branch outside disassembly")
        op, args, following = ins[pc]
        path = path + (state,)
        reached.add(pc)
        if op == "bl":
            return visit(int(args, 16), stack + (following,), path, calls)
        if op == "b.n" or op in conditional:
            if op in conditional:
                visit(following, stack, path, calls)
            return visit(int(args.split()[-1], 16), stack, path, calls)
        if op in {"bx", "pop"}:
            require(stack and (op, args) in {("bx", "lr"), ("pop", "{r4, pc}")}, "unmatched return")
            return visit(stack[-1], stack[:-1], path, calls)
        if op == "mov.w":
            index, ret = service(ins, pc)
            reached.add(following)
            calls += (index,)
            if index in (2, 64):
                if index == 64:
                    require(len(stack) == 1, "unexpected job boundary")
                    completions.add((ret, stack[-1]))
                paths.append((len(path), calls))
                return
            require(index in (1, 65), "unhandled service")
            return visit(ret, stack, path, calls)
        require(op in ordinary and not args.startswith(("pc,", "r15,")), "unhandled instruction " + op)
        return visit(following, stack, path, calls)

    visit(start, stack, (), ())
    require(len(completions) == 1 and any(calls[-1] == 2 for _, calls in paths), "missing job path")
    ret, continuation = next(iter(completions))
    successful = [row for row in paths if row[1][-1] == 64]
    require(len(successful) == 1, "unexpected success branches")
    summary = dict(pc=start, returns=list(reversed(stack)), instructions=max(n for n, _ in paths),
                   services=max(len(calls) for _, calls in paths), paths=len(paths),
                   completion_services=list(successful[0][1]), failed_paths=len(paths)-1,
                   decoded_addresses=len(reached))
    return summary, (ret, continuation)


def inspect_entry(item, board, tmp):
    require((item["model"], item["frequency_hz"]) == BOARDS[board], "model mismatch")
    code = bytes.fromhex(item["little_endian_hex"])
    require(digest(code) == item["code_sha256"] and item["little_endian_hex"] == code.hex()
            and 0 < len(code) <= 8192 and len(code) % 2 == 0, "invalid code capture")
    require(all(re.fullmatch("[0-9a-f]{64}", item[k]) for k in ("application_elf", "firmware_elf")),
            "invalid image digest")
    require(item["flash_base"] == 0x0801e000 and item["entries"] == {"Sample_Run": 204, "Adjust_Run": 256},
            "changed entry layout requires review")
    base = tomllib.loads((ROOT / "examples/realtime/system.toml").read_text(encoding="utf-8"))
    declarations = {t["entry"]: t["wcet_ticks"] for t in base["apps"][0]["threads"]}
    require(item["wcet_ticks"] == declarations and base["kernel"]["tick_hz"] == 500,
            "WCET declaration changed")
    binary = tmp / "application.bin"
    binary.write_bytes(code)
    text = command("arm-none-eabi-objdump", "-D", "-b", "binary", "-m", "arm", "-M", "force-thumb", binary)
    ins = parse_disassembly(text, code)
    phases = {}
    for name in ENTRIES:
        first, (ret, resume) = walk(ins, item["entries"][name])
        later, context = walk(ins, ret, (resume,))
        expected = [65, 64] if name == "Sample_Run" else [1, 65, 64]
        require(context == (ret, resume) and first["completion_services"] == later["completion_services"] == expected,
                "invalid recurring job boundary")
        phases[name] = dict(first=first, resumed=later)
    return phases


def statement(label, item, phases):
    text = bytes.fromhex(item["little_endian_hex"])
    halfwords = ", ".join(f"0x{h:04x}" for h, in struct.iter_unpack("<H", text))
    result = [f"def code{label} : Array Nat := #[{halfwords}]\n"]
    for task, cases in phases.items():
        cap_n = max(row["instructions"] for row in cases.values())
        cap_s = max(row["services"] for row in cases.values())
        ticks = item["wcet_ticks"][task]
        period = item["frequency_hz"] // 500
        for phase, row in cases.items():
            name = label + task.split("_")[0] + phase.title()
            pc = f"⟨{row['pc']}, {row['returns']}⟩"
            count = f"⟨{row['instructions']}, {row['services']}⟩"
            result.append(f"""
theorem closed{name} : JobClosed (jobDecode code{label}) {pc} {count} := by
  apply jobBoundSound (fuel := 96)
  decide +kernel

theorem within{name} (n m i s cycles : Nat) (done : Bool)
    (path : JobPath (jobDecode code{label}) {pc} n m done)
    (cost : cycles ≤ n * i + m * s)
    (fit : {cap_n} * i + {cap_s} * s ≤ {ticks * period}) :
    cycles ≤ {ticks * period} := by
  apply jobWithinDeclared closed{name} path i s cycles {period} {ticks} cost
  dsimp
  omega
""")
    return "\n".join(result)


def negative_theorems():
    # Reject unrecognised instructions even on one leg of a branch. In the last
    # two cases the fall-through is a valid stop and the taken arm is invalid.
    cases = [
        ([0xbe00], 0), ([0xe7fe], 0), ([0x4770], 0), ([0xbd10], 0), ([0xf7ff], 0),
        ([0xf7ff, 0xf801], 0), ([0xf04f, 0x0c40], 0), ([0xf04f, 0x0c40, 0xdf02], 0),
        ([0xf04f, 0x0c44, 0xdf01], 0), ([0xf04f, 0x0c40, 0xdf01], 1),
        ([0x4604, 0xe7ff], 0), ([0xe400], 0), ([0xd001, 0xf04f, 0x0c40, 0xdf01], 0),
        ([0xb110, 0xf04f, 0x0c40, 0xdf01, 0xe7fe], 0),
    ]
    return "\n".join(
        f"theorem rejectJob{i} : jobBound (jobDecode #{code}) 12 ⟨{pc}, []⟩ = none := by decide +kernel"
        for i, (code, pc) in enumerate(cases))


def audit(source, output):
    declared = set(re.findall(r"^theorem (\w+)", source, re.MULTILINE))
    require(PROOF <= declared and len(declared) == 8 + 3 * 8 + 14, "missing proof")
    deps = {}
    for line in output.splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"'SS\.(\w+)' (?:depends on axioms: \[(.*)\]|does not depend on any axioms)", line)
        require(match, "unexpected Lean output " + line[:300])
        name, raw = match.groups()
        axioms = raw.split(", ") if raw else []
        require(set(axioms) <= ALLOWED and name not in deps, "unapproved axiom or duplicate theorem")
        deps[name] = sorted(axioms)
    require(declared == set(deps), "incomplete axiom review")
    return deps


def lean(captures, paths, tmp):
    base = (ROOT / "proof/SSJob.lean").read_text(encoding="utf-8")
    extra = "\n".join(statement(b.title(), captures[b], paths[b]) for b in BOARDS)
    extra += "\n" + negative_theorems()
    names = re.findall(r"^theorem (\w+)", extra, re.MULTILINE)
    source = (base + "\nnamespace SS\nset_option maxHeartbeats 9000000\nset_option maxRecDepth 8000\n" +
              extra + "\n" + "\n".join("#print axioms " + n for n in names) + "\nend SS\n")
    require(not re.search(r"\b(sorry|admit|native_decide|axiom)\b", source), "unexpected proof primitive")
    generated = tmp / "JobSamples.lean"
    generated.write_text(source, encoding="utf-8", newline="\n")
    log = command("lean", "-t0", "-DwarningAsError=true", "-j2", generated)
    return dict(theorems=len(names)+len(PROOF), source_sha256=digest(source.encode()),
                transitive_axioms=audit(source, log))


def check_controls(item, board, tmp):
    def reject(change):
        try:
            inspect_entry({**item, **change}, board, tmp)
        except (ValueError, KeyError):
            return
        raise ValueError("invalid review accepted")

    reject(dict(flash_base=0))
    reject(dict(model="unknown"))
    reject(dict(wcet_ticks={}))
    reject(dict(entries={}))
    reject(dict(code_sha256="0" * 64))
    reject(dict(application_elf=""))
    for addr, data in [
        (204, "fee7"), (204, "7047"), (204, "00be"), (0x84, "02df"), (0x86, "00bf"),
        (0x88, "4ff0440c"), (0xe4, "00be"), (0x100, "fee7"), (0x164, "fee7")
    ]:
        raw = bytearray.fromhex(item["little_endian_hex"])
        change = bytes.fromhex(data)
        raw[addr:addr+len(change)] = change
        reject(dict(little_endian_hex=raw.hex(), code_sha256=digest(raw)))
    return 15


def match_record(board, item):
    filename = ROOT / "tests/hardware/results" / (board + "-realtime.json")
    record = json.loads(filename.read_bytes())
    program, obs = record["program"], record["observation"]
    require(record["hardware"] and program["verified"] and obs["matched_elf"] and obs["cfsr"] == 0
            and obs["result"] == "PASS" and obs["test"] == "bench_realtime"
            and program["elf"] == obs["elf"] == item["firmware_elf"]
            and program["model"] == obs["model"] == item["model"]
            and obs["delta"]["rounds"] > 0, "missing or mismatched board evidence")



def render(report):
    rows, budgets, references = [], [], []
    for board, item in report["captures"].items():
        model = item["model"]
        for task in ENTRIES:
            phases = report["paths"][board][task]
            cold, resumed = phases["first"], phases["resumed"]
            def cell(record):
                return f'{record["instructions"]} + {record["services"]} SVC'
            rows.append(f'| {model} | `{task}` | {cell(cold)} | {cell(resumed)} | '
                        f'{cold["paths"]} / {resumed["paths"]} |')
            cap_n = max(x["instructions"] for x in phases.values())
            cap_s = max(x["services"] for x in phases.values())
            ticks = item["wcet_ticks"][task]
            cycles = ticks * (item["frequency_hz"] // 500)
            budgets.append(f'| {model} | `{task}` | {ticks} | {cap_n} I + {cap_s} S ≤ {cycles:,} |')
        references.append(f'| {model} | `{item["firmware_elf"][:16]}` | `{item["code_sha256"][:16]}` |')
    return """# 双任务样例的指令路径上界

[采样和控制任务](../examples/realtime/control.c) 在 500 Hz 节拍下每 40 个节拍释放一次。下表统计从函数入口或上次完成调用的返回位置，到下一次提交完成或错误休眠请求的用户态路径。普通 Thumb 指令与 SVC 分开计数。包含错误分支，条件跳转按两个方向展开。每行的两项分别取上界，不假设同时达到。

| 芯片 | 任务 | 首次 | 后续每次 | 首次 / 后续路径数 |
|---|---|---:|---:|---:|
""" + "\n".join(rows) + """

## 能推出的时间结论

设每条普通指令的成本上界为 I 个 CPU 周期，每次 SVC 的成本上界为 S 个周期。I 必须覆盖最慢指令、流水线重填、多寄存器传送、存储器等待和屏障。S 必须包含调用进入、内核执行和所计的返回开销。若对每条路径，实际收费周期均不超过这两类开销之和，且满足下表右侧条件，则该段的收费周期不超过任务声明的 WCET 对应周期数。Lean 按每个入口单独证明这一蕴含。

| 芯片 | 任务 | 声明 WCET / tick | 充分条件，单位为周期 |
|---|---|---:|---:|
""" + "\n".join(budgets) + """

3 和 6 tick 分别是标称时钟下的 6 ms 和 12 ms。它们是用户输入。I 与 S 尚无设备级证明。未计入的干扰、中断和被挂起时长需要另行分析。错误休眠请求不意味着工作成功，返回错误引起的重试循环也没有总时间上界。参见[停止延迟契约](REALTIME_TARGETS.md)和[单独负载的实测分布](PERFORMANCE_HARDWARE.md)。本表没有给出整套固件或板上端到端 WCET。

## 来自哪些指令

| 芯片 | 固件 ELF 摘要前缀 | 应用指令区摘要前缀 |
|---|---|---|
""" + "\n".join(references) + """

采集器先运行 `ss-verify`，读取入口符号，复核应用 ELF、应用 BIN 与固件 ELF 的只读可执行加载段。每个目标保留应用原始字节、摘要、入口及分支统计，见[路径数据](../tests/performance/results/job-paths.json)。GNU objdump 提供独立的指令解码。Python 遍历直接跳转及返回栈，定位首次完成调用唯一的恢复点。后续从该点重走路径，检查仍返回相同的边界。

[SSJob](../proof/SSJob.lean) 直接读取应用段的小端半字，支持这个工程实际用到的 Thumb 指令子集和系统调用封装。成功的证明要求两个分支都有有限推导。未知指令、无匹配的返回、截断、超出探索深度以及死循环都会被拒绝。对每个目标和入口，Lean 内核检查具体字节和路径上限，并检查按声明周期计费的条件定理。汇编语义参考 [Armv7-M 架构手册](https://developer.arm.com/documentation/ddi0403/latest/) 和 [ST PM0214](https://www.st.com/resource/en/programming_manual/DM00046982-.pdf#page=142)。

信任边界包括 ELF 与符号提取、ABI 入口、初始及恢复寄存器、保存的返回地址、SVC 遵循约定、代码和栈不被破坏、指令不触发硬件异常，以及解码器对 Arm 指令语义的对应。模型不证明应用数据正确、编译器正确、外设时延或硬件安全。证据只对应列出的字节。改变工具链、优化级别或代码后应重新核对，不能把本表推广到任意工程。

## 复现

```powershell
. .\\scripts\\env.ps1
python tests/performance/job_report.py --check
```

`--check` 从归档的字节重新反汇编、生成 12 组入口命题、检查 46 条定理和传递公理，再比较报告。可加 `--rebuild target/boards` 比对三个已构建的 `*-realtime` 工程的应用字节，或加 `--records` 检查三份实板记录绑定的 ELF 摘要。`--capture target/boards` 用当前核验过的三个工程更新归档。脚本不连接探针。
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--check", action="store_true")
    modes.add_argument("--capture", type=Path, help="directory containing the three previously verified projects")
    parser.add_argument("--rebuild", type=Path, help="require identical app bytes from new builds")
    parser.add_argument("--verifier", type=Path, default=ROOT / "target/debug/ss-verify")
    parser.add_argument("--records", action="store_true", help="also bind each archived firmware ELF to a SWD record")
    parser.add_argument("--save-lean", type=Path, help="save the checked, generated Lean statements for review")
    args = parser.parse_args()
    initial = hashes()
    canonical = json.loads(REPORT.read_bytes()) if args.check else None
    captures = (canonical["captures"] if canonical else
                {b: capture(args.capture, args.verifier, b) for b in BOARDS})
    require(list(captures) == list(BOARDS), "missing board")
    with tempfile.TemporaryDirectory(prefix="ss-jobs-") as name:
        tmp = Path(name)
        paths = {b: inspect_entry(captures[b], b, tmp) for b in BOARDS}
        controls = sum(check_controls(captures[b], b, tmp) for b in BOARDS)
        proof = lean(captures, paths, tmp)
        if args.save_lean:
            args.save_lean.parent.mkdir(exist_ok=True, parents=True)
            args.save_lean.write_bytes((tmp / "JobSamples.lean").read_bytes())
    for b in BOARDS:
        if args.rebuild:
            candidate = capture(args.rebuild, args.verifier, b)
            for field in ("code_sha256", "entries", "flash_base", "wcet_ticks", "model", "frequency_hz"):
                require(captures[b][field] == candidate[field], f"{b} rebuild changed {field}")
        if args.records:
            match_record(b, captures[b])
    report = dict(schema=1, inputs=initial, model="SSJob", captures=captures, paths=paths,
                  proof=proof, negative_disassembly_controls=controls, stops_at_first_request=True,
                  unconditional_hardware_wcet=False, implementation_equivalence_proved=False)
    require(initial == hashes(), "inputs changed during review")
    text = render(report)
    if args.check:
        require(canonical == report and DOC.read_text(encoding="utf-8") == text,
                "job path evidence changed")
    else:
        REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
        DOC.write_text(text, encoding="utf-8", newline="\n")
    print("PASS 3 linked applications, 12 entry contexts, 46 Lean theorems, 45 disassembly controls")
    print("Conditional cost only. Hardware WCET is unknown.")


if __name__ == "__main__":
    main()
