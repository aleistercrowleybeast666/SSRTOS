# 三板制品与实测对应表

[当前验收](MATRIX.md) · [资源与测量](MEASUREMENTS.md) · [保护与恢复](PROTECTED_RUNS.md) · [原始输入](../../tests/acceptance/validation/reference-builds.json) · [当前制品差异](../../tests/acceptance/validation/device-builds.json)

本轮核查 137 个不同构建配置。SDK 输入基线 `1a7123b11afa`，原 104 项台架清单 `ab6e3897ab98`。两版中 4 项的工程输入、工具、归一化命令、配置、资源、内核摘要及 ELF 一致。原工况中 102 项采用本轮上板记录，2 项按相同制品复用，FAIL 0 项，UNKNOWN 0 项。

控制器修复后，对原制品表和另两份 H743 缓存配置共 139 项进行重建。125 项的 ELF、BIN、HEX、资源和规范化命令未变。12 项含独占内部定时器，另有两项 F407 分步通信的 BIN 仅改变了 `driver.rs` 源位置行号 253→249。14 项均[重新烧录并核对](../../tests/acceptance/validation/device-reruns.json)。三份新增[故障恢复镜像](DEVICE_RECOVERY.md)另列，未计入原表。以 `python tests/acceptance/revision.py --check --negative` 核对基线、SDK 差异、制品变化及重测。[观测异常和恢复到 Standard 的记录](../../tests/acceptance/validation/device-observations.json)单独留存。

每个单元的前两列为编程 Flash 和加载或预留 RAM 字节，括号为相对原构建的增量。受测对象是表中列出的具体镜像。同一份应用换系统配置、编译器、时钟或内存布局均需重新分析。首列名称包含板卡代号和实际台架用例。链接指向采样文件，完整 SHA-256、工具与命令归一化摘要在上方清单中。

原观察没有 HEX/BIN 摘要，复用限于相同 ELF 已验证加载内容。对于本轮早期制品，当前 SDK 重新生成后还核对 HEX、BIN、时钟计划、Lean 配置计数与编译命令。不同阶段的 SDK 输入摘要保留原值。相同制品可复用对应的运行观察，不能据此复用其他源码审查或证明。

## 原 104 项

| 板与工况 | 模式 | Flash B | RAM B | ELF 前缀 | 观察 |
| --- | --- | ---: | ---: | --- | --- |
| f407ve-access | Protected | 66898 (+32) | 67120 (+0) | `22536caf03b0` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-access | Protected | 66978 (+32) | 67120 (+0) | `073b8ba347a7` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-access | Protected | 68482 (+32) | 67120 (+0) | `c0ebdf739045` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-adc | Standard | 13709 (+0) | 25424 (+0) | `eeaf07fc9206` | [PASS adc-f407](../../tests/acceptance/validation/adc-f407.json) |
| g474rc-adc | Standard | 13925 (+0) | 25424 (+0) | `664fb2bba2d3` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-adc | Standard | 14349 (+0) | 25424 (+0) | `865efb474002` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-adc_trace | Protected | 88282 (+1528) | 67120 (+0) | `90061c25bed3` | [PASS device-reruns](../../tests/acceptance/validation/device-reruns.json) |
| g474rc-adc_trace | Protected | 88806 (+1544) | 67120 (+0) | `06c53e93ba96` | [PASS device-reruns](../../tests/acceptance/validation/device-reruns.json) |
| h743zi-adc_trace | Protected | 91326 (+1640) | 67120 (+0) | `0c321d27aa23` | [PASS device-reruns](../../tests/acceptance/validation/device-reruns.json) |
| f407ve-adc_window | Protected | 86326 (+1536) | 50640 (+0) | `852ad94d5564` | [PASS device-reruns](../../tests/acceptance/validation/device-reruns.json) |
| g474rc-adc_window | Protected | 86842 (+1536) | 50640 (+0) | `db5875d669e1` | [PASS device-reruns](../../tests/acceptance/validation/device-reruns.json) |
| h743zi-adc_window | Protected | 89338 (+1632) | 50640 (+0) | `88f93f3cb2ab` | [PASS device-reruns](../../tests/acceptance/validation/device-reruns.json) |
| f407ve-blocks | Standard | 22369 (+0) | 25472 (+0) | `64e56b902a54` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-blocks | Standard | 22449 (+0) | 25472 (+0) | `335e740fc08e` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-blocks | Standard | 22889 (+0) | 25472 (+0) | `8495140db6a5` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-boot | Standard | 5728 (+0) | 5544 (+0) | `87f061e0ffba` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-boot | Standard | 5808 (+0) | 5544 (+0) | `7dbd6721f696` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-boot | Standard | 6028 (+0) | 5544 (+0) | `b76b73a643aa` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-compact | Standard | 3744 (+0) | 8152 (+0) | `a1741a11bd0d` | [PASS R1/D7](../../tests/acceptance/checkpoints/D7.json) |
| g474rc-compact | Standard | 3824 (+0) | 8152 (+0) | `8e069e800ca5` | [PASS R1/D7](../../tests/acceptance/checkpoints/D7.json) |
| h743zi-compact | Standard | 4588 (+0) | 8152 (+0) | `f2b84adf4426` | [PASS cycles](../../tests/acceptance/validation/cycles.json) |
| f407ve-control_loop | Standard | 19617 (+0) | 28696 (+0) | `675989acd7b3` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-control_loop | Standard | 19697 (+0) | 28696 (+0) | `41c54d794243` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-control_loop | Standard | 20037 (+0) | 28696 (+0) | `ba5895faed60` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-core | Standard | 9936 (+0) | 8712 (+0) | `9e4589735b84` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-core | Standard | 10016 (+0) | 8712 (+0) | `738258eda3cf` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-core | Standard | 10320 (+0) | 8712 (+0) | `b0c2158f0c3c` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-device | Protected | 73554 (+48) | 67008 (+0) | `af9f70e12c85` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-device | Protected | 73878 (+48) | 67008 (+0) | `ea12a1191317` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-device | Protected | 75966 (+56) | 67008 (+0) | `b228c7f444a3` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-dma | Standard | 16301 (+0) | 25496 (+0) | `7c892a55033f` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-dma | Standard | 16341 (+0) | 25496 (+0) | `7ec8a8424e22` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-dma | Standard | 17677 (+0) | 25504 (+0) | `6adaf2fa40d7` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-dma_recovery | Protected | 87182 (+64) | 50552 (+0) | `a8baced14698` | [PASS guard-core](../../tests/acceptance/validation/guard-core.json) |
| g474rc-dma_recovery | Protected | 87314 (+56) | 50552 (+0) | `164201babbb6` | [PASS guard-core](../../tests/acceptance/validation/guard-core.json) |
| h743zi-dma_recovery | Protected | 93534 (+80) | 50560 (+0) | `e0b95d647154` | [PASS guard-core](../../tests/acceptance/validation/guard-core.json) |
| f407ve-events | Standard | 10700 (+0) | 9264 (+0) | `b6bbaf36f83b` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-events | Standard | 10780 (+0) | 9264 (+0) | `b5559007a62c` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-events | Standard | 11052 (+0) | 9264 (+0) | `b7e119d1a85a` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-fdcan | Standard | 9980 (+0) | 7648 (+0) | `f04649f034f1` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-fdcan | Standard | 10472 (+0) | 7648 (+0) | `fd62e0f86db0` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-firmware_check | Standard | 72261 (+0) | 49952 (+0) | `b4c4af60ba89` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-firmware_check | Standard | 72333 (+0) | 49952 (+0) | `800832c0bde7` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-firmware_check | Standard | 72653 (+0) | 49952 (+0) | `018acc9ccd34` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-frames | Standard | 13780 (+0) | 8760 (+0) | `c04063bb5839` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-frames | Standard | 13860 (+0) | 8760 (+0) | `69eef5932222` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-frames | Standard | 14088 (+0) | 8760 (+0) | `e9fd43bc364d` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-io_trace | Protected | 105806 (+64) | 67352 (+0) | `e9c5328f06bf` | [PASS device-reruns](../../tests/acceptance/validation/device-reruns.json) |
| g474rc-io_trace | Protected | 94266 (+56) | 67184 (+0) | `f3ed3c937c14` | [PASS guard-io](../../tests/acceptance/validation/guard-io.json) |
| h743zi-io_trace | Protected | 100614 (+80) | 67192 (+0) | `55822babb710` | [PASS guard-io](../../tests/acceptance/validation/guard-io.json) |
| f407ve-jobs | Standard | 15297 (+0) | 28496 (+0) | `6df33c17901b` | [PASS cycles](../../tests/acceptance/validation/cycles.json) |
| g474rc-jobs | Standard | 15393 (+0) | 28496 (+0) | `ebed8bcfe13b` | [PASS cycles](../../tests/acceptance/validation/cycles.json) |
| h743zi-jobs | Standard | 15777 (+0) | 28496 (+0) | `743aac5391ce` | [PASS cycles](../../tests/acceptance/validation/cycles.json) |
| f407ve-latency | Standard | 3664 (+0) | 10712 (+0) | `9306c52dd841` | [PASS cycles](../../tests/acceptance/validation/cycles.json) |
| g474rc-latency | Standard | 3744 (+0) | 10712 (+0) | `7d9ea48fa102` | [PASS cycles](../../tests/acceptance/validation/cycles.json) |
| h743zi-latency | Standard | 4500 (+0) | 10712 (+0) | `13c950f21ce1` | [PASS cycles](../../tests/acceptance/validation/cycles.json) |
| f407ve-lifecycle | Protected | 66262 (+32) | 50416 (+0) | `7a17bb798c19` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-lifecycle | Protected | 66342 (+32) | 50416 (+0) | `6e73ac533062` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-lifecycle | Protected | 67846 (+32) | 50416 (+0) | `5678b851eaeb` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-lock_recovery | Protected | 78402 (+24) | 67336 (+0) | `0bca01f16cba` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-lock_recovery | Protected | 78482 (+24) | 67336 (+0) | `710e94f0fc9b` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-lock_recovery | Protected | 80154 (+32) | 67336 (+0) | `6493bc85f043` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-lock_trace | Protected | 80354 (+24) | 83816 (+0) | `ab77fda4a619` | [PASS guard-core](../../tests/acceptance/validation/guard-core.json) |
| g474rc-lock_trace | Protected | 80434 (+24) | 83816 (+0) | `c3c0553e8e63` | [PASS guard-core](../../tests/acceptance/validation/guard-core.json) |
| h743zi-lock_trace | Protected | 82146 (+32) | 83816 (+0) | `1115d640a70d` | [PASS guard-core](../../tests/acceptance/validation/guard-core.json) |
| f407ve-memory | Protected | 70402 (+32) | 116704 (+0) | `9ae02c62a7d4` | [PASS guard-core](../../tests/acceptance/validation/guard-core.json) |
| g474rc-memory | Protected | 70482 (+32) | 67552 (+0) | `28765593fed7` | [PASS guard-core](../../tests/acceptance/validation/guard-core.json) |
| h743zi-memory | Protected | 71994 (+32) | 116704 (+0) | `5c0c5548609e` | [PASS guard-core](../../tests/acceptance/validation/guard-core.json) |
| f407ve-observer | Standard | 17641 (+0) | 38872 (+0) | `77b05fdda40f` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-observer | Standard | 17721 (+0) | 38872 (+0) | `212bd97c7d47` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-observer | Standard | 18217 (+0) | 38872 (+0) | `99f2bbb730c8` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-partition | Standard | 15753 (+0) | 62584 (+0) | `f4ab368b046e` | [PASS cycles](../../tests/acceptance/validation/cycles.json) |
| g474rc-partition | Standard | 15833 (+0) | 62584 (+0) | `5117260cd38f` | [PASS cycles](../../tests/acceptance/validation/cycles.json) |
| h743zi-partition | Standard | 16193 (+0) | 62584 (+0) | `32a04959bb69` | [PASS cycles](../../tests/acceptance/validation/cycles.json) |
| f407ve-quota | Protected | 57718 (+24) | 83496 (+0) | `3d213abad939` | [PASS clock-m4](../../tests/acceptance/validation/clock-m4.json) |
| g474rc-quota | Protected | 57798 (+24) | 83496 (+0) | `0983a61dad50` | [PASS clock-m4](../../tests/acceptance/validation/clock-m4.json) |
| h743zi-quota | Protected | 59078 (+32) | 83496 (+0) | `ade8a71555dd` | [PASS clock-m7](../../tests/acceptance/validation/clock-m7.json) |
| f407ve-realtime | Standard | 14233 (+0) | 25560 (+0) | `8c9aa8f0992b` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-realtime | Standard | 14329 (+0) | 25560 (+0) | `4ffee417b379` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-realtime | Standard | 14729 (+0) | 25560 (+0) | `950cbbfad405` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-records | Protected | 80142 (+24) | 67440 (+0) | `9c58f14ca003` | [PASS guard-core](../../tests/acceptance/validation/guard-core.json) |
| g474rc-records | Protected | 80222 (+24) | 67440 (+0) | `5ac35429f326` | [PASS guard-core](../../tests/acceptance/validation/guard-core.json) |
| h743zi-records | Protected | 81974 (+32) | 67440 (+0) | `783e91b299bb` | [PASS guard-core](../../tests/acceptance/validation/guard-core.json) |
| f407ve-recovery | Protected | 76978 (+32) | 67056 (+0) | `e85e673bf0fa` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-recovery | Protected | 77058 (+32) | 67056 (+0) | `b6bd59e110ae` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-recovery | Protected | 78762 (+32) | 67056 (+0) | `1935df471c76` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-service_load | Standard | 76173 (+0) | 87080 (+0) | `714b48bfd27a` | [PASS cycles](../../tests/acceptance/validation/cycles.json) |
| g474rc-service_load | Standard | 76253 (+0) | 87080 (+0) | `ec20673d4fbc` | [PASS cycles](../../tests/acceptance/validation/cycles.json) |
| h743zi-service_load | Standard | 76701 (+0) | 87080 (+0) | `9d9b7c8f7a1e` | [PASS cycles](../../tests/acceptance/validation/cycles.json) |
| f407ve-services | Standard | 32993 (+0) | 43488 (+0) | `240f7f02fd26` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-services | Standard | 33073 (+0) | 43488 (+0) | `a65f0eaed014` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-services | Standard | 33689 (+0) | 43488 (+0) | `8def6d0775ca` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-stepped | Protected | 103818 (+64) | 50872 (+0) | `59fcff18658e` | [PASS device-reruns](../../tests/acceptance/validation/device-reruns.json) |
| g474rc-stepped | Protected | 92286 (+56) | 50704 (+0) | `920ab1dd652e` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-stepped | Protected | 98594 (+80) | 50712 (+0) | `e833deeaba57` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-telemetry | Standard | 63317 (+0) | 49952 (+0) | `2dd4f585ce54` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-telemetry | Standard | 63397 (+0) | 49952 (+0) | `c5cc15d4444a` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-telemetry | Standard | 64013 (+0) | 49952 (+0) | `267cd186a63b` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| f407ve-timer | Standard | 19141 (+440) | 33736 (+0) | `f879e38b45cb` | [PASS device-reruns](../../tests/acceptance/validation/device-reruns.json) |
| g474rc-timer | Standard | 19237 (+448) | 33736 (+0) | `edc9db537418` | [PASS device-reruns](../../tests/acceptance/validation/device-reruns.json) |
| h743zi-timer | Standard | 19605 (+504) | 33736 (+0) | `d4e22d06668c` | [PASS device-reruns](../../tests/acceptance/validation/device-reruns.json) |
| f407ve-timing | Protected | 67530 (+24) | 100288 (+0) | `c6259245121e` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| g474rc-timing | Protected | 67610 (+24) | 67520 (+0) | `44c0897d1aed` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |
| h743zi-timing | Protected | 69106 (+32) | 100288 (+0) | `4634366200f1` | [PASS board-changes](../../tests/acceptance/validation/board-changes.json) |

## 其他配置、示例及外设


| 板与工况 | 模式 | Flash B | RAM B | ELF 前缀 | 观察 |
| --- | --- | ---: | ---: | --- | --- |
| f407ve-benchmark | Standard | 25505 | 61120 | `ea31031f94a8` | [PASS cycles](../../tests/acceptance/validation/cycles.json) |
| g474rc-benchmark | Standard | 25585 | 61120 | `f7c0648d28a1` | [PASS cycles](../../tests/acceptance/validation/cycles.json) |
| h743zi-benchmark | Standard | 25961 | 61120 | `fbd4c1b093e7` | [PASS cycles](../../tests/acceptance/validation/cycles.json) |
| f407ve-core-hsi | Standard | 9936 | 8712 | `750d6d96398c` | [PASS clock-m4](../../tests/acceptance/validation/clock-m4.json) |
| g474rc-core-hsi | Standard | 10016 | 8712 | `9fe547a0e191` | [PASS clock-m4](../../tests/acceptance/validation/clock-m4.json) |
| h743zi-core-hsi | Standard | 10320 | 8712 | `c4026b576276` | [PASS clock-m7](../../tests/acceptance/validation/clock-m7.json) |
| f407ve-core-pll | Standard | 10440 | 8712 | `4c7fbf64cf7e` | [PASS clock-m4](../../tests/acceptance/validation/clock-m4.json) |
| g474rc-core-pll | Standard | 10584 | 8712 | `fbaef6bb1b20` | [PASS clock-m4](../../tests/acceptance/validation/clock-m4.json) |
| h743zi-core-pll | Standard | 11000 | 8712 | `7fdba7ab68ba` | [PASS clock-m7](../../tests/acceptance/validation/clock-m7.json) |
| f407ve-display_demo | Standard | 14573 | 25400 | `8ded636589dc` | [PASS display_demo](../../tests/acceptance/validation/display_demo.json) |
| f407ve-multiboard | Protected | 75598 | 50968 | `cfaedffa1acf` | [PASS multiboard](../../tests/acceptance/validation/multiboard.json) |
| g474rc-multiboard | Protected | 75678 | 50968 | `03da60cf0423` | [PASS multiboard](../../tests/acceptance/validation/multiboard.json) |
| h743zi-multiboard | Protected | 77310 | 50968 | `04acc0e3608c` | [PASS multiboard](../../tests/acceptance/validation/multiboard.json) |
| h743zi-nor_after | Standard | 9668 | 8704 | `7e52ba5e1f3b` | [PASS nor-scratch](../../tests/acceptance/validation/nor-scratch.json) |
| h743zi-nor_before | Standard | 9668 | 8704 | `1eab6064977a` | [PASS nor-scratch](../../tests/acceptance/validation/nor-scratch.json) |
| h743zi-nor_cleanup | Standard | 10148 | 8704 | `750bfba741a0` | [PASS nor-scratch](../../tests/acceptance/validation/nor-scratch.json) |
| h743zi-nor_clear | Standard | 10612 | 16896 | `cb403c21eedf` | [PASS nor-littlefs](../../tests/acceptance/validation/nor-littlefs.json) |
| h743zi-nor_create | Standard | 24388 | 17672 | `97bad693e43f` | [PASS nor-littlefs](../../tests/acceptance/validation/nor-littlefs.json) |
| h743zi-nor_empty | Standard | 9748 | 16896 | `d0b9f7df137f` | [PASS nor-littlefs](../../tests/acceptance/validation/nor-littlefs.json) |
| h743zi-nor_map | Standard | 9644 | 8704 | `e7700a4974ea` | [PASS nor-littlefs](../../tests/acceptance/validation/nor-littlefs.json) |
| h743zi-nor_mount | Standard | 23420 | 17672 | `813f6aa65013` | [PASS nor-littlefs](../../tests/acceptance/validation/nor-littlefs.json) |
| h743zi-nor_program | Standard | 10180 | 8704 | `eeaa8481d101` | [PASS nor-scratch](../../tests/acceptance/validation/nor-scratch.json) |
| h743zi-nor_readback | Standard | 9668 | 8704 | `0bb8b9041fa4` | [PASS nor-scratch](../../tests/acceptance/validation/nor-scratch.json) |
| h743zi-nor_scan | Standard | 9708 | 8704 | `36d610d01bcd` | [PASS nor-scratch](../../tests/acceptance/validation/nor-scratch.json) |
| f407ve-quota-pll | Protected | 58518 | 83496 | `4c081793d3ba` | [PASS clock-m4](../../tests/acceptance/validation/clock-m4.json) |
| g474rc-quota-pll | Protected | 58662 | 83496 | `33c694a0e451` | [PASS clock-m4](../../tests/acceptance/validation/clock-m4.json) |
| h743zi-quota-pll | Protected | 60046 | 83496 | `2d882be103fc` | [PASS clock-m7](../../tests/acceptance/validation/clock-m7.json) |
| f407ve-ram_fatfs | Standard | 23456 | 87920 | `b391a1e72003` | [PASS media](../../tests/acceptance/validation/media.json) |
| f407ve-ram_littlefs | Standard | 30080 | 88256 | `b1482d53497b` | [PASS media](../../tests/acceptance/validation/media.json) |
| h743zi-storage_demo | Standard | 9684 | 8704 | `a010eaa21d99` | [PASS storage_demo](../../tests/acceptance/validation/storage_demo.json) |
| f407ve-timer-pll | Standard | 19645 | 33736 | `9c8912d0b01d` | [PASS device-reruns](../../tests/acceptance/validation/device-reruns.json) |
| g474rc-timer-pll | Standard | 19805 | 33736 | `72744b607726` | [PASS device-reruns](../../tests/acceptance/validation/device-reruns.json) |
| h743zi-timer-pll | Standard | 20285 | 33736 | `ebb06bb73e91` | [PASS device-reruns](../../tests/acceptance/validation/device-reruns.json) |

## 复核和适用条件

`python tests/acceptance/board_delta.py --check --negative` 只运行离线核对。另可用 `--project 工况名 工程目录` 在本地验证选定工程再比较。工程中的 .ss/build 必须来自当前 SDK。只有项目根、SDK 根允许规范化，文件、工具、参数、顺序、镜像、计费配置和工具运行库都需保留。

F407 与 G474 的 PLL 定时器初始镜像因 `arch/arm/driver.rs` 的源位置行号 110→112 各变化一个字节，当时换成[重烧记录](../../tests/acceptance/validation/clock-current.json)。[较早的 M4 记录](../../tests/acceptance/validation/clock-m4.json)原样保留。两者均由本轮控制器改动后的再次实测接替。物理观察限于各自的采样时段，计数回退、无效读数、外部链路、断电持久性和测量上界另行评价。
