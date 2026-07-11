[CmdletBinding()]
param(
    [string]$PythonPath,
    [string]$VenvPath
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"

$ProjectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$RequirementsPath = Join-Path $ProjectRoot "requirements.txt"
$ExampleEnvPath = Join-Path $ProjectRoot ".env.example"
$EnvPath = Join-Path $ProjectRoot ".env"

if ([string]::IsNullOrWhiteSpace($VenvPath)) {
    $VenvPath = Join-Path $ProjectRoot ".venv"
}
elseif (-not [System.IO.Path]::IsPathRooted($VenvPath)) {
    $VenvPath = Join-Path $ProjectRoot $VenvPath
}
$VenvPath = [System.IO.Path]::GetFullPath($VenvPath)

function Get-PythonVersion {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Command,
        [string[]]$PrefixArguments = @()
    )

    try {
        $output = @(
            & $Command @PrefixArguments -c "import sys; print('.'.join(str(part) for part in sys.version_info[:3]))" 2>&1
        )
        $exitCode = $LASTEXITCODE
    }
    catch {
        return $null
    }

    if ($exitCode -ne 0 -or $output.Count -eq 0) {
        return $null
    }

    $version = ([string]$output[-1]).Trim()
    if ($version -notmatch '^\d+\.\d+\.\d+$') {
        return $null
    }
    return $version
}

function Test-Python311 {
    param([string]$Version)
    return -not [string]::IsNullOrWhiteSpace($Version) -and $Version -match '^3\.11\.'
}

function New-PythonSelection {
    param(
        [string]$Command,
        [string[]]$PrefixArguments,
        [string]$Version
    )
    return [pscustomobject]@{
        Command = $Command
        PrefixArguments = $PrefixArguments
        Version = $Version
    }
}

function Resolve-Python311 {
    if (-not [string]::IsNullOrWhiteSpace($PythonPath)) {
        $explicitCommand = $null
        if (Test-Path -LiteralPath $PythonPath -PathType Leaf) {
            $explicitCommand = (Resolve-Path -LiteralPath $PythonPath).Path
        }
        else {
            $explicit = Get-Command -Name $PythonPath -CommandType Application -ErrorAction SilentlyContinue
            if ($null -ne $explicit) {
                $explicitCommand = $explicit.Source
            }
        }

        if ([string]::IsNullOrWhiteSpace($explicitCommand)) {
            throw "The executable supplied by -PythonPath was not found: $PythonPath"
        }

        $explicitVersion = Get-PythonVersion -Command $explicitCommand
        if (-not (Test-Python311 -Version $explicitVersion)) {
            throw "-PythonPath must resolve to Python 3.11; detected: $explicitVersion"
        }
        return New-PythonSelection -Command $explicitCommand -PrefixArguments @() -Version $explicitVersion
    }

    $candidates = @()

    $pyLauncher = Get-Command -Name "py" -CommandType Application -ErrorAction SilentlyContinue
    if ($null -ne $pyLauncher) {
        $candidates += [pscustomobject]@{
            Command = $pyLauncher.Source
            PrefixArguments = @("-3.11")
        }
    }

    $pythonCommand = Get-Command -Name "python" -CommandType Application -ErrorAction SilentlyContinue
    if ($null -ne $pythonCommand) {
        $candidates += [pscustomobject]@{
            Command = $pythonCommand.Source
            PrefixArguments = @()
        }
    }

    $python311Command = Get-Command -Name "python3.11" -CommandType Application -ErrorAction SilentlyContinue
    if ($null -ne $python311Command) {
        $candidates += [pscustomobject]@{
            Command = $python311Command.Source
            PrefixArguments = @()
        }
    }

    foreach ($candidate in $candidates) {
        $version = Get-PythonVersion -Command $candidate.Command -PrefixArguments $candidate.PrefixArguments
        if (Test-Python311 -Version $version) {
            return New-PythonSelection -Command $candidate.Command -PrefixArguments $candidate.PrefixArguments -Version $version
        }
    }

    throw "Python 3.11 was not found. Install it or pass -PythonPath explicitly."
}

if (-not (Test-Path -LiteralPath $RequirementsPath -PathType Leaf)) {
    throw "requirements.txt was not found at $RequirementsPath"
}

$VenvPython = Join-Path $VenvPath "Scripts\python.exe"
if (Test-Path -LiteralPath $VenvPath) {
    if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
        throw "The existing venv is invalid and was preserved: $VenvPath"
    }

    $venvVersion = Get-PythonVersion -Command $VenvPython
    if (-not (Test-Python311 -Version $venvVersion)) {
        throw "The existing venv must use Python 3.11 and was preserved; detected: $venvVersion"
    }
    Write-Host "Using existing Python $venvVersion venv: $VenvPath"
}
else {
    $selection = Resolve-Python311
    $prefixArguments = @($selection.PrefixArguments)
    Write-Host "Creating Python $($selection.Version) venv: $VenvPath"
    & $selection.Command @prefixArguments -m venv $VenvPath
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create venv at $VenvPath"
    }

    if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
        throw "The venv was created without the expected interpreter: $VenvPython"
    }
    $venvVersion = Get-PythonVersion -Command $VenvPython
    if (-not (Test-Python311 -Version $venvVersion)) {
        throw "The new venv is not Python 3.11; detected: $venvVersion"
    }
}

Write-Host "Installing pinned project dependencies..."
& $VenvPython -m pip install --requirement $RequirementsPath
if ($LASTEXITCODE -ne 0) {
    throw "Dependency installation failed."
}

if (Test-Path -LiteralPath $EnvPath) {
    Write-Host "Keeping existing .env unchanged."
}
elseif (Test-Path -LiteralPath $ExampleEnvPath -PathType Leaf) {
    Copy-Item -LiteralPath $ExampleEnvPath -Destination $EnvPath
    Write-Host "Created .env from .env.example."
}
else {
    Write-Warning ".env.example was not found; .env was not created."
}

Write-Host "Local setup complete. Activate with: $VenvPath\Scripts\Activate.ps1"
