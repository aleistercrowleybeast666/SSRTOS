param([string]$Code = '', [string]$OutputDirectory = 'dist')
. (Join-Path $PSScriptRoot 'ui-tools.ps1')
if (-not $Code) {
    $bin = Split-Path -Parent (Get-Command code.cmd).Source
    $Code = Join-Path (Split-Path -Parent $bin) 'Code.exe'
}
$Code = (Resolve-Path -LiteralPath $Code).Path
$workspace = Join-Path $Cache ('vscode-check-' + [Guid]::NewGuid().ToString('N'))
$installed = Join-Path $workspace 'installed'
$profile = Join-Path $workspace 'userdata'
$project = Join-Path $workspace 'firmware'
$prior = $env:SSRTOS_EXTENSION_TEST
$priorRestricted = $env:SSRTOS_CHECK_RESTRICTED
$priorElectron = $env:ELECTRON_RUN_AS_NODE
Remove-Item Env:ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue
Push-Location $env:SSRTOS_SDK
try {
    $version=(Get-Content -LiteralPath tools/vscode/package.json -Raw -Encoding UTF8 | ConvertFrom-Json).version
    $archive=(Resolve-Path -LiteralPath (Join-Path $OutputDirectory "ssrtos-$version.vsix")).Path
    $test=(Resolve-Path -LiteralPath 'tools/vscode/test/host.cjs').Path
    [IO.Directory]::CreateDirectory($workspace) | Out-Null
    $env:SSRTOS_EXTENSION_TEST=$workspace
    Write-Output "VS Code isolated test $workspace"
    ss new $project minimal --json
    Assert-SSRTOSCommand 'Create test project'
    code.cmd --user-data-dir $profile --extensions-dir $installed --install-extension $archive --force
    Assert-SSRTOSCommand 'VSIX install'
    $listing=code.cmd --user-data-dir $profile --extensions-dir $installed --list-extensions --show-versions
    if($listing -notcontains "ssrtos.ssrtos@$version"){throw "VSIX missing: $listing"}
    $extension=Join-Path $installed "ssrtos.ssrtos-$version"
    $arguments=@(
        '--new-window','--skip-welcome','--skip-release-notes','--disable-updates','--disable-telemetry',
        ('--user-data-dir="' + $profile + '"'),('--extensions-dir="' + (Join-Path $workspace 'test-extensions') + '"'),
        ('--extensionDevelopmentPath="' + $extension + '"'),('--extensionTestsPath="' + $test + '"'),
        ('"' + $project + '"')
    )
    # Only the temporary, CLI-created Minimal sample is loaded. Test the
    # restricted extension first, then an isolated, fully enabled test host.
    $env:SSRTOS_CHECK_RESTRICTED='1'
    $limited=Start-Process -WindowStyle Hidden -FilePath $Code -ArgumentList $arguments -PassThru -RedirectStandardOutput "$workspace\limited.log" -RedirectStandardError "$workspace\limited-error.log"
    $null = $limited.Handle
    if(-not $limited.WaitForExit(95000)){throw "Restricted test timeout PID $($limited.Id)"}
    if($limited.ExitCode -ne 0 -or -not (Test-Path "$workspace\restricted-pass.json")){
        Get-Content -LiteralPath "$workspace\checks.log" -Tail 12 -ErrorAction SilentlyContinue
        throw "Restricted extension host test failed in $workspace"
    }
    $env:SSRTOS_CHECK_RESTRICTED='0'
    $arguments=@('--disable-workspace-trust') + $arguments
    $testProcess=Start-Process -WindowStyle Hidden -FilePath $Code -ArgumentList $arguments -PassThru -RedirectStandardOutput "$workspace\output.log" -RedirectStandardError "$workspace\error.log"
    $null = $testProcess.Handle
    if(-not $testProcess.WaitForExit(185000)){throw "Extension test timeout, isolated PID $($testProcess.Id)"}
    if(Test-Path "$workspace\checks.log"){Get-Content -LiteralPath "$workspace\checks.log" -Encoding UTF8}
    if($testProcess.ExitCode -ne 0 -or -not (Test-Path "$workspace\host-pass.json")){
        Get-Content -LiteralPath "$workspace\error.log","$workspace\output.log" -Tail 12
        throw "VS Code host test failed. See $workspace"
    }
    Get-Content -LiteralPath "$workspace\host-pass.json" -Encoding UTF8
} finally {
    $env:SSRTOS_EXTENSION_TEST=$prior
    $env:SSRTOS_CHECK_RESTRICTED=$priorRestricted
    if ($null -ne $priorElectron) { $env:ELECTRON_RUN_AS_NODE=$priorElectron }
    Pop-Location
}
