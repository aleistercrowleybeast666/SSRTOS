param(
    [ValidateSet('qemu-riscv32','qemu-xtensa','rust','xtensa-esp-elf','riscv32-esp-elf','esptool')]
    [string[]]$Packages = @('qemu-riscv32','qemu-xtensa','rust','xtensa-esp-elf','riscv32-esp-elf','esptool')
)
# x86_64 Windows. SDK-local process environment only. The tool cache and
# extracted distributions live next to existing cross compilers on D:.
. (Join-Path $PSScriptRoot 'env.ps1')
$ErrorActionPreference='Stop'
$Destination = Join-Path $ToolRoot 'Espressif'
$RustUrl = 'https://github.com/esp-rs/rust-build/releases/download/v1.100.0.0'
$QemuUrl = 'https://github.com/espressif/qemu/releases/download/esp-develop-9.2.2-20250817'
$GccUrl = 'https://github.com/espressif/crosstool-NG/releases/download/esp-14.2.0_20251107'
$Assets = @{
    'rust' = @("$RustUrl/rust-1.100.0.0-x86_64-pc-windows-msvc.zip",'1299e2399e0eb6d2199c2c7318beac308b8b031137fdd0530b23cabe5d312a37','rust-1.100.0.0',1,'bin/rustc.exe')
    'qemu-riscv32' = @("$QemuUrl/qemu-riscv32-softmmu-esp_develop_9.2.2_20250817-x86_64-w64-mingw32.tar.xz",'9474015f24d27acb7516955ec932e5307226bd9d6652cdc870793ed36010ab73','qemu-riscv32-9.2.2_20250817',1,'bin/qemu-system-riscv32.exe')
    'qemu-xtensa' = @("$QemuUrl/qemu-xtensa-softmmu-esp_develop_9.2.2_20250817-x86_64-w64-mingw32.tar.xz",'ef550b912726997f3c1ff4a4fb13c1569e2b692efdc5c9f9c3c926a8f7c540fa','qemu-xtensa-9.2.2_20250817',1,'bin/qemu-system-xtensa.exe')
    'xtensa-esp-elf' = @("$GccUrl/xtensa-esp-elf-14.2.0_20251107-x86_64-w64-mingw32.zip",'b0de5062da2f05d1773d1537421134e2a7517bd74a06c3b5763b07f94e38bece','xtensa-esp-elf-14.2.0_20251107',1,'bin/xtensa-esp-elf-gcc.exe')
    'riscv32-esp-elf' = @("$GccUrl/riscv32-esp-elf-14.2.0_20251107-x86_64-w64-mingw32.zip",'373abecd1cdfd480b09b8659e319e636064f99fec46f635a05c5413e5f009c05','riscv32-esp-elf-14.2.0_20251107',1,'bin/riscv32-esp-elf-gcc.exe')
}
[IO.Directory]::CreateDirectory($Cache) | Out-Null
foreach ($package in $Packages) {
    if ($package -eq 'esptool') {continue}
    $url,$sha,$folder,$strip,$check = $Assets[$package]
    $archive=Join-Path $Cache ([IO.Path]::GetFileName($url))
    $target=Join-Path $Destination $folder
    $marker=Join-Path $target ".$package.sha256"
    $expected=Join-Path $target $check
    if ((Test-Path -LiteralPath $marker) -and (Get-Content -LiteralPath $marker -Raw).Trim() -eq $sha -and (Test-Path -LiteralPath $expected)) {
        Write-Output "Found $expected"
        continue
    }
    if (Test-Path -LiteralPath $expected) {throw "Refusing to replace existing unmanaged $expected"}
    if (-not (Test-Path -LiteralPath $archive)) {
        curl.exe --proto '=https' --proto-redir '=https' -fsSL --retry 3 --connect-timeout 25 --max-time 1800 --output "$archive.partial" "$url"
        if ($LASTEXITCODE -ne 0) {throw "Download failed for $package"}
        if ((Get-FileHash -LiteralPath "$archive.partial").Hash -ne $sha) {throw "Invalid SHA-256 for $package"}
        Move-Item -LiteralPath "$archive.partial" -Destination $archive
    }
    if ((Get-FileHash -LiteralPath $archive).Hash -ne $sha) {throw "Invalid SHA-256 for $archive"}
    [IO.Directory]::CreateDirectory($target) | Out-Null
    tar.exe -xf $archive -C $target --strip-components $strip
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $expected)) {throw "Extraction failed for $package"}
    [IO.File]::WriteAllText($marker,$sha)
    Write-Output "Verified and installed $package in $target"
}
if ($Packages -contains 'esptool') {
    $env:PIP_CACHE_DIR = Join-Path $Cache 'pip'
    $env:PIP_DISABLE_PIP_VERSION_CHECK = '1'
    $venv = Join-Path $Destination 'esptool'
    $python = Join-Path $venv 'Scripts\python.exe'
    if (-not (Test-Path $python)) {
        python -c "import struct, sys; sys.exit(0 if sys.version_info[:2] == (3,14) and struct.calcsize('P') == 8 else 1)"
        if ($LASTEXITCODE -ne 0) {throw 'Use CPython 3.14 x86_64 to install the pinned esptool packages'}
        python -m venv "$venv"
        if ($LASTEXITCODE -ne 0) {throw 'Cannot initialize esptool venv'}
    }
    & $python -m pip install -q --require-hashes -r "$PSScriptRoot\requirements-esp.txt"
    if ($LASTEXITCODE -ne 0) {throw 'Failed to install esptool'}
    & $python -m pip check
    if ($LASTEXITCODE -ne 0) {throw 'Inconsistent esptool packages'}
    & "$venv\Scripts\esptool.exe" version
    if ($LASTEXITCODE -ne 0) {throw 'esptool self check failed'}
}
if ($Packages -contains 'rust') {
    $ErrorActionPreference='Stop'
    $espRoot = Join-Path $ToolRoot 'Espressif'
    $xtRust = Join-Path $espRoot 'rust-1.100.0.0'
    $compiler = Join-Path $xtRust 'bin\rustc.exe'
    $source = Join-Path $xtRust 'lib\rustlib\src\rust\library'
    $sysroot = Join-Path $espRoot 'sysroot-1.100.0.0'
    $triple='xtensa-esp32s3-none-elf'
    $libs = Join-Path $sysroot "lib\rustlib\$triple\lib"
    [IO.Directory]::CreateDirectory($libs) | Out-Null
    $settings = @("--target=$triple","--sysroot=$sysroot",'--edition=2024','--crate-type=rlib','-Cpanic=abort','-Copt-level=s','-Ccodegen-units=1','-Zforce-unstable-if-unmarked','--cap-lints=allow')
    & $compiler @settings --crate-name core "$source\core\src\lib.rs" -o "$libs\libcore.rlib"
    if ($LASTEXITCODE -ne 0) {throw 'Failed to cross-compile core'}
    & $compiler @settings --crate-name compiler_builtins "$source\compiler-builtins\compiler-builtins\src\lib.rs" --extern "core=$libs\libcore.rlib" --cfg 'feature="compiler-builtins"' --cfg 'feature="unmangled-names"' --cfg 'feature="mem"' --cfg 'feature="arch"' -o "$libs\libcompiler_builtins.rlib"
    if ($LASTEXITCODE -ne 0) {throw 'Failed to cross-compile compiler_builtins'}
    Write-Output "Ready for $triple in $sysroot"
}
