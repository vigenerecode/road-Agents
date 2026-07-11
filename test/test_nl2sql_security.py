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


@pytest.mark.parametrize(
    "sql",
    [
        'SELECT * FROM U&"patients" LIMIT 100',
        'SELECT p.U&"ph\\006fne" FROM patients p LIMIT 100',
        'SELECT U&"pg_sl\\0065ep"(10) LIMIT 1',
        'select * from u&"patients" limit 100',
        'SELECT  *  FROM  U & "patients"  LIMIT 100',
        'SELECT U&"patients" UESCAPE \'!\' LIMIT 100',
    ],
)
def test_rejects_postgres_unicode_escaped_identifiers(sql):
    ok, _ = _validate_sql(sql)
    assert ok is False


def test_unicode_escaped_identifier_text_inside_literal_is_not_structural():
    ok, sql = _validate_sql(
        'SELECT \'U&"patients" UESCAPE \'\'!\'\'\' AS note FROM consultations'
    )

    assert ok is True
    assert sql.endswith("LIMIT 100")


@pytest.mark.parametrize(
    "function_call",
    [
        "setval('seq', 1)",
        "nextval('seq')",
        "pg_terminate_backend(1)",
        "pg_cancel_backend(1)",
        "pg_advisory_lock(1)",
        "pg_try_advisory_lock(1)",
        "dblink_connect('x')",
        "dblink_disconnect('x')",
        "dblink_exec('x', 'DELETE FROM t')",
        "lo_open(1, 1)",
        "set_config('x', 'y', false)",
        "pg_sleep(1)",
        "custom_schema.user_defined_function(1)",
        '"custom_schema"."count"(1)',
        '"COUNT"(1)',
        'pg_catalog."pg_sleep"(1)',
    ],
)
def test_rejects_side_effecting_or_unknown_function_calls(function_call):
    ok, _ = _validate_sql(f"SELECT {function_call} LIMIT 1")
    assert ok is False


@pytest.mark.parametrize(
    "sql",
    [
        'SELECT "PG_CATALOG"."lower"(\'x\')',
        'SELECT "Pg_Catalog".count(*)',
    ],
)
def test_rejects_case_distinct_quoted_pg_catalog_schema(sql):
    ok, _ = _validate_sql(sql)
    assert ok is False


@pytest.mark.parametrize(
    "sql",
    [
        'SELECT "pg_catalog"."count"(*) FROM consultations',
        "SELECT pg_catalog.count(*) FROM consultations",
    ],
)
def test_allows_exact_or_unquoted_pg_catalog_schema(sql):
    ok, _ = _validate_sql(sql)
    assert ok is True


@pytest.mark.parametrize(
    "sql",
    [
        'SELECT "Phone" FROM "patients"',
        'SELECT "phone" FROM "Patients"',
    ],
)
def test_quoted_patient_identifiers_compare_case_sensitively(sql):
    ok, _ = _validate_sql(sql)
    assert ok is True


@pytest.mark.parametrize(
    "sql",
    [
        'SELECT "phone" FROM "patients"',
        "SELECT PhOnE FROM PaTiEnTs",
    ],
)
def test_exact_quoted_and_folded_unquoted_patient_pii_still_blocked(sql):
    ok, _ = _validate_sql(sql)
    assert ok is False


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT COUNT(*) FROM consultations",
        "SELECT SUM(id), AVG(id), MIN(id), MAX(id) FROM consultations",
        "SELECT COALESCE(LOWER('A'), UPPER('b'))",
        "SELECT DATE_TRUNC('day', created_at) FROM consultations",
        "SELECT EXTRACT(YEAR FROM created_at) FROM consultations",
        "SELECT ROUND(AVG(id), 2) FROM consultations",
        "SELECT CAST(id AS TEXT) FROM consultations",
        "SELECT pg_catalog.count(*) FROM consultations",
        'SELECT "pg_catalog"."count"(*) FROM consultations',
        "SELECT id FROM consultations WHERE id IN (SELECT id FROM consultations)",
        "SELECT EXISTS (SELECT 1 FROM consultations)",
        "SELECT COUNT(*) FILTER (WHERE id > 0) FROM consultations",
        "SELECT SUM(id) OVER (ORDER BY id) FROM consultations",
        "SELECT id = ANY(ARRAY[1, 2]) FROM consultations",
        "SELECT id > ALL(SELECT id FROM consultations) FROM consultations",
    ],
)
def test_allows_explicit_read_only_functions_and_sql_syntax(sql):
    ok, validated = _validate_sql(sql)
    assert ok is True
    assert "LIMIT" in validated.upper()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT id FROM consultations FOR UPDATE",
        "SELECT id FROM consultations FOR NO KEY UPDATE",
        "SELECT id FROM consultations FOR SHARE",
        "SELECT id FROM consultations FOR KEY SHARE",
    ],
)
def test_rejects_top_level_row_locking_clauses(sql):
    ok, _ = _validate_sql(sql)
    assert ok is False


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM "
        "(SELECT id FROM consultations FOR UPDATE) AS locked_rows",
        "SELECT EXISTS "
        "(SELECT 1 FROM consultations FOR NO KEY UPDATE)",
        "SELECT * FROM (SELECT * FROM "
        "(SELECT id FROM consultations FOR SHARE) AS shared_rows) AS nested",
        "SELECT EXISTS "
        "(SELECT 1 FROM consultations FOR KEY SHARE)",
    ],
)
def test_rejects_nested_row_locking_clauses_at_any_depth(sql):
    ok, _ = _validate_sql(sql)
    assert ok is False


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 'FOR UPDATE / FOR SHARE' AS note FROM consultations",
        "SELECT SUBSTRING('abcdef' FROM 2 FOR 3)",
    ],
)
def test_non_structural_or_non_locking_for_text_is_allowed(sql):
    ok, _ = _validate_sql(sql)
    assert ok is True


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
