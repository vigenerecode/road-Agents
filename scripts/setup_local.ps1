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

function Get-PythonIdentity {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Command,
        [string[]]$PrefixArguments = @()
    )

    $probe = "import json, sys; print(json.dumps({'version': '.'.join(str(part) for part in sys.version_info[:3]), 'executable': sys.executable, 'prefix': sys.prefix, 'base_prefix': sys.base_prefix}))"
    try {
        $output = @(
            & $Command @PrefixArguments -c $probe 2>&1
        )
        $exitCode = $LASTEXITCODE
    }
    catch {
        return $null
    }

    if ($exitCode -ne 0 -or $output.Count -eq 0) {
        return $null
    }

    $jsonLine = $null
    for ($index = $output.Count - 1; $index -ge 0; $index--) {
        $line = ([string]$output[$index]).Trim()
        if (-not [string]::IsNullOrWhiteSpace($line)) {
            $jsonLine = $line
            break
        }
    }
    if ([string]::IsNullOrWhiteSpace($jsonLine)) {
        return $null
    }

    try {
        $identity = $jsonLine | ConvertFrom-Json
    }
    catch {
        return $null
    }

    $version = ([string]$identity.version).Trim()
    $executable = ([string]$identity.executable).Trim()
    $prefix = ([string]$identity.prefix).Trim()
    $basePrefix = ([string]$identity.base_prefix).Trim()
    if (
        $version -notmatch '^\d+\.\d+\.\d+$' -or
        [string]::IsNullOrWhiteSpace($executable) -or
        [string]::IsNullOrWhiteSpace($prefix) -or
        [string]::IsNullOrWhiteSpace($basePrefix)
    ) {
        return $null
    }

    return [pscustomobject]@{
        Version = $version
        Executable = $executable
        Prefix = $prefix
        BasePrefix = $basePrefix
    }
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

function Get-NormalizedPath {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Path
    )

    try {
        $fullPath = [System.IO.Path]::GetFullPath($Path)
    }
    catch {
        return $null
    }

    $pathRoot = [System.IO.Path]::GetPathRoot($fullPath)
    if ([string]::Equals(
        $fullPath,
        $pathRoot,
        [System.StringComparison]::OrdinalIgnoreCase
    )) {
        return $fullPath
    }

    $trimCharacters = [char[]]@(
        [System.IO.Path]::DirectorySeparatorChar,
        [System.IO.Path]::AltDirectorySeparatorChar
    )
    return $fullPath.TrimEnd($trimCharacters)
}

function Assert-VenvIdentity {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ExpectedVenvPath,
        [Parameter(Mandatory = $true)]
        [string]$VenvPython,
        [Parameter(Mandatory = $true)]
        [ValidateSet("existing", "new")]
        [string]$Context
    )

    $venvConfig = Join-Path $ExpectedVenvPath "pyvenv.cfg"
    if (-not (Test-Path -LiteralPath $venvConfig -PathType Leaf)) {
        throw "The $Context venv is invalid because pyvenv.cfg is missing and was preserved: $ExpectedVenvPath"
    }
    if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
        throw "The $Context venv is invalid because its interpreter is missing and was preserved: $ExpectedVenvPath"
    }

    $identity = Get-PythonIdentity -Command $VenvPython
    if ($null -eq $identity -or -not (Test-Python311 -Version $identity.Version)) {
        $detectedVersion = if ($null -eq $identity) { "unknown" } else { $identity.Version }
        throw "The $Context venv must use Python 3.11 and was preserved; detected: $detectedVersion"
    }

    $expectedPrefix = Get-NormalizedPath -Path $ExpectedVenvPath
    $actualPrefix = Get-NormalizedPath -Path $identity.Prefix
    $basePrefix = Get-NormalizedPath -Path $identity.BasePrefix
    if (
        [string]::IsNullOrWhiteSpace($expectedPrefix) -or
        [string]::IsNullOrWhiteSpace($actualPrefix) -or
        [string]::IsNullOrWhiteSpace($basePrefix)
    ) {
        throw "The $Context venv identity is invalid and was preserved: $ExpectedVenvPath"
    }
    if ([string]::Equals(
        $actualPrefix,
        $basePrefix,
        [System.StringComparison]::OrdinalIgnoreCase
    )) {
        throw "The $Context venv identity is not isolated from its base interpreter and was preserved: $ExpectedVenvPath"
    }
    if (-not [string]::Equals(
        $actualPrefix,
        $expectedPrefix,
        [System.StringComparison]::OrdinalIgnoreCase
    )) {
        throw "The $Context venv identity does not match the requested path and was preserved: $ExpectedVenvPath"
    }

    return $identity
}

function Resolve-Python311 {
    if (-not [string]::IsNullOrWhiteSpace($PythonPath)) {
        $explicitCommand = $null
        if (Test-Path -LiteralPath $PythonPath -PathType Leaf) {
            $explicitCommand = (Resolve-Path -LiteralPath $PythonPath).Path
        }
        else {
            $explicitMatches = @(
                Get-Command -Name $PythonPath -All -CommandType Application -ErrorAction SilentlyContinue
            )
            if ($explicitMatches.Count -gt 0) {
                $explicitCommand = [string]$explicitMatches[0].Source
            }
        }

        if ([string]::IsNullOrWhiteSpace($explicitCommand)) {
            throw "The executable supplied by -PythonPath was not found: $PythonPath"
        }

        $explicitIdentity = Get-PythonIdentity -Command $explicitCommand
        if ($null -eq $explicitIdentity -or -not (Test-Python311 -Version $explicitIdentity.Version)) {
            $detectedVersion = if ($null -eq $explicitIdentity) { "unknown" } else { $explicitIdentity.Version }
            throw "-PythonPath must resolve to Python 3.11; detected: $detectedVersion"
        }
        return New-PythonSelection -Command $explicitCommand -PrefixArguments @() -Version $explicitIdentity.Version
    }

    $candidates = @()

    foreach ($pyLauncher in @(
        Get-Command -Name "py" -All -CommandType Application -ErrorAction SilentlyContinue
    )) {
        $candidates += [pscustomobject]@{
            Command = $pyLauncher.Source
            PrefixArguments = @("-3.11")
        }
    }

    foreach ($pythonCommand in @(
        Get-Command -Name "python" -All -CommandType Application -ErrorAction SilentlyContinue
    )) {
        $candidates += [pscustomobject]@{
            Command = $pythonCommand.Source
            PrefixArguments = @()
        }
    }

    foreach ($python311Command in @(
        Get-Command -Name "python3.11" -All -CommandType Application -ErrorAction SilentlyContinue
    )) {
        $candidates += [pscustomobject]@{
            Command = $python311Command.Source
            PrefixArguments = @()
        }
    }

    $seenCandidates = @{}
    foreach ($candidate in $candidates) {
        $command = [string]$candidate.Command
        $prefixArguments = @($candidate.PrefixArguments)
        $candidateKey = $command.ToLowerInvariant() + "`n" + ($prefixArguments -join "`n")
        if ($seenCandidates.ContainsKey($candidateKey)) {
            continue
        }
        $seenCandidates[$candidateKey] = $true

        $identity = Get-PythonIdentity -Command $command -PrefixArguments $prefixArguments
        if ($null -ne $identity -and (Test-Python311 -Version $identity.Version)) {
            return New-PythonSelection -Command $command -PrefixArguments $prefixArguments -Version $identity.Version
        }
    }

    throw "Python 3.11 was not found. Install it or pass -PythonPath explicitly."
}

if (-not (Test-Path -LiteralPath $RequirementsPath -PathType Leaf)) {
    throw "requirements.txt was not found at $RequirementsPath"
}

$VenvPython = Join-Path $VenvPath "Scripts\python.exe"
if (Test-Path -LiteralPath $VenvPath) {
    $venvIdentity = Assert-VenvIdentity -ExpectedVenvPath $VenvPath -VenvPython $VenvPython -Context "existing"
    Write-Host "Using existing Python $($venvIdentity.Version) venv: $VenvPath"
}
else {
    $selection = Resolve-Python311
    $prefixArguments = @($selection.PrefixArguments)
    Write-Host "Creating Python $($selection.Version) venv: $VenvPath"
    & $selection.Command @prefixArguments -m venv $VenvPath
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create venv at $VenvPath"
    }

    $venvIdentity = Assert-VenvIdentity -ExpectedVenvPath $VenvPath -VenvPython $VenvPython -Context "new"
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
