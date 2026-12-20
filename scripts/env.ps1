# Dot-source from PowerShell. No changes to the system PATH.
$env:SSRTOS_SDK = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$ToolRoot = 'D:\Tools\Environment'
if ($env:SS_TOOLS) { $ToolRoot = $env:SS_TOOLS }
# Other SDK scripts also use ToolRoot and Cache. A PATH-only installation
# may have no D: drive, so don't resolve unavailable tools through PSDrive.
$Cache = [IO.Path]::Combine($ToolRoot, 'SSRTOS-Cache')
if ([IO.Directory]::Exists("$Cache\tmp")) {
    $env:TEMP = $env:TMP = "$Cache\tmp"
    $env:npm_config_cache = "$Cache\npm"
}
if ([IO.File]::Exists("$ToolRoot\Rust\cargo\bin\cargo.exe")) {
    $env:CARGO_HOME = "$ToolRoot\Rust\cargo"
    $env:RUSTUP_HOME = "$ToolRoot\Rust\rustup"
}
& {
    $bins = @("$env:SSRTOS_SDK\dist", "$env:SSRTOS_SDK\target\debug")
    foreach ($relative in @('Rust\cargo\bin', 'Lean\4.19.0\bin', 'ArmGNU\14.3-rel1\bin',
            'OpenOCD\20250710-0.12.0\bin', 'ZephyrSDK\zephyr-sdk-1.0.1\hosttools\qemu')) {
        $bin = [IO.Path]::Combine($ToolRoot, $relative)
        if ([IO.Directory]::Exists($bin)) { $bins += $bin }
    }
    $rest = $env:Path -split ';' | Where-Object { $_ -notin $bins }
    $env:Path = ($bins + @($rest)) -join ';'
}
