[CmdletBinding()]
param(
    [ValidateSet("minimal", "standard")]
    [string]$Mode = "minimal",
    [string]$BaseUrl = "http://127.0.0.1:8080",
    [switch]$Graph,
    [switch]$Files,
    [ValidateRange(1, 30)]
    [int]$RequestTimeoutSeconds = 5
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"

$ProjectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$BaseUrl = $BaseUrl.TrimEnd("/")
$Failures = New-Object System.Collections.Generic.List[string]

function Write-Pass {
    param([string]$Check)
    Write-Host "PASS $Check"
}

function Write-Fail {
    param([string]$Check, [string]$Reason)
    $script:Failures.Add("$Check`: $Reason")
    Write-Host "FAIL $Check | $Reason"
}

function Get-JsonEndpoint {
    param([string]$Path)
    return Invoke-RestMethod -Uri "$BaseUrl$Path" -Method Get -TimeoutSec $RequestTimeoutSeconds
}

function Assert-DisabledDependency {
    param([string]$Name, [object]$Dependency)
    if (
        $null -eq $Dependency -or
        $Dependency.enabled -ne $false -or
        $null -ne $Dependency.ok -or
        $Dependency.ready -ne $false
    ) {
        Write-Fail -Check "dependency $Name" -Reason "expected disabled/ok=null/ready=false"
        return
    }
    Write-Pass -Check "dependency $Name disabled"
}

function Assert-ReadyDependency {
    param([string]$Name, [object]$Dependency)
    if (
        $null -eq $Dependency -or
        $Dependency.enabled -ne $true -or
        $Dependency.ok -ne $true -or
        $Dependency.ready -ne $true
    ) {
        Write-Fail -Check "dependency $Name" -Reason "expected enabled/ok=true/ready=true"
        return
    }
    Write-Pass -Check "dependency $Name ready"
}

try {
    $root = Get-JsonEndpoint -Path "/"
    if ($root.status -ne "ok") { throw "status is not ok" }
    Write-Pass -Check "GET /"
}
catch {
    Write-Fail -Check "GET /" -Reason "request or contract failed"
}

try {
    $health = Get-JsonEndpoint -Path "/health"
    if ($health.status -ne "ok") { throw "status is not ok" }
    Write-Pass -Check "GET /health"
}
catch {
    Write-Fail -Check "GET /health" -Reason "request or contract failed"
}

$deps = $null
try {
    $deps = Get-JsonEndpoint -Path "/health/deps"
    if ([string]$deps.mode -ne $Mode) { throw "mode mismatch" }
    if ([string]::IsNullOrWhiteSpace([string]$deps.trace_id)) { throw "trace_id missing" }
    if ($null -eq $deps.dependencies) { throw "dependencies missing" }
    Write-Pass -Check "GET /health/deps"
}
catch {
    Write-Fail -Check "GET /health/deps" -Reason "request or contract failed"
}

if ($null -ne $deps -and $null -ne $deps.dependencies) {
    $vector = $deps.dependencies.vector_store
    if ($null -eq $vector -or $vector.enabled -ne $true -or $vector.ok -ne $true) {
        Write-Fail -Check "dependency vector_store" -Reason "expected enabled and ok=true"
    }
    else {
        Write-Pass -Check "dependency vector_store healthy (ready may be false)"
    }

    if ($Mode -eq "minimal") {
        foreach ($name in @("postgres", "redis", "minio", "neo4j")) {
            Assert-DisabledDependency -Name $name -Dependency $deps.dependencies.$name
        }
    }
    else {
        Assert-ReadyDependency -Name "postgres" -Dependency $deps.dependencies.postgres
        Assert-ReadyDependency -Name "redis" -Dependency $deps.dependencies.redis
        if ($Files) {
            Assert-ReadyDependency -Name "minio" -Dependency $deps.dependencies.minio
        }
        else {
            Assert-DisabledDependency -Name "minio" -Dependency $deps.dependencies.minio
        }
        if ($Graph) {
            Assert-ReadyDependency -Name "neo4j" -Dependency $deps.dependencies.neo4j
        }
        else {
            Assert-DisabledDependency -Name "neo4j" -Dependency $deps.dependencies.neo4j
        }
    }
}

try {
    $docs = Invoke-WebRequest -Uri ($BaseUrl + "/docs") -Method Get -UseBasicParsing -TimeoutSec $RequestTimeoutSeconds
    if ([int]$docs.StatusCode -ne 200) { throw "unexpected status" }
    Write-Pass -Check "GET /docs"
}
catch {
    Write-Fail -Check "GET /docs" -Reason "request failed"
}

Write-Host "SKIP P8 fixture/live checks | P8 fixture is not available yet."
if ($Failures.Count -gt 0) {
    Write-Host "FAIL smoke summary | $($Failures.Count) check(s) failed"
    exit 1
}
Write-Host "PASS smoke summary | mode=$Mode root=$ProjectRoot"
