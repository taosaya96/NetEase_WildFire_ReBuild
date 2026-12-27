[CmdletBinding()]
param(
    [string]$Root,
    [string]$Output,
    [string]$Work,
    [string]$Cache,
    [switch]$FromSource,
    [switch]$CheckOnly,
    [switch]$PrepareOnly,
    [switch]$VerifyOnly,
    [switch]$Offline,
    [switch]$NoLaunch,
    [ValidateRange(1,64)][int]$Jobs = 6,
    [ValidateRange(15,600)][int]$Seconds = 75
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$kit = $PSScriptRoot
$kitParent = Split-Path -Parent $kit
$private = $null
$lock = $null
$status = 1
function Get-AbsolutePath([string]$Path) {
    return $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
}
function Get-Digest([string]$Path) {
    return (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant()
}
function Test-InsidePath([string]$Path, [string]$Parent) {
    $a = [IO.Path]::GetFullPath($Path).TrimEnd('\') + '\'
    $b = [IO.Path]::GetFullPath($Parent).TrimEnd('\') + '\'
    return $a.StartsWith($b, [StringComparison]::OrdinalIgnoreCase)
}
function Find-OriginalRes {
    $options = @()
    if ($Root) {
        $options += Get-AbsolutePath $Root
    } else {
        if ($env:WF_PROJECT_ROOT) { $options += $env:WF_PROJECT_ROOT }
        foreach ($start in @($kitParent,(Get-Location).Path)) {
            $d = [IO.DirectoryInfo]$start
            for ($i = 0; $d -and $i -lt 6; $i++) {
                $options += $d.FullName
                $d = $d.Parent
            }
        }
    }
    foreach ($base in $options) {
        foreach ($path in @("$base\client\res","$base\res",$base)) {
            if ([IO.File]::Exists("$path\entities.bag") -or [IO.File]::Exists("$path\gui.bag")) {
                return [IO.Path]::GetFullPath($path)
            }
        }
    }
    throw '找不到原包。请指定 -Root "原项目目录"，也可指定 client 或 client\res。'
}
function Find-Package($Item) {
    $locations = @("$kit\packages\$($Item.file)", "$Work\packages\$($Item.file)")
    if ($Cache) { $locations += "$Cache\packages\$($Item.file)" }
    foreach ($file in $locations) {
        if ([IO.File]::Exists($file)) {
            if ((Get-Item -LiteralPath $file).Length -eq $Item.size -and (Get-Digest $file) -eq $Item.sha256) {
                return $file
            }
            Write-Host "跳过校验不符的环境包 $file" -ForegroundColor Yellow
        }
    }
    return $null
}
function Receive-Package($Item) {
    if ($Offline) { throw "离线环境缺少完整依赖 $($Item.file)" }
    $uri = [uri]$Item.url
    if ($uri.Scheme -ne 'https' -or $uri.Host -notin @('www.python.org','github.com','files.pythonhosted.org','download.visualstudio.microsoft.com')) {
        throw "环境包地址无效 $uri"
    }
    [void][IO.Directory]::CreateDirectory("$Work\packages")
    $target = "$Work\packages\$($Item.file)"
    $tmp = "$target.$([Guid]::NewGuid().ToString('N')).part"
    $ProgressPreference = 'SilentlyContinue'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    foreach ($attempt in 1..3) {
        try {
            Write-Host "下载 $($Item.file)  ($attempt/3)"
            Invoke-WebRequest -UseBasicParsing -Uri $uri -OutFile $tmp -TimeoutSec 180
            if ((Get-Item -LiteralPath $tmp).Length -ne $Item.size -or (Get-Digest $tmp) -ne $Item.sha256) {
                throw "SHA-256 或大小与清单不符 $($Item.file)"
            }
            if ([IO.File]::Exists($target)) {
                [IO.File]::Move($target, "$target.invalid.$([guid]::NewGuid().ToString('N'))")
            }
            [IO.File]::Move($tmp,$target)
            return $target
        } catch {
            if ($attempt -eq 3) { throw }
        } finally {
            if ([IO.File]::Exists($tmp)) { [IO.File]::Delete($tmp) }
        }
    }
}
function Assert-WritableTree([string]$Path) {
    $p = [IO.DirectoryInfo]$Path
    while ($p) {
        if ($p.Exists -and ($p.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "请为新工程和缓存选择不经过目录联接的路径 $($p.FullName)"
        }
        $p = $p.Parent
    }
}
try {
    if (-not [Environment]::Is64BitOperatingSystem -or [Environment]::OSVersion.Version.Major -lt 10) {
        throw '需要 Windows 10 或更新版本的 x64 电脑。'
    }
    if (@(@($CheckOnly,$PrepareOnly,$VerifyOnly) | Where-Object { $_ }).Count -gt 1) {
        throw 'CheckOnly、PrepareOnly、VerifyOnly 只能选一个。'
    }
    if ($FromSource -and $VerifyOnly) { throw 'VerifyOnly 用于现有工程，请省略 FromSource。' }
    Write-Host '[1/5] 检查部署工具和输入目录'
    $files = Get-Content -LiteralPath "$kit\data\checksums.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($record in $files) {
        $name = "$kit\$($record.file)"
        if (-not [IO.File]::Exists($name) -or (Get-Digest $name) -ne $record.sha256) {
            throw "工具文件缺失或与清单不符，请重新复制整个文件夹 $name"
        }
    }
    $inputs = Get-Content -LiteralPath "$kit\data\inputs.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    $res = if ($VerifyOnly) { '' } else { Find-OriginalRes }
    $where = $kitParent
    if ($res) {
        $base = Split-Path -Parent (Split-Path -Parent $res)
        if ((Split-Path -Leaf $res) -ieq 'res' -and (Split-Path -Leaf (Split-Path -Parent $res)) -ieq 'client' -and
            (Test-InsidePath $where (Split-Path -Parent $res))) { $where = $base }
        $missing = @()
        foreach ($field in $inputs.packages.psobject.Properties) {
            $name = Join-Path $res $field.Name
            if (-not [IO.File]::Exists($name)) { $missing += $field.Name }
            elseif ((Get-Item -LiteralPath $name).Length -ne $field.Value) {
                Write-Host "原包大小有变化，将逐记录检查 $($field.Name)" -ForegroundColor Yellow
            }
        }
        if ($missing.Count) { throw "缺少原包 $($missing -join ', ')。请使用对应版本的原项目。" }
        Write-Host "原始资源 $res  ($($inputs.stats.packages) 个必需包)"
        if ($FromSource) {
            foreach ($file in @('client/game/tw2.xml','viewer-webgpu/native_resources.py','viewer-webgpu/packed_xml.py','viewer-webgpu/resource_hash.py','research/ENTITIES_PY/client/tw2.py','research/UNPACK3/entities/_manifest/entities.csv','wfsrv/legacy/tools/mercury_fake/visual_config.json')) {
                if (-not [IO.File]::Exists("$base\$file")) { throw "源码重建缺少 $file。仅有原版客户端时请使用默认部署。" }
            }
        }
    }
    if (-not $Output) { $Output = Join-Path $where 'WildFire.Project' }
    $Output = Get-AbsolutePath $Output
    if (-not $Work) { $Work = Join-Path (Split-Path -Parent $Output) '.WildFire.Setup' }
    $Work = Get-AbsolutePath $Work
    if ($Cache) { $Cache = Get-AbsolutePath $Cache }
    if ([IO.File]::Exists($Output) -or [IO.File]::Exists($Work)) { throw '输出和工作缓存需要使用目录路径。' }
    foreach ($dir in @($Output,$Work)) {
        if ($dir.Contains(';') -or (Test-InsidePath $dir $kit) -or (Test-InsidePath $kit $dir)) {
            throw "请指定与工具文件夹相互独立、没有分号的路径 $dir"
        }
        if ($res -and ((Test-InsidePath $dir $res) -or (Test-InsidePath $res $dir) -or
            ((Split-Path -Leaf $res) -ieq 'res' -and (Split-Path -Leaf (Split-Path -Parent $res)) -ieq 'client' -and
            ((Test-InsidePath $dir "$base\client") -or (Test-InsidePath $dir "$base\research"))))) {
            throw "不能写入原始客户端或研究目录 $dir"
        }
        # Never select an original client tree even if only verifying output.
        $ancestor = [IO.DirectoryInfo]$dir
        while ($ancestor) {
            if ([IO.File]::Exists((Join-Path $ancestor.FullName 'res\entities.bag')) -or
                [IO.File]::Exists((Join-Path $ancestor.FullName 'entities.bag'))) {
                throw "输出路径位于原始客户端中 $dir"
            }
            $ancestor = $ancestor.Parent
        }
        Assert-WritableTree $dir
    }
    if ((Test-InsidePath $Output $Work) -or (Test-InsidePath $Work $Output)) {
        throw '输出和工作缓存必须使用相互独立的目录。'
    }
    if ($VerifyOnly -and -not [IO.Directory]::Exists($Output)) { throw "未找到待验证的工程 $Output" }
    Write-Host "输出 $Output"
    Write-Host "工作缓存 $Work"
    $existing = Test-Path -LiteralPath $Output
    $dev = $FromSource -and ($PrepareOnly -or -not $existing)
    $workSpace = 150MB
    if ($dev) {
        $workSpace = 14GB
        if ($PrepareOnly) { $workSpace = 5GB }
        if ([IO.File]::Exists("$Work\source\port\build\desktop\game\bin\client\win32\bwclient_h.exe")) {
            $workSpace = 2GB
        }
    }
    $outputSpace = if ($existing -or $PrepareOnly) { 0 } else { $inputs.stats.size + 256MB }
    $requirements = @{}
    foreach ($pair in @(@($Output,$outputSpace),@($Work,$workSpace))) {
        $drive = [IO.Path]::GetPathRoot($pair[0])
        $requirements[$drive] = [long]$requirements[$drive] + [long]$pair[1]
    }
    foreach ($drive in $requirements.Keys) {
        $free = ([IO.DriveInfo]::new($drive)).AvailableFreeSpace
        Write-Host ("{0} 可用 {1:N2} GiB，预计需要 {2:N2} GiB" -f $drive,($free / 1GB),($requirements[$drive] / 1GB))
        if ($free -lt $requirements[$drive]) { throw "磁盘空间不足 $drive" }
    }
    Write-Host '[2/5] 检查私有运行环境和依赖包'
    $gitPath = ''
    if ($dev) {
        $git = Get-Command git.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($git -and ((& $git.Source --version) -match 'git version (\d+\.\d+\.\d+)') -and ([version]$Matches[1] -ge [version]'2.45.0')) {
            $gitPath = $git.Source
        }
    }
    $packages = Get-Content -LiteralPath "$kit\data\environment.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    $selected = @()
    $unavailable = @()
    foreach ($item in $packages) {
        if ($item.role -eq 'dev' -and -not $dev) { continue }
        if ($item.role -eq 'git' -and (-not $dev -or $gitPath)) { continue }
        $selected += $item
        $found = Find-Package $item
        if (-not $found) { $unavailable += $item.file }
    }
    Write-Host "环境包 $($selected.Count - $unavailable.Count)/$($selected.Count) 已通过 SHA-256 检查"
    if ($unavailable.Count) {
        Write-Host "需下载 $($unavailable -join ', ')"
        if ($Offline) { throw '离线模式不能补下载缺失的环境包。' }
    }
    if ($existing -and -not $PrepareOnly) { Write-Host '目标已存在。保留已有工程，完成校验后按参数决定是否运行预览。' }
    if (Get-Process -Name wf,bwclient_h -ErrorAction SilentlyContinue) {
        if (-not ($CheckOnly -or $PrepareOnly -or $NoLaunch -or $VerifyOnly)) { throw '已有客户端运行，停止部署，避免双开。' }
        Write-Host '检测到已有客户端。本次不会启动客户端。'
    }
    if ($dev) { Write-Host '源码模式还需在准备阶段核对两个引擎仓库及 MSVC、SDK、CMake 和 Ninja。' }
    if ($CheckOnly) {
        Write-Host 'CHECK_ONLY OK    已检查输入、空间、工具完整性和环境包状态。未联网、未写入、未运行客户端。'
        exit 0
    }
    [void][IO.Directory]::CreateDirectory($Work)
    $lock = [IO.File]::Open("$Work\setup.lock",[IO.FileMode]::OpenOrCreate,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None)
    $paths = @{}
    foreach ($item in $selected) {
        $path = Find-Package $item
        if (-not $path) { $path = Receive-Package $item }
        $paths[$item.file] = $path
    }
    $private = Join-Path $Work ('run-' + [guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($private)
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $pyItem = $selected | Where-Object role -eq 'python'
    [IO.Compression.ZipFile]::ExtractToDirectory($paths[$pyItem.file], "$private\python")
    # Child scripts in source builds use script-relative imports and an explicit PYTHONHOME.
    if ($dev) { [IO.File]::Move("$private\python\python313._pth","$private\python\isolated.pth.disabled") }
    $options = [ordered]@{
        res=$res; output=$Output; work=$Work; cache=$Cache; git=$gitPath; packages=$paths
        dev=[bool]$dev; offline=[bool]$Offline; prepare=[bool]$PrepareOnly
        verify=[bool]$VerifyOnly; no_launch=[bool]$NoLaunch; jobs=$Jobs; seconds=$Seconds
    }
    $options | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath "$private\options.json" -Encoding UTF8
    & "$private\python\python.exe" -I -S -B -X utf8 "$kit\tools\deploy.py" "$private\options.json"
    $status = $LASTEXITCODE
} catch {
    [Console]::Error.WriteLine("部署中止。$($_.Exception.Message)")
    [Console]::Error.WriteLine("位置 $($_.InvocationInfo.ScriptLineNumber)  $($_.InvocationInfo.Line)")
} finally {
    if ($private -and [IO.Directory]::Exists($private)) {
        $resolved = (Get-Item -LiteralPath $private -Force)
        if ($resolved.Parent.FullName -eq [IO.Path]::GetFullPath($Work).TrimEnd('\') -and $resolved.Name -match '^run-[0-9a-f]{32}$' -and
            -not ($resolved.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            Remove-Item -LiteralPath $resolved.FullName -Force -Recurse
        }
    }
    if ($lock) { $lock.Dispose() }
}
exit $status
