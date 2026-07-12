[CmdletBinding()]
param(
    [ValidateSet("fixture", "live")]
    [string]$Mode = "fixture",
    [string]$OutputBase,
    [string]$RunId,
    [string]$LiveServiceUrl,
    [string]$PythonPath
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"

$ProjectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$PythonScript = Join-Path $PSScriptRoot "run_local_demo.py"

function Resolve-Python311 {
    param([string]$RequestedPath)

    if ([string]::IsNullOrWhiteSpace($RequestedPath)) {
        $candidate = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    }
    elseif (Test-Path -LiteralPath $RequestedPath -PathType Leaf) {
        $candidate = (Resolve-Path -LiteralPath $RequestedPath).Path
    }
    else {
        $matches = @(Get-Command -Name $RequestedPath -All -CommandType Application -ErrorAction SilentlyContinue)
        if ($matches.Count -eq 0) {
            throw "The executable supplied by -PythonPath was not found."
        }
        $candidate = [string]$matches[0].Source
    }

    if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) {
        throw "Python 3.11 venv was not found. Run setup_local.ps1 or pass -PythonPath."
    }
    $candidate = (Resolve-Path -LiteralPath $candidate).Path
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
        throw "Python 3.11 is required."
    }
    return [string]$identity.executable
}

$Python = Resolve-Python311 -RequestedPath $PythonPath
$Arguments = @($PythonScript, "--mode", $Mode)
if (-not [string]::IsNullOrWhiteSpace($OutputBase)) {
    $Arguments += @("--output-base", $OutputBase)
}
if (-not [string]::IsNullOrWhiteSpace($RunId)) {
    $Arguments += @("--run-id", $RunId)
}
if (-not [string]::IsNullOrWhiteSpace($LiveServiceUrl)) {
    $Arguments += @("--live-service-url", $LiveServiceUrl)
}

Push-Location $ProjectRoot
try {
    & $Python @Arguments
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
