# Build a local evaluation candidate. No calls to a remote repository or hosting provider.
[CmdletBinding()]
param([ValidateNotNullOrEmpty()][string]$OutputDirectory = 'dist/v0.1.0-alpha.1')
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'ui-tools.ps1')
Push-Location $env:SSRTOS_SDK
$previousPython = $env:PYTHONPATH
$previousEncoding = $env:PYTHONUTF8
$previousBytecode = $env:PYTHONDONTWRITEBYTECODE
try {
    $env:PYTHONUTF8 = '1'
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $parsers = [IO.Path]::Combine($ToolRoot, 'SSRTOS-Assurance', 'python')
    if (-not $env:PYTHONPATH -and [IO.Directory]::Exists($parsers)) { $env:PYTHONPATH = $parsers }
    $out = [IO.Path]::GetFullPath($OutputDirectory, $env:SSRTOS_SDK)
    if (Test-Path -LiteralPath $out) { throw 'Select a new directory. Keep old candidates intact.' }
    $id = git rev-parse HEAD
    Assert-SSRTOSCommand 'Git revision'
    $stage = Join-Path $env:SSRTOS_SDK "target/alpha/kit-$id"
    $release = Get-Content -LiteralPath website/release.json -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($release.publication -ne 'hold' -or $release.prerelease -ne $true) {
        throw 'Build script is limited to local preview candidates.'
    }
    python scripts/release.py --check-sources
    Assert-SSRTOSCommand 'Source identity'
    python scripts/check-alpha.py
    Assert-SSRTOSCommand 'Replay recorded acceptance without board access'
    python tests/alpha/review_packet.py
    Assert-SSRTOSCommand 'Review packet generation'
    & (Join-Path $PSScriptRoot 'build-release.ps1') -OutputDirectory $stage -VSCode
    Assert-SSRTOSCommand 'Independent Windows SDK checks'
    python scripts/alpha_rights.py --tools $ToolRoot
    Assert-SSRTOSCommand 'Local notice and component comparisons'
    if ((git rev-parse HEAD) -ne $id) { throw 'Source revision changed during the build.' }
    $archive = Join-Path $stage "SSRTOS-$($release.components)-windows-x64.zip"
    python scripts/alpha_release.py --windows $archive --out $out
    Assert-SSRTOSCommand 'ZIP set and identities'
    python scripts/check-alpha-release.py --assets $out
    Assert-SSRTOSCommand 'Release set integrity and refusal tests'
    python scripts/check-source-sdk.py --assets $out
    Assert-SSRTOSCommand 'Source-only developer installation'
    $site = Join-Path $out 'site'
    python website/build.py --assets $out --out $site
    Assert-SSRTOSCommand 'Versioned local site'
    python website/check.py --site $site
    Assert-SSRTOSCommand 'Pages, links and metadata'
    node website/check.cjs $site
    Assert-SSRTOSCommand 'Browser checks'
    python scripts/alpha_release.py --verify $out --review
    Assert-SSRTOSCommand 'Final asset and review comparisons'
    if ((git rev-parse HEAD) -ne $id) { throw 'Source revision changed during the build.' }
    Write-Output "PASS local candidate $id"
    Write-Output "HOLD distribution. Browser entry $site\index.html"
} finally {
    $env:PYTHONPATH = $previousPython
    $env:PYTHONUTF8 = $previousEncoding
    $env:PYTHONDONTWRITEBYTECODE = $previousBytecode
    Pop-Location
}
