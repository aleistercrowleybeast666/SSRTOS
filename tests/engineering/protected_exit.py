"""Run an unprivileged thread to its implicit return on both SVC ABIs."""
import argparse
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from tier_b_lab import ROOT, run_ss, save, sha


def check(root, mcu):
    p = root / mcu
    run_ss(["new", p, "protected_small", "--mcu", mcu, "--shared-sdk"])
    cfg = p/"system.toml"
    src = cfg.read_text("utf8")
    assert src.count("[[apps]]")==1
    src = src.replace("[[apps]]","[self_test]\nexpected_faults = 0\n\n[[apps]]")
    thread = next(l for l in src.splitlines() if 'entry = "Client_Run"' in l)
    watch = thread.replace("2048","1536").replace("budget_ticks = 20","budget_ticks = 10")
    once = watch.replace("Client_Run","Once_Run").replace("priority = 2","priority = 1")
    src = src.replace(thread, once+",\n"+watch)
    (p/"client.c").write_text("""#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_test.h"

static volatile uint32_t s_completed;

void Once_Run(void)
{
    /* Deliberate C return through the application-local exit veneer. */
    ++s_completed;
}

void Client_Run(void)
{
    if (ss_kernel_time_sleep(2u) != SS_OK)
    {
        ss_arch_simulation_end(1u);
    }
    ss_arch_simulation_end(s_completed == 1u ? 0u : 2u);
}
""","utf8",newline="\n")
    v6 = mcu.startswith("STM32G0")
    if v6:
        cfg.write_text(src.replace("stack_bytes = 1536","stack_bytes = 1568",1),"utf8",newline="\n")
        reason = run_ss(["validate",p],expect_ok=False)
        assert reason["code"]=="SS405" and "256" in str(reason), reason
    cfg.write_text(src,"utf8",newline="\n")
    result = run_ss(["test",p])
    log=result["simulation"]
    assert result["mode"]=="Protected" and result["verification"]["status"]=="PASS"
    assert "RESULT 0 FAULTS 0" in log and len(re.findall(r"(?m)^THREAD ",log))==2,log
    out=p/".ss/simulation"
    print("PASS",mcu,"two entries, clean thread return, continued tick service",flush=True)
    return dict(mcu=mcu,elf=sha(out/"firmware.elf"),log=sha(out/"simulation.log"),
                system=sha(cfg),hardware=sha(p/"hardware.toml"),source=sha(p/"client.c"),
                status="PASS",guard_alignment_rejected=True if v6 else None,
                exit_offset=72 if v6 else 48,model_checks=result["lean_theorems"])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--part",action="append")
    args=parser.parse_args()
    assert not args.out or not args.out.exists()
    with TemporaryDirectory(prefix="exit-test-",dir=ROOT/"target") as d:
        results=[check(Path(d),part) for part in (args.part or ["STM32G071C8T6","STM32H563ZIT6"])]
    save(args.out,__file__,dict(results=results,boundary="QEMU software time only. M0+ uses the Cortex-M3 ISA proxy."))


if __name__=="__main__":
    main()
