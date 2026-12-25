"""Isolated F407 pairs. No other probe, UART, SPI or external media are touched."""
import argparse
from pathlib import Path
import time
import alpha_support as c
import bench_sites as sites
from alpha_support import require
import link_check
import links

PAIRS = {"can": {"can_reply": "F4-B", "can_request": "F4-A"},
         "uart": {"uart_send": "F4-C", "uart_receive": "F4-B"},
         "back": {"back_receive": "F4-C", "back_send": "F4-B"}}


def uart(dest, role):
    links.make(dest, "uart_receive")
    if role == "uart_receive":
        path = dest / "endpoint.c"
        text = path.read_text("ascii").replace("    SsTick active = begin;",
            "    Serial_Send(0xa5u);\n    Serial_Send(0x5au);\n    SsTick active = begin;")
        links.write(path, text)
        return
    hw, sys = dest / "hardware.toml", dest / "system.toml"
    links.write(hw, hw.read_text("ascii").split("[pins]")[0].replace("Link-uart-receive", "Peer-usart3"))
    txt = sys.read_text("ascii").split("\npermissions =")[0].replace("uart_receive", "uart_peer")
    links.write(sys, txt.replace("= true", "= false") + "\n")
    header = dest / "link_role.h"
    links.write(header, header.read_text("ascii").replace("ALPHA_ROLE 3", "ALPHA_ROLE 4")
                .replace("#define LINK_DEVICE SS_DEVICE_USART2\n", ""))
    path = dest / "endpoint.c"
    source = path.read_text("ascii").replace("static void Serial_Send", (c.HERE / "links/usart3.inc")
                                             .read_text("ascii") + "\nstatic void Serial_Send")
    source = source.replace("ss_driver_uart_send_try(LINK_DEVICE, value)", "Peer_Send(value)")
    source = source.replace("ss_driver_uart_receive_try(LINK_DEVICE, &ack)", "Peer_Receive(&ack)")
    source = source.replace("    for (;;) { (void)ss_kernel_time_sleep(500u); }",
                            '    for (;;) { __asm__ volatile("nop"); }')
    links.write(path, source.replace("    Link_Exercise();", """    Peer_Init();
    const SsTick waiting = ss_kernel_time_now();
    uint32_t previous = 0u;
    for (;;)
    {
        uint32_t byte;
        const SsResult status = Peer_Receive(&byte);
        if (status == SS_OK)
        {
            if (previous == 0xa5u && byte == 0x5au) { break; }
            previous = byte;
        }
        else if (status != SS_WOULD_BLOCK) { previous = 0u; }
        if (ss_kernel_time_now() - waiting > 120000u) { Link_Finish(30u); }
    }
    s_link_report.started = ss_kernel_time_now();
    Link_Exercise();"""))


def reverse(dest, role):
    if role == "back_receive":
        uart(dest, "uart_send")
        header = dest / "link_role.h"
        links.write(header, header.read_text("ascii").replace("ALPHA_ROLE 4", "ALPHA_ROLE 3"))
        path = dest / "endpoint.c"
        source = path.read_text("ascii")
        start = source.index("    SsTick active = begin;")
        end = source.index("    Serial_Send(0x06u);", start)
        source = source[:start] + """    uint32_t idle = 0u;
    while (s_link_report.rounds < 8192u)
    {
        uint32_t byte;
        const SsResult r = Peer_Receive(&byte);
        if (r == SS_OK)
        {
            if (byte != Serial_Byte(s_link_report.rounds)) { Link_Finish(24u); }
            Link_Accept(byte, 1u);
        }
        else if (r != SS_WOULD_BLOCK) { Link_Finish(25u); }
        else if (++idle % 64u == 0u && ss_kernel_time_now()-begin >= 5000u) { Link_Finish(26u); }
    }
""" + source[end:]
        links.write(path, source)
    else:
        require(role == "back_send", "unknown responder")
        links.make(dest, "uart_receive")
        header = dest / "link_role.h"
        links.write(header, header.read_text("ascii").replace("ALPHA_ROLE 3", "ALPHA_ROLE 4"))
        hw = dest / "hardware.toml"
        links.write(hw, hw.read_text("ascii").replace("Link-uart-receive", "Link-uart-back")
                    .replace("irq = 38\n", "").replace(", rx_irq = 1", ""))
        path = dest / "endpoint.c"
        source = path.read_text("ascii").replace("    Link_Exercise();", """    (void)ss_kernel_time_sleep(20u);
    uint32_t ignored;
    (void)ss_driver_uart_receive_try(LINK_DEVICE, &ignored);
    Serial_Send(0xa5u);
    Serial_Send(0x5au);
    (void)ss_kernel_time_sleep(5u);
    s_link_report.started = ss_kernel_time_now();
    Link_Exercise();""")
        links.write(path, source)


def make(dest, role):
    if role in PAIRS['back']:
        return reverse(dest, role)
    if role in PAIRS["uart"]:
        return uart(dest, role)
    require(role in ("can_reply", "can_request"), "unknown receiver")
    links.make(dest, "can_request")
    if role == "can_reply":
        for name in ("hardware.toml", "system.toml", "link_role.h"):
            file = dest / name
            source = file.read_text("ascii").replace("can_request", role).replace("can-request", "can-reply")
            source = source.replace("ALPHA_ROLE 1", "ALPHA_ROLE 2")
            if name == "system.toml":
                source = source.replace("291", "@ID@").replace("292", "291").replace("@ID@", "292")
            links.write(file, source)
    hw, cfg = c.config(dest)
    grants = cfg["apps"][0]["permissions"]
    tx = 291 if role == "can_request" else 292
    require(hw["mcu"] == "STM32F407VET6" and hw["flash_bytes"] == 131072 and
            hw["devices"] == [dict(name="CAN1", pins=["PB8", "PB9"], settings=dict(init=1, external=1))]
            and grants == [dict(device="CAN1", rights=[right], first=i, last=i, exclusive=True)
                           for right, i in (("write", tx), ("read", 583-tx))], "unexpected CAN configuration")


def context(folder, role):
    return sites.context(folder, c.describe(make, role), "f407ve", "s_link_report", 11, "link")


def execute(group, folder, mapping, out):
    active = {k: sites.bind(context(folder/k, k), label, mapping[label]) for k, label in PAIRS[group].items()}
    for ctx in active.values():
        sites.check_live(ctx)
    out.mkdir(parents=True, exist_ok=False)
    programs, results = {}, {}
    for role, ctx in active.items():
        programs[role] = sites.program(ctx)
        c.write_new(out / f"{role}-program.json", programs[role])
        print(ctx["instance"], role, "program verified", flush=True)
    time.sleep(4)
    for role, ctx in active.items():
        data = sites.collect(ctx, programs[role])
        c.write_new(out / f"{role}.json", data)
        w = data["words"]
        print(role, "code, rounds, bytes", w[2:5], "ticks", (w[9]-w[8]) & 0xffffffff, flush=True)
        require(data["cfsr"] == data["hfsr"] == "00000000" and data["vtor"] == "08000000", "fault")
        results[role] = w
    if group == "back":
        link_check.pair("uart", {key.replace("back_", "uart_"): w for key, w in results.items()})
    else:
        link_check.pair(group, results)
    print("verified both endpoints", group, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("group", choices=PAIRS)
    p.add_argument("folder", type=Path)
    p.add_argument("--build", action="store_true")
    p.add_argument("--targets", type=Path)
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    base = args.folder.resolve()
    if args.build:
        for key in PAIRS[args.group]:
            make(base/key, key)
            links.ss("build", base/key)
            print("built", key, flush=True)
    if args.output:
        require(args.targets, "private bindings required")
        execute(args.group, base, sites.validate(c.read(args.targets)), args.output)
    else:
        for key in PAIRS[args.group]:
            print("preflight", key, context(base/key, key)["code"][:12], flush=True)
