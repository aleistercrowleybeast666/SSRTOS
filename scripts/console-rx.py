"""Create an IRQ RX copy of an SSRTOS console template. Never flashes a board."""
import argparse
import json
import os
from pathlib import Path
import subprocess


def request(action, project, *args, payload=None):
    cli = os.environ.get("SSRTOS_CLI", "ss")
    data = json.dumps(payload).encode() if payload is not None else None
    try:
        proc = subprocess.run([cli, action, project, *args, "--json"], input=data,
                              capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(f"Cannot run {cli} {action}. Check PATH and SSRTOS_CLI. {exc}") from exc
    if proc.returncode:
        raise SystemExit((proc.stdout or proc.stderr).decode("utf-8", "replace"))
    return json.loads(proc.stdout)["data"]


def create(project, template):
    if project.exists() or project.is_symlink():
        raise SystemExit(f"Choose a new directory, already exists: {project}")
    request("new", project, template)
    state = request("editor", project)
    model = state["model"]
    board = model["hardware"]
    devices = board["devices"]
    if (board["mcu"] != "STM32F407VGT6" or board["board"] != "Reference-UART2-HSI"
            or board["cpu_hz"] != 16000000 or board["flash_bytes"] != 1048576
            or board["pins"] != {"PA2": "USART2_TX", "PA3": "USART2_RX"}
            or len(devices) != 1 or devices[0]["name"] != "USART2"
            or devices[0]["irq"] != 38 or devices[0]["settings"] != {"init": 1, "baud": 115200}):
        raise SystemExit("Unexpected console template. Review hardware.toml before changing RX.")
    devices[0]["settings"]["rx_irq"] = 1
    update = dict(model=model, revision=state["revision"])
    if request("draft", project, payload=update)["model"] != model:
        raise SystemExit("Unexpected draft. No changes saved.")
    saved = request("save", project, payload=update)
    if saved["saved"] != ["hardware.toml"] or request("validate", project) != model:
        raise SystemExit("Unexpected changes. Check the project before use.")
    print(f"Created {project} ({template}, F407VG USART2 RX IRQ 38, 115200 8N1).")
    print("Board configuration only. No firmware built or flashed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="new project directory")
    parser.add_argument("--rust", action="store_true", help="use the Rust console and C sensor")
    args = parser.parse_args()
    create(args.project, "rust_console" if args.rust else "shell")
