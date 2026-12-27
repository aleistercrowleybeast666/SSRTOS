# Local Windows x64 engineering kit. Requires a committed source snapshot.
param([switch]$Test, [switch]$VSCode, [ValidateNotNullOrEmpty()][string]$OutputDirectory = 'dist',
      [switch]$LocalPreview)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'ui-tools.ps1')
Push-Location $env:SSRTOS_SDK
$priorOffline = $env:CARGO_NET_OFFLINE
$priorInstall = $env:RUSTUP_AUTO_INSTALL
$priorFlags = $env:CARGO_ENCODED_RUSTFLAGS
try {
    $before = git rev-parse HEAD
    Assert-SSRTOSCommand 'Git revision'
    if ($LocalPreview -and -not $PSBoundParameters.ContainsKey('OutputDirectory')) {
        $OutputDirectory = Join-Path 'target' ('local-preview-' + $before.Substring(0,7))
    }
    $OutputDirectory = [System.IO.Path]::GetFullPath($OutputDirectory, $env:SSRTOS_SDK)
    python scripts/release.py --check-sources
    Assert-SSRTOSCommand 'SDK source inventory'
    python scripts/check-review.py --records-only --assurance
    Assert-SSRTOSCommand 'Offline records'
    python tests/host/kit.py
    Assert-SSRTOSCommand 'Kit regression tests'

    $env:CARGO_NET_OFFLINE = 'true'
    $env:RUSTUP_AUTO_INSTALL = '0'
    # Remap only host-tool compiler paths. Preserve spaces and do not pass
    # these arguments to schema generation or to downstream firmware builds.
    $flags = @("--remap-path-prefix=$env:SSRTOS_SDK=/sdk")
    $cargoBase = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $HOME '.cargo' }
    $flags += "--remap-path-prefix=$cargoBase=/cargo"
    $env:CARGO_ENCODED_RUSTFLAGS = $flags -join [char]31
    cargo build --frozen --release --jobs 1 --target-dir target -p ss-cli -p ss-verify
    Assert-SSRTOSCommand 'CLI and verifier'
    $env:CARGO_ENCODED_RUSTFLAGS = $priorFlags

    & (Join-Path $PSScriptRoot 'build-vscode.ps1') -OutputDirectory $OutputDirectory
    $version = (Get-Content -LiteralPath tools/vscode/package.json -Raw -Encoding UTF8 | ConvertFrom-Json).version
    $archive = Join-Path $OutputDirectory "SSRTOS-$version-windows-x64.zip"
    python tools/vscode/sdk_docs.py --check --vsix (Join-Path $OutputDirectory "ssrtos-$version.vsix")
    Assert-SSRTOSCommand 'VSIX documentation'
    if ((git rev-parse HEAD) -ne $before) { throw 'Source revision changed during the build.' }
    python scripts/release.py --output-dir $OutputDirectory
    Assert-SSRTOSCommand 'Kit packaging'
    python scripts/release.py --check --output-dir $OutputDirectory
    Assert-SSRTOSCommand 'Kit manifest'
    $checks = @('--records-only')
    if ($Test -or $VSCode) { $checks = @('--desktop') }
    if ($VSCode) { $checks += '--vscode' }
    if ($LocalPreview) { $checks += '--local-preview' }
    python scripts/check-release.py --archive $archive @checks
    Assert-SSRTOSCommand 'Fresh package validation'
    if ($LocalPreview) {
        python scripts/local_preview.py --archive $archive
        Assert-SSRTOSCommand 'Local engineering preview'
        python scripts/studio_portable.py --archive $archive
        Assert-SSRTOSCommand 'Portable SSStudio and isolated file association tests'
        $portable = Join-Path $OutputDirectory "portable/SSStudio-Portable-$version-$($before.Substring(0,7))-windows-x64.zip"
        python tests/engineering/project_open.py --archive $archive --portable $portable
        Assert-SSRTOSCommand 'Portable project opening without UI'
    }
} finally {
    $env:CARGO_ENCODED_RUSTFLAGS = $priorFlags
    $env:CARGO_NET_OFFLINE = $priorOffline
    $env:RUSTUP_AUTO_INSTALL = $priorInstall
    Pop-Location
}
