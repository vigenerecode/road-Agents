# src/agents/knowledge/nl2sql.py

from __future__ import annotations
import asyncio
import re
import json
from loguru import logger
from langchain_core.messages import SystemMessage
from langchain_core.language_models import BaseChatModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from src.agents.knowledge.prompts import NL2SQL_PROMPT, SQL_QA_PROMPT
from src.agents.knowledge.tool_specs import ToolPayload

MAX_SQL_RETRIES = 2
SQL_TIMEOUT_SECONDS = 10

# DML/DDL 写操作拦截（与顺序无关）
FORBIDDEN_PATTERNS = [
    re.compile(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|GRANT|REVOKE)\b", re.IGNORECASE),
]

# PII 语义级校验：不依赖"表名在前、字段在后"的脆弱顺序假设。
# 原正则 r"\bpatients\b[^;]*\b(phone|id_card)\b" 要求 patients 出现在字段之前，
# 但 `SELECT p.phone FROM patients p` 里 phone 在 patients 之前，可绕过 → 泄露 PII。
_PATIENTS_TABLE = re.compile(r"\bpatients\b", re.IGNORECASE)
_SENSITIVE_COLUMN = re.compile(r"\b(phone|id_card)\b", re.IGNORECASE)
# 匹配 `SELECT *` / `SELECT p.*`，但不匹配 `SELECT COUNT(*)`
_STAR_SELECT = re.compile(r"\bSELECT\s+(\*|\w+\.\*)", re.IGNORECASE)


def _touches_patient_pii(sql: str) -> bool:
    """判断查询是否可能读出 patients 表的 PII（phone/id_card）。

    规则：查询触及 patients 表，且 (显式引用敏感列 或 用 SELECT * 取全列) → 视为触达 PII。
    不依赖字段与表名的出现顺序，堵住 `SELECT p.phone FROM patients p` 这类绕过。
    """
    if not _PATIENTS_TABLE.search(sql):
        return False
    if _SENSITIVE_COLUMN.search(sql):
        return True
    if _STAR_SELECT.search(sql):
        return True
    return False


def _validate_sql(sql: str) -> tuple[bool, str]:
    stripped = sql.strip().rstrip(";")
    if not stripped.upper().startswith("SELECT"):
        return False, "只允许 SELECT 查询"
    for pattern in FORBIDDEN_PATTERNS:
        if pattern.search(stripped):
            return False, "查询包含禁止的操作或字段"
    if _touches_patient_pii(stripped):
        return False, "查询涉及患者敏感字段（phone/id_card），已被安全策略拦截"
    if "LIMIT" not in stripped.upper():
        stripped += " LIMIT 100"
    return True, stripped


async def _generate_sql(
    question: str, llm: BaseChatModel, error_hint: str = "",
) -> str:
    extra = ""
    if error_hint:
        extra = f"\n\n上一次生成的 SQL 执行报错：{error_hint}\n请修正后重新生成。"
    prompt = NL2SQL_PROMPT.format(question=question) + extra
    response = await llm.ainvoke([SystemMessage(content=prompt)])
    sql = response.content.strip()
    if "```" in sql:
        sql = sql.split("```")[1].lstrip("sql").strip()
    return sql

SqlRawResult = list[dict] | str


async def _search_sql_raw_with_sql(
    question: str,
    llm: BaseChatModel,
    db: AsyncSession,
) -> tuple[SqlRawResult, str | None]:
    """NL2SQL：LLM 生成 SQL → 安全校验 → 执行（带重试）→ LLM 整合。"""
    error_hint = ""
    for attempt in range(MAX_SQL_RETRIES + 1):
        raw_sql = await _generate_sql(question, llm, error_hint)
        logger.info("nl2sql_generated | attempt={}", attempt + 1)

        valid, validated = _validate_sql(raw_sql)
        if not valid:
            logger.warning("nl2sql_rejected_by_policy")
            return f"查询被安全策略拦截：{validated}。请换一种方式提问。", None

        try:
            query_result = await asyncio.wait_for(
                db.execute(text(validated)),
                timeout=SQL_TIMEOUT_SECONDS,
            )
            rows = query_result.mappings().all()
            data = [dict(row) for row in rows[:100]]
            break
        except asyncio.TimeoutError:
            logger.warning(
                "nl2sql_timeout | timeout_seconds={}",
                SQL_TIMEOUT_SECONDS,
            )
            return f"查询执行超时（{SQL_TIMEOUT_SECONDS}秒），请简化查询条件后重试。", None
        except Exception as e:
            error_hint = type(e).__name__
            logger.warning(
                "nl2sql_failed | attempt={} error_type={}",
                attempt + 1,
                type(e).__name__,
            )
            if attempt == MAX_SQL_RETRIES:
                return "数据查询执行失败，请尝试换一种方式提问。", None
    else:
        return "数据查询执行失败，请尝试换一种方式提问。", None

    if not data:
        return "未查询到相关数据。", validated

    return data, validated


async def search_sql_raw(
    question: str,
    llm: BaseChatModel,
    db: AsyncSession,
) -> SqlRawResult:
    result, _ = await _search_sql_raw_with_sql(question, llm, db)
    return result

async def search_sql_with_evidence(
    question: str,
    llm: BaseChatModel,
    db: AsyncSession,
) -> ToolPayload:
    data, executed_sql = await _search_sql_raw_with_sql(question, llm, db)
    if isinstance(data, str):
        return ToolPayload(content=data, evidence_count=0)

    result_str = json.dumps(data, ensure_ascii=False, indent=2, default=str)
    # 增强生成回答
    prompt = SQL_QA_PROMPT.format(
        question=question, sql=executed_sql or "", result=result_str,
    )
    response = await llm.ainvoke([SystemMessage(content=prompt)])
    return ToolPayload(content=response.content, evidence_count=len(data))


async def search_sql(
    question: str,
    llm: BaseChatModel,
    db: AsyncSession,
) -> str:
    """兼容旧调用方：只返回 NL2SQL 的用户可见字符串。"""
    payload = await search_sql_with_evidence(question, llm, db)
    return str(payload.content)
