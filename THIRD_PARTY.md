# SSRTOS upstream components and reuse

The MIT license in `LICENSE` covers original SSRTOS work. Copyright (c) 2026 SSRTOS Contributors.
It does not replace third-party terms or select a license for your own application. Keep the SSRTOS copyright
and permission notice in copies or substantial portions. Review the licenses of the components you actually
ship, including your toolchain runtime, vendor files, filesystem and application libraries.

| Component | Distribution and notices |
| --- | --- |
| Rust dependencies | The SDK lockfile and `docs/dependencies.json` identify the source, version, checksum and declared license of each external package. Windows binaries carry `notices/cargo/` and `notices/rust/`. The inventory includes development and optional dependencies. It is not a claim that all are linked into every image. |
| Rust runtime | Preserve applicable notices for the actual library build. The matching toolchain notices are in `notices/rust/` in Windows kits. Toolchains themselves are separate. |
| void and unicode-ident | Preserve the pinned upstream MIT notice for void 1.0.2 and the Unicode notice for unicode-ident alongside the applicable license. See `docs/DEPENDENCIES.md`. |
| WebView2 SDK | The Windows desktop kit includes the loader, two .NET assemblies and Microsoft's original `dist/WebView2-LICENSE.txt` and `dist/WebView2-NOTICE.txt`. They are not required by the project firmware. The WebView2 Runtime is installed separately. |
| esbuild | Generated helpers in the desktop and extension bundles use the notice under `docs/licenses/esbuild-0.25.12/LICENSE`. The extension also embeds it in `extension/LICENSE.txt`. |
| Optional components | VS Code, Cube packages, upstream FatFs and littlefs, probe software, runtimes, compilers and device data supplied by the integrator are not redistributed here. Their own licenses apply. |

The MAX6675 and TMP102 example packages from the earlier development tree and their dependent files
are excluded from distribution due to unresolved permissions. `docs/withheld.json` lists original digests.
Historical measurements are retained as records only. The SPI loopback example is original SSRTOS code.

License permissions and verification are independent. Changes to source, configuration, toolchain or hardware
require an impact review before reusing a reported result. MIT does not require publishing your own application.
