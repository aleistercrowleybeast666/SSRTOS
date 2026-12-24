"""Exercise SSRTOS/IOC backend checks without importing or compiling vendor sources."""
from pathlib import Path
from tempfile import TemporaryDirectory

from arm_fixture import ROOT, command, need

SERIAL = """Mcu.CPN=STM32F407VET6
Mcu.IP0=USART2
Mcu.IP1=I2C1
PA2.Signal=USART2_TX
PA3.Signal=USART2_RX
PB6.Signal=I2C1_SCL
PB7.Signal=I2C1_SDA
USART2.BaudRate=115200
"""
CONTROL = ("--enable", "USART2,I2C1", "--endpoints", "I2C1=0x3C")


def aliases(ioc):
    cases = [
        ("H743ZIT6", ["USB2_OTG_FS", "IWDG1", "WWDG1"], ["USB", "IWDG", "WWDG"]),
        ("F407VET6", ["USB_OTG_FS"], ["USB"]),
        ("F103C8T6", ["CAN"], ["CAN1"]),
        ("C071RBT6", ["USB_DRD_FS", "CORTEX_M0+"], ["USB"]),
        ("G474RET6", ["USB_DRD_FS"], []),
    ]
    for part, names, expected in cases:
        raw = [f"Mcu.CPN=STM32{part}", "Mcu.IPNb=8", "Board.Custom=UART"]
        raw += [f"Mcu.IP{i}={name}" for i, name in enumerate([*names, "NEW_IP", "NEW_IP"])]
        ioc.write_text("\ufeff" + "\n".join(raw), "utf8")
        data = command("assess", ioc)
        missing = ["NEW_IP"] if expected else ["NEW_IP", "USB_DRD_FS"]
        need(data["unmapped"] == missing, (part, data["unmapped"]))
        need(sorted(d["name"] for d in data["devices"]) == sorted(expected), (part, data["devices"]))
        need(data["annotations"] >= 3, "unknown declarations and properties must survive")
        need(data["artifact"]["status"] == data["protected_evidence"]["status"] == "UNKNOWN",
             "IOC is not a verified image")
    print("PASS five IOC profiles, seven aliases/system entries, unknown declarations retained")


def only_native(result):
    owners = result["owners"]
    paths = [api for checks in owners.values() for device in checks.values() for api in device.values()]
    need(paths and all(a["status"] == "BLOCKED" and "Standard" in a["reason"] for a in paths),
         "unexpected Protected path")


def trial(temp, ioc):
    ioc.write_text(SERIAL + "Mcu.IP2=FATFS\nMcu.IP3=FREERTOS\nMcu.IP4=MEMORYMAP\nMcu.IP5=NEW_IP\n", "utf8")
    labels = command("assess", ioc)
    need(labels["manual_import"] == ["FATFS", "FREERTOS", "MEMORYMAP"] and
         labels["unresolved_ip"] == ["NEW_IP"] and
         labels["unmapped"] == labels["manual_import"] + labels["unresolved_ip"], "IP classification")
    ioc.write_text(SERIAL + "Mcu.IP2=TIM5\n", "utf8")
    data = command("assess", ioc, *CONTROL)
    need("TIM5" in str(data["protected"]["reasons"]) and
         data["protected"]["starter"]["status"] == "FAIL", "budget conflict")
    act = data["activation"]
    need(act["mapped_together"]["protected"]["status"] == "FAIL" and
         "TIM5" in act["mapped_together"]["protected"]["reason"], "activation budget block")
    need(all(row["protected"]["status"] == "FAIL" and "TIM5" in row["protected"]["reason"]
             for row in act["devices"].values()), "per-device protected budget block")
    ioc.write_text(SERIAL, "utf8")
    inactive = command("assess", ioc)["activation"]
    need(inactive["mapped"] == 2 and inactive["selected"] == [] and
         not inactive["automatic_activation"] and
         inactive["implementation_equivalence"] == "UNKNOWN", "inactive activation metadata")
    need(inactive["mapped_together"]["standard"]["status"] == "UNKNOWN" and
         inactive["devices"]["I2C1"]["standard"]["status"] == "UNKNOWN" and
         inactive["devices"]["USART2"]["standard"]["status"] == "PASS" and
         inactive["devices"]["USART2"]["protected"]["status"] == "PASS", "missing endpoint stays UNKNOWN")
    data = command("assess", ioc, *CONTROL)
    active = data["activation"]
    need(active["mapped"] == 2 and sorted(active["selected"]) == ["I2C1", "USART2"] and
         active["mapped_together"]["standard"]["status"] == "PASS" and
         active["mapped_together"]["protected"]["status"] == "PASS" and
         active["individually_configurable"] == {"standard": 2, "protected": 2} and
         active["devices"]["I2C1"]["standard"]["HAL"]["status"] == "CANDIDATE" and
         "v2" in active["devices"]["I2C1"]["standard"]["LL"]["reason"] and
         active["devices"]["USART2"]["standard"]["HAL"]["status"] == "CANDIDATE" and
         active["devices"]["USART2"]["standard"]["LL"]["status"] == "CANDIDATE", "active activation probe")
    only_native(data["protected"]["starter"]["backend_review"])
    review = data["standard"]["starter"]["backend_review"]
    owner = review["owners"]["blink"]
    need(owner["I2C1"]["HAL"]["status"] == "CANDIDATE" and
         "v2" in owner["I2C1"]["LL"]["reason"], "I2C v1")
    need(all(a == {"path": "standard_polling", "status": "CANDIDATE", "transfer_grants": 1}
             for a in owner["USART2"].values()), "serial grant transfer")
    need(review["physical"] == review["local_pack"] == "UNKNOWN", "vendor sources not inspected")
    project = temp / "工程 A"
    command("new", project, "minimal", "--ioc", ioc, *CONTROL)
    files = [project / (k + ".toml") for k in ["hardware", "system"]]
    initial = [f.read_bytes() for f in files]
    result = command("assess", project)
    need(result["backends"]["review"] == review == command("vendor", project)["review"], "IOC/project drift")
    need(result["standard"]["configuration"] == "PASS" and not result["automatic_fallback"], "static scope")
    for select, transfer in [("I2C1=LL", ["--transfer"]), ("USART2=HAL", [])]:
        command("vendor", project, "--owner", "blink", "--select", select, *transfer, reject="SS223")
    need([f.read_bytes() for f in files] == initial, "assessment changed project")
    # A different owner must not inherit a grant. A valid 128 Hz tick is not a HAL timebase.
    system = files[-1]
    system.write_text(system.read_text("utf8").replace("tick_hz = 1000", "tick_hz = 128") + """
[[apps]]
name = "reader"
sources = ["reader.c"]
threads = [{entry = "Reader_Run", priority = 10, stack_bytes = 1024}]
""", "utf8")
    checks = command("assess", project)["backends"]["review"]["owners"]
    need("timebase" in checks["blink"]["USART2"]["HAL"]["reason"], "incompatible HAL tick")
    need(checks["blink"]["USART2"]["LL"]["status"] == "CANDIDATE", "LL has no HAL tick dependency")
    need("native grants" in checks["reader"]["USART2"]["LL"]["reason"], "cross-owner transfer")
    data = command("assess", ROOT / "tests/host/fixtures/reference.ioc", "--enable", "USART2")
    blocked = data["standard"]["starter"]["backend_review"]["owners"]["blink"]["USART2"]
    need(all(a["status"] == "BLOCKED" and "ISR or DMA" in a["reason"] for a in blocked.values()),
         "IRQ/DMA polling mismatch")
    ref_act = data["activation"]
    need(ref_act["devices"]["GPIOD"]["standard"]["HAL"]["status"] == "CANDIDATE" and
         ref_act["devices"]["GPIOD"]["standard"]["LL"]["status"] == "CANDIDATE" and
         all(ref_act["devices"]["USART2"]["standard"][api]["status"] == "BLOCKED" for api in ("HAL", "LL")),
         "reference activation backend candidates")
    mixed = command("assess", ROOT / "tests/host/fixtures/timer-mixed.ioc")["activation"]
    need(mixed["devices"]["TIM3"]["annotations"] == 0 and
         mixed["devices"]["TIM3"]["standard"]["status"] == "PASS" and
         mixed["devices"]["TIM3"]["protected"]["status"] == "PASS",
         "mapped timer IOC keys should not show as unreviewed")
    only_native(command("assess", ROOT / "examples/protected_device")["backends"]["review"])
    print("PASS IOC/project/vendor parity, budget IRQ, exclusive transfer, tick, DMA, two owners, Protected")


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        root = Path(folder)
        source = root / "控制器 A.ioc"
        aliases(source)
        trial(root, source)
