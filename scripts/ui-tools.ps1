# Keep SDK dependencies and browser data outside the checkout.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'env.ps1')
$UiTools = if ($env:SS_UI_TOOLS) { $env:SS_UI_TOOLS } else { Join-Path $ToolRoot 'SSRTOS-UI' }
$WebVersion = '1.0.3537.50'
$WebView = Join-Path $UiTools "WebView2-$WebVersion"
$WebHash = '5EA526BBD728ADDA0DA4D31219267E96460494A427E4894C4E09D9F320F4B9AA'
$env:NODE_PATH = Join-Path $UiTools 'node_modules'
$tscPath = Join-Path $env:NODE_PATH '.bin\tsc.cmd'
$esbuildPath = Join-Path $env:NODE_PATH '.bin\esbuild.cmd'
function Assert-SSRTOSCommand([string] $Operation) {
    if ($LASTEXITCODE -ne 0) { throw "$Operation failed ($LASTEXITCODE)" }
}
