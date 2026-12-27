# Copy only data matching the repository lock. No execution from external kits.
[CmdletBinding()]
param(
    [string]$Kit,
    [switch]$CheckOnly,
    [switch]$WithoutPackages
)
Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$homeKit = Join-Path $PSScriptRoot 'WildFire.RestoreKit'
$parent = Split-Path -Parent $PSScriptRoot
$bundle = $null

function Check-Directory([string]$Path) {
    if (Test-Path -LiteralPath $Path) {
        $item = Get-Item -Force -LiteralPath $Path
        if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Expected a local directory without links: $Path"
        }
    }
}
function Get-Digest([IO.Stream]$Stream) {
    $hasher = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($hasher.ComputeHash($Stream)).Replace('-','').ToLowerInvariant() }
    finally { $hasher.Dispose() }
}
function Check-ItemDigest([string]$Path, [string]$Digest) {
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ne $Digest) {
        throw "Different file or link, refusing to replace: $Path"
    }
}
function Get-KitStream([string]$Name, [long]$Length) {
    if ($bundle) {
        $entry = $bundle.GetEntry('WildFire.RestoreKit/' + $Name)
        if (!$entry) { $entry = $bundle.GetEntry($Name) }
        if (!$entry) { return }
        if ($entry.Length -ne $Length) { throw "Wrong archive entry length: $Name" }
        return $entry.Open()
    }
    $path = Join-Path $Kit $Name
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) { return }
    if ((Get-Item -LiteralPath $path).Length -ne $Length) { throw "Wrong input length: $Name" }
    return [IO.File]::OpenRead($path)
}
function Import-LockedFile([string]$Name, [string]$Digest, [long]$Length, [bool]$Required) {
    if ($Name -notmatch '^(data/changes\.zip|packages/[a-zA-Z0-9_][a-zA-Z0-9._+-]*)$' -or
        $Digest -notmatch '^[0-9a-f]{64}$' -or $Length -le 0) { throw "Invalid lock entry: $Name" }
    $target = Join-Path $homeKit $Name
    $directory = Split-Path -Parent $target
    Check-Directory $directory
    if (Test-Path -LiteralPath $target) {
        Check-ItemDigest $target $Digest
        Write-Host "Verified existing $Name"
        return $true
    }
    $inputStream = Get-KitStream $Name $Length
    if (!$inputStream) {
        if ($Required) { throw "Missing $Name. Supply -Kit with a matching complete local WildFire.RestoreKit folder or ZIP." }
        return $false
    }
    $temporary = $null
    try {
        if ($CheckOnly) {
            if ((Get-Digest $inputStream) -ne $Digest) { throw "Digest mismatch: $Name" }
            Write-Host "Validated source $Name"
        } else {
            [IO.Directory]::CreateDirectory($directory) | Out-Null
            $temporary = Join-Path $directory ([Guid]::NewGuid().ToString('N') + '.part')
            $destination = [IO.File]::Open($temporary, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
            try { $inputStream.CopyTo($destination) } finally { $destination.Dispose() }
            Check-ItemDigest $temporary $Digest
            [IO.File]::Move($temporary, $target)
            Write-Host "Imported $Name"
        }
    } finally {
        $inputStream.Dispose()
        if ($temporary -and [IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) }
    }
    return $true
}
try {
    Check-Directory $homeKit
    Check-Directory (Join-Path $homeKit 'data')
    if (!$Kit) {
        foreach ($candidate in @((Join-Path $parent 'WildFire.RestoreKit'),
                                 (Join-Path $parent 'WildFire.RestoreKit.zip'),
                                 (Join-Path $PSScriptRoot 'WildFire.RestoreKit.zip'), $homeKit)) {
            if ((Test-Path -LiteralPath (Join-Path $candidate 'data/changes.zip') -PathType Leaf) -or
                (Test-Path -LiteralPath $candidate -PathType Leaf)) { $Kit = $candidate; break }
        }
    }
    if (!$Kit) { throw 'Supply -Kit with a local WildFire.RestoreKit folder or ZIP. No game files will be downloaded.' }
    $Kit = (Resolve-Path -LiteralPath $Kit).ProviderPath
    if (Test-Path -LiteralPath $Kit -PathType Leaf) { $bundle = [IO.Compression.ZipFile]::OpenRead($Kit) }
    $locks = Get-Content -LiteralPath (Join-Path $homeKit 'data/checksums.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $changes = @($locks | Where-Object file -eq 'data/changes.zip')
    $envEntry = @($locks | Where-Object file -eq 'data/environment.json')
    if ($changes.Count -ne 1 -or $envEntry.Count -ne 1) { throw 'Missing or ambiguous local lock.' }
    $environment = Join-Path $homeKit 'data/environment.json'
    Check-ItemDigest $environment $envEntry[0].sha256
    $null = Import-LockedFile 'data/changes.zip' $changes[0].sha256 64959395 $true
    $count = 0
    if (!$WithoutPackages) {
        $packages = Get-Content -LiteralPath $environment -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($entry in $packages) {
            if (Import-LockedFile ('packages/' + $entry.file) $entry.sha256 $entry.size $false) { $count++ }
        }
    }
    if ($CheckOnly) { Write-Host "KIT SOURCE OK (read-only), optional packages: $count" }
    else { Write-Host "KIT READY, optional packages: $count. Next: .\WildFire.RestoreKit\Restore.cmd -CheckOnly" }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    if ($bundle) { $bundle.Dispose() }
}
