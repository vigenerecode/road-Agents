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

from src.core.config import Settings
from src.infra import vector_store


ROOT = Path(__file__).resolve().parents[1]
SETUP_SCRIPT = ROOT / "scripts" / "setup_local.ps1"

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


def test_settings_ignore_removed_keys_in_an_existing_env_file(tmp_path: Path) -> None:
    legacy_env = tmp_path / ".env"
    legacy_env.write_text(
        "MILVUS_HOST=localhost\nMILVUS_PORT=19530\nVECTOR_BACKEND=chroma\n",
        encoding="utf-8",
    )

    settings = Settings(_env_file=legacy_env)

    assert settings.VECTOR_STORE_PATH == "data/chroma"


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
    assert re.search(r"(?i)Get-Command[^\r\n]+python", source)
    assert "-3.11" in source
    assert "python3.11" in source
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
            "powershell.exe",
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


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell behavior test")
def test_setup_local_creates_requested_venv_and_preserves_existing_env(
    tmp_path: Path,
) -> None:
    assert sys.version_info[:2] == (3, 11)
    project_root = tmp_path / "fake-project"
    scripts_path = project_root / "scripts"
    scripts_path.mkdir(parents=True)
    copied_script = scripts_path / "setup_local.ps1"
    shutil.copy2(SETUP_SCRIPT, copied_script)
    (project_root / "requirements.txt").write_text("", encoding="utf-8")
    (project_root / ".env.example").write_text(
        "APP_NAME=from-example\n",
        encoding="utf-8",
    )
    sentinel = b"APP_NAME=keep-existing\r\nSENTINEL=unchanged\r\n"
    env_path = project_root / ".env"
    env_path.write_bytes(sentinel)
    venv_path = tmp_path / "requested-venv"

    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(copied_script),
            "-PythonPath",
            sys.executable,
            "-VenvPath",
            str(venv_path),
        ],
        cwd=project_root,
        capture_output=True,
        text=True,
        check=False,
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
    assert SETUP_SCRIPT.exists()
    venv_path = tmp_path / "existing-venv"
    scripts_path = venv_path / "Scripts"
    scripts_path.mkdir(parents=True)
    fake_python = scripts_path / "python.exe"
    shutil.copy2(os.environ["ComSpec"], fake_python)
    marker = venv_path / "keep-me.txt"
    marker.write_text("must survive", encoding="utf-8")

    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(SETUP_SCRIPT),
            "-PythonPath",
            sys.executable,
            "-VenvPath",
            str(venv_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "Python 3.11" in output
    assert marker.read_text(encoding="utf-8") == "must survive"
    assert fake_python.exists()
