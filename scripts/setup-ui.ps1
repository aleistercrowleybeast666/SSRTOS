param([string]$Tools)
if($Tools){$env:SS_TOOLS=$Tools}
. (Join-Path $PSScriptRoot 'ui-tools.ps1')
[IO.Directory]::CreateDirectory($UiTools) | Out-Null
[IO.Directory]::CreateDirectory((Join-Path $Cache 'tmp')) | Out-Null
$env:TEMP = $env:TMP = Join-Path $Cache 'tmp'
$env:npm_config_cache = Join-Path $Cache 'npm'
if ((Test-Path -LiteralPath (Join-Path $UiTools 'package.json')) -and
    (Get-Content -LiteralPath (Join-Path $UiTools 'package.json') -Raw | ConvertFrom-Json).name -ne 'ssrtos-ui-tools') {
    throw 'Refusing to replace an unrelated Node project'
}
Copy-Item -LiteralPath (Join-Path $env:SSRTOS_SDK 'tools/frontend/package.json'),(Join-Path $env:SSRTOS_SDK 'tools/frontend/package-lock.json') -Destination $UiTools
Push-Location $UiTools
try {
    npm.cmd install --ignore-scripts --no-fund --no-audit
    Assert-SSRTOSCommand 'Pinned UI dependency installation'
    & $esbuildPath --version
    Assert-SSRTOSCommand 'esbuild'
} finally { Pop-Location }
$package = Join-Path $Cache "webview2-$WebVersion.nupkg"
if (-not (Test-Path $package) -or (Get-FileHash -LiteralPath $package).Hash -ne $WebHash) {
    $url = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$WebVersion/microsoft.web.webview2.$WebVersion.nupkg"
    Invoke-WebRequest -Uri $url -OutFile $package
}
if ((Get-FileHash -LiteralPath $package).Hash -ne $WebHash) {throw 'WebView2 package SHA-256 mismatch'}
if (-not (Test-Path -LiteralPath $WebView)) {
    Expand-Archive -LiteralPath $package -DestinationPath $WebView
}
Write-Output "UI dependencies ready in $UiTools"
