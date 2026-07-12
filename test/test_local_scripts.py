from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = {
    name: ROOT / "scripts" / f"{name}.ps1"
    for name in ("setup_local", "start_local", "stop_local", "smoke_local", "verify_local")
}
POWERSHELL_EXE = (
    Path(os.environ.get("SystemRoot", r"C:\Windows"))
    / "System32"
    / "WindowsPowerShell"
    / "v1.0"
    / "powershell.exe"
)


def _run_powershell(
    command: str,
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
    timeout: int = 30,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            str(POWERSHELL_EXE),
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            command,
        ],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _copy_script_project(tmp_path: Path) -> Path:
    project = tmp_path / "isolated-project"
    scripts = project / "scripts"
    scripts.mkdir(parents=True)
    for script in SCRIPTS.values():
        if script.exists():
            shutil.copy2(script, scripts / script.name)
    shutil.copy2(ROOT / "docker-compose.yml", project / "docker-compose.yml")
    return project


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _manifest(
    project: Path,
    *,
    pid: int,
    port: int,
    python_path: str,
    compose_enabled: bool = False,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "project_root": str(project.resolve()),
        "pid": pid,
        "python_path": python_path,
        "port": port,
        "app_module": "src.main:app",
        "app_dir": str(project.resolve()),
        "mode": "minimal" if not compose_enabled else "standard",
        "compose_enabled": compose_enabled,
        "compose_project": "",
        "compose_file": str((project / "docker-compose.yml").resolve()),
        "compose_services": [],
        "compose_profiles": [],
        "created_at_utc": "2026-07-12T00:00:00Z",
    }


def test_local_scripts_are_portable_safe_and_powershell_51_parseable() -> None:
    for name, path in SCRIPTS.items():
        assert path.exists(), f"missing {path.name}"
        source = path.read_text(encoding="utf-8")
        assert "$PSScriptRoot" in source
        assert not re.search(r"(?i)[a-z]:\\users\\", source)
        assert not re.search(r"(?i)Remove-Item[^\r\n]*-[^\r\n]*Recurse[^\r\n]*\*", source)
        assert not re.search(r"(?i)(taskkill|Stop-Process)[^\r\n]*(python|pythonw)\b", source)
        assert "milvus" not in source.casefold()

        env = os.environ.copy()
        env["SCRIPT_UNDER_TEST"] = str(path)
        result = _run_powershell(
            "$tokens = $null; $errors = $null; "
            "[void][System.Management.Automation.Language.Parser]::ParseFile("
            "$env:SCRIPT_UNDER_TEST, [ref]$tokens, [ref]$errors); "
            "if ($errors.Count -gt 0) { $errors | Out-String | Write-Error; exit 1 }",
            cwd=ROOT,
            env=env,
        )
        assert result.returncode == 0, f"{name}: {result.stdout}{result.stderr}"


def test_start_script_declares_runtime_and_safety_contract() -> None:
    source = SCRIPTS["start_local"].read_text(encoding="utf-8")

    for expected in (
        'ValidateSet("minimal", "standard")',
        "$PythonPath",
        "$Port",
        "$PostgresPort",
        "$RedisPort",
        "$Graph",
        "$Files",
        "APP_RUNTIME_MODE",
        "DB_PORT",
        "REDIS_PORT",
        "TIANGONG_POSTGRES_PORT",
        "TIANGONG_REDIS_PORT",
        "MINIO_ENABLED",
        "NEO4J_ENABLED",
        "Start-Process",
        "-WindowStyle",
        "Hidden",
        "--app-dir",
        "src.main:app",
        "--no-access-log",
        "data",
        "run",
        "ConvertTo-Json",
        "postgres",
        "redis",
        "--project-name",
    ):
        assert expected in source
    assert re.search(r"(?is)minimal.*(?:Graph|Files).*(?:throw|Write-Error)", source)


def test_compose_services_do_not_use_global_container_names() -> None:
    source = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")

    assert "container_name:" not in source
    assert "${TIANGONG_DATA_ROOT:-./docker}" in source
    assert "${TIANGONG_POSTGRES_PORT:-5432}:5432" in source
    assert "${TIANGONG_REDIS_PORT:-6379}:6379" in source


def test_stop_script_requires_manifest_and_strict_process_identity() -> None:
    source = SCRIPTS["stop_local"].read_text(encoding="utf-8")

    for expected in (
        "ConvertFrom-Json",
        "Get-CimInstance",
        "Win32_Process",
        "src.main:app",
        "--app-dir",
        "--port",
        "project_root",
        "compose_project",
        "--project-name",
        "Stop-Process -Id",
    ):
        assert expected in source
    assert "Get-Process python" not in source
    assert "docker compose down" not in source


def test_smoke_script_runs_fixture_demo_without_live_fallback() -> None:
    source = SCRIPTS["smoke_local"].read_text(encoding="utf-8")

    for endpoint in ('"/"', '"/health"', '"/health/deps"', '"/docs"'):
        assert endpoint in source
    for marker in (
        "PASS",
        "FAIL",
        "P8 fixture demo",
        "vector_store",
        "postgres",
        "redis",
        "$PythonPath",
        "run_local_demo.py",
        '"--mode", "fixture"',
        "GetTempPath",
        "NewGuid",
    ):
        assert marker in source
    assert 'ValidateSet("minimal", "standard")' in source
    assert "SKIP P8" not in source
    assert '"--mode", "live"' not in source


def test_verify_script_runs_real_local_verification_contract() -> None:
    source = SCRIPTS["verify_local"].read_text(encoding="utf-8")

    for expected in (
        "3.11",
        "pip check",
        "import src.main",
        "compileall",
        "pytest",
        "Parser]::ParseFile",
        "--profile",
        "files",
        "graph",
        "git",
        "diff",
        "--check",
        '"run_local_demo.ps1"',
        "run_local_demo.py",
        '"--mode", "fixture"',
        "P8 fixture demo",
        "GetTempPath",
        "NewGuid",
    ):
        assert expected in source
    assert "SKIP P8" not in source


def test_verify_residual_scan_expands_bounded_directories_to_files() -> None:
    source = SCRIPTS["verify_local"].read_text(encoding="utf-8")

    assert "Get-ChildItem" in source
    assert "-Recurse" in source
    assert "-File" in source


def test_docker_resolution_uses_one_explicit_application_match() -> None:
    for name in ("start_local", "stop_local", "verify_local"):
        source = SCRIPTS[name].read_text(encoding="utf-8")
        assert "$dockerMatches = @(Get-Command" in source
        assert "$dockerMatches[0].Source" in source


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell behavior test")
def test_start_minimal_never_invokes_docker_and_writes_scoped_manifest(
    tmp_path: Path,
) -> None:
    project = _copy_script_project(tmp_path)
    marker = tmp_path / "docker-invoked.txt"
    start_marker = tmp_path / "start-process.txt"
    args_marker = tmp_path / "start-args.txt"
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    (fake_bin / "docker.cmd").write_text(
        f'@echo off\r\n>"{marker}" echo %*\r\nexit /b 0\r\n',
        encoding="ascii",
    )
    port = _free_port()
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join((str(fake_bin), env["PATH"]))
    env["START_SCRIPT"] = str(project / "scripts" / "start_local.ps1")
    env["START_MARKER"] = str(start_marker)
    env["ARGS_MARKER"] = str(args_marker)
    command = r"""
function global:Start-Process {
    param(
        [string]$FilePath,
        [object[]]$ArgumentList,
        [string]$WorkingDirectory,
        [object]$WindowStyle,
        [switch]$PassThru,
        [string]$RedirectStandardOutput,
        [string]$RedirectStandardError
    )
    Set-Content -LiteralPath $env:START_MARKER -Value $FilePath
    Set-Content -LiteralPath $env:ARGS_MARKER -Value ($ArgumentList -join "`n")
    [pscustomobject]@{ Id = 424242 }
}
function global:Invoke-RestMethod {
    param([string]$Uri, [int]$TimeoutSec, [object]$Method)
    if ($Uri -like '*/health') { return [pscustomobject]@{ status = 'ok' } }
    throw "unexpected URI: $Uri"
}
& $env:START_SCRIPT -Mode minimal -Port %PORT% -PythonPath %PYTHON% -StartupTimeoutSeconds 2
""".replace("%PORT%", str(port)).replace("%PYTHON%", "'" + sys.executable.replace("'", "''") + "'")

    result = _run_powershell(command, cwd=project, env=env)

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert start_marker.exists()
    assert not marker.exists(), output
    args = args_marker.read_text(encoding="utf-8")
    assert "src.main:app" in args
    assert "--app-dir" in args
    assert str(project.resolve()) in args
    assert "--no-access-log" in args
    manifest_path = project / "data" / "run" / f"local-runtime-{port}.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["pid"] == 424242
    assert manifest["project_root"].casefold() == str(project.resolve()).casefold()
    assert manifest["port"] == port
    assert manifest["compose_enabled"] is False


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell behavior test")
def test_start_rejects_an_occupied_port_before_starting_any_process(
    tmp_path: Path,
) -> None:
    project = _copy_script_project(tmp_path)
    start_marker = tmp_path / "start-process.txt"
    env = os.environ.copy()
    env["START_SCRIPT"] = str(project / "scripts" / "start_local.ps1")
    env["START_MARKER"] = str(start_marker)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = int(listener.getsockname()[1])
        command = r"""
function global:Start-Process {
    Set-Content -LiteralPath $env:START_MARKER -Value 'invoked'
    [pscustomobject]@{ Id = 424242 }
}
& $env:START_SCRIPT -Mode minimal -Port %PORT% -PythonPath %PYTHON% -StartupTimeoutSeconds 1
""".replace("%PORT%", str(port)).replace("%PYTHON%", "'" + sys.executable.replace("'", "''") + "'")
        result = _run_powershell(command, cwd=project, env=env)

    assert result.returncode != 0
    assert "port" in (result.stdout + result.stderr).casefold()
    assert not start_marker.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell behavior test")
def test_start_standard_rolls_back_its_compose_project_when_process_start_fails(
    tmp_path: Path,
) -> None:
    project = _copy_script_project(tmp_path)
    docker_marker = tmp_path / "docker-calls.txt"
    environment_marker = tmp_path / "environment.json"
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    (fake_bin / "docker.cmd").write_text(
        f'@echo off\r\n>>"{docker_marker}" echo %*\r\nexit /b 0\r\n',
        encoding="ascii",
    )
    ports = [_free_port() for _ in range(4)]
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join((str(fake_bin), env["PATH"]))
    env["START_SCRIPT"] = str(project / "scripts" / "start_local.ps1")
    env["ENVIRONMENT_MARKER"] = str(environment_marker)
    sentinels = {
        "TIANGONG_DATA_ROOT": "sentinel-data-root",
        "TIANGONG_POSTGRES_PORT": "sentinel-postgres",
        "TIANGONG_REDIS_PORT": "sentinel-redis",
        "TIANGONG_REDIS_UI_PORT": "sentinel-redis-ui",
        "APP_RUNTIME_MODE": "sentinel-mode",
        "DB_PORT": "sentinel-db-port",
        "REDIS_PORT": "sentinel-runtime-redis",
        "MINIO_ENABLED": "sentinel-minio",
        "NEO4J_ENABLED": "sentinel-neo4j",
    }
    env.update(sentinels)
    command = r"""
function global:Start-Process {
    throw 'simulated Start-Process failure'
}
try {
    & $env:START_SCRIPT `
        -Mode standard `
        -Port %PORT% `
        -PostgresPort %POSTGRES_PORT% `
        -RedisPort %REDIS_PORT% `
        -RedisUiPort %REDIS_UI_PORT% `
        -PythonPath %PYTHON% `
        -StartupTimeoutSeconds 1
    exit 0
}
catch {
    $snapshot = [ordered]@{}
    foreach ($name in @(
        'TIANGONG_DATA_ROOT',
        'TIANGONG_POSTGRES_PORT',
        'TIANGONG_REDIS_PORT',
        'TIANGONG_REDIS_UI_PORT',
        'APP_RUNTIME_MODE',
        'DB_PORT',
        'REDIS_PORT',
        'MINIO_ENABLED',
        'NEO4J_ENABLED'
    )) {
        $snapshot[$name] = [System.Environment]::GetEnvironmentVariable($name, 'Process')
    }
    $snapshot | ConvertTo-Json | Set-Content -LiteralPath $env:ENVIRONMENT_MARKER -Encoding UTF8
    exit 17
}
"""
    replacements = {
        "%PORT%": str(ports[0]),
        "%POSTGRES_PORT%": str(ports[1]),
        "%REDIS_PORT%": str(ports[2]),
        "%REDIS_UI_PORT%": str(ports[3]),
        "%PYTHON%": "'" + sys.executable.replace("'", "''") + "'",
    }
    for old, new in replacements.items():
        command = command.replace(old, new)

    result = _run_powershell(command, cwd=project, env=env)

    output = result.stdout + result.stderr
    assert result.returncode == 17, output
    calls = docker_marker.read_text(encoding="utf-8").splitlines()
    project_name = "tiangong-" + hashlib.sha256(
        str(project.resolve()).lower().encode()
    ).hexdigest()[:12]
    compose_scope = (
        f"compose --project-name {project_name} --file "
        f"{project / 'docker-compose.yml'}"
    )
    assert len(calls) == 2, calls
    assert calls[0].startswith(compose_scope), calls
    assert calls[0].endswith("up -d postgres redis"), calls
    assert calls[1] == f"{compose_scope} down", calls
    manifest_path = project / "data" / "run" / f"local-runtime-{ports[0]}.json"
    assert not manifest_path.exists()
    assert json.loads(environment_marker.read_text(encoding="utf-8-sig")) == sentinels


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell behavior test")
def test_stop_refuses_to_kill_a_live_process_with_a_mismatched_command_line(
    tmp_path: Path,
) -> None:
    project = _copy_script_project(tmp_path)
    port = _free_port()
    run_dir = project / "data" / "run"
    run_dir.mkdir(parents=True)
    manifest_path = run_dir / f"local-runtime-{port}.json"
    manifest_path.write_text(
        json.dumps(
            _manifest(
                project,
                pid=os.getpid(),
                port=port,
                python_path=sys.executable,
            )
        ),
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["STOP_SCRIPT"] = str(project / "scripts" / "stop_local.ps1")

    result = _run_powershell(
        f"& $env:STOP_SCRIPT -Port {port} -ShutdownTimeoutSeconds 2",
        cwd=project,
        env=env,
    )

    assert result.returncode != 0
    assert "mismatch" in (result.stdout + result.stderr).casefold()
    assert manifest_path.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell behavior test")
def test_stop_terminates_only_a_manifest_owned_matching_python_process(
    tmp_path: Path,
) -> None:
    project = _copy_script_project(tmp_path)
    port = _free_port()
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import time; time.sleep(60)",
            "uvicorn",
            "src.main:app",
            "--app-dir",
            str(project.resolve()),
            "--port",
            str(port),
        ]
    )
    try:
        run_dir = project / "data" / "run"
        run_dir.mkdir(parents=True)
        manifest_path = run_dir / f"local-runtime-{port}.json"
        manifest_path.write_text(
            json.dumps(
                _manifest(
                    project,
                    pid=child.pid,
                    port=port,
                    python_path=sys.executable,
                )
            ),
            encoding="utf-8",
        )
        env = os.environ.copy()
        env["STOP_SCRIPT"] = str(project / "scripts" / "stop_local.ps1")

        result = _run_powershell(
            f"& $env:STOP_SCRIPT -Port {port} -ShutdownTimeoutSeconds 5",
            cwd=project,
            env=env,
        )

        output = result.stdout + result.stderr
        assert result.returncode == 0, output
        child.wait(timeout=5)
        assert not manifest_path.exists()
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=5)


class _SmokeHandler(BaseHTTPRequestHandler):
    dependencies: dict[str, Any] = {}

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        if self.path == "/docs":
            payload = b"<html><body>Swagger UI</body></html>"
            content_type = "text/html"
        elif self.path == "/":
            payload = json.dumps({"name": "test", "status": "ok"}).encode()
            content_type = "application/json"
        elif self.path == "/health":
            payload = json.dumps({"status": "ok"}).encode()
            content_type = "application/json"
        elif self.path == "/health/deps":
            payload = json.dumps(self.dependencies).encode()
            content_type = "application/json"
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: object) -> None:
        return


def _dependency(enabled: bool, ok: bool | None, ready: bool) -> dict[str, Any]:
    return {"enabled": enabled, "ok": ok, "ready": ready}


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell behavior test")
def test_smoke_minimal_accepts_vector_not_ready_and_requires_others_disabled(
    tmp_path: Path,
) -> None:
    project = _copy_script_project(tmp_path)
    demo_marker = tmp_path / "fixture-demo.txt"
    demo_script = project / "scripts" / "run_local_demo.py"
    demo_script.write_text(
        "from pathlib import Path\n"
        "import argparse, sys\n"
        "p=argparse.ArgumentParser(); p.add_argument('--mode'); "
        "p.add_argument('--output-base'); p.add_argument('--run-id'); a=p.parse_args()\n"
        f"Path({str(demo_marker)!r}).write_text(a.mode + '\\n' + a.output_base + '\\n' + a.run_id)\n"
        "sys.stderr.write('bounded fixture warning\\n')\n",
        encoding="utf-8",
    )
    _SmokeHandler.dependencies = {
        "status": "degraded",
        "mode": "minimal",
        "trace_id": "trace-test",
        "dependencies": {
            "postgres": _dependency(False, None, False),
            "redis": _dependency(False, None, False),
            "minio": _dependency(False, None, False),
            "vector_store": _dependency(True, True, False),
            "neo4j": _dependency(False, None, False),
        },
    }
    server = ThreadingHTTPServer(("127.0.0.1", 0), _SmokeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = int(server.server_address[1])
        result = subprocess.run(
            [
                str(POWERSHELL_EXE),
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(project / "scripts" / "smoke_local.ps1"),
                "-Mode",
                "minimal",
                "-BaseUrl",
                f"http://127.0.0.1:{port}",
                "-PythonPath",
                sys.executable,
            ],
            cwd=project,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert output.count("PASS") >= 4
    assert "PASS P8 fixture demo" in output
    assert "SKIP" not in output
    assert "FAIL" not in output
    demo_lines = demo_marker.read_text(encoding="utf-8").splitlines()
    assert demo_lines[0] == "fixture"
    assert "tiangong-demo-runs" in demo_lines[1]
    assert demo_lines[2].startswith("smoke-")
