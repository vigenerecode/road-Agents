import sys
from pathlib import Path
from types import SimpleNamespace

import sqlalchemy as sa
from alembic.config import Config
from alembic.script import Script, ScriptDirectory

from src.modules.medical.model import Consultation


ROOT = Path(__file__).resolve().parents[1]
PREVIOUS_HEAD = "56b80cf07752"
MIGRATION_REVISION = "8b4e1f7ca2d9"
NEW_COMMENT = "向量索引中的文档 ID"
LEGACY_COMMENT = "向量化后在 Milvus 中的文档 ID"


def _script_directory() -> ScriptDirectory:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    return ScriptDirectory.from_config(config)


def _migration_revision() -> Script:
    revision = _script_directory().get_revision(MIGRATION_REVISION)

    assert revision is not None
    return revision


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


def test_migration_lookup_ignores_a_later_current_head(monkeypatch) -> None:
    target_revision = SimpleNamespace(
        revision=MIGRATION_REVISION,
        down_revision=PREVIOUS_HEAD,
    )
    later_revision = SimpleNamespace(
        revision="later_revision",
        down_revision=MIGRATION_REVISION,
    )
    requested_revisions: list[str] = []

    class LaterHeadScripts:
        def get_heads(self) -> list[str]:
            return [later_revision.revision]

        def get_revision(self, revision: str):
            requested_revisions.append(revision)
            return {
                MIGRATION_REVISION: target_revision,
                later_revision.revision: later_revision,
            }[revision]

    monkeypatch.setattr(
        sys.modules[__name__],
        "_script_directory",
        lambda: LaterHeadScripts(),
    )

    revision = _migration_revision()

    assert requested_revisions == [MIGRATION_REVISION]
    assert revision is target_revision


def test_consultation_uses_backend_neutral_vector_document_id() -> None:
    columns = Consultation.__table__.columns

    assert "vector_doc_id" in columns
    assert "milvus_doc_id" not in columns
    column = columns["vector_doc_id"]
    assert isinstance(column.type, sa.String)
    assert column.type.length == 100
    assert column.nullable is True
    assert column.comment == NEW_COMMENT


def test_vector_document_id_migration_uses_actual_parent() -> None:
    revision = _migration_revision()

    assert revision.down_revision == PREVIOUS_HEAD


def test_migration_graph_has_only_one_head() -> None:
    assert len(_script_directory().get_heads()) == 1


def test_vector_document_id_upgrade_renames_column_and_updates_comment(monkeypatch) -> None:
    migration = _migration_revision().module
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
    migration = _migration_revision().module
    calls = _capture_alter_column(monkeypatch, migration)

    migration.downgrade()

    _assert_alter_column_call(
        calls,
        old_name="vector_doc_id",
        new_name="milvus_doc_id",
        comment=LEGACY_COMMENT,
        existing_comment=NEW_COMMENT,
    )
