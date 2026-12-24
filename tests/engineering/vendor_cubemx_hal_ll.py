"""End-to-end verification of SSRTOS Native vs STM32Cube HAL/LL driver boundary
across Tier B CubeMX Cortex-M STM32 MCUs using local STM32Cube firmware packs.

Tests:
1. STM32F446RET6 (M4F, C app): HAL GPIO + HAL UART (via SSRTOS read-only HAL_RCC_GetPCLK1Freq) + LL TIM2 + LL bus gate.
2. STM32F429ZIT6 (M4F, Mixed Rust + C app): Rust logic calling C HAL GPIO + LL CRC shim.
3. STM32F103ZET6 (M3, High-Density STM32F103xE): HAL GPIO + HAL USART1 (via HAL_RCC_GetPCLK2Freq).
4. STM32H723ZGT6 (M7, AXI RAM 0x24000000): HAL GPIO + LL TIM6.
5. STM32C091RCT6 (M0+): HAL GPIO + LL TIM3.
6. STM32G0B1RET6 (M0+, split --hal/--header/--core): HAL GPIO + LL TIM2.
7. Negative guards: forbidden system IPs (RCC/DMA1/FLASH/NVIC), forbidden system symbols (HAL_Init/SystemClock_Config), Protected mode rejection.

Offline build and independent ELF verification only; physical behavior remains UNKNOWN.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
CLI = Path(os.environ.get("SSRTOS_CLI", ROOT / "target/debug/ss.exe"))
DB = Path(os.environ.get("STM32CUBEMX_DB", r"D:\DevTools-System\STM32CubeMX\db\mcu"))


def _find_pack(env_name, prefix):
    explicit = os.environ.get(env_name)
    if explicit:
        return Path(explicit)
    roots = []
    if os.environ.get("STM32CUBE_REPO"):
        roots.append(Path(os.environ["STM32CUBE_REPO"]))
    roots.append(Path.home() / "STM32Cube/Repository")
    roots.append(Path(r"D:\Tools\Embedded\STM32\Repository"))
    for repo in roots:
        if repo.is_dir():
            matches = sorted((m for m in repo.glob(f"{prefix}*") if m.is_dir()), reverse=True)
            if matches:
                return matches[0]
    return Path.home() / "STM32Cube/Repository" / prefix


_REF_DIR = Path(
    os.environ.get(
        "STM32_REF_DIR",
        Path(os.environ.get("SS_TOOLS", r"D:\Tools\Environment")) / "STM32-Reference",
    )
)
PACK_F4 = _find_pack("STM32CUBE_F4", "STM32Cube_FW_F4_")
PACK_F1 = _find_pack("STM32CUBE_F1", "STM32Cube_FW_F1_")
PACK_H7 = _find_pack("STM32CUBE_H7", "STM32Cube_FW_H7_")
PACK_C0 = _find_pack("STM32CUBE_C0", "STM32Cube_FW_C0_")
G0_HAL = _REF_DIR / "stm32g0xx-hal-driver/Inc"
G0_DEV = _REF_DIR / "cmsis-device-g0/Include"
G0_CORE = PACK_C0 / "Drivers/CMSIS/Core/Include"


def run_ss(args, expect_ok=True):
    env = dict(os.environ, SSRTOS_SDK=str(ROOT), STM32CUBEMX_DB=str(DB))
    proc = subprocess.run(
        [str(CLI), *args, "--json"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    try:
        data = json.loads(proc.stdout)
    except Exception as exc:
        raise AssertionError(f"Non-JSON for {args}: rc={proc.returncode} out={proc.stdout!r} err={proc.stderr!r}") from exc
    if expect_ok:
        assert proc.returncode == 0 and data.get("ok") is True, f"Expected OK for {args}, got {data}"
        return data["data"]
    assert proc.returncode != 0 or data.get("ok") is False, f"Expected FAIL for {args}, got {data}"
    return data


def bump_stack(proj, bytes_needed=2048):
    sys_toml = proj / "system.toml"
    txt = sys_toml.read_text(encoding="utf-8")
    sys_toml.write_text(txt.replace("stack_bytes = 768", f"stack_bytes = {bytes_needed}"), encoding="utf-8")


def attach_vendor(proj, owner, select, pack=None, split=None):
    base = ["vendor", str(proj), "--owner", owner, "--select", select]
    if pack is not None:
        base.extend(["--pack", str(pack)])
    else:
        hal, header, core = split
        base.extend(["--hal", str(hal), "--header", str(header), "--core", str(core)])
    plan = run_ss(base)
    applied = run_ss([*base, "--apply", "--review", plan["review"]])
    assert applied["applied"] is True
    return applied


def test_f446_hal_uart_and_ll_tim(tmp):
    proj = tmp / "f446_hal_ll"
    run_ss(["new", str(proj), "minimal", "--mcu", "STM32F446RET6", "--db", str(DB), "--pack", str(PACK_F4), "--shared-sdk"])
    attach_vendor(proj, "blink", "GPIOA=HAL,USART2=HAL,TIM2=LL", pack=PACK_F4)
    bump_stack(proj, 2048)
    (proj / "blink.c").write_text(
        """#include "ss_kernel.h"
#include "stm32f4xx_hal.h"
#include "stm32f4xx_ll_bus.h"
#include "stm32f4xx_ll_tim.h"

void Blink_Run(void)
{
    __HAL_RCC_GPIOA_CLK_ENABLE();
    __HAL_RCC_USART2_CLK_ENABLE();
    LL_APB1_GRP1_EnableClock(LL_APB1_GRP1_PERIPH_TIM2);

    GPIO_InitTypeDef io = {0};
    io.Pin = GPIO_PIN_5;
    io.Mode = GPIO_MODE_OUTPUT_PP;
    io.Pull = GPIO_NOPULL;
    io.Speed = GPIO_SPEED_FREQ_LOW;
    HAL_GPIO_Init(GPIOA, &io);

    UART_HandleTypeDef huart = {0};
    huart.Instance = USART2;
    huart.Init.BaudRate = 115200u;
    huart.Init.WordLength = UART_WORDLENGTH_8B;
    huart.Init.StopBits = UART_STOPBITS_1;
    huart.Init.Parity = UART_PARITY_NONE;
    huart.Init.Mode = UART_MODE_TX_RX;
    huart.Init.HwFlowCtl = UART_HWCONTROL_NONE;
    huart.Init.OverSampling = UART_OVERSAMPLING_16;
    if (HAL_UART_Init(&huart) != HAL_OK)
    {
        return;
    }

    LL_TIM_SetAutoReload(TIM2, 999u);
    LL_TIM_EnableCounter(TIM2);

    for (;;)
    {
        HAL_GPIO_TogglePin(GPIOA, GPIO_PIN_5);
        HAL_Delay(10u);
    }
}
""",
        encoding="utf-8",
    )
    built = run_ss(["build", str(proj)])
    assert built["image"] == "IMAGE_CONSISTENT"
    ver = run_ss(["verify", str(proj)])
    assert ver["verification"]["status"] == "PASS"
    assert ver["image"] == "IMAGE_CONSISTENT"

    # Negative: attempting to define HAL_Init or SystemClock_Config in user C must fail SS513.
    orig_c = (proj / "blink.c").read_text(encoding="utf-8")
    for bad_fn in ("HAL_StatusTypeDef HAL_Init(void) { return HAL_OK; }\n", "void SystemClock_Config(void) {}\n"):
        (proj / "blink.c").write_text(orig_c + "\n" + bad_fn, encoding="utf-8")
        err = run_ss(["build", str(proj)], expect_ok=False)
        assert "SS513" in json.dumps(err), err
    (proj / "blink.c").write_text(orig_c, encoding="utf-8")
    print(f"PASS STM32F446RET6 (M4F) HAL GPIO+UART+HAL_Delay + LL TIM2+Bus: flash={built['flash_programmed']} B ram={built['ram_reserved']} B")


def test_f429_mixed_rust_plus_c_hal_ll(tmp):
    # Demonstrates SSRTOS recommended Mixed Rust + C HAL/LL pattern on Tier B!
    proj = tmp / "f429_mixed_rust_hal"
    run_ss(["new", str(proj), "mixed", "--mcu", "STM32F429ZIT6", "--db", str(DB), "--pack", str(PACK_F4), "--shared-sdk"])
    # Check apps in mixed template
    sys_txt = (proj / "system.toml").read_text(encoding="utf-8")
    # Put companion C HAL/LL BSP unit inside the single Rust/C mixed app
    # First inspect app name from system.toml via assess
    info = run_ss(["assess", str(proj)])
    # In examples/mixed, app is "mixed" (with both .rs and .c sources) or two apps; check system.toml
    import tomllib
    sys_cfg = tomllib.loads(sys_txt)
    c_app = next(a["name"] for a in sys_cfg["apps"] if any(s.endswith(".c") for s in a["sources"]))
    attach_vendor(proj, c_app, "GPIOA=HAL,CRC=LL", pack=PACK_F4)
    # Add a thin C HAL/LL BSP unit called from Rust!
    c_src = next(s for a in sys_cfg["apps"] if a["name"] == c_app for s in a["sources"] if s.endswith(".c"))
    orig = (proj / c_src).read_text(encoding="utf-8")
    (proj / c_src).write_text(
        '#include "stm32f4xx_hal.h"\n#include "stm32f4xx_ll_bus.h"\n#include "stm32f4xx_ll_crc.h"\n'
        + orig
        + """
uint32_t Bsp_HalToggleAndCrc(uint32_t word)
{
    __HAL_RCC_GPIOA_CLK_ENABLE();
    LL_AHB1_GRP1_EnableClock(LL_AHB1_GRP1_PERIPH_CRC);
    HAL_GPIO_TogglePin(GPIOA, GPIO_PIN_5);
    LL_CRC_FeedData32(CRC, word);
    return LL_CRC_ReadData32(CRC);
}
""",
        encoding="utf-8",
    )
    rs_src = next(s for a in sys_cfg["apps"] for s in a["sources"] if s.endswith(".rs"))
    rs_orig = (proj / rs_src).read_text(encoding="utf-8")
    # Call the C HAL/LL shim from Rust via extern "C"
    (proj / rs_src).write_text(
        rs_orig + '\nextern "C" { fn Bsp_HalToggleAndCrc(word: u32) -> u32; }\n'
        + '#[no_mangle]\npub extern "C" fn rust_bsp_probe(x: u32) -> u32 { unsafe { Bsp_HalToggleAndCrc(x) } }\n',
        encoding="utf-8",
    )
    built = run_ss(["build", str(proj)])
    assert built["image"] == "IMAGE_CONSISTENT"
    ver = run_ss(["verify", str(proj)])
    assert ver["verification"]["status"] == "PASS"
    print(f"PASS STM32F429ZIT6 (M4F) Mixed Rust + C HAL GPIO/LL CRC: flash={built['flash_programmed']} B ram={built['ram_reserved']} B")


def test_f103ze_hal_uart(tmp):
    proj = tmp / "f103ze_hal"
    run_ss(["new", str(proj), "minimal", "--mcu", "STM32F103ZET6", "--db", str(DB), "--pack", str(PACK_F1), "--shared-sdk"])
    attach_vendor(proj, "blink", "GPIOC=HAL,USART1=HAL", pack=PACK_F1)
    bump_stack(proj, 2048)
    (proj / "blink.c").write_text(
        """#include "ss_kernel.h"
#include "stm32f1xx_hal.h"

void Blink_Run(void)
{
    __HAL_RCC_GPIOC_CLK_ENABLE();
    __HAL_RCC_USART1_CLK_ENABLE();
    GPIO_InitTypeDef io = {0};
    io.Pin = GPIO_PIN_13;
    io.Mode = GPIO_MODE_OUTPUT_PP;
    io.Speed = GPIO_SPEED_FREQ_LOW;
    HAL_GPIO_Init(GPIOC, &io);

    UART_HandleTypeDef huart = {0};
    huart.Instance = USART1;
    huart.Init.BaudRate = 115200u;
    huart.Init.WordLength = UART_WORDLENGTH_8B;
    huart.Init.StopBits = UART_STOPBITS_1;
    huart.Init.Parity = UART_PARITY_NONE;
    huart.Init.Mode = UART_MODE_TX_RX;
    huart.Init.HwFlowCtl = UART_HWCONTROL_NONE;
    if (HAL_UART_Init(&huart) != HAL_OK) { return; }

    for (;;)
    {
        HAL_GPIO_TogglePin(GPIOC, GPIO_PIN_13);
        if (ss_kernel_time_sleep(10u) != SS_OK) { return; }
    }
}
""",
        encoding="utf-8",
    )
    built = run_ss(["build", str(proj)])
    assert built["image"] == "IMAGE_CONSISTENT"
    ver = run_ss(["verify", str(proj)])
    assert ver["verification"]["status"] == "PASS"
    print(f"PASS STM32F103ZET6 (M3 HD) HAL GPIO+USART1: flash={built['flash_programmed']} B ram={built['ram_reserved']} B")


def test_h723_c091_g0b1_hal_ll(tmp):
    cases = [
        ("STM32H723ZGT6", "stm32h7xx", "GPIOB=HAL,TIM6=LL", "GPIOB", "GPIO_PIN_0", "TIM6", PACK_H7, None),
        ("STM32C091RCT6", "stm32c0xx", "GPIOA=HAL,TIM3=LL", "GPIOA", "GPIO_PIN_5", "TIM3", PACK_C0, None),
        ("STM32G0B1RET6", "stm32g0xx", "GPIOA=HAL,TIM2=LL", "GPIOA", "GPIO_PIN_5", "TIM2", None, (G0_HAL, G0_DEV, G0_CORE)),
    ]
    for mcu, series, sel, gpio, pin, tim, pack, split in cases:
        proj = tmp / f"v_{mcu}"
        new_args = ["new", str(proj), "minimal", "--mcu", mcu, "--db", str(DB), "--shared-sdk"]
        if pack is not None:
            new_args.extend(["--pack", str(pack)])
        else:
            new_args.extend(["--header", str(split[1])])
        run_ss(new_args)
        attach_vendor(proj, "blink", sel, pack=pack, split=split)
        bump_stack(proj, 2048)
        (proj / "blink.c").write_text(
            f"""#include "ss_kernel.h"
#include "{series}_hal.h"
#include "{series}_ll_tim.h"

void Blink_Run(void)
{{
    GPIO_InitTypeDef io = {{0}};
    io.Pin = {pin};
    io.Mode = GPIO_MODE_OUTPUT_PP;
    io.Pull = GPIO_NOPULL;
    io.Speed = GPIO_SPEED_FREQ_LOW;
    HAL_GPIO_Init({gpio}, &io);
    LL_TIM_SetAutoReload({tim}, 1000u);
    LL_TIM_EnableCounter({tim});
    for (;;)
    {{
        HAL_GPIO_TogglePin({gpio}, {pin});
        if (ss_kernel_time_sleep(10u) != SS_OK) {{ return; }}
    }}
}}
""",
            encoding="utf-8",
        )
        built = run_ss(["build", str(proj)])
        assert built["image"] == "IMAGE_CONSISTENT"
        ver = run_ss(["verify", str(proj)])
        assert ver["verification"]["status"] == "PASS"
        print(f"PASS {mcu:15s} ({series}) {sel:18s}: flash={built['flash_programmed']:5d} B ram={built['ram_reserved']:5d} B")


def test_pure_ll_system_core_clock(tmp):
    proj = tmp / "f446_pure_ll"
    run_ss(["new", str(proj), "minimal", "--mcu", "STM32F446RET6", "--db", str(DB), "--pack", str(PACK_F4), "--shared-sdk"])
    attach_vendor(proj, "blink", "TIM2=LL", pack=PACK_F4)
    bump_stack(proj, 2048)
    (proj / "blink.c").write_text(
        """#include "ss_kernel.h"
#include "stm32f4xx_ll_bus.h"
#include "stm32f4xx_ll_tim.h"

static volatile uint32_t observed_hz;

void Blink_Run(void)
{
    LL_APB1_GRP1_EnableClock(LL_APB1_GRP1_PERIPH_TIM2);
    observed_hz = SystemCoreClock;
    LL_TIM_SetAutoReload(TIM2, (observed_hz / 1000u) - 1u);
    LL_TIM_EnableCounter(TIM2);
    for (;;)
    {
        if (ss_kernel_time_sleep(10u) != SS_OK) { return; }
    }
}
""",
        encoding="utf-8",
    )
    built = run_ss(["build", str(proj)])
    assert built["image"] == "IMAGE_CONSISTENT"
    ver = run_ss(["verify", str(proj)])
    assert ver["verification"]["status"] == "PASS"
    print(f"PASS STM32F446RET6 pure-LL TIM2 + SystemCoreClock: flash={built['flash_programmed']} B ram={built['ram_reserved']} B")


def test_negative_system_ips(tmp):
    proj = tmp / "neg_sys"
    run_ss(["new", str(proj), "minimal", "--mcu", "STM32F446RET6", "--db", str(DB), "--pack", str(PACK_F4), "--shared-sdk"])
    for bad in ("RCC=HAL", "DMA1=HAL", "NVIC=HAL", "FLASH=HAL", "EXTI=LL", "CORTEX=HAL"):
        err = run_ss(
            ["vendor", str(proj), "--owner", "blink", "--select", bad, "--pack", str(PACK_F4)],
            expect_ok=False,
        )
        assert "SS223" in json.dumps(err), (bad, err)
    # Negative lifecycle/recovery guard on vendor owner
    attach_vendor(proj, "blink", "TIM2=LL", pack=PACK_F4)
    sys_toml = proj / "system.toml"
    orig_sys = sys_toml.read_text(encoding="utf-8")
    for field in ('shell_control = true', 'recovery = "stop_app"'):
        sys_toml.write_text(
            orig_sys.replace('name = "blink"\n', f'name = "blink"\n{field}\n', 1),
            encoding="utf-8",
        )
        err = run_ss(["validate", str(proj)], expect_ok=False)
        assert "SS223" in json.dumps(err), (field, err)
    sys_toml.write_text(orig_sys, encoding="utf-8")
    print("PASS negative system-owned IP and lifecycle/recovery rejections")


def main():
    for p in (DB, PACK_F4, PACK_F1, PACK_H7, PACK_C0, G0_HAL, G0_DEV, G0_CORE):
        assert p.exists(), f"Missing local ST reference path: {p}"
    with tempfile.TemporaryDirectory(prefix="ss-vendor-cubemx-") as td:
        tmp = Path(td)
        test_negative_system_ips(tmp)
        test_pure_ll_system_core_clock(tmp)
        test_f446_hal_uart_and_ll_tim(tmp)
        test_f429_mixed_rust_plus_c_hal_ll(tmp)
        test_f103ze_hal_uart(tmp)
        test_h723_c091_g0b1_hal_ll(tmp)
    print("PASS all Tier B HAL/LL direct-extension, pure-LL, Mixed Rust+C, and boundary checks")


if __name__ == "__main__":
    main()
