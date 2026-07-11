from pathlib import Path

import sqlalchemy as sa
from alembic.config import Config
from alembic.script import Script, ScriptDirectory

from src.modules.medical.model import Consultation


ROOT = Path(__file__).resolve().parents[1]
PREVIOUS_HEAD = "56b80cf07752"
NEW_COMMENT = "向量索引中的文档 ID"
LEGACY_COMMENT = "向量化后在 Milvus 中的文档 ID"


def _script_directory() -> ScriptDirectory:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    return ScriptDirectory.from_config(config)


def _new_head_revision() -> Script:
    scripts = _script_directory()
    heads = scripts.get_heads()

    assert len(heads) == 1
    head = scripts.get_revision(heads[0])
    assert head is not None
    assert head.revision != PREVIOUS_HEAD, "expected a new migration after the previous head"
    assert head.down_revision == PREVIOUS_HEAD
    return head


def _capture_alter_column(monkeypatch, migration):
    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def record(*args, **kwargs) -> None:
        calls.append((args, kwargs))

    monkeypatch.setattr(migration.op, "alter_column", record)
    return calls


def _assert_alter_column_call(
    calls,
    *,
    old_name: str,
    new_name: str,
    comment: str,
    existing_comment: str,
) -> None:
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert args == ("consultations", old_name)
    assert set(kwargs) == {
        "new_column_name",
        "existing_type",
        "existing_nullable",
        "comment",
        "existing_comment",
    }
    assert kwargs["new_column_name"] == new_name
    assert isinstance(kwargs["existing_type"], sa.String)
    assert kwargs["existing_type"].length == 100
    assert kwargs["existing_nullable"] is True
    assert kwargs["comment"] == comment
    assert kwargs["existing_comment"] == existing_comment


def test_consultation_uses_backend_neutral_vector_document_id() -> None:
    columns = Consultation.__table__.columns

    assert "vector_doc_id" in columns
    assert "milvus_doc_id" not in columns
    column = columns["vector_doc_id"]
    assert isinstance(column.type, sa.String)
    assert column.type.length == 100
    assert column.nullable is True
    assert column.comment == NEW_COMMENT


def test_vector_document_id_migration_is_the_only_head_with_actual_parent() -> None:
    head = _new_head_revision()

    assert _script_directory().get_heads() == [head.revision]


def test_vector_document_id_upgrade_renames_column_and_updates_comment(monkeypatch) -> None:
    migration = _new_head_revision().module
    calls = _capture_alter_column(monkeypatch, migration)

    migration.upgrade()

    _assert_alter_column_call(
        calls,
        old_name="milvus_doc_id",
        new_name="vector_doc_id",
        comment=NEW_COMMENT,
        existing_comment=LEGACY_COMMENT,
    )


def test_vector_document_id_downgrade_restores_column_name_and_comment(monkeypatch) -> None:
    migration = _new_head_revision().module
    calls = _capture_alter_column(monkeypatch, migration)

    migration.downgrade()

    _assert_alter_column_call(
        calls,
        old_name="vector_doc_id",
        new_name="milvus_doc_id",
        comment=LEGACY_COMMENT,
        existing_comment=NEW_COMMENT,
    )
