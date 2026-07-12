from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from pydantic import ValidationError

from src.core.config import Settings
from src.infra import vector_store


ROOT = Path(__file__).resolve().parents[1]
SETUP_SCRIPT = ROOT / "scripts" / "setup_local.ps1"
POWERSHELL_EXE = (
    Path(os.environ.get("SystemRoot", r"C:\Windows"))
    / "System32"
    / "WindowsPowerShell"
    / "v1.0"
    / "powershell.exe"
)

EXPECTED_REQUIREMENTS = {
    "alembic==1.18.4",
    "asyncpg==0.30.0",
    "bcrypt==5.0.0",
    "chromadb==1.5.9",
    "dashscope==1.25.16",
    "fastapi==0.135.1",
    "httpx==0.28.1",
    "langchain==1.2.15",
    "langchain-community==0.4.1",
    "langchain-core==1.2.28",
    "langchain-deepseek==1.0.1",
    "langchain-openai==1.1.12",
    "langgraph==1.1.6",
    "langgraph-checkpoint==4.0.1",
    "langgraph-checkpoint-redis==0.4.0",
    "langgraph-prebuilt==1.0.9",
    "llama-index-core==0.14.20",
    "llama-index-readers-file==0.6.0",
    "loguru==0.7.3",
    "minio==7.2.18",
    "neo4j==5.28.2",
    "psycopg2==2.9.11",
    "pydantic==2.12.5",
    "pydantic-settings==2.13.1",
    "PyJWT==2.12.1",
    "PyYAML==6.0.3",
    "python-dotenv==1.2.2",
    "redis==7.3.0",
    "SQLAlchemy==2.0.48",
    "starlette==0.52.1",
    "tqdm==4.67.3",
    "uvicorn[standard]==0.42.0",
    "pytest==9.0.2",
    "pytest-asyncio==1.3.0",
}


def test_settings_have_no_milvus_or_vector_backend_switch() -> None:
    assert {"MILVUS_HOST", "MILVUS_PORT", "VECTOR_BACKEND"}.isdisjoint(
        Settings.model_fields
    )


def test_runtime_settings_default_to_minimal_with_optional_dependencies_disabled() -> None:
    settings = Settings(_env_file=None)

    assert settings.APP_RUNTIME_MODE == "minimal"
    assert settings.MINIO_ENABLED is False
    assert settings.NEO4J_ENABLED is False
    assert settings.DEPENDENCY_CHECK_TIMEOUT_SECONDS == 2.0
    assert settings.CRITIC_MODE == "shadow"
    assert settings.CRITIC_TIMEOUT_SECONDS == 8.0
    assert settings.CRITIC_MIN_CONFIDENCE == 0.75
    assert settings.CRITIC_RUBRIC_VERSION == "medical_critic_v1"


def test_p4c_settings_reject_online_critic_enforcement() -> None:
    with pytest.raises(ValidationError, match="P4-D"):
        Settings(_env_file=None, CRITIC_MODE="enforce_high_risk")


@pytest.mark.parametrize("mode", ["off", "shadow"])
def test_p4c_settings_accept_only_non_enforcing_critic_modes(mode: str) -> None:
    settings = Settings(_env_file=None, CRITIC_MODE=mode)

    assert settings.CRITIC_MODE == mode


@pytest.mark.parametrize("timeout", [0, -0.1, 10.1])
def test_critic_timeout_is_positive_and_bounded(timeout: float) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, CRITIC_TIMEOUT_SECONDS=timeout)


@pytest.mark.parametrize("confidence", [-0.01, 1.01])
def test_critic_min_confidence_is_a_probability(confidence: float) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, CRITIC_MIN_CONFIDENCE=confidence)


@pytest.mark.parametrize("runtime_mode", ["minimal", "standard"])
def test_runtime_mode_accepts_only_supported_values(runtime_mode: str) -> None:
    settings = Settings(_env_file=None, APP_RUNTIME_MODE=runtime_mode)

    assert settings.APP_RUNTIME_MODE == runtime_mode


def test_runtime_mode_rejects_unsupported_value() -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None, APP_RUNTIME_MODE="full")

    assert exc_info.value.errors()[0]["type"] == "literal_error"


@pytest.mark.parametrize("timeout", [0.01, 10.0])
def test_dependency_timeout_accepts_bounded_values(timeout: float) -> None:
    settings = Settings(
        _env_file=None,
        DEPENDENCY_CHECK_TIMEOUT_SECONDS=timeout,
    )

    assert settings.DEPENDENCY_CHECK_TIMEOUT_SECONDS == timeout


@pytest.mark.parametrize("timeout", [0, -0.1, 10.1])
def test_dependency_timeout_is_positive_and_bounded(timeout: float) -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(
            _env_file=None,
            DEPENDENCY_CHECK_TIMEOUT_SECONDS=timeout,
        )

    assert exc_info.value.errors()[0]["type"] in {
        "greater_than",
        "less_than_equal",
    }


def test_settings_ignore_removed_keys_in_an_existing_env_file(tmp_path: Path) -> None:
    legacy_env = tmp_path / ".env"
    legacy_env.write_text(
        "MILVUS_HOST=localhost\nMILVUS_PORT=19530\nVECTOR_BACKEND=chroma\n",
        encoding="utf-8",
    )

    settings = Settings(_env_file=legacy_env)

    assert settings.VECTOR_STORE_PATH == "data/chroma"


def test_settings_reject_unknown_key_in_an_existing_env_file(tmp_path: Path) -> None:
    legacy_env = tmp_path / ".env"
    legacy_env.write_text(
        "MILVUS_HOST=localhost\n"
        "MILVUS_PORT=19530\n"
        "VECTOR_BACKEND=chroma\n"
        "DB_PASSWROD=must-not-be-silently-ignored\n",
        encoding="utf-8",
    )

    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=legacy_env)

    assert "db_passwrod" in str(exc_info.value).lower()


def test_settings_reject_unknown_constructor_argument() -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None, DB_PASSWROD="must-not-be-silently-ignored")

    assert "DB_PASSWROD" in str(exc_info.value)


def test_vector_store_factory_has_only_the_chroma_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    settings = SimpleNamespace(VECTOR_STORE_PATH=str(tmp_path / "chroma"))
    monkeypatch.setattr(vector_store, "get_settings", lambda: settings)
    vector_store.get_vector_store.cache_clear()

    try:
        store = vector_store.get_vector_store()
    finally:
        vector_store.get_vector_store.cache_clear()

    assert isinstance(store, vector_store.ChromaVectorStore)
    source = (ROOT / "src" / "infra" / "vector_store.py").read_text(
        encoding="utf-8"
    )
    assert "VECTOR_BACKEND" not in source
    assert "milvus" not in source.lower()


def test_requirements_are_the_pinned_direct_dependency_set() -> None:
    lines = {
        line.strip()
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }

    assert lines == EXPECTED_REQUIREMENTS
    assert not any(
        re.match(r"pymilvus(?:\[.*?\])?(?:[<>=!~]|$)", line, re.IGNORECASE)
        for line in lines
    )


def test_legacy_milvus_modules_are_removed() -> None:
    assert not (ROOT / "src" / "infra" / "milvus_client.py").exists()
    assert not (ROOT / "src" / "infra" / "milvus_store.py").exists()


def test_compose_has_only_local_runtime_services_and_profiles() -> None:
    compose = yaml.safe_load(
        (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    )
    services = compose["services"]

    assert set(services) == {"postgres", "redis", "minio", "neo4j"}
    assert {
        name for name, service in services.items() if "profiles" not in service
    } == {"postgres", "redis"}
    assert services["minio"]["profiles"] == ["files"]
    assert services["neo4j"]["profiles"] == ["graph"]


def test_compose_has_no_milvus_resources_or_stale_named_volumes() -> None:
    compose_path = ROOT / "docker-compose.yml"
    compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    text = compose_path.read_text(encoding="utf-8").lower()

    assert not compose.get("volumes")
    for forbidden in (
        "./docker/etcd_data",
        "./docker/milvus_data",
        "etcd_data:",
        "milvus_data:",
        "milvusdb/",
        "zilliz/attu",
    ):
        assert forbidden not in text


def test_setup_local_is_portable_and_powershell_51_parseable() -> None:
    assert SETUP_SCRIPT.exists()
    source = SETUP_SCRIPT.read_text(encoding="utf-8")

    assert "$PSScriptRoot" in source
    assert not re.search(r"(?i)[a-z]:\\users\\", source)
    assert re.search(r"\[string\]\s*\$PythonPath", source)
    assert re.search(r"\[string\]\s*\$VenvPath", source)
    assert "sys.version_info" in source
    assert "sys.executable" in source
    assert "sys.prefix" in source
    assert "sys.base_prefix" in source
    assert re.search(r"(?i)Get-Command[^\r\n]+python", source)
    assert "-3.11" in source
    assert "python3.11" in source
    assert "SkipInstall" not in source
    assert "Remove-Item" not in source
    assert "pip install --upgrade" not in source.lower()

    env = os.environ.copy()
    env["SETUP_SCRIPT_UNDER_TEST"] = str(SETUP_SCRIPT)
    parse_command = (
        "$tokens = $null; $errors = $null; "
        "[void][System.Management.Automation.Language.Parser]::ParseFile("
        "$env:SETUP_SCRIPT_UNDER_TEST, [ref]$tokens, [ref]$errors); "
        "if ($errors.Count -gt 0) { $errors | Out-String | Write-Error; exit 1 }"
    )
    result = subprocess.run(
        [
            str(POWERSHELL_EXE),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            parse_command,
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _create_fake_setup_project(tmp_path: Path, name: str) -> tuple[Path, Path]:
    project_root = tmp_path / name
    scripts_path = project_root / "scripts"
    scripts_path.mkdir(parents=True)
    copied_script = scripts_path / "setup_local.ps1"
    shutil.copy2(SETUP_SCRIPT, copied_script)
    (project_root / "requirements.txt").write_text("", encoding="utf-8")
    return project_root, copied_script


def _write_python_forwarder(
    path: Path,
    interpreter: Path,
    *,
    invocation_marker: Path | None = None,
    python_path: Path | None = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["@echo off"]
    if invocation_marker is not None:
        lines.append(f'>>"{invocation_marker}" echo invoked')
    if python_path is not None:
        lines.append(f'set "PYTHONPATH={python_path}"')
    lines.extend((f'"{interpreter}" %*', "exit /b %ERRORLEVEL%"))
    path.write_text("\r\n".join(lines) + "\r\n", encoding="ascii")


def _run_setup(
    copied_script: Path,
    project_root: Path,
    *arguments: str,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            str(POWERSHELL_EXE),
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(copied_script),
            *arguments,
        ],
        cwd=project_root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _isolate_base_python_pip(tmp_path: Path, env: dict[str, str]) -> Path:
    shadow_root = tmp_path / "pip-shadow"
    pip_package = shadow_root / "pip"
    pip_package.mkdir(parents=True)
    (pip_package / "__init__.py").write_text("", encoding="utf-8")
    invocation_marker = tmp_path / "base-pip-was-invoked.txt"
    (pip_package / "__main__.py").write_text(
        "from pathlib import Path\n"
        f"Path({str(invocation_marker)!r}).write_text('invoked', encoding='utf-8')\n"
        "raise SystemExit(86)\n",
        encoding="utf-8",
    )
    env["PYTHONPATH"] = str(shadow_root)
    env["PIP_REQUIRE_VIRTUALENV"] = "true"
    return invocation_marker


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell behavior test")
def test_setup_local_creates_requested_venv_and_preserves_existing_env(
    tmp_path: Path,
) -> None:
    assert sys.version_info[:2] == (3, 11)
    project_root, copied_script = _create_fake_setup_project(
        tmp_path, "fake-project"
    )
    (project_root / ".env.example").write_text(
        "APP_NAME=from-example\n",
        encoding="utf-8",
    )
    sentinel = b"APP_NAME=keep-existing\r\nSENTINEL=unchanged\r\n"
    env_path = project_root / ".env"
    env_path.write_bytes(sentinel)
    venv_path = tmp_path / "requested-venv"

    result = _run_setup(
        copied_script,
        project_root,
        "-PythonPath",
        sys.executable,
        "-VenvPath",
        str(venv_path),
    )

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    venv_python = venv_path / "Scripts" / "python.exe"
    assert venv_python.exists()
    version = subprocess.run(
        [
            str(venv_python),
            "-c",
            "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert version.stdout.strip() == "3.11"
    assert not (project_root / ".venv").exists()
    assert env_path.read_bytes() == sentinel


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell behavior test")
def test_setup_local_rejects_non_311_existing_venv_without_deleting_it(
    tmp_path: Path,
) -> None:
    project_root, copied_script = _create_fake_setup_project(
        tmp_path, "reject-non-311"
    )
    venv_path = tmp_path / "existing-venv"
    scripts_path = venv_path / "Scripts"
    scripts_path.mkdir(parents=True)
    fake_python = scripts_path / "python.exe"
    shutil.copy2(os.environ["ComSpec"], fake_python)
    (venv_path / "pyvenv.cfg").write_text(
        "home = C:\\not-python-311\n",
        encoding="utf-8",
    )
    marker = venv_path / "keep-me.txt"
    marker.write_text("must survive", encoding="utf-8")

    result = _run_setup(
        copied_script,
        project_root,
        "-PythonPath",
        sys.executable,
        "-VenvPath",
        str(venv_path),
    )

    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "Python 3.11" in output
    assert marker.read_text(encoding="utf-8") == "must survive"
    assert fake_python.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell behavior test")
def test_setup_local_explicit_python_name_uses_first_application_match(
    tmp_path: Path,
) -> None:
    assert sys.version_info[:2] == (3, 11)
    project_root, copied_script = _create_fake_setup_project(
        tmp_path, "explicit-python-resolution"
    )
    first_bin = tmp_path / "first-bin"
    second_bin = tmp_path / "second-bin"
    first_marker = tmp_path / "first-python-invoked.txt"
    second_marker = tmp_path / "second-python-invoked.txt"
    _write_python_forwarder(
        first_bin / "python.cmd",
        Path(sys.executable),
        invocation_marker=first_marker,
    )
    _write_python_forwarder(
        second_bin / "python.cmd",
        Path(sys.executable),
        invocation_marker=second_marker,
    )
    venv_path = tmp_path / "explicit-requested-venv"
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join(
        (str(first_bin), str(second_bin), str(Path(os.environ["SystemRoot"]) / "System32"))
    )

    result = _run_setup(
        copied_script,
        project_root,
        "-PythonPath",
        "python",
        "-VenvPath",
        str(venv_path),
        env=env,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert (venv_path / "Scripts" / "python.exe").exists()
    assert first_marker.exists()
    assert not second_marker.exists()
    assert "System.Object[]" not in output


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell behavior test")
def test_setup_local_auto_discovery_checks_each_python_source_in_order(
    tmp_path: Path,
) -> None:
    assert sys.version_info[:2] == (3, 11)
    project_root, copied_script = _create_fake_setup_project(
        tmp_path, "automatic-python-resolution"
    )
    first_bin = tmp_path / "non-311-bin"
    second_bin = tmp_path / "python-311-bin"
    fake_site = tmp_path / "fake-python-310-site"
    fake_site.mkdir()
    (fake_site / "sitecustomize.py").write_text(
        "import sys\nsys.version_info = (3, 10, 0, 'final', 0)\n",
        encoding="utf-8",
    )
    first_marker = tmp_path / "non-311-invoked.txt"
    second_marker = tmp_path / "python-311-invoked.txt"
    _write_python_forwarder(
        first_bin / "python.cmd",
        Path(sys.executable),
        invocation_marker=first_marker,
        python_path=fake_site,
    )
    _write_python_forwarder(
        second_bin / "python.cmd",
        Path(sys.executable),
        invocation_marker=second_marker,
    )
    venv_path = tmp_path / "auto-requested-venv"
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join(
        (str(first_bin), str(second_bin), str(Path(os.environ["SystemRoot"]) / "System32"))
    )

    result = _run_setup(
        copied_script,
        project_root,
        "-VenvPath",
        str(venv_path),
        env=env,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert (venv_path / "Scripts" / "python.exe").exists()
    assert first_marker.exists()
    assert second_marker.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell behavior test")
def test_setup_local_requires_pyvenv_cfg_and_preserves_directory(
    tmp_path: Path,
) -> None:
    project_root, copied_script = _create_fake_setup_project(
        tmp_path, "missing-pyvenv-config"
    )
    venv_path = tmp_path / "missing-pyvenv-cfg"
    scripts_path = venv_path / "Scripts"
    scripts_path.mkdir(parents=True)
    shutil.copy2(Path(os.environ["SystemRoot"]) / "py.exe", scripts_path / "python.exe")
    marker = venv_path / "keep-me.txt"
    marker.write_text("must survive", encoding="utf-8")
    env = os.environ.copy()
    pip_marker = _isolate_base_python_pip(tmp_path, env)

    result = _run_setup(
        copied_script,
        project_root,
        "-VenvPath",
        str(venv_path),
        env=env,
    )

    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "pyvenv.cfg" in output
    assert "Installing pinned project dependencies" not in output
    assert marker.read_text(encoding="utf-8") == "must survive"
    assert not pip_marker.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell behavior test")
def test_setup_local_rejects_real_311_interpreter_outside_target_venv(
    tmp_path: Path,
) -> None:
    project_root, copied_script = _create_fake_setup_project(
        tmp_path, "wrong-venv-identity"
    )
    venv_path = tmp_path / "fake-target-venv"
    scripts_path = venv_path / "Scripts"
    scripts_path.mkdir(parents=True)
    shutil.copy2(Path(os.environ["SystemRoot"]) / "py.exe", scripts_path / "python.exe")
    (venv_path / "pyvenv.cfg").write_text(
        "home = C:\\not-the-target-venv\n",
        encoding="utf-8",
    )
    marker = venv_path / "keep-me.txt"
    marker.write_text("must survive", encoding="utf-8")
    env = os.environ.copy()
    pip_marker = _isolate_base_python_pip(tmp_path, env)

    result = _run_setup(
        copied_script,
        project_root,
        "-VenvPath",
        str(venv_path),
        env=env,
    )

    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "venv identity" in output.lower()
    assert "Installing pinned project dependencies" not in output
    assert marker.read_text(encoding="utf-8") == "must survive"
    assert not pip_marker.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell behavior test")
def test_setup_local_validates_new_venv_identity_before_installing(
    tmp_path: Path,
) -> None:
    project_root, copied_script = _create_fake_setup_project(
        tmp_path, "wrong-new-venv-identity"
    )
    creator = tmp_path / "fake-venv-creator.cmd"
    creator.write_text(
        "\r\n".join(
            (
                "@echo off",
                'if /I "%~1"=="-m" goto maybe_create',
                "goto forward",
                ":maybe_create",
                'if /I not "%~2"=="venv" goto forward',
                'mkdir "%~3\\Scripts"',
                f'copy /Y "{Path(os.environ["SystemRoot"]) / "py.exe"}" '
                '"%~3\\Scripts\\python.exe" >nul',
                '>"%~3\\pyvenv.cfg" echo home = C:\\not-the-target-venv',
                '>"%~3\\keep-me.txt" echo must survive',
                "exit /b 0",
                ":forward",
                f'"{Path(sys.executable)}" %*',
                "exit /b %ERRORLEVEL%",
            )
        )
        + "\r\n",
        encoding="ascii",
    )
    venv_path = tmp_path / "new-fake-target-venv"
    env = os.environ.copy()
    pip_marker = _isolate_base_python_pip(tmp_path, env)

    result = _run_setup(
        copied_script,
        project_root,
        "-PythonPath",
        str(creator),
        "-VenvPath",
        str(venv_path),
        env=env,
    )

    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "new venv identity" in output.lower()
    assert "Installing pinned project dependencies" not in output
    assert (venv_path / "keep-me.txt").read_text(encoding="utf-8").strip() == (
        "must survive"
    )
    assert not pip_marker.exists()
