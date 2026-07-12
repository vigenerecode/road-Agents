[CmdletBinding()]
param(
    [string]$PythonPath
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"

$ProjectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$ComposeFile = Join-Path $ProjectRoot "docker-compose.yml"
$Scripts = @(
    "setup_local.ps1",
    "start_local.ps1",
    "stop_local.ps1",
    "smoke_local.ps1",
    "verify_local.ps1",
    "run_local_demo.ps1"
)
$Failures = New-Object System.Collections.Generic.List[string]

function Write-Pass {
    param([string]$Check)
    Write-Host "PASS $Check"
}

function Write-Fail {
    param([string]$Check)
    $script:Failures.Add($Check)
    Write-Host "FAIL $Check"
}

function Invoke-NativeCheck {
    param(
        [string]$Name,
        [string]$FilePath,
        [string[]]$Arguments
    )
    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        Write-Fail -Check "$Name (exit $LASTEXITCODE)"
        return
    }
    Write-Pass -Check $Name
}

function Resolve-Python311 {
    if ([string]::IsNullOrWhiteSpace($PythonPath)) {
        $candidate = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    }
    else {
        $candidate = $PythonPath
    }
    if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) {
        throw "Python interpreter was not found: $candidate"
    }
    $candidate = (Resolve-Path -LiteralPath $candidate).Path
    $version = @(& $candidate -c "import sys; print('.'.join(map(str, sys.version_info[:3])))" 2>&1)
    if ($LASTEXITCODE -ne 0 -or $version.Count -eq 0 -or ([string]$version[-1]) -notmatch '^3\.11\.') {
        throw "Python 3.11 is required."
    }
    Write-Pass -Check "Python 3.11"
    return $candidate
}

Push-Location $ProjectRoot
try {
    $Python = Resolve-Python311
    Invoke-NativeCheck -Name "pip check" -FilePath $Python -Arguments @("-m", "pip", "check")
    Invoke-NativeCheck -Name "import src.main" -FilePath $Python -Arguments @("-c", "import src.main")
    Invoke-NativeCheck -Name "compileall" -FilePath $Python -Arguments @("-m", "compileall", "-q", "src", "scripts", "test")
    Invoke-NativeCheck -Name "pytest" -FilePath $Python -Arguments @("-m", "pytest")

    foreach ($scriptName in $Scripts) {
        $scriptPath = Join-Path $PSScriptRoot $scriptName
        $tokens = $null
        $errors = $null
        [void][System.Management.Automation.Language.Parser]::ParseFile(
            $scriptPath,
            [ref]$tokens,
            [ref]$errors
        )
        if ($errors.Count -gt 0) {
            $errors | Out-String | Write-Error
            Write-Fail -Check "PowerShell parser $scriptName"
        }
        else {
            Write-Pass -Check "PowerShell parser $scriptName"
        }
    }

    $DemoScript = Join-Path $PSScriptRoot "run_local_demo.py"
    $DemoOutputBase = [System.IO.Path]::Combine(
        [System.IO.Path]::GetTempPath(),
        "tiangong-demo-runs"
    )
    $DemoRunId = "verify-$([Guid]::NewGuid().ToString('N'))"
    Invoke-NativeCheck -Name "P8 fixture demo" -FilePath $Python -Arguments @(
        $DemoScript,
        "--mode", "fixture",
        "--output-base", $DemoOutputBase,
        "--run-id", $DemoRunId
    )

    $dockerMatches = @(Get-Command -Name "docker" -CommandType Application -ErrorAction SilentlyContinue)
    if ($dockerMatches.Count -eq 0) {
        Write-Fail -Check "docker compose config default/files/graph (Docker CLI missing)"
    }
    else {
        $dockerCommand = [string]$dockerMatches[0].Source
        Invoke-NativeCheck -Name "compose config default" -FilePath $dockerCommand -Arguments @(
            "compose", "--project-name", "tiangong-verify", "--file", $ComposeFile, "config"
        )
        Invoke-NativeCheck -Name "compose config files" -FilePath $dockerCommand -Arguments @(
            "compose", "--project-name", "tiangong-verify", "--file", $ComposeFile, "--profile", "files", "config"
        )
        Invoke-NativeCheck -Name "compose config graph" -FilePath $dockerCommand -Arguments @(
            "compose", "--project-name", "tiangong-verify", "--file", $ComposeFile, "--profile", "graph", "config"
        )
    }

    $git = Get-Command -Name "git" -CommandType Application -ErrorAction SilentlyContinue
    if ($null -eq $git) {
        Write-Fail -Check "git diff --check (Git missing)"
    }
    else {
        Invoke-NativeCheck -Name "git diff --check" -FilePath $git.Source -Arguments @(
            "-C", $ProjectRoot, "diff", "--check"
        )
    }

    $runtimeScanTargets = @(
        Get-ChildItem -LiteralPath (Join-Path $ProjectRoot "src") -Recurse -File |
            Where-Object { $_.Extension -eq ".py" }
        Get-ChildItem -LiteralPath (Join-Path $ProjectRoot "scripts") -Recurse -File |
            Where-Object { $_.Extension -in @(".py", ".ps1") }
        Get-Item -LiteralPath (Join-Path $ProjectRoot "requirements.txt")
        Get-Item -LiteralPath $ComposeFile
    )
    $removedVectorName = 'mil' + 'vus'
    $removedRuntimePattern = 'py' + $removedVectorName +
        '|' + $removedVectorName + 'db/' +
        '|zil' + 'liz/attu' +
        '|docker/' + 'etcd_data'
    $forbiddenRuntime = Select-String `
        -LiteralPath @($runtimeScanTargets | ForEach-Object { $_.FullName }) `
        -Pattern $removedRuntimePattern `
        -CaseSensitive:$false `
        -ErrorAction SilentlyContinue
    if ($null -ne $forbiddenRuntime) {
        $forbiddenRuntime | Select-Object -First 20 | ForEach-Object { Write-Host $_ }
        Write-Fail -Check "bounded removed-runtime residual scan"
    }
    else {
        Write-Pass -Check "bounded removed-runtime residual scan"
    }

    $wildcardDeletePattern = '(?i)Remove-' +
        'Item.*-Re' +
        'curse.*\x2a'
    $globalPythonKillPattern = '(?i)(?:task' +
        'kill|Stop-' +
        'Process).*py' +
        'thon'
    $unsafePattern = '(?i)[a-z]:\\users\\|' +
        $globalPythonKillPattern +
        '|' + $wildcardDeletePattern
    $unsafeScriptPatterns = Select-String `
        -Path ($Scripts | ForEach-Object { Join-Path $PSScriptRoot $_ }) `
        -Pattern $unsafePattern `
        -ErrorAction SilentlyContinue
    if ($null -ne $unsafeScriptPatterns) {
        $unsafeScriptPatterns | Select-Object -First 20 | ForEach-Object { Write-Host $_ }
        Write-Fail -Check "bounded unsafe-script residual scan"
    }
    else {
        Write-Pass -Check "bounded unsafe-script residual scan"
    }

}
finally {
    Pop-Location
}

if ($Failures.Count -gt 0) {
    Write-Host "FAIL verification summary | $($Failures.Count) check(s) failed"
    exit 1
}
Write-Host "PASS verification summary"
