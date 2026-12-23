# 工程追踪与短测复核

[当前矩阵](MATRIX.md) · [工程复用资料](ENGINEERING.md) · [142 项增量复核](../../tests/alpha/README.md) · [原 137 个配置](BOARD_CHANGES.md) · [独立 I-cache 对照](../../tests/acceptance/validation/icache.json) · [原主机结果](../../tests/acceptance/validation/engineering-host.json) · [设备变更复验](../../tests/acceptance/validation/device-host.json) · [恢复配置](DEVICE_RECOVERY.md)

每个编号链接到对应判据、结论和原始证据。按功能组列出需要一起复查的设计、实现和用例。相关用例提供影响分析入口，不能把一个用例通过理解为同组所有能力都通过。精确的验收依赖由[记录清单](../../tests/acceptance/validation/current.json)逐项列出。

查询任一需求、新旧编号、源文件、用例、板卡工况、记录或镜像摘要会输出 JSON。返回的 related_commands 和 related_images 是复核线索，evidence 给出直接依据。未接线、未支持和集成方范围的条目也可查到边界。

```powershell
python tests/acceptance/engineering.py --find B13a
python tests/acceptance/engineering.py --find driver/src/dma.rs
python tests/acceptance/engineering.py --find g474rc-quota-pll
```

含 `-build` 的关联镜像仅代表构建，`-qemu` 代表 CPU 仿真。补充示例和同制品的重复检查可以有不同名称，数量不能解释为独立的实物配置数。[差异表](../../tests/alpha/results/rebuild31.json)和[重测](../../tests/alpha/results/retest31.json)对应 142 项主表。试验或诊断固件不得作为普通应用直接发布。

## 同一镜像短测（历史 HSI）

[首次烧写与快照](../../tests/acceptance/validation/board-changes.json) · [后续不停核快照](../../tests/acceptance/validation/continuity.json) · [较早同类参照](../../tests/acceptance/checkpoints/D19a.json)

三板 Standard，HSI，1 kHz，bench_core。每轮包含调度、整数和浮点寄存器、排队、递归互斥、信号量、事件及通知。每个观察点读取两份一致快照。间隔和跨度取主机 UTC 整秒，按标称频率对相邻区间和累计偏差检查，容差为 2 秒加区间长度的 3%。短测至少四对快照，跨度不少于 600 秒，同一制品且无允许中断。这是采样窗口间的进展证据，不能排除两次观察之间发生后又消失的异常。

| 目标 | ELF 前缀 | UTC 末次 | 编程后秒数 | 快照对 | 末次 tick | 末次轮数 |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| f407ve | `9e4589735b84` | 2026-12-21T21:19:10Z | 1814 | 6 | 1824440 | 608146 |
| g474rc | `738258eda3cf` | 2026-12-21T21:19:15Z | 1811 | 6 | 1809550 | 452387 |
| h743zi | `b0c2158f0c3c` | 2026-12-21T21:19:19Z | 1805 | 6 | 1806065 | 602021 |

首次沿用长测检查器时 F407 比例检查 FAIL，G474 和 H743 通过。旧长测以每轮 4 tick 核对 F407，D19a 和本次核心负载在 F407 都观察到 3 tick。按较早的 D19a 分板复核，F407、G474、H743 的 tick 分别为轮数乘 3、4、3 再加 2。该经验关系只约束这套负载。原检查器保留旧比例，H743 的[历史中断](../SOAK.md)仍单独跟踪。

## 从需求到实现

| 需求和当前结论 | 设计 | 实现或边界 | 关联主机命令 | 实板工况 |
| --- | --- | --- | --- | --- |
| [A01 PASS](MATRIX.md#a01) [A02 PASS](MATRIX.md#a02) [A03 PASS](MATRIX.md#a03) [A04 PASS](MATRIX.md#a04) | [ARCHITECTURE](../ARCHITECTURE.md) [READY_QUEUE](../READY_QUEUE.md) | [scheduler.rs](../../kernel/src/scheduler.rs)<br>[entry.S](../../arch/arm/entry.S)<br>[runtime.rs](../../arch/arm/runtime.rs) | [H01](#h01) [H06](#h06) [H07](#h07) [H24](#h24) [H49](#h49) [H56](#h56) [H58](#h58) [H59](#h59) | boot core compact latency |
| [A05 PASS](MATRIX.md#a05) [C05 PASS](MATRIX.md#c05) [C12 UNKNOWN](MATRIX.md#c12) | [REALTIME](../REALTIME.md) [JOB_TRACE](../JOB_TRACE.md) [ALPHA_TIMING](../acceptance/ALPHA_TIMING.md) [ALPHA_SUPPLY](../acceptance/ALPHA_SUPPLY.md) | [time.rs](../../kernel/src/time.rs)<br>[wall.rs](../../kernel/src/wall.rs)<br>[realtime.rs](../../tools/cli/src/realtime.rs)<br>[SSRealtime.lean](../../proof/SSRealtime.lean)<br>[supply.py](../../tests/alpha/supply.py) | [H55](#h55) [H56](#h56) [H57](#h57) [H60](#h60) [H62](#h62) [H63](#h63) | jobs realtime partition control_loop |
| [A06 PASS](MATRIX.md#a06) [A07 PASS](MATRIX.md#a07) [B27 PASS](MATRIX.md#b27) [B28 PASS](MATRIX.md#b28) [B29 PASS](MATRIX.md#b29) [B32 PASS](MATRIX.md#b32) | [PROTECTED](../PROTECTED.md) [RAM_RESTART](../RAM_RESTART.md) | [apps.rs](../../arch/arm/apps.rs)<br>[frame.rs](../../arch/arm/frame.rs)<br>[regions.rs](../../arch/arm/regions.rs)<br>[tables.rs](../../tools/verify/src/tables.rs) | [H01](#h01) [H06](#h06) [H07](#h07) [H11](#h11) [H31](#h31) [H35](#h35) [H48](#h48) [H52](#h52) [H64](#h64) | lifecycle recovery timing |
| [A08 PASS](MATRIX.md#a08) | [READY_QUEUE](../READY_QUEUE.md) | [lib.rs](../../dynamic/src/lib.rs)<br>[dynamic.rs](../../arch/arm/dynamic.rs) | [H01](#h01) [H22](#h22) [H58](#h58) | — |
| [A09 PASS](MATRIX.md#a09) [B22 PASS](MATRIX.md#b22) | [BLOCKS](../BLOCKS.md) [IPC_VERIFICATION](../IPC_VERIFICATION.md) | [leases.rs](../../comm/src/leases.rs)<br>[transfer.rs](../../comm/src/transfer.rs)<br>[blocks.rs](../../arch/arm/blocks.rs) | [H01](#h01) [H22](#h22) [H50](#h50) [H51](#h51) [H52](#h52) [H53](#h53) | blocks events lock_recovery |
| [A10 PASS](MATRIX.md#a10) [B30 PASS](MATRIX.md#b30) | [ARCHITECTURE](../ARCHITECTURE.md) | [mutex.rs](../../comm/src/mutex.rs)<br>[scheduler.rs](../../kernel/src/scheduler.rs) | [H01](#h01) [H14](#h14) [H15](#h15) | lock_recovery lock_trace |
| [A11 PASS](MATRIX.md#a11) [A12 PASS](MATRIX.md#a12) [A13 PASS](MATRIX.md#a13) | [EVENTS](../EVENTS.md) [IPC_VERIFICATION](../IPC_VERIFICATION.md) | [sync.rs](../../comm/src/sync.rs)<br>[events.rs](../../comm/src/events.rs)<br>[buffer.rs](../../comm/src/buffer.rs)<br>[ipc.rs](../../arch/arm/ipc.rs) | [H01](#h01) [H49](#h49) [H50](#h50) [H51](#h51) [H53](#h53) | core events frames |
| [A14 PASS](MATRIX.md#a14) [A15 PASS](MATRIX.md#a15) [A16 PASS](MATRIX.md#a16) [A17 N/A](MATRIX.md#a17) [B06 PASS](MATRIX.md#b06) | [RECORD_PORTS](../RECORD_PORTS.md) | [ports.rs](../../app/src/ports.rs)<br>[records.rs](../../tools/config/src/records.rs)<br>[ipc.rs](../../arch/arm/ipc.rs) | [H01](#h01) [H17](#h17) [H20](#h20) [H22](#h22) [H51](#h51) [H53](#h53) | access records multiboard |
| [A18 PASS](MATRIX.md#a18) [A20 PASS](MATRIX.md#a20) [B04 PASS](MATRIX.md#b04) [B05 PASS](MATRIX.md#b05) [B09 PASS](MATRIX.md#b09) | [DEVICE_PERMISSIONS](../DEVICE_PERMISSIONS.md) | [permissions.rs](../../tools/config/src/permissions.rs)<br>[driver.rs](../../arch/arm/driver.rs)<br>[lib.rs](../../driver/src/lib.rs) | [H01](#h01) [H03](#h03) [H04](#h04) [H17](#h17) [H26](#h26) [H30](#h30) [H45](#h45) [N29](#n29) | device access |
| [A19 PASS](MATRIX.md#a19) [B08 PASS](MATRIX.md#b08) [E03 N/A](MATRIX.md#e03) | [DRIVER_PACKAGES](../DRIVER_PACKAGES.md) | [packages.rs](../../tools/config/src/packages.rs)<br>[packages.rs](../../tools/cli/src/packages.rs) | [H29](#h29) [H44](#h44) | — |
| [A21 PASS](MATRIX.md#a21) [B12 PASS](MATRIX.md#b12) [B13b PASS](MATRIX.md#b13b) [B21 PASS](MATRIX.md#b21) | [STEPPED_IO](../STEPPED_IO.md) [DRIVER_TIMING](../DRIVER_TIMING.md) | [driver.rs](../../arch/arm/driver.rs)<br>[bus.rs](../../driver/src/bus.rs)<br>[bus.rs](../../platform/stm32/src/bus.rs)<br>[tests.rs](../../platform/stm32/src/bus/tests.rs) | [H01](#h01) [H14](#h14) [H25](#h25) [H26](#h26) [H27](#h27) [H29](#h29) | stepped io_trace |
| [A22a PASS](MATRIX.md#a22a) | [STM32_PLATFORM](../STM32_PLATFORM.md) | [ssd1306.c](../../examples/display_demo/ssd1306.c)<br>[bus_v1.rs](../../platform/stm32/src/bus_v1.rs) | [N09](#n09) [N20](#n20) | display_demo |
| [A22b PASS](MATRIX.md#a22b) [A58 PASS](MATRIX.md#a58) | [SERVICE_GUIDE](../SERVICE_GUIDE.md) | [storage_demo](../../examples/storage_demo)<br>[h743.rs](../../platform/stm32/src/h743.rs)<br>[nor](../../tests/hardware/stand/nor)<br>[storage](../../community/storage) | [N11](#n11) [N12](#n12) [N20](#n20) | storage_demo nor_scan nor_before nor_program nor_readback nor_cleanup nor_after nor_map nor_create nor_mount nor_clear nor_empty |
| [A22c UNKNOWN](MATRIX.md#a22c) | [DEVICE_PERMISSIONS](../DEVICE_PERMISSIONS.md) [STM32_PLATFORM](../STM32_PLATFORM.md) | [bus.rs](../../platform/stm32/src/bus.rs)<br>[bus_v1.rs](../../platform/stm32/src/bus_v1.rs)<br>[links.py](../../tests/alpha/links.py)<br>[link_run.py](../../tests/alpha/link_run.py)<br>[relay.py](../../tests/alpha/relay.py)<br>[relay_display.py](../../tests/alpha/relay_display.py)<br>[relay](../../tests/alpha/relay) | — | — |
| [A28 PASS](MATRIX.md#a28) | [DEVICE_PERMISSIONS](../DEVICE_PERMISSIONS.md) [STM32_PLATFORM](../STM32_PLATFORM.md) | [f407.rs](../../platform/stm32/src/f407.rs)<br>[fdcan.rs](../../platform/stm32/src/fdcan.rs)<br>[uart_rx.rs](../../platform/stm32/src/uart_rx.rs)<br>[links.py](../../tests/alpha/links.py)<br>[lab_links.py](../../tests/alpha/lab_links.py)<br>[lab_can.py](../../tests/alpha/lab_can.py)<br>[four_results.py](../../tests/alpha/four_results.py)<br>[field30.py](../../tests/alpha/field30.py)<br>[endpoints.py](../../tests/alpha/endpoints.py)<br>[endpoint_scope.py](../../tests/alpha/endpoint_scope.py)<br>[mailboxes.py](../../tests/alpha/mailboxes.py)<br>[after_night.py](../../tests/alpha/after_night.py)<br>[relay.py](../../tests/alpha/relay.py)<br>[relay](../../tests/alpha/relay)<br>[duplex_can.py](../../tests/alpha/duplex_can.py) | — | — |
| [A30 PASS](MATRIX.md#a30) | [SD_READ](../SD_READ.md) [STORAGE](../STORAGE.md) | [sd.rs](../../platform/stm32/src/sd.rs)<br>[links.py](../../tests/alpha/links.py)<br>[link_run.py](../../tests/alpha/link_run.py)<br>[tf_owner.py](../../tests/alpha/tf_owner.py)<br>[lab_cards.py](../../tests/alpha/lab_cards.py)<br>[field30.py](../../tests/alpha/field30.py)<br>[endpoints.py](../../tests/alpha/endpoints.py)<br>[followup.py](../../tests/alpha/followup.py)<br>[endpoint_scope.py](../../tests/alpha/endpoint_scope.py) | — | — |
| [A23 PASS](MATRIX.md#a23) [B13c PASS](MATRIX.md#b13c) | [STEPPED_IO](../STEPPED_IO.md) [DRIVER_TIMING](../DRIVER_TIMING.md) | [uart.rs](../../driver/src/uart.rs)<br>[uart_rx.rs](../../platform/stm32/src/uart_rx.rs)<br>[driver.rs](../../arch/arm/driver.rs) | [H19](#h19) [H25](#h25) | io_trace |
| [A24 PASS](MATRIX.md#a24) [B10 PASS](MATRIX.md#b10) [B11 PASS](MATRIX.md#b11) [B13a PASS](MATRIX.md#b13a) [B31 PASS](MATRIX.md#b31) | [DMA_MODEL](../DMA_MODEL.md) | [dma.rs](../../driver/src/dma.rs)<br>[driver.rs](../../arch/arm/driver.rs)<br>[dma.rs](../../platform/stm32/src/dma.rs)<br>[cache.rs](../../arch/arm/cache.rs) | [H01](#h01) [H07](#h07) [H38](#h38) [H45](#h45) | dma dma_recovery |
| [B49 PASS](MATRIX.md#b49) | [DMA_MODEL](../DMA_MODEL.md) [DEVICE_RECOVERY](../acceptance/DEVICE_RECOVERY.md) | [driver.rs](../../arch/arm/driver.rs)<br>[h743.rs](../../platform/stm32/src/h743.rs)<br>[dma.rs](../../platform/stm32/src/dma.rs)<br>[cache.rs](../../arch/arm/cache.rs)<br>[dma_cache.py](../../tests/acceptance/dma_cache.py)<br>[worker.c](../../tests/acceptance/fixtures/h743_dma/worker.c)<br>[supervisor.c](../../tests/acceptance/fixtures/h743_dma/supervisor.c) | [H07](#h07) [H45](#h45) [N28](#n28) | cached_dma |
| [A25 PASS](MATRIX.md#a25) [B13d PASS](MATRIX.md#b13d) [C09 UNKNOWN](MATRIX.md#c09) | [ANALOG](../ANALOG.md) | [adc.rs](../../driver/src/adc.rs)<br>[adc.rs](../../platform/stm32/src/adc.rs)<br>[driver.rs](../../arch/arm/driver.rs)<br>[adc.py](../../tests/alpha/adc.py)<br>[adc_idle.py](../../tests/alpha/adc_idle.py)<br>[adc_witness.h](../../tests/alpha/adc_witness.h)<br>[adc_path.py](../../tests/alpha/adc_path.py)<br>[lab_vcp.py](../../tests/alpha/lab_vcp.py)<br>[followup.py](../../tests/alpha/followup.py)<br>[adc_contrast.py](../../tests/alpha/adc_contrast.py) | [H27](#h27) [H43](#h43) | adc adc_window adc_trace |
| [A26 PASS](MATRIX.md#a26) [B13e PASS](MATRIX.md#b13e) | [TIMER_CONTROL](../TIMER_CONTROL.md) [DEVICE_RECOVERY](../acceptance/DEVICE_RECOVERY.md) | [timer.rs](../../platform/stm32/src/timer.rs)<br>[driver.rs](../../arch/arm/driver.rs)<br>[apps.rs](../../arch/arm/apps.rs)<br>[controller_case.py](../../tests/acceptance/controller_case.py) | [H46](#h46) [N27](#n27) [N29](#n29) | timer timer-pll controller |
| [B13f PASS](MATRIX.md#b13f) | [DEVICE_PERMISSIONS](../DEVICE_PERMISSIONS.md) [DEVICE_RECOVERY](../acceptance/DEVICE_RECOVERY.md) | [ip.rs](../../platform/stm32/src/ip.rs)<br>[driver.rs](../../arch/arm/driver.rs)<br>[apps.rs](../../arch/arm/apps.rs)<br>[retirement.rs](../../tests/acceptance/fixtures/retirement.rs) | [H45](#h45) [N29](#n29) | — |
| [A27 PASS](MATRIX.md#a27) [B13g PASS](MATRIX.md#b13g) | [DRIVER_TIMING](../DRIVER_TIMING.md) [DEVICE_RECOVERY](../acceptance/DEVICE_RECOVERY.md) | [f407.rs](../../platform/stm32/src/f407.rs)<br>[fdcan.rs](../../platform/stm32/src/fdcan.rs)<br>[driver.rs](../../arch/arm/driver.rs)<br>[controller_case.py](../../tests/acceptance/controller_case.py) | [H45](#h45) [N27](#n27) [N29](#n29) | fdcan controller |
| [A29 PASS](MATRIX.md#a29) | [SD_READ](../SD_READ.md) | [validate.rs](../../tools/config/src/validate.rs)<br>[sd.rs](../../platform/stm32/src/sd.rs) | [H47](#h47) | — |
| [B13h UNKNOWN](MATRIX.md#b13h) | [STORAGE](../STORAGE.md) | [storage.rs](../../tools/config/src/storage.rs)<br>[media.rs](../../arch/arm/driver/media.rs)<br>[media.S](../../arch/arm/media.S)<br>[media.rs](../../driver/src/media.rs)<br>[nor.rs](../../platform/stm32/src/nor.rs)<br>[sd.rs](../../platform/stm32/src/sd.rs)<br>[ss_media.c](../../sdk/c/src/ss_media.c)<br>[media_check.py](../../tests/alpha/media_check.py)<br>[store_board.py](../../tests/alpha/store_board.py)<br>[tf_owner.py](../../tests/alpha/tf_owner.py)<br>[nor_revoke.py](../../tests/alpha/nor_revoke.py)<br>[sector7.py](../../tests/alpha/sector7.py)<br>[sector7](../../tests/alpha/sector7)<br>[pair.py](../../tests/alpha/pair.py)<br>[pair_guard.c](../../tests/alpha/pair_guard.c)<br>[dual_media.py](../../scripts/dual_media.py)<br>[media32.py](../../tests/alpha/media32.py)<br>[field30.py](../../tests/alpha/field30.py)<br>[lab_twins.py](../../tests/alpha/lab_twins.py)<br>[lab_restore.py](../../tests/alpha/lab_restore.py)<br>[withdraw.py](../../tests/alpha/withdraw.py)<br>[withdraw](../../tests/alpha/withdraw)<br>[after_night.py](../../tests/alpha/after_night.py) | [H47](#h47) | — |
| [A31 PASS](MATRIX.md#a31) [A32 PASS](MATRIX.md#a32) [A33 PASS](MATRIX.md#a33) [A34 PASS](MATRIX.md#a34) | [SERVICES](../SERVICES.md) | [command.rs](../../service/src/command.rs)<br>[work.rs](../../service/src/work.rs)<br>[ss_shell.c](../../sdk/c/src/ss_shell.c)<br>[inspection.rs](../../arch/arm/inspection.rs) | [H10](#h10) [H18](#h18) [H19](#h19) [H54](#h54) [H61](#h61) | services observer |
| [A35 PASS](MATRIX.md#a35) [A36 N/A](MATRIX.md#a36) | [SERVICE_LOAD](../SERVICE_LOAD.md) | [lib.rs](../../service/src/lib.rs)<br>[services.rs](../../arch/arm/services.rs) | [H33](#h33) | telemetry firmware_check service_load |
| [A37 PASS](MATRIX.md#a37) [A41 PASS](MATRIX.md#a41) [A42 PASS](MATRIX.md#a42) [A57 PASS](MATRIX.md#a57) | [APPLICATION_DEVELOPMENT](../APPLICATION_DEVELOPMENT.md) | [project.rs](../../tools/cli/src/project.rs)<br>[source.rs](../../tools/cli/src/source.rs)<br>[build.rs](../../tools/cli/src/build.rs)<br>[rust](../../sdk/rust) | [H16](#h16) [H20](#h20) [H21](#h21) [H22](#h22) [H23](#h23) [H31](#h31) [H39](#h39) [H40](#h40) [N24](#n24) | records |
| [A38 PASS](MATRIX.md#a38) [A39 PASS](MATRIX.md#a39) | [WINDOWS](../WINDOWS.md) [APPLICATION_DEVELOPMENT](../APPLICATION_DEVELOPMENT.md) | [src](../../tools/studio/src)<br>[src](../../tools/vscode/src)<br>[editor.rs](../../tools/cli/src/editor.rs) | [H17](#h17) [N01](#n01) [N02](#n02) [N03](#n03) [N04](#n04) [N05](#n05) [N06](#n06) | — |
| [A40 PASS](MATRIX.md#a40) [A55 PASS](MATRIX.md#a55) | [STM32_PLATFORM](../STM32_PLATFORM.md) | [ioc.rs](../../tools/config/src/ioc.rs)<br>[ioc.rs](../../tools/cli/src/ioc.rs)<br>[svd.py](../../tools/port/svd.py) | [H05](#h05) [H17](#h17) [N21](#n21) | — |
| [A43 PASS](MATRIX.md#a43) [C10 PASS](MATRIX.md#c10) | [FOOTPRINT](../FOOTPRINT.md) | [build.rs](../../tools/cli/src/build.rs)<br>[image.rs](../../tools/verify/src/image.rs) | [H29](#h29) [H46](#h46) [H50](#h50) [H54](#h54) [H59](#h59) [H60](#h60) | compact benchmark latency service_load |
| [A47 PASS](MATRIX.md#a47) [A48 PASS](MATRIX.md#a48) [A49 N/A](MATRIX.md#a49) [B39 PASS](MATRIX.md#b39) [B40 N/A](MATRIX.md#b40) [D02 PASS](MATRIX.md#d02) | [PORT_STATIC](../PORT_STATIC.md) [PORTING](../PORTING.md) | [common](../../arch/common)<br>[f103.rs](../../platform/stm32/src/f103.rs)<br>[platform.rs](../../tools/config/src/platform.rs)<br>[port_static](../../scripts/port_static) | [H02](#h02) [H03](#h03) [H04](#h04) [H05](#h05) [H24](#h24) [H43](#h43) | — |
| [A50 PASS](MATRIX.md#a50) [A51 PASS](MATRIX.md#a51) [B15 PASS](MATRIX.md#b15) [B20 PASS](MATRIX.md#b20) [B46 PASS](MATRIX.md#b46) | [STM32_PLATFORM](../STM32_PLATFORM.md) | [platform.rs](../../tools/config/src/platform.rs)<br>[clock.rs](../../tools/config/src/clock.rs)<br>[clock.rs](../../platform/stm32/src/clock.rs)<br>[budget.rs](../../platform/stm32/src/budget.rs) | [H03](#h03) [H28](#h28) [H30](#h30) [H55](#h55) [N15](#n15) [N16](#n16) [N19](#n19) | core-hsi core-pll quota quota-pll timer-pll |
| [A52 PASS](MATRIX.md#a52) [B47 PASS](MATRIX.md#b47) | [SERVICE_GUIDE](../SERVICE_GUIDE.md) | [multiboard_demo](../../examples/multiboard_demo)<br>[services.rs](../../tools/config/src/services.rs) | [N08](#n08) [N23](#n23) | multiboard |
| [A53 PASS](MATRIX.md#a53) [A54 PASS](MATRIX.md#a54) [B48 PASS](MATRIX.md#b48) | [SERVICE_GUIDE](../SERVICE_GUIDE.md) [STORAGE](../STORAGE.md) | [ss_storage.c](../../sdk/c/src/ss_storage.c)<br>[ss_diagnostics.c](../../sdk/c/src/ss_diagnostics.c)<br>[services.rs](../../tools/config/src/services.rs)<br>[storage](../../community/storage)<br>[ss_store.c](../../sdk/c/src/ss_store.c)<br>[storage.rs](../../tools/config/src/storage.rs)<br>[storage.rs](../../sdk/rust/src/storage.rs)<br>[dual_storage](../../examples/dual_storage)<br>[development.py](../../tests/alpha/development.py)<br>[mixstore.py](../../tests/alpha/mixstore.py)<br>[mixstore](../../tests/alpha/mixstore)<br>[storage_files.py](../../scripts/storage_files.py)<br>[dual_media.py](../../scripts/dual_media.py) | [N10](#n10) [N23](#n23) | multiboard ram_fatfs ram_littlefs |
| [A56 PASS](MATRIX.md#a56) | [STM32_PLATFORM](../STM32_PLATFORM.md) | [vendor.rs](../../tools/config/src/vendor.rs)<br>[vendor.rs](../../tools/cli/src/vendor.rs)<br>[vendor_time.c.in](../../tools/cli/src/vendor_time.c.in) | [N25](#n25) | — |
| [B01 PASS](MATRIX.md#b01) [B02 PASS](MATRIX.md#b02) [B03 PASS](MATRIX.md#b03) | [PROTECTED](../PROTECTED.md) | [mpu.rs](../../arch/arm/mpu.rs)<br>[frame.rs](../../arch/arm/frame.rs)<br>[entry.S](../../arch/arm/entry.S) | [H35](#h35) [H48](#h48) [H49](#h49) | memory lifecycle |
| [B16 PASS](MATRIX.md#b16) [B17 PASS](MATRIX.md#b17) [B18 PASS](MATRIX.md#b18) [B19 PASS](MATRIX.md#b19) [B23 PASS](MATRIX.md#b23) [C01 PASS](MATRIX.md#c01) | [TIME_PROTECTION](../TIME_PROTECTION.md) | [meter.rs](../../kernel/src/meter.rs)<br>[wall.rs](../../kernel/src/wall.rs)<br>[quota.rs](../../arch/arm/quota.rs)<br>[quota_trace.rs](../../arch/arm/quota_trace.rs) | [H01](#h01) [H13](#h13) [H14](#h14) [H35](#h35) [H36](#h36) [H37](#h37) [N17](#n17) | quota quota-pll timing lock_trace |
| [B34 PASS](MATRIX.md#b34) [B35 PASS](MATRIX.md#b35) [B37 PASS](MATRIX.md#b37) [B38 PASS](MATRIX.md#b38) | [INCREMENTAL](../INCREMENTAL.md) | [validate.rs](../../tools/config/src/validate.rs)<br>[impact.rs](../../tools/cli/src/impact.rs)<br>[evidence.rs](../../tools/cli/src/evidence.rs)<br>[image.rs](../../tools/verify/src/image.rs) | [H01](#h01) [H11](#h11) [H12](#h12) [H17](#h17) [H30](#h30) [H31](#h31) [H32](#h32) [H42](#h42) [H45](#h45) [H48](#h48) | records quota memory |
| [C03 UNKNOWN](MATRIX.md#c03) [C08 PASS](MATRIX.md#c08) [C11 PASS](MATRIX.md#c11) | [LATENCY](../LATENCY.md) [DRIVER_TIMING](../DRIVER_TIMING.md) [PERFORMANCE](../PERFORMANCE.md) [ALPHA_TIMING](../acceptance/ALPHA_TIMING.md) | [cycles.rs](../../arch/arm/cycles.rs)<br>[dispatch_trace.rs](../../arch/arm/dispatch_trace.rs)<br>[timing.rs](../../arch/arm/timing.rs)<br>[timing.py](../../tests/alpha/timing.py)<br>[pll.py](../../tests/alpha/pll.py)<br>[edges.py](../../tests/alpha/edges.py) | [H14](#h14) [H56](#h56) [N14](#n14) | latency benchmark benchmark-icache partition lock_trace io_trace adc_trace |
| [C06 UNKNOWN](MATRIX.md#c06) [C13 PASS](MATRIX.md#c13) | [SOAK](../SOAK.md) | [core.c](../../tests/hardware/stand/core.c)<br>[soak_report.py](../../tests/performance/soak_report.py)<br>[night.py](../../tests/alpha/night.py)<br>[mixed.py](../../tests/alpha/mixed.py)<br>[four_soak.py](../../tests/alpha/four_soak.py)<br>[monitor_book.py](../../tests/alpha/monitor_book.py)<br>[soak_can.py](../../tests/alpha/soak_can.py)<br>[soak_results.py](../../tests/alpha/soak_results.py)<br>[audit_can.py](../../tests/alpha/audit_can.py)<br>[duplex_can.py](../../tests/alpha/duplex_can.py) | [H08](#h08) | core |
| [C02 UNKNOWN](MATRIX.md#c02) [C04 UNKNOWN](MATRIX.md#c04) [C07 UNKNOWN](MATRIX.md#c07) [D04 UNKNOWN](MATRIX.md#d04) | [TIMING_BOUNDS](../TIMING_BOUNDS.md) | [SSMeter.lean](../../proof/SSMeter.lean)<br>[entry.S](../../arch/arm/entry.S)<br>[quota.rs](../../arch/arm/quota.rs)<br>[budget.rs](../../platform/stm32/src/budget.rs) | — | — |
| [D01 PASS](MATRIX.md#d01) [D12 PASS](MATRIX.md#d12) | [WINDOWS](../WINDOWS.md) | [inputs.rs](../../tools/cli/src/inputs.rs)<br>[hex.rs](../../tools/verify/src/hex.rs)<br>[relocate.py](../../tests/acceptance/relocate.py)<br>[protected_elf.py](../../tests/acceptance/protected_elf.py) | [H09](#h09) [H12](#h12) [N18](#n18) [N22](#n22) | — |
| [D03 PASS](MATRIX.md#d03) | [DMA_MODEL](../DMA_MODEL.md) [RAM_RESTART](../RAM_RESTART.md) | [SSMeter.lean](../../proof/SSMeter.lean)<br>[SSCalendar.lean](../../proof/SSCalendar.lean)<br>[SSDma.lean](../../proof/SSDma.lean)<br>[SSProof.lean](../../proof/SSProof.lean)<br>[meter.rs](../../kernel/src/meter.rs)<br>[dma.rs](../../driver/src/dma.rs)<br>[SSTrace.lean](../../tests/acceptance/SSTrace.lean)<br>[accounts.py](../../tests/acceptance/accounts.py) | [H34](#h34) [H35](#h35) [H36](#h36) [H37](#h37) [H38](#h38) | — |
| [D05 PASS](MATRIX.md#d05) [D06 PASS](MATRIX.md#d06) [D07 PASS](MATRIX.md#d07) [D08 UNKNOWN](MATRIX.md#d08) [D11 PASS](MATRIX.md#d11) | [QUALITY](../acceptance/QUALITY.md) [ALPHA_REVIEW](../ALPHA_REVIEW.md) | [source_inventory.py](../../tests/acceptance/source_inventory.py)<br>[coverage_c.py](../../tests/acceptance/coverage_c.py)<br>[coverage_kernel.py](../../tests/acceptance/coverage_kernel.py)<br>[review_packet.py](../../tests/alpha/review_packet.py)<br>[screen.py](../../tests/alpha/screen.py)<br>[origins.py](../../tests/alpha/origins.py) | [N07](#n07) [N23](#n23) [N26](#n26) | — |
| [D09 PASS](MATRIX.md#d09) [D10 PASS](MATRIX.md#d10) [D13 PASS](MATRIX.md#d13) | [SAFETY_MANUAL](../SAFETY_MANUAL.md) [ENGINEERING](../acceptance/ENGINEERING.md) | [scope.py](../../tests/acceptance/scope.py)<br>[engineering.py](../../tests/acceptance/engineering.py)<br>[board_delta.py](../../tests/acceptance/board_delta.py)<br>[impact.py](../../tests/alpha/impact.py)<br>[delta31.py](../../tests/alpha/delta31.py)<br>[retest31.py](../../tests/alpha/retest31.py)<br>[check-alpha.py](../../scripts/check-alpha.py) | [H12](#h12) [H41](#h41) [N13](#n13) | — |
| [E01 N/A](MATRIX.md#e01) [E02 N/A](MATRIX.md#e02) [E04 N/A](MATRIX.md#e04) [E05 N/A](MATRIX.md#e05) | [SAFETY_MANUAL](../SAFETY_MANUAL.md) | [KNOWN_ISSUES.md](../../docs/KNOWN_ISSUES.md) | — | — |

## 从用例回查需求

H 编号沿用历史用例名称，当前结论独立按本批实际命令和时间选择。H39 指安装后真实执行的临时目录命令。N 编号沿用前次新增命令。[14 项更新](../../tests/alpha/results/host32.json)与[模板更新](../../tests/alpha/results/templates33.json)按原命令号关联。主机、QEMU、构建和存档核对均不触碰探针。最新状态不覆盖此前的失败。

| 编号 | 实际命令 | 最新 | 关联需求 |
| --- | --- | --- | --- |
| <a id="h01"></a>H01 | `cargo test --locked --offline --workspace --all-features -j 1` | PASS | A03 A04 A06 A07 A08 A10 A11 A14 A16 A21 A24 B04 B22 B23 B31 B34 B37 |
| <a id="h02"></a>H02 | `cargo clippy --locked --offline --workspace --all-targets --all-features -j 1 -- -D warnings` | PASS | D02 |
| <a id="h03"></a>H03 | `scripts/check-port-sources.py --rust --cross --json` | PASS | B04 B15 B39 D02 |
| <a id="h04"></a>H04 | `tests/host/port_static.py --rust --cross` | PASS | A47 A48 A49 B04 B39 B40 D02 |
| <a id="h05"></a>H05 | `tests/host/port_contract.py --cross --qemu` | PASS | A40 A47 A48 A49 A55 B39 B40 D02 |
| <a id="h06"></a>H06 | `tests/host/fill_blocks.py` | PASS | A02 B28 |
| <a id="h07"></a>H07 | `tests/host/bench.py` | PASS | A01 A06 B11 B27 B49 |
| <a id="h08"></a>H08 | `tests/host/bench_runs.py` | PASS | C06 C13 |
| <a id="h09"></a>H09 | `tests/host/swd_identity.py` | PASS | D01 D12 |
| <a id="h10"></a>H10 | `tests/host/publications.py` | PASS | A31 A32 A33 A34 |
| <a id="h11"></a>H11 | `tests/host/checkpoint_replay.py` | PASS | B32 B38 |
| <a id="h12"></a>H12 | `tests/host/firmware_identity.py` | PASS | B34 B35 B37 B38 D01 D09 D10 D12 D13 |
| <a id="h13"></a>H13 | `tests/host/quota_trace.py` | PASS | B16 B17 B18 B19 B23 C01 |
| <a id="h14"></a>H14 | `tests/host/interval_trace.py` | PASS | B16 B17 B18 B19 B21 B23 B30 C01 C03 C08 C11 |
| <a id="h15"></a>H15 | `tests/host/lock_recovery.py` | PASS | A10 B30 |
| <a id="h16"></a>H16 | `tests/host/cli_help.py` | PASS | A37 A41 A42 A57 |
| <a id="h17"></a>H17 | `tests/host/editor.py` | PASS | A14 A20 A38 A39 A40 A55 B09 B37 |
| <a id="h18"></a>H18 | `tests/host/service_policy.py` | PASS | A31 A32 A33 A34 |
| <a id="h19"></a>H19 | `tests/host/console_rx.py` | PASS | A23 A31 A32 A33 A34 B13c |
| <a id="h20"></a>H20 | `tests/host/record_ports.py` | PASS | A14 A15 A16 A17 A42 B06 |
| <a id="h21"></a>H21 | `tests/host/starters.py` | PASS | A41 |
| <a id="h22"></a>H22 | `tests/host/rust_sdk.py` | PASS | A08 A09 A14 A15 A16 A17 A37 A41 A42 A57 B06 |
| <a id="h23"></a>H23 | `tests/host/tutorial.py` | PASS | A37 A41 A42 A57 |
| <a id="h24"></a>H24 | `tests/host/port_schedule.py` | PASS | A01 A02 A03 A04 A48 |
| <a id="h25"></a>H25 | `tests/host/stepped_stand.py` | PASS | A21 A23 B12 B13b B13c B21 |
| <a id="h26"></a>H26 | `tests/host/stepped_io.py` | PASS | A18 A20 A21 B04 B05 B09 B12 B13b B21 |
| <a id="h27"></a>H27 | `tests/host/adc_window.py` | PASS | A25 B12 B13d C09 |
| <a id="h28"></a>H28 | `tests/host/bench_profiles.py` | PASS | B20 |
| <a id="h29"></a>H29 | `tests/host/tmp102.py --elf` | PASS | A19 A21 A43 B08 B12 E03 |
| <a id="h30"></a>H30 | `tests/host/budget_timer.py --elf` | PASS | A50 A51 B09 B15 B20 B34 B35 B46 |
| <a id="h31"></a>H31 | `tests/host/scopes.py` | PASS | A07 A37 B34 B35 B37 B38 |
| <a id="h32"></a>H32 | `tests/host/incremental.py` | PASS | B34 B35 B37 B38 |
| <a id="h33"></a>H33 | `tests/host/loaded_control.py` | PASS | A35 A36 |
| <a id="h34"></a>H34 | `lake build` | PASS | D03 |
| <a id="h35"></a>H35 | `tests/acceptance/ram_model.py --json` | PASS | B03 B23 B28 D03 |
| <a id="h36"></a>H36 | `tests/acceptance/calendar_model.py --json` | PASS | B18 B19 B23 D03 |
| <a id="h37"></a>H37 | `tests/acceptance/meter_model.py --json` | PASS | B16 B18 B19 D03 |
| <a id="h38"></a>H38 | `tests/acceptance/dma_model.py --glue --json` | PASS | A24 B10 B31 D03 |
| <a id="h39"></a>H39 | `tests/host/all_examples.py --stm32 --temporary` | PASS | A37 A41 A42 A57 |
| <a id="h40"></a>H40 | `tests/host/starters.py --build` | PASS | A41 |
| <a id="h41"></a>H41 | `scripts/check-review.py --records-only --assurance` | PASS | D09 D10 D13 |
| <a id="h42"></a>H42 | `tests/acceptance/replay.py --json` | PASS | B38 |
| <a id="h43"></a>H43 | `tests/host/adc.py --matrix` | PASS | A25 A47 B13d C09 |
| <a id="h44"></a>H44 | `tests/host/packages.py --matrix` | PASS | A19 B08 E03 |
| <a id="h45"></a>H45 | `tests/host/device_grants.py --matrix` | PASS | A18 A20 A24 A27 B04 B05 B09 B10 B11 B13a B13f B13g B31 B35 B49 |
| <a id="h46"></a>H46 | `tests/host/timer_control.py --matrix` | PASS | A26 A43 B13e |
| <a id="h47"></a>H47 | `tests/host/sd_read.py` | PASS | A29 B13h |
| <a id="h48"></a>H48 | `tests/host/guard_profiles.py` | PASS | A06 A07 B01 B02 B03 B27 B28 B29 B32 B34 |
| <a id="h49"></a>H49 | `tests/host/frames.py` | PASS | A02 A13 B01 B02 B03 |
| <a id="h50"></a>H50 | `tests/host/ipc_matrix.py` | PASS | A11 A12 A13 A43 B22 C10 |
| <a id="h51"></a>H51 | `tests/host/byte_ipc.py` | PASS | A11 A12 A13 A14 A15 A16 A17 B06 B22 |
| <a id="h52"></a>H52 | `tests/host/block_ipc.py` | PASS | A09 B22 B29 |
| <a id="h53"></a>H53 | `tests/host/event_ipc.py` | PASS | A09 A11 A12 A13 B06 B22 |
| <a id="h54"></a>H54 | `tests/host/service_matrix.py` | PASS | A31 A32 A33 A34 A43 C10 |
| <a id="h55"></a>H55 | `tests/host/realtime.py` | PASS | A05 B20 C05 C12 |
| <a id="h56"></a>H56 | `tests/host/latency.py` | PASS | A01 A02 A03 A04 C03 C05 C08 C11 |
| <a id="h57"></a>H57 | `tests/host/control.py` | PASS | A05 C05 C12 |
| <a id="h58"></a>H58 | `tests/host/ready_dynamic.py` | PASS | A01 A02 A03 A04 A08 |
| <a id="h59"></a>H59 | `tests/host/compact_profiles.py` | PASS | A01 A04 A43 C10 |
| <a id="h60"></a>H60 | `tests/host/job_sampling.py --matrix` | PASS | A05 A43 C05 C12 |
| <a id="h61"></a>H61 | `tests/host/observer.py --matrix` | PASS | A31 A32 A33 A34 |
| <a id="h62"></a>H62 | `tests/host/partition_trace.py --check` | PASS | A05 C05 C12 |
| <a id="h63"></a>H63 | `tests/host/partition_trace.py --matrix` | PASS | A05 C05 C12 |
| <a id="h64"></a>H64 | `tests/host/self_test.py` | PASS | A06 A07 B27 B28 B29 B32 |
| <a id="n01"></a>N01 | `node tests/host/studio.cjs --budget-trace` | PASS | A38 A39 |
| <a id="n02"></a>N02 | `node tests/host/studio.cjs --code` | PASS | A38 A39 |
| <a id="n03"></a>N03 | `node tests/host/studio.cjs --cortex-m` | PASS | A38 A39 |
| <a id="n04"></a>N04 | `node tests/host/studio.cjs --impact` | PASS | A38 A39 |
| <a id="n05"></a>N05 | `node tests/host/studio.cjs --port-check` | PASS | A38 A39 |
| <a id="n06"></a>N06 | `node tests/host/studio.cjs --ports --devices` | PASS | A38 A39 |
| <a id="n07"></a>N07 | `tests/acceptance/coverage_c.py --check` | PASS | D05 D06 D07 D08 D11 |
| <a id="n08"></a>N08 | `tests/acceptance/demos_live.py` | PASS | A52 B47 |
| <a id="n09"></a>N09 | `tests/acceptance/demos_live.py --case display_demo` | PASS | A22a |
| <a id="n10"></a>N10 | `tests/acceptance/demos_live.py --case media` | PASS | A53 A54 B48 |
| <a id="n11"></a>N11 | `tests/acceptance/demos_live.py --case scratch` | PASS | A22b A58 |
| <a id="n12"></a>N12 | `tests/acceptance/demos_live.py --case storage_demo` | PASS | A22b A58 |
| <a id="n13"></a>N13 | `tests/acceptance/history.py --previous` | PASS | D09 D10 D13 |
| <a id="n14"></a>N14 | `tests/acceptance/measured.py --check` | PASS | C03 C08 C11 |
| <a id="n15"></a>N15 | `tests/acceptance/physical.py` | PASS | A50 A51 B15 B20 B46 |
| <a id="n16"></a>N16 | `tests/acceptance/physical.py --file tests/acceptance/validation/clock-m7.json` | PASS | A50 A51 B15 B20 B46 |
| <a id="n17"></a>N17 | `tests/acceptance/protection_runs.py --check --negative` | PASS | B16 B17 B18 B19 B23 C01 |
| <a id="n18"></a>N18 | `tests/host/build_routes.py` | PASS | D01 D12 |
| <a id="n19"></a>N19 | `tests/host/clock_tree.py --elf` | PASS | A50 A51 B15 B20 B46 |
| <a id="n20"></a>N20 | `tests/host/demo_io.py` | PASS | A22a A22b A58 |
| <a id="n21"></a>N21 | `tests/host/ioc_roundtrip.py` | PASS | A40 A55 |
| <a id="n22"></a>N22 | `tests/host/kit.py` | PASS | D01 D12 |
| <a id="n23"></a>N23 | `tests/host/service_io.py --integration` | PASS | A52 A53 A54 B47 B48 D05 D06 D07 D08 D11 |
| <a id="n24"></a>N24 | `tests/host/source_editor.py` | PASS | A37 A41 A42 A57 |
| <a id="n25"></a>N25 | `tests/host/vendor.py` | PASS | A56 |
| <a id="n26"></a>N26 | `cargo fmt --all -- --check` | PASS | D05 D06 D07 D08 D11 |
| <a id="n27"></a>N27 | `tests/acceptance/controller_case.py --negative` | PASS | A26 A27 B13e B13g |
| <a id="n28"></a>N28 | `tests/acceptance/dma_cache.py --negative` | PASS | B49 |
| <a id="n29"></a>N29 | `tests/acceptance/retirement.py` | PASS | A18 A20 A26 A27 B04 B05 B09 B13e B13f B13g |
