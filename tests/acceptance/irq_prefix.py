"""Account for the normal path to a TIM5 read in the selected Cortex-M binaries.

Each node is a PC plus a direct call stack. Expand successors in both directions at
data-dependent branches, including infeasible ones. A cut is a named, out-of-scope
exit, never a shortcut to the target. Ranks are only for paths reaching that target.
"""
import argparse
from collections import Counter, defaultdict
from graphlib import CycleError, TopologicalSorter
import json
from pathlib import Path
import re
import tempfile

import protected_elf as obj
import trace_certificates as traces
from baseline import ROOT, identity, replay, require
from common import fingerprints, run, sha

SAVED = obj.SAVED.with_name("irq_prefix.json")
PROOF = "tests/acceptance/SSPrefix.lean"
SOURCES = (PROOF, "tests/acceptance/irq_prefix.py", "tests/acceptance/trace_certificates.py",
           *obj.SOURCES, "arch/arm/quota_trace.rs", "arch/arm/runtime.rs", "arch/arm/io.rs",
           "platform/stm32/src/budget.rs")
ENTRIES = {
    "compare": ("ss_budget_irq", "ss_arch_budget"),
    "tick": ("SysTick_Handler", "ss_arch_tick"),
    "switch": ("PendSV_Handler", "ss_arch_switch"),
    "reject": ("PendSV_Handler", "ss_arch_fault"),
    "fault": (obj.FAULT, "ss_arch_fault"),
    "svc": ("SVC_Handler", "ss_arch_svc"),
}
BRANCHES = {"b.n", "beq.n", "bne.n", "bcc.n", "bhi.n", "cbz", "cbnz"}
MEMORY = {"ldr", "ldr.w", "ldrb.w", "str", "str.w", "strb.w"}
SIMPLE = set(("add add.w adds and.w bic.w cmp cmp.w cpsid it ite lsls lsrs mov mov.w movcc movcs "
              "movhi movne movs movt movw mrs mrseq mrsne muls orr.w sub subs tst tst.w").split())
ZERO = (0, 0, 0)


def effects(body):
    """Return the software MSP debit and the number of explicit data transfers."""
    op, _, args = body.partition(" ")
    if op in ("push", "pop", "stmdb", "ldmia.w", "vstmdbeq"):
        if body == "vstmdbeq r0!, {s16-s31}":
            return 0, 16
        if body == "stmdb r0!, {r4, r5, r6, r7, r8, r9, sl, fp, lr}":
            return 0, 9
        require(body in ("push {r7, lr}", "push {r0, lr}", "push {r2, lr}", "push {r4, r5, r6, r7, lr}",
                         "stmdb sp!, {r8, r9, fp}", "pop {r7, pc}", "ldmia.w sp!, {r2, lr}",
                         "ldmia.w sp!, {r0, lr}"), "unknown multi-register operation " + body)
        count = len(body.split("{")[1].split(","))
        return (4 if op in ("push", "stmdb") else -4) * count, count
    if op in ("add", "sub") and args.startswith("sp, "):
        require(re.fullmatch(r"sp, #\d+", args), "nonconstant MSP update")
        return int(args.split("#")[1]) * (1 if op == "sub" else -1), 0
    require(op in SIMPLE | BRANCHES | MEMORY | {"bl"} or body == "bx lr", "unsupported instruction " + body)
    require(not re.search(r"^(sp|pc),|\][!,]", args), "unsupported control or stack write")
    return 0, int(op in MEMORY)


def outgoing(table, node, role):
    pc, stack = node
    body, owner, nxt = table[pc]
    op = body.split()[0]
    if op == "bl" or op in BRANCHES:
        target = int(body.split()[2 if op in ("cbz", "cbnz") else 1], 16)
        name = table[target][1]
        if op == "bl":
            if name.startswith("_ZN4core9panicking"):
                return [], "panic"
            if name == "fatal":
                return [], "fatal"
            if name == "ss_arch_first":
                require(owner == "SVC_Handler", "first-dispatch call outside SVC")
                return [], "startup"
            if "6budget6disarm17h" in name:
                require(owner == "ss_arch_budget", "unexpected early disarm")
                return [], "no_account"
            require(len(stack) < 24 and pc not in stack, "recursive call or unexpected depth")
            require(nxt == pc + 4, "unmapped BL continuation")
            return [(target, stack + (pc,))], None
        if name == "bad_stack":
            require(owner == "PendSV_Handler" and op == "beq.n", "unexpected bad-stack control")
            return [(target if role == "reject" else nxt, stack)], "other_frame"
        return ([(target, stack)] if op == "b.n" else [(target, stack), (nxt, stack)]), None
    if body in ("pop {r7, pc}", "bx lr"):
        require(stack, "unexpected return before clock read")
        return [(table[stack[-1]][2], stack[:-1])], None
    return [(nxt, stack)], None


def clock_load(table, functions, node, role):
    """Validate the displayed register materialization and the load on the expected call chain."""
    pc, stack = node
    body, name, _ = table[pc]
    if "13read_volatile17h" not in name or body != "ldr r0, [r0, #0]":
        return False
    names = [table[p][1] for p in stack]
    if not any("5quota5stamp17h" in n for n in names):
        return False
    if "ss_arch_mask_enter" in names:
        return False  # instrumentation has its own preliminary read
    require(len(names) >= 6 and ENTRIES[role][1] in names, "clock read in wrong handler")
    require(("12end_interval17h" in names[-5] if role != "svc" else names[-5] == "ss_arch_svc")
            and "5quota5stamp17h" in names[-4] and "6budget3now17h" in names[-3]
            and "Registers$GT$4read17h" in names[-2] and "runtime4read17h" in names[-1],
            "unexpected timing call chain")

    def code(fn):
        return [b for _, b in functions[fn]]

    now, io, read, load = map(code, [*names[-3:], name])
    require(now[:4] == ["push {r7, lr}", "mov r7, sp", "movw r1, #3108", "movt r1, #16384"]
            and io[:3] == ["push {r7, lr}", "mov r7, sp", "mov r0, r1"]
            and read[:2] == ["push {r7, lr}", "mov r7, sp"]
            and read[2].startswith("movw r1, #") and read[3].startswith("movt r1, #")
            and [functions[n][i][0] for n, i in zip(names[-3:], (4, 3, 4))] == list(stack[-3:]),
            "unexpected TIM5 address transfer")
    require(functions[name][12][0] == pc and load[:5] == [
        "push {r7, lr}", "mov r7, sp", "sub sp, #16", "str r1, [sp, #4]", "str r0, [sp, #8]"]
        and load[6:9] == ["ldr r2, [sp, #4]", "ldr r0, [sp, #8]", "movs r1, #4"]
        and load[9].startswith("bl ") and "precondition_check" in load[9]
        and load[11] == "ldr r0, [sp, #8]" and all(
            load[i].startswith("b.n ") and int(load[i].split()[1], 16) == functions[name][i + 1][0]
            for i in (5, 10)), "unexpected volatile load sequence")
    return True


def lookup(functions):
    flat = sorted((pc, body, k) for k, code in functions.items() for pc, body in code)
    table = {pc: (b, k, after[0]) for (pc, b, k), after in zip(flat, flat[1:])}
    require(len(table) == len(flat) - 1, "duplicate PCs")
    return table


def explore(table, functions, entry, role):
    root = (entry, ())
    graph, cuts, ends = {}, Counter(), []
    pending = [root]
    while pending:
        node = pending.pop()
        if node in graph:
            continue
        pc, _ = node
        require(pc in table, "unknown instruction")
        body, _, nxt = table[pc]
        effects(body)
        if clock_load(table, functions, node, role):
            ends.append(node)
            graph[node] = []
            continue
        outgoing_nodes, cut = outgoing(table, node, role)
        if (nxt, node[1]) in outgoing_nodes:
            require(nxt - pc in (2, 4), f"unmapped fall-through after {pc:x}")
        if cut:
            cuts[cut] += 1
        graph[node] = outgoing_nodes
        pending.extend(outgoing_nodes)
    require(len(ends) == 1, f"{role}: expected one target call context, got {len(ends)}")
    # Children first. Also detect loops on paths that never hit the target.
    order = list(TopologicalSorter(graph).static_order())
    relevant = {ends[0]}
    for node in order:
        if any(child in relevant for child in graph[node]):
            relevant.add(node)
    require(root in relevant, "target is unreachable")
    graph = {node: tuple(c for c in graph[node] if c in relevant) for node in order if node in relevant}
    return root, ends[0], graph, cuts


def compact(table, graph, root):
    """Fold straight-line runs, preserving every surviving split and join."""
    depth, transfers, parents = {root: 0}, {}, defaultdict(list)
    for node in reversed(graph):
        pc, stack = node
        body = table[pc][0]
        delta, count = effects(body)
        after = depth[node] + delta
        require(after >= 0, "MSP above entry")
        if body in ("pop {r7, pc}", "bx lr"):
            require(stack and depth[(stack[-1], stack[:-1])] == after, "unbalanced call")
        transfers[node] = (count, max(depth[node], after))
        for child in graph[node]:
            require(depth.setdefault(child, after) == after, "different SP at join")
            parents[child].append(node)
    cuts = {node for node in graph if len(parents[node]) != 1 or len(graph[parents[node][0]]) > 1}
    blocks, numbers = [], {}
    for start in graph:
        if start not in cuts:
            continue
        pc, cost, words, peak = start, 0, 0, 0
        while True:
            cost += 1
            words += transfers[pc][0]
            peak = max(peak, transfers[pc][1])
            targets = graph[pc]
            if len(targets) != 1 or targets[0] in cuts:
                break
            pc = targets[0]
        numbers[start] = len(blocks)
        blocks.append([cost, words, peak, *[numbers[target] for target in targets]])
    require(sum(b[0] for b in blocks) == len(graph) and numbers[root] == len(blocks)-1,
            "lost instruction or inconsistent graph")
    return blocks


def rank(blocks):
    """Independent bounds for slots, transfers and explicit MSP use, not cycles."""
    ranks, edges, covered = [], set(), set()
    require(blocks, "empty certificate")
    for idx, row in enumerate(blocks):
        require(3 <= len(row) <= 5 and all(type(x) is int and x >= 0 for x in row), "invalid block")
        n, w, p, *children = row
        require(n > 0 and p % 4 == 0 and w <= 16 * n and all(c < idx for c in children)
                and bool(children) == (idx != 0), "unexpected block successors or cost")
        covered.update(children)
        future = [ranks[j] for j in children] or [ZERO]
        slots, words, peak = (max(values) for values in zip(*future))
        current = (n + slots, w + words, max(p, peak))
        ranks.append(current)
        edges.update((current, (n, w, p), dst) for dst in future)
    require(covered == set(range(len(blocks)-1)), "unused graph fragment")
    return ranks[-1], edges


def analyze(functions, ref, graphs):
    table = lookup(functions)
    paths = {}
    for role, (entry, _) in ENTRIES.items():
        addr = ref["sites"]["mask"][entry]
        require(table[addr][:2] == ("cpsid i", entry), "not a checked PRIMASK entry")
        root, end, graph, cuts = explore(table, functions, addr, role)
        blocks = compact(table, graph, root)
        peak, _ = rank(blocks)
        name = identity(blocks)
        require(graphs.setdefault(name, blocks) == blocks, "inconsistent graph")
        logged = sum(table[n[0]][1] == "ss_arch_mask_enter" and table[n[0]][0].startswith("push ")
                     for n in graph)
        require(logged == int(ref["trace"]), "missing or unexpected log prefix")
        paths[role] = dict(entry=addr, stop=end[0], calls=list(end[1]), cuts=dict(cuts), nodes=len(graph),
                           graph=name, upper=list(peak))
    require(len({p["stop"] for p in paths.values()}) == 1, "different volatile load sites")
    return paths


def lean_text(edges):
    def triple(t):
        return "⟨" + ", ".join(map(str, t)) + "⟩"

    text = ["import SSPrefix", "open SS.Prefix", "set_option maxHeartbeats 3000000",
            "set_option maxRecDepth 8192", "def graph : List Edge := ["]
    text.append(",\n".join("  ⟨" + ", ".join(map(triple, edge)) + "⟩" for edge in sorted(edges)))
    text.extend(["]", "theorem graphOK : graph.all valid = true := by decide +kernel",
                 "theorem projected {start actual : Count} (w : Path graph start actual) :",
                 "    within actual start := bound graphOK w",
                 "#print axioms graphOK", "#print axioms projected", ""])
    return "\n".join(text)


def prove(edges):
    require(run("lean", "--version").startswith("Lean (version 4.19.0,"), "expect Lean 4.19.0")
    with tempfile.TemporaryDirectory(prefix="ss-prefix-") as temp:
        folder = Path(temp).resolve()
        src = ROOT / PROOF
        out = traces.lean(folder, "--root=" + str(src.parent), "-o", str(folder / "SSPrefix.olean"), str(src))
        require(re.findall(r"'SS.Prefix\.(\w+)' depends on axioms:", out) == ["descent", "bound", "conditional"]
                and all(s in {"propext, Quot.sound", "propext, Classical.choice, Quot.sound"}
                        for s in re.findall(r"\[(.+?)\]", out)), "unexpected proof dependencies")
        source = folder / "Ranks.lean"
        source.write_text(lean_text(edges), encoding="utf8", newline="\n")
        result = traces.lean(folder, str(source))
        require("'graphOK' does not depend on any axioms" in result
                and "'projected' depends on axioms: [propext, Classical.choice, Quot.sound]" in result,
                "missing projected path proof: " + result)
        # Force one target back into its own predecessor rank.
        src, use, _ = sorted(edges)[-1]
        source.write_text(lean_text({(src, use, src)}), encoding="utf8", newline="\n")
        try:
            traces.lean(folder, str(source))
        except ValueError as error:
            require("decide" in str(error) and "false" in str(error), "unexpected negative control error")
        else:
            raise ValueError("Lean accepted a positive-cost loop")


def check(data, refs):
    require(data["schema"] == "ssrtos-prefix-v1" and data["inputs"] == fingerprints(SOURCES)
            and data["objects"] == identity(refs) and data["revision"] == refs["revision"]
            and data["runs"].keys() == refs["runs"].keys() and len(data["runs"]) == 45,
            "different input identities")
    graphs = data["graphs"]
    edges, used = set(), set()
    for name, blocks in graphs.items():
        require(name == identity(blocks), "graph digest changed")
        _, es = rank(blocks)
        edges.update(es)
    calls = {"compare": 7, "switch": 7, "tick": 7, "fault": 8, "reject": 8, "svc": 6}
    for key, cases in data["runs"].items():
        require(cases.keys() == ENTRIES.keys(), "incomplete set " + key)
        require(len({row["stop"] for row in cases.values()}) == 1, "inconsistent load PC")
        ref = refs["runs"][key]
        for role, row in cases.items():
            blocks = graphs[row["graph"]]
            used.add(row["graph"])
            upper, _ = rank(blocks)
            require(row["upper"] == list(upper) and sum(b[0] for b in blocks) == row["nodes"]
                    and row["entry"] == ref["sites"]["mask"][ENTRIES[role][0]]
                    and len(row["calls"]) == calls[role] and all(
                        type(a) is int and a % 2 == 0 and 0x8000000 <= a < 0x8020000
                        for a in [row["stop"], *row["calls"]]), "invalid prefix " + key + " " + role)
            require(row["cuts"].keys() <= {"panic", "fatal", "no_account", "other_frame", "startup"}
                    and all(type(n) is int and n > 0 for n in row["cuts"].values())
                    and row["cuts"].get("startup", 0) == int(role == "svc")
                    and row["cuts"].get("no_account", 0) == int(role == "compare")
                    and row["cuts"].get("other_frame", 0) == int(role in ("switch", "reject")),
                    "unexpected exit class " + key)
    require(used == graphs.keys() and sha(lean_text(edges).encode()) == data["lean_instance"],
            "unreferenced graph or changed witness")
    require(data["controls"] == {k: 9 for k in refs["runs"] if k.endswith(("-quota", "-records"))},
            "missing negative controls")
    return edges


def reject(call):
    try:
        call()
    except (ValueError, CycleError):
        return
    raise ValueError("invalid graph accepted")


def controls(functions, ref, cases):
    """Construct in-memory counterexamples, without changing the files or a device."""
    table = lookup(functions)
    stop = cases["compare"]["stop"]
    now = table[cases["compare"]["calls"][-3]][1]
    load = table[stop][1]
    irq = ENTRIES["compare"][0]
    tests = [
        (irq, 0, "nop"),
        (irq, 1, "blx r0"),
        (irq, 1, "push {r7, pc}"),
        (irq, 1, "mov sp, r0"),
        (irq, 1, "b.n %x" % functions[irq][0][0]),
        (now, 2, "movw r1, #0"),
        (now, 3, "movt r1, #0"),
        (load, 11, "ldr r0, [sp, #4]"),
        (load, 12, "ldrb r0, [r0, #0]"),
    ]
    for name, index, replacement in tests:
        patches = {name: list(functions[name])}
        address, old = patches[name][index]
        require(old != replacement, "test did not change the input")
        patches[name][index] = (address, replacement)
        reject(lambda: analyze(functions | patches, ref, {}))
    return len(tests)


def extract(folder, refs):
    version = run("arm-none-eabi-objdump", "--version").splitlines()[0]
    require(version == refs["disassembler"], "different disassembler")
    graphs, runs, tested = {}, {}, {}
    for key, ref in sorted(refs["runs"].items()):
        build = folder / key / ".ss/build"
        path = build / "firmware.elf"
        firmware = obj.binary.elf_data(path, ref["elf"])
        board, case = key.split("-", 1)
        digest = obj.check_vectors(board, firmware, (build / "firmware.bin").read_bytes())
        require(digest == ref["vectors"], "different vector table " + key)
        functions = obj.binary.disassembly(path)
        require(obj.authority(functions, ref["threads"]) == ref["sites"], "different PRIMASK sites " + key)
        obj.assembly(firmware, functions, ref["trace"])
        runs[key] = analyze(functions, ref, graphs)
        if case in ("quota", "records"):
            tested[key] = controls(functions, ref, runs[key])
    edges = set().union(*(rank(b)[1] for b in graphs.values()))
    return dict(schema="ssrtos-prefix-v1", revision=refs["revision"], inputs=fingerprints(SOURCES),
                objects=identity(refs), runs=runs, controls=tested, graphs=graphs,
                lean_instance=sha(lean_text(edges).encode()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="offline metadata and block rank checks")
    group.add_argument("--elf-root", type=Path, help="folder with board-case/.ss/build/firmware.elf and .bin")
    parser.add_argument("--prove", action="store_true", help="check the projected graph with Lean")
    parser.add_argument("--save", type=Path, help="create a new record after a full inspection and proof")
    args = parser.parse_args()
    if not __debug__ or (args.save and (args.check or not args.prove or args.save.exists())):
        parser.error("enable assertions and use --elf-root and --prove with a fresh output path")
    refs = replay.read(obj.SAVED)
    data = replay.read(obj.baseline.DEFAULT)
    obj.check(data, refs, obj.baseline.check(data, obj.baseline.reference()))
    record = replay.read(SAVED) if args.check else extract(args.elf_root, refs)
    edges = check(record, refs)
    if args.prove:
        prove(edges)
    if args.save:
        with args.save.open("x", encoding="utf8", newline="\n") as f:
            # Compact rows avoid saving disassembly or machine-local file names.
            body = json.dumps(record, sort_keys=True, separators=(",", ":"))
            f.write(body.replace('},"', '},\n"').replace(']],"', ']],\n"') + "\n")
    elif not args.check:
        require(identity(record) == identity(replay.read(SAVED)), "different binary analysis")
    print("PASS", "offline record" if args.check else "ELF disassembly", len(record["runs"]), "images,",
          len(ENTRIES) * len(record["runs"]), "entry/endpoint pairs,", len(record["graphs"]), "distinct graphs,",
          len(edges), "rank edges,", "Lean replayed" if args.prove else "no proof rerun",
          "no probe, no physical time bound")


if __name__ == "__main__":
    main()
