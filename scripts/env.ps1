# Dot-source from PowerShell. No changes to the system PATH.
$env:SSRTOS_SDK = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$ToolRoot = 'D:\Tools\Environment'
if ($env:SS_TOOLS) { $ToolRoot = $env:SS_TOOLS }
$Cache = Join-Path $ToolRoot 'SSRTOS-Cache'
if (Test-Path $Cache) {
    $env:TEMP = Join-Path $Cache 'tmp'
    $env:TMP = $env:TEMP
    $env:npm_config_cache = Join-Path $Cache 'npm'
}
if (Test-Path (Join-Path $ToolRoot 'Rust\cargo\bin\cargo.exe')) {
    $env:CARGO_HOME = Join-Path $ToolRoot 'Rust\cargo'
    $env:RUSTUP_HOME = Join-Path $ToolRoot 'Rust\rustup'
    $env:Path = "$env:CARGO_HOME\bin;$env:Path"
}
$env:Path = "$ToolRoot\Lean\4.19.0\bin;$ToolRoot\ZephyrSDK\zephyr-sdk-1.0.1\hosttools\qemu;$env:Path"
$env:Path = "$env:SSRTOS_SDK\dist;$env:SSRTOS_SDK\target\debug;$env:Path"
