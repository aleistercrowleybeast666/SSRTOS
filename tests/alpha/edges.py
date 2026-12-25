"""Measure the mixed fixture in a separate diagnostic SDK. Build only, unless explicitly armed for the internal Flash test."""
from hashlib import sha256
from pathlib import Path
import argparse
import alpha_support as c
from alpha_support import require
import diagnostic as diag
import mix

QUOTA = "arch/arm/quota.rs"
SIZE = 1152 + 28 * 512


def address(board):
    result = diag.plan(board)["address"] + 512 - 16384
    require(result + SIZE <= diag.plan(board)["address"], "ledger overlap")
    return result


def replace(text, original, update, count=1):
    require(text.count(original) == count, "invalid hook " + original)
    return text.replace(original, update)


def patches(board):
    base = hex(address(board))
    macro, span = [(c.HERE / name).read_text("ascii").replace("@BASE@", base)
                   for name in ("edge.S.in", "edge.rs.in")]
    entry = diag.entry(board).decode("ascii")
    init = f"""    ldr r0, ={base}
    movs r1, #0
    movs r2, #32
.Lzero_edges:
    str r1, [r0], #4
    subs r2, #1
    bne .Lzero_edges
    ldr r0, ={base}
    ldr r1, =0x53534531
    str r1, [r0]
"""
    entry = replace(entry, "    bl ss_arch_init", init + "    bl ss_arch_init")
    entry = replace(entry, ".macro measure_entry", macro + "\n.macro measure_entry")
    for i, label in enumerate(("SVC_Handler", "SysTick_Handler", "PendSV_Handler", "ss_budget_irq",
                               "#endif\n", "ss_arch_irq")):
        field = (label + ":\n" if i != 4 else label) + "    cpsid i\n"
        if i == 4:
            field += "    measure_entry 4"
            entry = replace(entry, field, field.replace("    measure_entry", "    edge_begin 4\n    measure_entry"))
        else:
            entry = replace(entry, field, field + f"    edge_begin {i}\n")
    entry = replace(entry, "    measure_exit\n    cpsie i", "    measure_exit\n    edge_end\n    cpsie i", 5)
    src = (c.ROOT / QUOTA).read_text("ascii")
    src = replace(src, "self.wall = Wall::new(stamp());",
                  f"let origin = stamp();\n        self.wall = Wall::new(origin);\n        write({base}usize + 4, origin);")
    src = replace(src, "    #[cfg(ss_budget_trace)]\n    grant: u32,", "    grant: u32,")
    src = replace(src, "                #[cfg(ss_budget_trace)]\n                grant,", "                grant,")
    hook = "        #[cfg(ss_budget_trace)]\n        self.record_interval"
    src = replace(src, hook, span + hook)
    return {diag.ENTRY: entry.encode("ascii"), QUOTA: src.encode("ascii")}


def inputs(board, *, archived=False):
    sdk = c.lineage.campaign() if archived else c.lineage.current()
    return {**sdk, **{path: sha256(blob).hexdigest() for path, blob in patches(board).items()}}


def stage(path, board):
    changes = patches(board)
    diag.stage(path, board)
    for name, body in changes.items():
        (path / "sdk" / name).write_bytes(body)
    diag.command(path, "build")
    _, image, _ = diag.checked(path, board, edges=True)
    print("PASS isolated edges", board, image["elf_sha256"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", choices=c.BOARDS)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", action="store_true", help="read a matching, already programmed image")
    parser.add_argument("--probe", help="explicit private probe serial")
    parser.add_argument("--program-and-run", action="store_true", help="explicit internal Flash test")
    args = parser.parse_args()
    path, board = args.path.resolve(), args.board
    if args.capture or args.program_and_run:
        import night
        import time
        require(not (args.capture and args.program_and_run) and args.probe
                and path.name == "diag_" + board and not (path / "checked.json").exists(),
                "explicit probe and new results required")
        ctx = night.preflight(board, path.parent, args.probe, edges=True)
        receipt = path / "program.json"
        if args.program_and_run:
            require(not receipt.exists(), "already programmed")
            p = night.program(ctx)
            c.write_new(receipt, p)
            time.sleep(7.1)
        else:
            p = c.read(receipt)
        diag.check_binding(board, ctx["binding"], p, edges=True)
        state = night.take_checkpoint(ctx, p, path / "attempts.jsonl")
        c.write_new(path / "checked.json", dict(binding=ctx["binding"], program=p, state=state))
    else:
        require(not args.probe, "build is offline")
        stage(path, board)
