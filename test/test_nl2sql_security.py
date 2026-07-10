# test/test_nl2sql_security.py
"""NL2SQL 安全校验测试：确保 PII 敏感字段无法通过任何常见 SQL 写法泄露。

对应 code-review Critical #1：原正则要求 patients 在前、phone/id_card 在后，
`SELECT p.phone FROM patients p` 这种字段在前的写法可绕过。
"""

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
