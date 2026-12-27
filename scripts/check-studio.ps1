param([string] $Exe = 'tools\studio\out\SSStudio.exe', [switch]$NativeOnly)
. (Join-Path $PSScriptRoot 'ui-tools.ps1')
Push-Location $env:SSRTOS_SDK
$oldData = $env:SSRTOS_STUDIO_DATA
try {
    if (-not $NativeOnly) {
        node tests/host/review.cjs
        Assert-SSRTOSCommand 'Offline resource and timing report'
        node tests/host/studio.cjs
        Assert-SSRTOSCommand 'Editor end-to-end tests'
        node tests/host/studio.cjs --project-map
        Assert-SSRTOSCommand 'Project map and driver grants'
        node tests/host/studio.cjs --storage
        Assert-SSRTOSCommand 'Storage editor end-to-end tests'
    }
    $verify = Join-Path $Cache ('native-' + [Guid]::NewGuid().ToString('N'))
    $env:SSRTOS_STUDIO_DATA=$verify
    $process=Start-Process -FilePath (Resolve-Path -LiteralPath $Exe).Path -ArgumentList '--self-test' -PassThru -WindowStyle Hidden
    if(-not $process.WaitForExit(250000)){throw "Self-test timeout PID $($process.Id)"}
    if($process.ExitCode -ne 0 -or -not (Test-Path "$verify\native-check.json")){
        Get-Content -LiteralPath "$verify\native-check.error" -ErrorAction SilentlyContinue
        throw "Native test failed, see $verify"
    }
    Get-Content -LiteralPath "$verify\native-check.json" -Encoding UTF8
    Write-Output "Capture directory $verify"
} finally {
    $env:SSRTOS_STUDIO_DATA=$oldData
    Pop-Location
}
