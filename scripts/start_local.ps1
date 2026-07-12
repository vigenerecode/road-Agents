[CmdletBinding()]
param(
    [ValidateSet("minimal", "standard")]
    [string]$Mode = "minimal",
    [ValidateRange(1, 65535)]
    [int]$Port = 8080,
    [ValidateRange(1, 65535)]
    [int]$PostgresPort = 5432,
    [ValidateRange(1, 65535)]
    [int]$RedisPort = 6379,
    [ValidateRange(1, 65535)]
    [int]$RedisUiPort = 8001,
    [switch]$Graph,
    [switch]$Files,
    [string]$PythonPath,
    [ValidateRange(1, 300)]
    [int]$StartupTimeoutSeconds = 30
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"

$ProjectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$ComposeFile = Join-Path $ProjectRoot "docker-compose.yml"
$RunDirectory = Join-Path (Join-Path $ProjectRoot "data") "run"
$ManifestPath = Join-Path $RunDirectory "local-runtime-$Port.json"
$LogDirectory = Join-Path $RunDirectory "logs"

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

function Resolve-Python311 {
    param([string]$RequestedPath)

    $candidate = $null
    if ([string]::IsNullOrWhiteSpace($RequestedPath)) {
        $candidate = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
        if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            throw "Python 3.11 venv was not found at $candidate. Run setup_local.ps1 or pass -PythonPath."
        }
        $candidate = (Resolve-Path -LiteralPath $candidate).Path
    }
    elseif (Test-Path -LiteralPath $RequestedPath -PathType Leaf) {
        $candidate = (Resolve-Path -LiteralPath $RequestedPath).Path
    }
    else {
        $matches = @(Get-Command -Name $RequestedPath -All -CommandType Application -ErrorAction SilentlyContinue)
        if ($matches.Count -eq 0) {
            throw "The executable supplied by -PythonPath was not found: $RequestedPath"
        }
        $candidate = [string]$matches[0].Source
    }

    $probe = "import json,sys; print(json.dumps({'version': '.'.join(map(str, sys.version_info[:3])), 'executable': sys.executable}))"
    $output = @(& $candidate -c $probe 2>&1)
    if ($LASTEXITCODE -ne 0 -or $output.Count -eq 0) {
        throw "Unable to validate the Python interpreter."
    }
    try {
        $identity = ([string]$output[-1]) | ConvertFrom-Json
    }
    catch {
        throw "Unable to validate the Python interpreter identity."
    }
    if (([string]$identity.version) -notmatch '^3\.11\.') {
        throw "Python 3.11 is required; detected: $($identity.version)"
    }
    return Get-NormalizedPath -Path ([string]$identity.executable)
}

function Assert-PortAvailable {
    param([int]$LocalPort)

    $listener = New-Object System.Net.Sockets.TcpListener(
        [System.Net.IPAddress]::Loopback,
        $LocalPort
    )
    try {
        $listener.Start()
    }
    catch {
        throw "Port $LocalPort is already occupied; no process was started."
    }
    finally {
        try { $listener.Stop() } catch { }
    }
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

function Invoke-Compose {
    param([string[]]$Arguments)
    $dockerMatches = @(Get-Command -Name "docker" -CommandType Application -ErrorAction SilentlyContinue)
    if ($dockerMatches.Count -eq 0) {
        throw "Docker CLI was not found."
    }
    $dockerCommand = [string]$dockerMatches[0].Source
    & $dockerCommand compose @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Docker Compose command failed with exit code $LASTEXITCODE."
    }
}

function ConvertTo-ProcessArgument {
    param([string]$Value)
    if ($Value -notmatch '[\s"]') {
        return $Value
    }
    return '"' + ($Value.Replace('"', '\"')) + '"'
}

function Test-CoreDependenciesReady {
    param([object]$Response)
    if ($null -eq $Response -or $null -eq $Response.dependencies) {
        return $false
    }
    foreach ($name in @("postgres", "redis")) {
        $dependency = $Response.dependencies.$name
        if (
            $null -eq $dependency -or
            $dependency.enabled -ne $true -or
            $dependency.ok -ne $true -or
            $dependency.ready -ne $true
        ) {
            return $false
        }
    }
    return $true
}

if ($Mode -eq "minimal" -and ($Graph -or $Files)) {
    throw "-Graph and -Files require -Mode standard; minimal mode never invokes Docker."
}
if (Test-Path -LiteralPath $ManifestPath) {
    throw "A runtime manifest already exists for port $Port. Run stop_local.ps1 first: $ManifestPath"
}

$Python = Resolve-Python311 -RequestedPath $PythonPath
Assert-PortAvailable -LocalPort $Port

if ($Mode -eq "standard") {
    $requestedPorts = @($Port, $PostgresPort, $RedisPort, $RedisUiPort)
    if (@($requestedPorts | Select-Object -Unique).Count -ne $requestedPorts.Count) {
        throw "API, PostgreSQL, Redis, and Redis UI ports must be distinct."
    }
    foreach ($dependencyPort in @($PostgresPort, $RedisPort, $RedisUiPort)) {
        Assert-PortAvailable -LocalPort $dependencyPort
    }
}

$ComposeEnabled = $Mode -eq "standard"
$ComposeProject = if ($ComposeEnabled) { Get-ComposeProjectName -RootPath $ProjectRoot } else { "" }
$ComposeDataRoot = if ($ComposeEnabled) {
    Join-Path (Join-Path $RunDirectory "compose") $ComposeProject
}
else {
    ""
}
$ComposeProfiles = @()
$ComposeServices = @()
$ComposeNeedsRollback = $false
$Process = $null
try {
if ($ComposeEnabled) {
    if (-not (Test-Path -LiteralPath $ComposeFile -PathType Leaf)) {
        throw "docker-compose.yml was not found at $ComposeFile"
    }
    $ComposeServices = @("postgres", "redis")
    if ($Files) {
        $ComposeProfiles += "files"
        $ComposeServices += "minio"
    }
    if ($Graph) {
        $ComposeProfiles += "graph"
        $ComposeServices += "neo4j"
    }
    $composeArguments = @("--project-name", $ComposeProject, "--file", $ComposeFile)
    foreach ($profile in $ComposeProfiles) {
        $composeArguments += @("--profile", $profile)
    }
    $composeEnvironmentNames = @(
        "TIANGONG_DATA_ROOT",
        "TIANGONG_POSTGRES_PORT",
        "TIANGONG_REDIS_PORT",
        "TIANGONG_REDIS_UI_PORT"
    )
    $previousComposeEnvironment = @{}
    foreach ($name in $composeEnvironmentNames) {
        $previousComposeEnvironment[$name] = [System.Environment]::GetEnvironmentVariable($name, "Process")
    }
    try {
        [System.IO.Directory]::CreateDirectory($ComposeDataRoot) | Out-Null
        $env:TIANGONG_DATA_ROOT = $ComposeDataRoot
        $env:TIANGONG_POSTGRES_PORT = [string]$PostgresPort
        $env:TIANGONG_REDIS_PORT = [string]$RedisPort
        $env:TIANGONG_REDIS_UI_PORT = [string]$RedisUiPort
        $composeArguments += @("up", "-d") + $ComposeServices
        $ComposeNeedsRollback = $true
        Invoke-Compose -Arguments $composeArguments
    }
    finally {
        foreach ($name in $composeEnvironmentNames) {
            [System.Environment]::SetEnvironmentVariable(
                $name,
                $previousComposeEnvironment[$name],
                "Process"
            )
        }
    }
}

[System.IO.Directory]::CreateDirectory($RunDirectory) | Out-Null
[System.IO.Directory]::CreateDirectory($LogDirectory) | Out-Null
$StdOutPath = Join-Path $LogDirectory "uvicorn-$Port.stdout.log"
$StdErrPath = Join-Path $LogDirectory "uvicorn-$Port.stderr.log"
$Arguments = @(
    "-m",
    "uvicorn",
    "src.main:app",
    "--app-dir",
    (ConvertTo-ProcessArgument -Value $ProjectRoot),
    "--host",
    "127.0.0.1",
    "--port",
    [string]$Port,
    "--no-access-log"
)

$EnvironmentNames = @(
    "APP_RUNTIME_MODE",
    "DB_PORT",
    "REDIS_PORT",
    "MINIO_ENABLED",
    "NEO4J_ENABLED"
)
$PreviousEnvironment = @{}
foreach ($name in $EnvironmentNames) {
    $PreviousEnvironment[$name] = [System.Environment]::GetEnvironmentVariable($name, "Process")
}

try {
    $env:APP_RUNTIME_MODE = $Mode
    $env:DB_PORT = [string]$PostgresPort
    $env:REDIS_PORT = [string]$RedisPort
    $env:MINIO_ENABLED = if ($Files) { "true" } else { "false" }
    $env:NEO4J_ENABLED = if ($Graph) { "true" } else { "false" }
    $Process = Start-Process `
        -FilePath $Python `
        -ArgumentList $Arguments `
        -WorkingDirectory $ProjectRoot `
        -WindowStyle Hidden `
        -RedirectStandardOutput $StdOutPath `
        -RedirectStandardError $StdErrPath `
        -PassThru
}
finally {
    foreach ($name in $EnvironmentNames) {
        [System.Environment]::SetEnvironmentVariable($name, $PreviousEnvironment[$name], "Process")
    }
}

$Manifest = [ordered]@{
    schema_version = 1
    project_root = $ProjectRoot
    pid = [int]$Process.Id
    python_path = $Python
    port = $Port
    app_module = "src.main:app"
    app_dir = $ProjectRoot
    mode = $Mode
    compose_enabled = $ComposeEnabled
    compose_project = $ComposeProject
    compose_file = $ComposeFile
    compose_data_root = $ComposeDataRoot
    compose_services = @($ComposeServices)
    compose_profiles = @($ComposeProfiles)
    dependency_ports = [ordered]@{
        postgres = $PostgresPort
        redis = $RedisPort
        redis_ui = $RedisUiPort
    }
    created_at_utc = [DateTime]::UtcNow.ToString("o")
}
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText(
    $ManifestPath,
    ($Manifest | ConvertTo-Json -Depth 5),
    $Utf8NoBom
)

$BaseUrl = "http://127.0.0.1:$Port"
$Deadline = [DateTime]::UtcNow.AddSeconds($StartupTimeoutSeconds)
$Ready = $false
while ([DateTime]::UtcNow -lt $Deadline) {
    try {
        $health = Invoke-RestMethod -Uri "$BaseUrl/health" -Method Get -TimeoutSec 2
        if ($health.status -eq "ok") {
            if ($Mode -eq "minimal") {
                $Ready = $true
                break
            }
            $dependencies = Invoke-RestMethod -Uri "$BaseUrl/health/deps" -Method Get -TimeoutSec 5
            if (Test-CoreDependenciesReady -Response $dependencies) {
                $Ready = $true
                break
            }
        }
    }
    catch { }
    Start-Sleep -Milliseconds 250
}
if (-not $Ready) {
    throw "Local API did not satisfy $Mode readiness within $StartupTimeoutSeconds seconds."
}
$ComposeNeedsRollback = $false
}
catch {
    if ($null -ne $Process) {
        try { Stop-Process -Id ([int]$Process.Id) -Force -ErrorAction SilentlyContinue } catch { }
    }
    if ($ComposeNeedsRollback) {
        try {
            Invoke-Compose -Arguments @(
                "--project-name", $ComposeProject, "--file", $ComposeFile, "down"
            )
        }
        catch { }
    }
    Remove-Item -LiteralPath $ManifestPath -Force -ErrorAction SilentlyContinue
    throw
}

Write-Host "PASS local API started | mode=$Mode port=$Port pid=$($Process.Id)"
Write-Host "Manifest: $ManifestPath"
