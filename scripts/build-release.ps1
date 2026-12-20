# Local Windows x64 kit. Uses the installed toolchains and a committed tree.
param([switch]$Test, [switch]$VSCode)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'ui-tools.ps1')
Push-Location $env:SSRTOS_SDK
try {
    $before=git rev-parse HEAD
    Assert-SSRTOSCommand 'Git revision'
    if ((git status --porcelain --untracked-files=all)) { throw 'Commit the intended source snapshot before packaging.' }
    cargo build --locked --release -p ss-cli -p ss-verify
    Assert-SSRTOSCommand 'CLI and verifier'
    & (Join-Path $PSScriptRoot 'build-vscode.ps1')
    python tools/vscode/sdk_docs.py --check --vsix dist/ssrtos-0.1.0.vsix
    Assert-SSRTOSCommand 'VSIX documentation'
    if ((git rev-parse HEAD) -ne $before) { throw 'Source revision changed during the build.' }
    python scripts/release.py
    Assert-SSRTOSCommand 'Kit packaging'
    python scripts/release.py --check
    Assert-SSRTOSCommand 'Kit manifest'
    if ($Test -or $VSCode) {
        $checks=@('--desktop')
        if ($VSCode) { $checks+='--vscode' }
        python scripts/check-release.py @checks
        Assert-SSRTOSCommand 'Fresh package validation'
    }
} finally { Pop-Location }
