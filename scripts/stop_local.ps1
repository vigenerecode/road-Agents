[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int]$Port = 8080,
    [ValidateRange(1, 120)]
    [int]$ShutdownTimeoutSeconds = 20
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"

$ProjectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$RunDirectory = Join-Path (Join-Path $ProjectRoot "data") "run"
$ManifestPath = Join-Path $RunDirectory "local-runtime-$Port.json"

function Get-NormalizedPath {
    param([Parameter(Mandatory = $true)][string]$Path)
    $fullPath = [System.IO.Path]::GetFullPath($Path)
    $root = [System.IO.Path]::GetPathRoot($fullPath)
    if ([string]::Equals($fullPath, $root, [System.StringComparison]::OrdinalIgnoreCase)) {
        return $fullPath
    }
    return $fullPath.TrimEnd([char[]]@(
        [System.IO.Path]::DirectorySeparatorChar,
        [System.IO.Path]::AltDirectorySeparatorChar
    ))
}

function Test-SamePath {
    param([string]$Left, [string]$Right)
    try {
        $normalizedLeft = Get-NormalizedPath -Path $Left
        $normalizedRight = Get-NormalizedPath -Path $Right
    }
    catch {
        return $false
    }
    return [string]::Equals(
        $normalizedLeft,
        $normalizedRight,
        [System.StringComparison]::OrdinalIgnoreCase
    )
}

function Get-ComposeProjectName {
    param([string]$RootPath)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($RootPath.ToLowerInvariant())
        $hash = ([System.BitConverter]::ToString($sha.ComputeHash($bytes))).Replace("-", "").ToLowerInvariant()
    }
    finally {
        $sha.Dispose()
    }
    return "tiangong-$($hash.Substring(0, 12))"
}

function Assert-Manifest {
    param([object]$Manifest)
    if ([int]$Manifest.schema_version -ne 1) {
        throw "Runtime manifest mismatch: unsupported schema version."
    }
    if (-not (Test-SamePath -Left ([string]$Manifest.project_root) -Right $ProjectRoot)) {
        throw "Runtime manifest mismatch: project_root does not match this project."
    }
    if (-not (Test-SamePath -Left ([string]$Manifest.app_dir) -Right $ProjectRoot)) {
        throw "Runtime manifest mismatch: app_dir does not match this project."
    }
    if ([int]$Manifest.port -ne $Port) {
        throw "Runtime manifest mismatch: port does not match -Port $Port."
    }
    if ([string]$Manifest.app_module -ne "src.main:app") {
        throw "Runtime manifest mismatch: app module is not src.main:app."
    }

    if ([bool]$Manifest.compose_enabled) {
        $expectedProject = Get-ComposeProjectName -RootPath $ProjectRoot
        if (
            [string]::IsNullOrWhiteSpace([string]$Manifest.compose_project) -or
            [string]$Manifest.compose_project -notmatch '^tiangong-[a-f0-9]{12}$' -or
            [string]$Manifest.compose_project -ne $expectedProject
        ) {
            throw "Runtime manifest mismatch: compose_project is invalid."
        }
        $expectedComposeFile = Join-Path $ProjectRoot "docker-compose.yml"
        if (-not (Test-SamePath -Left ([string]$Manifest.compose_file) -Right $expectedComposeFile)) {
            throw "Runtime manifest mismatch: compose file is outside this project."
        }
        $allowedServices = @("postgres", "redis", "minio", "neo4j")
        foreach ($service in @($Manifest.compose_services)) {
            if ([string]$service -notin $allowedServices) {
                throw "Runtime manifest mismatch: unrecognized compose service."
            }
        }
    }
}

function Assert-OwnedPythonProcess {
    param([object]$Manifest, [object]$ProcessInfo)
    $name = ([string]$ProcessInfo.Name).ToLowerInvariant()
    if ($name -notin @("python.exe", "pythonw.exe", "python")) {
        throw "Live process mismatch: PID $($Manifest.pid) is not a Python process."
    }
    if (
        -not [string]::IsNullOrWhiteSpace([string]$ProcessInfo.ExecutablePath) -and
        -not (Test-SamePath -Left ([string]$ProcessInfo.ExecutablePath) -Right ([string]$Manifest.python_path))
    ) {
        throw "Live process mismatch: Python executable does not match the manifest."
    }
    $commandLine = [string]$ProcessInfo.CommandLine
    if ([string]::IsNullOrWhiteSpace($commandLine)) {
        throw "Live process mismatch: command line is unavailable."
    }
    $escapedRoot = [regex]::Escape((Get-NormalizedPath -Path $ProjectRoot))
    $appDirPattern = '(?i)--app-dir\s+(?:"' + $escapedRoot + '"|''' + $escapedRoot + '''|' + $escapedRoot + ')(?:\s|$)'
    $portPattern = '(?i)--port\s+' + [regex]::Escape([string]$Port) + '(?:\s|$)'
    if ($commandLine -notmatch '(?i)(?:^|\s)uvicorn(?:\s|$)') {
        throw "Live process mismatch: uvicorn marker is missing."
    }
    if ($commandLine -notmatch '(?i)(?:^|\s)src\.main:app(?:\s|$)') {
        throw "Live process mismatch: src.main:app marker is missing."
    }
    if ($commandLine -notmatch $appDirPattern) {
        throw "Live process mismatch: exact --app-dir project path is missing."
    }
    if ($commandLine -notmatch $portPattern) {
        throw "Live process mismatch: exact --port value is missing."
    }
}

function Test-PortAvailable {
    param([int]$LocalPort)
    $listener = New-Object System.Net.Sockets.TcpListener(
        [System.Net.IPAddress]::Loopback,
        $LocalPort
    )
    try {
        $listener.Start()
        return $true
    }
    catch {
        return $false
    }
    finally {
        try { $listener.Stop() } catch { }
    }
}

function Invoke-RecordedComposeDown {
    param([object]$Manifest)
    if (-not [bool]$Manifest.compose_enabled) {
        return
    }
    $dockerMatches = @(Get-Command -Name "docker" -CommandType Application -ErrorAction SilentlyContinue)
    if ($dockerMatches.Count -eq 0) {
        throw "Docker CLI was not found; recorded compose resources were not changed."
    }
    $dockerCommand = [string]$dockerMatches[0].Source
    $arguments = @(
        "compose",
        "--project-name",
        [string]$Manifest.compose_project,
        "--file",
        [string]$Manifest.compose_file,
        "down"
    )
    & $dockerCommand @arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Recorded project-scoped Docker Compose shutdown failed with exit code $LASTEXITCODE."
    }
}

if (-not (Test-Path -LiteralPath $ManifestPath -PathType Leaf)) {
    Write-Host "SKIP no runtime manifest for port $Port."
    exit 0
}

try {
    $Manifest = Get-Content -Raw -LiteralPath $ManifestPath | ConvertFrom-Json
}
catch {
    throw "Runtime manifest mismatch: JSON could not be parsed; nothing was stopped."
}
Assert-Manifest -Manifest $Manifest

$PidValue = [int]$Manifest.pid
$ProcessInfo = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $PidValue" -ErrorAction SilentlyContinue
if ($null -ne $ProcessInfo) {
    Assert-OwnedPythonProcess -Manifest $Manifest -ProcessInfo $ProcessInfo
    Stop-Process -Id $PidValue
    $deadline = [DateTime]::UtcNow.AddSeconds($ShutdownTimeoutSeconds)
    while (
        [DateTime]::UtcNow -lt $deadline -and
        $null -ne (Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $PidValue" -ErrorAction SilentlyContinue)
    ) {
        Start-Sleep -Milliseconds 200
    }
    if ($null -ne (Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $PidValue" -ErrorAction SilentlyContinue)) {
        throw "Owned API process did not stop within $ShutdownTimeoutSeconds seconds."
    }
}
else {
    Write-Host "SKIP stale API PID $PidValue was not running."
}

Invoke-RecordedComposeDown -Manifest $Manifest

$portDeadline = [DateTime]::UtcNow.AddSeconds($ShutdownTimeoutSeconds)
while ([DateTime]::UtcNow -lt $portDeadline -and -not (Test-PortAvailable -LocalPort $Port)) {
    Start-Sleep -Milliseconds 200
}
if (-not (Test-PortAvailable -LocalPort $Port)) {
    throw "Port $Port is still occupied; no unrelated process was killed."
}

Remove-Item -LiteralPath $ManifestPath -Force
Write-Host "PASS local runtime stopped | port=$Port pid=$PidValue"
