# Optional host-only instrumentation. Does not select a different firmware compiler.
. (Join-Path $PSScriptRoot 'env.ps1')
$ErrorActionPreference = 'Stop'
$night = 'nightly-2025-11-18'
$name = 'llvm-mingw-20261215-ucrt-x86_64'
$uri = "https://github.com/mstorsjo/llvm-mingw/releases/download/20261215/$name.zip"
$sha = '3a8a99a53ba23f48e8f9c41214e3170a97aeb1b0b7d9dd2eb4e2c514669a2797'
$zip = Join-Path $Cache "$name.zip"
$target = Join-Path $ToolRoot $name
$compiler = Join-Path $target 'bin\clang.exe'
[void][IO.Directory]::CreateDirectory($Cache)
if (!(Test-Path -LiteralPath "$ToolRoot\Rust\cargo\bin\rustup.exe")) {
    throw "Install rustup under $ToolRoot\Rust first (see docs/TOOLCHAINS.md)"
}
$nightDir = Join-Path $env:RUSTUP_HOME "toolchains\$night-x86_64-pc-windows-gnu"
if (!(Test-Path "$nightDir\bin\cargo-miri.exe") -or !(Test-Path "$nightDir\lib\rustlib\src\rust\library")) {
    rustup toolchain install $night --profile minimal --component miri,rust-src --no-self-update
    if ($LASTEXITCODE -ne 0) { throw 'Miri toolchain installation failed' }
}
if (!(Test-Path -LiteralPath $zip)) {
    for ($i = 0; $i -lt 6; $i++) {
        curl.exe --proto '=https' --proto-redir '=https' -fsSL --connect-timeout 25 --max-time 900 -C - "$uri" -o "$zip.partial"
        if ((Test-Path -LiteralPath "$zip.partial") -and (Get-Item -LiteralPath "$zip.partial").Length -eq 190743735) { break }
        if ($LASTEXITCODE -eq 33) { throw "Download refused resume. Inspect $zip.partial" }
    }
    if ((Get-FileHash -LiteralPath "$zip.partial").Hash -ne $sha) { throw 'Incomplete LLVM-MinGW download' }
    Move-Item -LiteralPath "$zip.partial" -Destination $zip
}
if ((Get-FileHash -LiteralPath $zip).Hash -ne $sha) { throw "Invalid SHA-256 for $zip" }
if (!(Test-Path -LiteralPath $target)) {
    tar.exe -xf $zip -C $ToolRoot
    if ($LASTEXITCODE -ne 0) { throw 'LLVM-MinGW extraction failed' }
}
if (!(Test-Path -LiteralPath $compiler)) { throw "Missing $compiler" }
& $compiler --version
if ($LASTEXITCODE -ne 0) { throw 'LLVM-MinGW check failed' }
Write-Output "Ready. Run python scripts/check_memory.py to generate and test both Miri sysroots in $Cache."
