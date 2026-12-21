param([switch]$SkipStudioBuild, [string]$OutputDirectory = 'dist')
. (Join-Path $PSScriptRoot 'ui-tools.ps1')
Push-Location $env:SSRTOS_SDK
try {
    cargo run --quiet --locked -p ss-config --bin ss-schema -- --check
    Assert-SSRTOSCommand 'Published SDK schemas'
    if(-not $SkipStudioBuild){ & (Join-Path $PSScriptRoot 'build-studio.ps1') }
    & $tscPath --pretty false --strict --skipLibCheck --target ES2022 --module commonjs --moduleResolution node --typeRoots "$env:NODE_PATH\@types" --types 'node,vscode' --noEmit (Get-ChildItem tools/vscode/src/*.ts).FullName
    Assert-SSRTOSCommand 'VS Code TypeScript'
    & $esbuildPath tools/vscode/src/extension.ts --bundle --platform=node --target=node20 --external:vscode --charset=utf8 --outfile=tools/vscode/out/extension.js
    Assert-SSRTOSCommand 'VS Code bundling'
    python tools/vscode/pack.py --output $OutputDirectory
    Assert-SSRTOSCommand 'VSIX packaging'
} finally { Pop-Location }
