. (Join-Path $PSScriptRoot 'ui-tools.ps1')
Push-Location $env:SSRTOS_SDK
try {
    if(-not (Test-Path -LiteralPath $tscPath)){throw 'Run scripts\setup-ui.ps1 to install the pinned UI tools first.'}
    $destination=Join-Path $env:SSRTOS_SDK 'tools\studio\out'
    $web=Join-Path $destination 'web'
    [IO.Directory]::CreateDirectory($web) | Out-Null
    & $tscPath --pretty false --strict --skipLibCheck --target ES2022 --module commonjs --lib 'ES2022,DOM,DOM.Iterable' --noEmit (Get-ChildItem tools/studio/src/*.ts).FullName
    Assert-SSRTOSCommand 'UI type checking'
    & $esbuildPath tools/studio/src/main.ts --bundle --loader:.svg=text --outfile=tools/studio/out/web/studio.js --target=es2022 --charset=utf8
    Assert-SSRTOSCommand 'UI bundling'
    Copy-Item -LiteralPath 'tools/studio/src/studio.css','tools/studio/src/index.html' -Destination $web
    & (Join-Path $PSScriptRoot 'write-icon.ps1') -Destination $destination
    $core = Join-Path $WebView 'lib\net462\Microsoft.Web.WebView2.Core.dll'
    $forms= Join-Path $WebView 'lib\net462\Microsoft.Web.WebView2.WinForms.dll'
    $loader=Join-Path $WebView 'runtimes\win-x64\native\WebView2Loader.dll'
    Copy-Item -LiteralPath $core,$forms,$loader -Destination $destination
    foreach($name in @('LICENSE','NOTICE')) {
        Copy-Item -LiteralPath (Join-Path $WebView "$name.txt") -Destination (Join-Path $destination "WebView2-$name.txt")
    }
    $compiler=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    & $compiler /utf8output /nologo /target:winexe /platform:x64 /codepage:65001 /optimize+ /warn:4 /warnaserror+ /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.Web.Extensions.dll "/reference:$core" "/reference:$forms" /win32manifest:tools/studio/Host/app.manifest "/win32icon:$destination\studio.ico" "/out:$destination\SSStudio.exe" (Get-ChildItem tools/studio/Host/*.cs).FullName
    Assert-SSRTOSCommand 'SSStudio host compilation'
    Write-Output "SSStudio ready in $destination"
} finally { Pop-Location }
