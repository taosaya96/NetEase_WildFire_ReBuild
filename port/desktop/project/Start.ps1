[CmdletBinding()]
param(
    [switch]$Practice,
    [switch]$Check,
    [ValidateRange(10,600)][int]$Seconds = 75
)
$ErrorActionPreference = 'Stop'
$bin = Join-Path $PSScriptRoot 'bin\client\win32'
$res = Join-Path $PSScriptRoot 'res'
$exe = Join-Path $bin 'bwclient_h.exe'
if ($res.Contains(';')) { throw 'BigWorld resource folders cannot contain a semicolon.' }
foreach ($file in @($exe, "$res\resources.xml", "$res\scripts\client\tw2.py", "$bin\x9-modules.tsv")) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing project file $file" }
}
# Set only the child process environment. A developer shell might contain a
# legacy archive mount, an overlay or an absolute path to another checkout.
$info = New-Object System.Diagnostics.ProcessStartInfo
$info.FileName = $exe
$info.WorkingDirectory = $bin
$info.UseShellExecute = $false
$info.Arguments = '-noConversion --res "' + $res + '"'
$vars = $info.EnvironmentVariables
foreach ($key in @($vars.Keys)) {
    if ($key -like 'WF_*' -or $key -in @('PYTHONHOME','PYTHONPATH')) { $vars.Remove($key) }
}
$vars['WF_X9_PROJECT'] = '1'
$vars['WF_X9_OS_DESC'] = 'Windows 64-Bit'
$vars['WF_X9_PUBLISHED'] = '0'
$vars['WF_X9_MULTIPLE_CLIENTS'] = '0'
$vars['DISABLE_RPYC'] = '1'
Add-Type -AssemblyName Microsoft.VisualBasic
$computer = New-Object Microsoft.VisualBasic.Devices.ComputerInfo
$vars['WF_X9_MEMORY_MB'] = [string][int]($computer.TotalPhysicalMemory / 1MB)
$vars['WF_X9_AVAILABLE_MEMORY_MB'] = [string][int]($computer.AvailablePhysicalMemory / 1MB)
if ($Practice) {
    $vars['WF_X9_SCENE'] = '1'
    $actor = Get-Content -LiteralPath "$res\x9actors\actor.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    $vars['WF_X9_ACTOR'] = $actor.model
    foreach ($item in $actor.weapons.psobject.Properties) {
        $vars['WF_X9_' + $item.Name.ToUpperInvariant()] = $item.Value.model
    }
}
if ($Check) {
    $logs = Join-Path $PSScriptRoot 'logs'
    [void][IO.Directory]::CreateDirectory($logs)
    $info.WindowStyle = 'Hidden'
    $vars['WF_X9_TRACE'] = '1'
    $vars['WF_X9_IMPORT_REPORT'] = '1'
    $vars['WF_X9_LAYOUT'] = '1'
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public class ProjectWindow {
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr w, uint message, IntPtr a, IntPtr b);
    public static bool Close(IntPtr window, uint expected) {
        uint pid;
        return GetWindowThreadProcessId(window, out pid) != 0 && pid == expected &&
               PostMessage(window, 0x10, IntPtr.Zero, IntPtr.Zero);
    }
}
'@
} else {
    $vars['WF_X9_VISIBLE'] = '1'
}
if ((Get-Process wf -ErrorAction SilentlyContinue) -or (Get-Process bwclient_h -ErrorAction SilentlyContinue)) {
    throw 'A client is already running.'
}
if ($Check) {
    $reports = @('frame-0','frame-1','imports')
    if ($Practice) { $reports += @('actor','release','scene','camera') }
    foreach ($name in $reports) { [IO.File]::WriteAllText("$bin\x9-$name.json",'') }
    [IO.File]::WriteAllText("$bin\x9-client.log",'')
    $stamp = [DateTime]::UtcNow.Ticks
    $vars['WF_X9_LAYOUT_BMP'] = Join-Path $logs "login-$stamp.bmp"
    $vars['WF_X9_CAPTURE'] = Join-Path $logs "frame-$stamp.bmp"
}
$client = [Diagnostics.Process]::Start($info)
try {
    if (-not $Check) {
        $client.WaitForExit()
        exit $client.ExitCode
    }
    $deadline = [DateTime]::UtcNow.AddSeconds($Seconds)
    while ([DateTime]::UtcNow -lt $deadline) {
        if ($client.WaitForExit(1000)) { throw "Early client exit $($client.ExitCode). See $bin\x9-client.log" }
        if (Select-String -LiteralPath "$bin\x9-client.log" -Pattern 'Guard trace:|X9: script error' -Quiet) {
            throw "Client initialization failed. See $bin\x9-client.log and x9-imports.json"
        }
    }
    function Read-ProjectReport([string]$Name) {
        Get-Content -LiteralPath "$bin\x9-$Name.json" -Encoding UTF8 -Raw | ConvertFrom-Json
    }
    $frames = foreach ($name in @('frame-0','frame-1')) {
        try { Read-ProjectReport $name } catch { continue }
    }
    $runtime = $frames | Sort-Object frame -Descending | Select-Object -First 1
    if (-not $runtime.hwnd -or -not [ProjectWindow]::Close([IntPtr]$runtime.hwnd,$client.Id)) {
        throw 'No client window owned by this check'
    }
    if (-not $client.WaitForExit(15000)) { throw 'Client failed to close normally' }
    $native = Get-Content -LiteralPath "$bin\x9-client.log" -Raw -Encoding UTF8
    $imports = Read-ProjectReport 'imports'
    $draw = $runtime.submitted
    $result = [ordered]@{
        exitCode=$client.ExitCode
        loose=$native.Contains('X9: loose project resources only')
        mountedBag=$native.Contains('X9: mounted read-only BAG resources')
        definitions=$native.Contains('X9: parsed 139 entity definitions')
        init=$native.Contains('X9: tw2.init returned normally')
        started=$native.Contains('X9: tw2.start returned normally')
        finalized=$native.Contains('X9: tw2.fini returned normally')
        login=($runtime.logon_state -and $runtime.visible -and $runtime.panel -eq 'LogonPanel')
        imports=$imports.passed.Count
        nativeInput=($imports.native_input -eq $true)
        layout=($imports.layout.draw.saved -and $imports.layout.draw.errors -eq 0 -and $imports.layout.draw.missing -eq 0)
        importErrors=@($imports.failed.psobject.Properties | Where-Object MemberType -eq NoteProperty).Count
        frame=$runtime.frame
        draw=$draw
        errors=($native -match 'Traceback \(most recent call last\)|Guard trace:|X9: script error')
        captured=((Test-Path -LiteralPath $vars['WF_X9_CAPTURE']) -and (Test-Path -LiteralPath $vars['WF_X9_LAYOUT_BMP']))
    }
    $ok = $result.exitCode -eq 0 -and $result.loose -and !$result.mountedBag -and $result.definitions -and
          $result.init -and $result.started -and $result.finalized -and $result.login -and !$result.errors -and
          $result.layout -and $result.nativeInput -and $result.imports -gt 0 -and $result.imports -eq $imports.targets.Count -and !$result.importErrors -and
          $result.frame -ge 5 -and !$runtime.flush_failed -and $draw.images -gt 0 -and $draw.text -gt 0 -and
          $draw.errors -eq 0 -and $draw.missing -eq 0 -and $result.captured
    $report = 'login'
    if ($Practice) {
        $report = 'practice'
        $result.rays = (Read-ProjectReport 'scene').ray_hits
        $result.actor = (Read-ProjectReport 'actor').phase
        $result.released = (Read-ProjectReport 'release').probe_references_released
        $camera = Read-ProjectReport 'camera'
        $result.camera = $camera.moved -and $camera.restored -and $camera.released
        $ok = $ok -and $result.rays -eq 3 -and $result.actor -eq 'verified' -and $result.released -and $result.camera
    }
    $result.passed = $ok
    $json = $result | ConvertTo-Json -Depth 6
    $json | Set-Content -LiteralPath "$logs\$report.json" -Encoding UTF8
    Write-Output $json
    if (-not $ok) { exit 1 }
} finally {
    if ($Check -and !$client.HasExited) { $client.Kill(); $client.WaitForExit() }
    $client.Dispose()
}
