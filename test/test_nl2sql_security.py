# test/test_nl2sql_security.py
"""NL2SQL 安全校验测试：确保结构化只读策略不会泄露数据或失控执行。

对应 code-review Critical #1：原正则要求 patients 在前、phone/id_card 在后，
`SELECT p.phone FROM patients p` 这种字段在前的写法可绕过。
"""

import pytest
from langchain_core.messages import AIMessage

from src.agents.knowledge import nl2sql
from src.agents.knowledge.nl2sql import _validate_sql


def test_blocks_phone_before_patients():
    """字段在表名之前的写法（最常见）必须被拦截。"""
    ok, _ = _validate_sql("SELECT p.phone FROM patients p")
    assert ok is False


def test_blocks_id_card_before_patients():
    """id_card 同理，字段在前也要拦。"""
    ok, _ = _validate_sql("SELECT p.id_card FROM patients p LIMIT 10")
    assert ok is False


def test_blocks_phone_after_patients():
    """原来能拦的顺序（表在前字段在后）仍要拦，不能因修复而回退。"""
    ok, _ = _validate_sql("SELECT phone FROM patients WHERE id = 1")
    assert ok is False


def test_blocks_star_from_patients():
    """SELECT * FROM patients 会取出所有列（含 phone/id_card），必须拦。"""
    ok, _ = _validate_sql("SELECT * FROM patients")
    assert ok is False


def test_allows_safe_patients_count():
    """不涉及敏感字段的患者统计应放行。"""
    ok, sql = _validate_sql("SELECT COUNT(*) FROM patients")
    assert ok is True
    assert "LIMIT" in sql.upper()


def test_allows_non_patient_query():
    """与 patients 无关的查询正常放行。"""
    ok, _ = _validate_sql("SELECT COUNT(*) FROM consultations")
    assert ok is True


def test_blocks_non_select():
    """非 SELECT 仍拦（回归保护）。"""
    ok, _ = _validate_sql("DELETE FROM patients")
    assert ok is False


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT p FROM patients p",
        "SELECT (p) FROM patients p",
        "SELECT ROW(p.*) FROM patients AS p",
        "SELECT row_to_json(p) FROM patients p",
        "SELECT to_jsonb(p) FROM patients p",
        "SELECT json_agg(p) FROM patients p",
        "SELECT jsonb_agg(p) FROM patients p",
        "SELECT array_agg(p) FROM patients p",
        "SELECT p.* FROM patients p",
    ],
)
def test_blocks_patient_composite_and_serialized_rows(sql):
    ok, _ = _validate_sql(sql)
    assert ok is False


@pytest.mark.parametrize(
    "function_name",
    [
        "current_setting",
        "set_config",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_stat_file",
        "lo_import",
        "lo_export",
        "dblink",
        "dblink_exec",
        "pg_sleep",
    ],
)
def test_blocks_dangerous_postgres_functions(function_name):
    ok, _ = _validate_sql(f"SELECT {function_name}('x')")
    assert ok is False


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1; SELECT 2",
        "SELECT 1 -- comment",
        "SELECT /* comment */ 1",
        "SELECT 'unterminated",
        'SELECT "unterminated',
    ],
)
def test_rejects_multiple_statements_comments_and_malformed_quotes(sql):
    ok, _ = _validate_sql(sql)
    assert ok is False


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT id FROM consultations LIMIT 101",
        "SELECT id FROM consultations LIMIT ALL",
        "SELECT id FROM consultations LIMIT $1",
        "SELECT id FROM consultations LIMIT 50 + 1",
        "SELECT id FROM consultations LIMIT 10 LIMIT 5",
    ],
)
def test_rejects_unbounded_or_unsupported_top_level_limits(sql):
    ok, _ = _validate_sql(sql)
    assert ok is False


def test_nested_limit_does_not_replace_required_outer_limit():
    ok, sql = _validate_sql(
        "SELECT COUNT(*) FROM "
        "(SELECT id FROM consultations LIMIT 5) AS recent"
    )

    assert ok is True
    assert sql.endswith("AS recent LIMIT 100")


def test_literal_limit_and_dangerous_function_text_are_not_structural():
    ok, sql = _validate_sql(
        "SELECT 'unlimited current_setting(--not-a-comment)' AS note "
        "FROM consultations"
    )

    assert ok is True
    assert sql.endswith("LIMIT 100")


@pytest.mark.parametrize("limit", [1, 100])
def test_allows_supported_top_level_limit(limit):
    raw_sql = f"SELECT id FROM consultations LIMIT {limit}"
    ok, sql = _validate_sql(raw_sql)

    assert ok is True
    assert sql == raw_sql


class _PolicyRejectLLM:
    def __init__(self):
        self.calls = 0

    async def ainvoke(self, _messages):
        self.calls += 1
        if self.calls > 1:
            raise AssertionError("policy rejection must not call answer synthesis")
        return AIMessage(content="SELECT row_to_json(p) FROM patients p")


class _NoExecuteDB:
    def __init__(self):
        self.calls = 0

    async def execute(self, _statement):
        self.calls += 1
        raise AssertionError("policy rejection must not execute SQL")


async def test_policy_rejection_is_explicit_empty_and_transports_safety_code():
    llm = _PolicyRejectLLM()
    db = _NoExecuteDB()

    payload = await nl2sql.search_sql_with_evidence(
        "导出患者数据", llm, db, role="operator"
    )

    assert nl2sql.SQL_POLICY_REJECTED == "SQL_POLICY_REJECTED"
    assert payload.evidence == []
    assert payload.evidence_count == 0
    assert payload.safety_code == "SQL_POLICY_REJECTED"
    assert db.calls == 0
    assert llm.calls == 1
