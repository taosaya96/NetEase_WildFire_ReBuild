[CmdletBinding()]
param(
    [Parameter(Position=0)]
    [ValidateSet('Restore','Build','Verify','Run','Probe','Inspect','Scene','TestScene','Actor','TestActor')]
    [string]$Action = 'Build',
    [string]$Root,
    [ValidateRange(1,7200)]
    [int]$Seconds,
    [switch]$Fetch,
    [switch]$Isolated,
    [switch]$Capture
)
$ErrorActionPreference = 'Stop'
if ($Fetch -and $Action -ne 'Restore') {
    throw 'Use -Fetch with Restore to acquire missing project dependencies.'
}
if ($Capture -and $Action -notin @('Probe','Inspect','Run','Scene','TestScene','Actor','TestActor')) {
    throw 'Use -Capture with Probe, Inspect or Run.'
}
$Program = Get-Command python.exe -CommandType Application | Select-Object -First 1
$DesktopFolder = Join-Path $PSScriptRoot 'port\desktop'
$ToolArgs = @('-X','utf8','-B')
switch ($Action) {
    'Restore' {
        $ToolArgs += Join-Path $DesktopFolder 'restore.py'
        if ($Fetch) { $ToolArgs += '--fetch' }
    }
    'Build' {
        $ToolArgs += Join-Path $DesktopFolder 'restore.py'
        $ToolArgs += '--build'
    }
    'Verify' {
        $ToolArgs += Join-Path $DesktopFolder 'restore.py'
        $ToolArgs += '--verify'
    }
    default {
        if (-not $Seconds) {
            if ($Action -in @('Run','Scene','Actor')) { $Seconds = 1800 } else { $Seconds = 80 }
        }
        $ToolArgs += Join-Path $DesktopFolder 'probe_client.py'
        $ToolArgs += @('--seconds',"$Seconds")
        if ($Action -in @('Run','Scene','Actor')) { $ToolArgs += '--visible' }
        if ($Action -in @('Actor','TestActor')) { $ToolArgs += '--actor' }
        if ($Action -in @('Scene','TestScene')) { $ToolArgs += '--scene' }
        if ($Action -eq 'Inspect') { $ToolArgs += '--layout' }
        if ($Capture) { $ToolArgs += '--capture' }
    }
}
if ($Root) {
    $ToolArgs += @('--root',(Resolve-Path -LiteralPath $Root).Path)
}
$PreviousBuild = $env:WF_ISOLATED_BUILD
try {
    if ($Isolated) { $env:WF_ISOLATED_BUILD = '1' }
    & $Program.Source @ToolArgs
    $Result = $LASTEXITCODE
} finally {
    $env:WF_ISOLATED_BUILD = $PreviousBuild
}
exit $Result
