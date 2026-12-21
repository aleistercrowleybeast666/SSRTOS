# 第三方依赖

以下条目来自锁文件、包清单和已安装的外部工具元数据。版本和许可名按上游声明记录。文件摘要与来源见[机器可读清单](dependencies.json)。版本变化后需重新生成。自研组件的使用条件由项目所有者决定。

## Rust 构建图

`cli` 包含命令行工具及独立复核器的正常依赖和构建依赖。`optional` 为启用所有应用扩展时的依赖。列表合并各目标条件，包括过程宏和构建工具。它不表示所有依赖都会链接进单份固件。默认内核不链接第三方 RTOS。二进制工具包的 `notices/cargo` 目录保留上游许可文件。
void 1.0.2 的 crate 只声明了 MIT。项目另行保存并校验[上游原文](https://github.com/reem/rust-void/blob/a6e061227f47ba8798b7e828ed0ac4e25382eb15/LICENSE-MIT)。

| 来源 | 版本 | 许可标识或文件 | 范围 |
|---|---|---|---|
| [bitflags](https://crates.io/crates/bitflags/1.3.2) | 1.3.2 | MIT/Apache-2.0 | optional |
| [block-buffer](https://crates.io/crates/block-buffer/0.10.4) | 0.10.4 | MIT OR Apache-2.0 | cli, optional |
| [byteorder](https://crates.io/crates/byteorder/1.5.1) | 1.5.1 | Unlicense OR MIT | optional |
| [cfg-if](https://crates.io/crates/cfg-if/1.0.5) | 1.0.5 | MIT OR Apache-2.0 | cli, optional |
| [cpufeatures](https://crates.io/crates/cpufeatures/0.2.17) | 0.2.17 | MIT OR Apache-2.0 | cli, optional |
| [crypto-common](https://crates.io/crates/crypto-common/0.1.7) | 0.1.7 | MIT OR Apache-2.0 | cli, optional |
| [curve25519-dalek](https://crates.io/crates/curve25519-dalek/4.1.3) | 4.1.3 | BSD-3-Clause | optional |
| [curve25519-dalek-derive](https://crates.io/crates/curve25519-dalek-derive/0.1.1) | 0.1.1 | MIT/Apache-2.0 | optional |
| [digest](https://crates.io/crates/digest/0.10.7) | 0.10.7 | MIT OR Apache-2.0 | cli, optional |
| [dyn-clone](https://crates.io/crates/dyn-clone/1.0.20) | 1.0.20 | MIT OR Apache-2.0 | cli |
| [ed25519](https://crates.io/crates/ed25519/2.2.3) | 2.2.3 | Apache-2.0 OR MIT | optional |
| [ed25519-dalek](https://crates.io/crates/ed25519-dalek/2.2.0) | 2.2.0 | BSD-3-Clause | optional |
| [embedded-hal](https://crates.io/crates/embedded-hal/0.2.7) | 0.2.7 | MIT OR Apache-2.0 | optional |
| [embedded-hal](https://crates.io/crates/embedded-hal/1.0.0) | 1.0.0 | MIT OR Apache-2.0 | optional |
| [embedded-io](https://crates.io/crates/embedded-io/0.6.1) | 0.6.1 | MIT OR Apache-2.0 | optional |
| [embedded-sdmmc](https://crates.io/crates/embedded-sdmmc/0.9.0) | 0.9.0 | MIT OR Apache-2.0 | optional |
| [equivalent](https://crates.io/crates/equivalent/1.0.3) | 1.0.3 | Apache-2.0 OR MIT | cli |
| [fiat-crypto](https://crates.io/crates/fiat-crypto/0.2.9) | 0.2.9 | MIT OR Apache-2.0 OR BSD-1-Clause | optional |
| [generic-array](https://crates.io/crates/generic-array/0.14.7) | 0.14.7 | MIT | cli, optional |
| [hash32](https://crates.io/crates/hash32/0.3.1) | 0.3.1 | MIT OR Apache-2.0 | optional |
| [hashbrown](https://crates.io/crates/hashbrown/0.17.2) | 0.17.2 | MIT OR Apache-2.0 | cli |
| [heapless](https://crates.io/crates/heapless/0.8.0) | 0.8.0 | MIT OR Apache-2.0 | optional |
| [heapless](https://crates.io/crates/heapless/0.9.4) | 0.9.4 | MIT OR Apache-2.0 | optional |
| [indexmap](https://crates.io/crates/indexmap/2.15.0) | 2.15.0 | Apache-2.0 OR MIT | cli |
| [itoa](https://crates.io/crates/itoa/1.0.19) | 1.0.19 | MIT OR Apache-2.0 | cli |
| [libc](https://crates.io/crates/libc/0.2.191) | 0.2.191 | MIT OR Apache-2.0 | cli, optional |
| [managed](https://crates.io/crates/managed/0.8.0) | 0.8.0 | 0BSD | optional |
| [memchr](https://crates.io/crates/memchr/2.8.4) | 2.8.4 | Unlicense OR MIT | cli |
| [nb](https://crates.io/crates/nb/0.1.3) | 0.1.3 | MIT OR Apache-2.0 | optional |
| [nb](https://crates.io/crates/nb/1.1.0) | 1.1.0 | MIT OR Apache-2.0 | optional |
| [object](https://crates.io/crates/object/0.37.3) | 0.37.3 | Apache-2.0 OR MIT | cli |
| [portable-atomic](https://crates.io/crates/portable-atomic/1.15.0) | 1.15.0 | Apache-2.0 OR MIT | optional |
| [proc-macro2](https://crates.io/crates/proc-macro2/1.0.107) | 1.0.107 | MIT OR Apache-2.0 | cli, optional |
| [quote](https://crates.io/crates/quote/1.0.47) | 1.0.47 | MIT OR Apache-2.0 | cli, optional |
| [rustc_version](https://crates.io/crates/rustc_version/0.4.1) | 0.4.1 | MIT OR Apache-2.0 | optional |
| [schemars](https://crates.io/crates/schemars/0.8.22) | 0.8.22 | MIT | cli |
| [schemars_derive](https://crates.io/crates/schemars_derive/0.8.22) | 0.8.22 | MIT | cli |
| [semver](https://crates.io/crates/semver/1.0.28) | 1.0.28 | MIT OR Apache-2.0 | optional |
| [serde](https://crates.io/crates/serde/1.0.230) | 1.0.230 | MIT OR Apache-2.0 | cli |
| [serde_core](https://crates.io/crates/serde_core/1.0.230) | 1.0.230 | MIT OR Apache-2.0 | cli |
| [serde_derive](https://crates.io/crates/serde_derive/1.0.230) | 1.0.230 | MIT OR Apache-2.0 | cli |
| [serde_derive_internals](https://crates.io/crates/serde_derive_internals/0.29.1) | 0.29.1 | MIT OR Apache-2.0 | cli |
| [serde_json](https://crates.io/crates/serde_json/1.0.157) | 1.0.157 | MIT OR Apache-2.0 | cli |
| [serde_spanned](https://crates.io/crates/serde_spanned/0.6.9) | 0.6.9 | MIT OR Apache-2.0 | cli |
| [sha2](https://crates.io/crates/sha2/0.10.9) | 0.10.9 | MIT OR Apache-2.0 | cli, optional |
| [signature](https://crates.io/crates/signature/2.2.0) | 2.2.0 | Apache-2.0 OR MIT | optional |
| [smoltcp](https://crates.io/crates/smoltcp/0.12.0) | 0.12.0 | 0BSD | optional |
| [stable_deref_trait](https://crates.io/crates/stable_deref_trait/1.2.1) | 1.2.1 | MIT OR Apache-2.0 | optional |
| [subtle](https://crates.io/crates/subtle/2.6.1) | 2.6.1 | BSD-3-Clause | optional |
| [syn](https://crates.io/crates/syn/2.0.119) | 2.0.119 | MIT OR Apache-2.0 | cli, optional |
| [syn](https://crates.io/crates/syn/3.0.10) | 3.0.10 | MIT OR Apache-2.0 | cli |
| [toml](https://crates.io/crates/toml/0.8.23) | 0.8.23 | MIT OR Apache-2.0 | cli |
| [toml_datetime](https://crates.io/crates/toml_datetime/0.6.11) | 0.6.11 | MIT OR Apache-2.0 | cli |
| [toml_edit](https://crates.io/crates/toml_edit/0.22.27) | 0.22.27 | MIT OR Apache-2.0 | cli |
| [toml_write](https://crates.io/crates/toml_write/0.1.2) | 0.1.2 | MIT OR Apache-2.0 | cli |
| [typenum](https://crates.io/crates/typenum/1.20.1) | 1.20.1 | MIT OR Apache-2.0 | cli, optional |
| [unicode-ident](https://crates.io/crates/unicode-ident/1.0.27) | 1.0.27 | (MIT OR Apache-2.0) AND Unicode-3.0 | cli, optional |
| [usb-device](https://crates.io/crates/usb-device/0.3.3) | 0.3.3 | MIT | optional |
| [usbd-serial](https://crates.io/crates/usbd-serial/0.2.2) | 0.2.2 | MIT | optional |
| [version_check](https://crates.io/crates/version_check/0.9.5) | 0.9.5 | MIT/Apache-2.0 | cli, optional |
| [void](https://crates.io/crates/void/1.0.2) | 1.0.2 | MIT | optional |
| [winnow](https://crates.io/crates/winnow/0.7.15) | 0.7.15 | MIT | cli |
| [zmij](https://crates.io/crates/zmij/1.0.23) | 1.0.23 | MIT | cli |

## 前端开发与测试

包含 npm 锁定的各平台可选构建器。包中不附带 node_modules。

| 来源 | 版本 | 许可标识或文件 | 范围 |
|---|---|---|---|
| [@esbuild/aix-ppc64](https://www.npmjs.com/package/@esbuild/aix-ppc64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/android-arm](https://www.npmjs.com/package/@esbuild/android-arm/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/android-arm64](https://www.npmjs.com/package/@esbuild/android-arm64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/android-x64](https://www.npmjs.com/package/@esbuild/android-x64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/darwin-arm64](https://www.npmjs.com/package/@esbuild/darwin-arm64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/darwin-x64](https://www.npmjs.com/package/@esbuild/darwin-x64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/freebsd-arm64](https://www.npmjs.com/package/@esbuild/freebsd-arm64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/freebsd-x64](https://www.npmjs.com/package/@esbuild/freebsd-x64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/linux-arm](https://www.npmjs.com/package/@esbuild/linux-arm/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/linux-arm64](https://www.npmjs.com/package/@esbuild/linux-arm64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/linux-ia32](https://www.npmjs.com/package/@esbuild/linux-ia32/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/linux-loong64](https://www.npmjs.com/package/@esbuild/linux-loong64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/linux-mips64el](https://www.npmjs.com/package/@esbuild/linux-mips64el/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/linux-ppc64](https://www.npmjs.com/package/@esbuild/linux-ppc64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/linux-riscv64](https://www.npmjs.com/package/@esbuild/linux-riscv64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/linux-s390x](https://www.npmjs.com/package/@esbuild/linux-s390x/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/linux-x64](https://www.npmjs.com/package/@esbuild/linux-x64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/netbsd-arm64](https://www.npmjs.com/package/@esbuild/netbsd-arm64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/netbsd-x64](https://www.npmjs.com/package/@esbuild/netbsd-x64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/openbsd-arm64](https://www.npmjs.com/package/@esbuild/openbsd-arm64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/openbsd-x64](https://www.npmjs.com/package/@esbuild/openbsd-x64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/openharmony-arm64](https://www.npmjs.com/package/@esbuild/openharmony-arm64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/sunos-x64](https://www.npmjs.com/package/@esbuild/sunos-x64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/win32-arm64](https://www.npmjs.com/package/@esbuild/win32-arm64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/win32-ia32](https://www.npmjs.com/package/@esbuild/win32-ia32/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@esbuild/win32-x64](https://www.npmjs.com/package/@esbuild/win32-x64/v/0.25.12) | 0.25.12 | MIT | 传递或平台可选 |
| [@types/node](https://www.npmjs.com/package/@types/node/v/22.18.6) | 22.18.6 | MIT | 直接 |
| [@types/vscode](https://www.npmjs.com/package/@types/vscode/v/1.95.0) | 1.95.0 | MIT | 直接 |
| [esbuild](https://www.npmjs.com/package/esbuild/v/0.25.12) | 0.25.12 | MIT | 直接 |
| [playwright-core](https://www.npmjs.com/package/playwright-core/v/1.56.1) | 1.56.1 | Apache-2.0 | 直接 |
| [prettier](https://www.npmjs.com/package/prettier/v/3.6.2) | 3.6.2 | MIT | 直接 |
| [typescript](https://www.npmjs.com/package/typescript/v/5.9.3) | 5.9.3 | Apache-2.0 | 直接 |
| [undici-types](https://www.npmjs.com/package/undici-types/v/6.21.0) | 6.21.0 | MIT | 传递或平台可选 |

## 桌面运行组件

SSStudio 随附 WebView2 SDK 的运行库和两份上游声明，操作系统需提供 WebView2 Runtime。

| 来源 | 版本 | 许可标识或文件 | 范围 |
|---|---|---|---|
| [Microsoft.Web.WebView2](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3537.50) | 1.0.3537.50 | Microsoft WebView2 SDK LICENSE.txt / NOTICE.txt | SSStudio |

## 可选 ESP 镜像构建工具

CPython 3.14 x64 参考工具环境。包中不附带 Python 解释器及这些工具。

| 来源 | 版本 | 许可标识或文件 | 范围 |
|---|---|---|---|
| [bitstring](https://pypi.org/project/bitstring/5.0.0/) | 5.0.0 | MIT | ESP |
| [cffi](https://pypi.org/project/cffi/2.1.1/) | 2.1.1 | MIT-0 | ESP |
| [click](https://pypi.org/project/click/8.5.1/) | 8.5.1 | BSD-3-Clause | ESP |
| [colorama](https://pypi.org/project/colorama/0.4.6/) | 0.4.6 | BSD License | ESP |
| [cryptography](https://pypi.org/project/cryptography/51.0.1/) | 51.0.1 | Apache-2.0 OR BSD-3-Clause | ESP |
| [esptool](https://pypi.org/project/esptool/5.1.0/) | 5.1.0 | GPLv2+ | ESP |
| [intelhex](https://pypi.org/project/intelhex/2.3.0/) | 2.3.0 | BSD | ESP |
| [markdown-it-py](https://pypi.org/project/markdown-it-py/4.4.0/) | 4.4.0 | MIT License | ESP |
| [mdurl](https://pypi.org/project/mdurl/0.1.2/) | 0.1.2 | MIT License | ESP |
| [pycparser](https://pypi.org/project/pycparser/3.12/) | 3.12 | BSD-3-Clause | ESP |
| [Pygments](https://pypi.org/project/Pygments/2.21.0/) | 2.21.0 | BSD-2-Clause | ESP |
| [pyserial](https://pypi.org/project/pyserial/3.5/) | 3.5 | BSD | ESP |
| [PyYAML](https://pypi.org/project/PyYAML/6.0.5/) | 6.0.5 | MIT | ESP |
| [reedsolo](https://pypi.org/project/reedsolo/1.7.0/) | 1.7.0 | Public Domain | ESP |
| [rich](https://pypi.org/project/rich/15.0.0/) | 15.0.0 | MIT | ESP |
| [rich-click](https://pypi.org/project/rich-click/1.9.9/) | 1.9.9 | MIT License | ESP |
| [tibs](https://pypi.org/project/tibs/2.0.2/) | 2.0.2 | MIT License | ESP |

## 源码复核工具

仅供主机源码分析。已按 [Windows CPython 3.14 x64 锁文件](../tests/assurance/requirements-win.lock) 核对 PyPI wheel 摘要。跨平台版本见[依赖声明](../tests/assurance/requirements.txt)。这些工具不链接进固件。

| 来源 | 版本 | 许可标识或文件 | 范围 |
|---|---|---|---|
| [tree-sitter-c](https://pypi.org/project/tree-sitter-c/0.24.2/) | 0.24.2 | MIT | 源码复核 |
| [tree-sitter-rust](https://pypi.org/project/tree-sitter-rust/0.24.2/) | 0.24.2 | MIT | 源码复核 |
| [tree-sitter](https://pypi.org/project/tree-sitter/0.27.0/) | 0.27.0 | MIT | 源码复核 |

## 可选文件系统输入

本地显式提供的 FatFs R0.12c（STM32CubeH7 1.12.1，ChaN 模块许可）和 littlefs 2.11.2（BSD-3-Clause）不随 SDK 分发，仅在选用相应工程时编入固件。见[范围与许可](../community/storage/README.md)和[逐文件固定摘要](../tests/hardware/media_fixture.py)。

## 复核

运行 `python scripts/dependencies.py --check`，从本地 Cargo 缓存和锁文件重算。更新 ESP 环境时向 `--esp-site` 传入 esptool 环境的 `Lib/site-packages`，以重新读取分发包元数据。需要联网准备的 Cargo 包可预先运行 `cargo fetch --locked`。

交叉工具链、操作系统、QEMU、Lean、调试器和编辑器独立安装。版本和准备方式见[入门](../README.md)、[移植](PORTING.md)、[多核与 ESP](MULTICORE.md)及[测试报告](TEST_REPORT.md)。Lean 项目使用工具链的标准库，未配置第三方 Lake 包。
