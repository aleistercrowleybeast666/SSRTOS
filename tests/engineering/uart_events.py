"""Native interrupt UART, shared request ABI with separate selected SVC. Offline."""
import argparse
from pathlib import Path

from arm_fixture import build, command, suite
from uart_build import GROUPS, fixture

SOURCE = """#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

void Client_Run(void)
{
    const SsId ports[] = { INPUTS };
    for (uint32_t i = 0; i < sizeof(ports) / sizeof(ports[0]); ++i)
    {
        SsBusRequest msg = { .tx_length = 2, .rx_length = 2, .data = { 7, 1 } };
        SsDriverPacket packet;
        if (ss_driver_uart_irq_start(ports[i], 0, &msg, 8) == SS_OK &&
            ss_driver_bus_poll_try(ports[i], msg.generation, &packet) == SS_WOULD_BLOCK)
        {
            (void)ss_driver_bus_cancel(ports[i], msg.generation);
        }
    }
}
"""


def one(path, key):
    board, mode = key.split("_")
    files = fixture(board, mode == "protected")
    files["reader.c"] = SOURCE.replace("INPUTS", ", ".join("SS_DEVICE_" + k for k in GROUPS[board]))
    hw = files["hardware.toml"].replace("rx_irq=1", "event_irq=1").replace(", idle=1", "")
    files["hardware.toml"] = hw.replace("data_bits=8, parity=1", "data_bits=9, parity=0", 1)
    test = key == "f407_protected"
    if test:
        path.mkdir()
        for name, data in files.items():
            (path / name).write_text(data, "utf8")
        for alt, reason in [("event_irq=2", "event_irq"), ("event_irq=1,rx_irq=1", "event_irq"),
                            ("event_irq=1,lin=10", "event_irq"), ("event_irq=1,dma_tx=1", "event_irq")]:
            (path / "hardware.toml").write_text(hw.replace("event_irq=1", alt, 1), "utf8")
            command("validate", path, reject=reason)
        (path / "hardware.toml").write_text(hw, "utf8")
        (path / "system.toml").write_text(files["system.toml"].replace("exclusive=true", "exclusive=false", 1), "utf8")
        command("validate", path, reject="exclusive")
    mutation = ("BUS_VECTORS", range(4), "SPI/I2C event vector mismatch")
    result = build(path, files, mutation if test else None, record=test)
    result["uart_irq"] = GROUPS[board]
    if test:
        result["negative_configs"] = 5
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    suite(["f407_protected", "g474_protected", "h743_protected", "f103_standard",
           "f407_standard", "g474_standard", "h743_standard"], one, args.out, 3)
