# src/agents/knowledge/nl2sql.py

from __future__ import annotations
import asyncio
import re
import json
from dataclasses import dataclass
from loguru import logger
from langchain_core.messages import SystemMessage
from langchain_core.language_models import BaseChatModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from src.agents.knowledge.prompts import NL2SQL_PROMPT, SQL_QA_PROMPT
from src.agents.knowledge.tool_specs import ToolPayload
from src.agents.knowledge.evidence_adapters import sql_rows_to_packets
from src.agents.knowledge.tool_access import OPERATION_ROLES

MAX_SQL_RETRIES = 2
SQL_TIMEOUT_SECONDS = 10
SQL_POLICY_REJECTED = "SQL_POLICY_REJECTED"

_SQL_POLICY_REJECTED_MESSAGE = "查询被安全策略拦截，请换一种方式提问。"

_FORBIDDEN_KEYWORDS = {
    "alter",
    "analyze",
    "call",
    "cluster",
    "comment",
    "copy",
    "create",
    "delete",
    "do",
    "drop",
    "grant",
    "insert",
    "into",
    "lock",
    "merge",
    "refresh",
    "reindex",
    "revoke",
    "truncate",
    "update",
    "vacuum",
}
_READ_ONLY_FUNCTIONS = {
    # Aggregates.
    "array_agg",
    "avg",
    "bit_and",
    "bit_or",
    "bit_xor",
    "bool_and",
    "bool_or",
    "corr",
    "count",
    "covar_pop",
    "covar_samp",
    "every",
    "json_agg",
    "jsonb_agg",
    "max",
    "min",
    "mode",
    "percentile_cont",
    "percentile_disc",
    "regr_avgx",
    "regr_avgy",
    "regr_count",
    "regr_intercept",
    "regr_r2",
    "regr_slope",
    "regr_sxx",
    "regr_sxy",
    "regr_syy",
    "stddev",
    "stddev_pop",
    "stddev_samp",
    "string_agg",
    "sum",
    "var_pop",
    "var_samp",
    "variance",
    "xmlagg",
    # Conditional, string, date/time, and numeric built-ins.
    "abs",
    "age",
    "ascii",
    "bit_length",
    "btrim",
    "cbrt",
    "ceil",
    "ceiling",
    "char_length",
    "character_length",
    "chr",
    "clock_timestamp",
    "coalesce",
    "concat",
    "concat_ws",
    "date_part",
    "date_trunc",
    "degrees",
    "div",
    "exp",
    "factorial",
    "floor",
    "format",
    "gcd",
    "greatest",
    "initcap",
    "justify_days",
    "justify_hours",
    "justify_interval",
    "lcm",
    "left",
    "length",
    "ln",
    "log",
    "log10",
    "lower",
    "lpad",
    "ltrim",
    "make_date",
    "make_interval",
    "make_time",
    "make_timestamp",
    "make_timestamptz",
    "md5",
    "mod",
    "now",
    "nullif",
    "octet_length",
    "overlay",
    "pi",
    "position",
    "power",
    "radians",
    "repeat",
    "replace",
    "reverse",
    "right",
    "round",
    "rpad",
    "rtrim",
    "scale",
    "sign",
    "split_part",
    "sqrt",
    "statement_timestamp",
    "strpos",
    "substr",
    "substring",
    "timezone",
    "to_char",
    "to_date",
    "to_timestamp",
    "transaction_timestamp",
    "translate",
    "trim",
    "trim_scale",
    "trunc",
    "upper",
    "width_bucket",
    # Window functions.
    "cume_dist",
    "dense_rank",
    "first_value",
    "lag",
    "last_value",
    "lead",
    "nth_value",
    "ntile",
    "percent_rank",
    "rank",
    "row_number",
}
_SQL_PAREN_FORMS = {
    "all",
    "and",
    "any",
    "array",
    "as",
    "cast",
    "distinct",
    "except",
    "exists",
    "extract",
    "filter",
    "from",
    "group",
    "having",
    "in",
    "intersect",
    "join",
    "not",
    "on",
    "or",
    "order",
    "over",
    "row",
    "select",
    "some",
    "union",
    "values",
    "where",
    "with",
}
_PATIENT_ROW_FUNCTIONS = {
    "array_agg",
    "json_agg",
    "jsonb_agg",
    "row",
    "row_to_json",
    "to_json",
    "to_jsonb",
}
_SENSITIVE_COLUMNS = {"phone", "id_card"}
_CLAUSE_TERMINATORS = {
    "except",
    "fetch",
    "for",
    "group",
    "having",
    "intersect",
    "limit",
    "offset",
    "order",
    "union",
    "where",
    "window",
}
_RELATION_ALIAS_STOP_WORDS = _CLAUSE_TERMINATORS | {
    "cross",
    "full",
    "inner",
    "join",
    "left",
    "on",
    "outer",
    "right",
}
_DOLLAR_QUOTE = re.compile(r"\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$")


@dataclass(frozen=True)
class _SqlToken:
    kind: str
    value: str
    start: int
    end: int
    depth: int


def _is_name(token: _SqlToken) -> bool:
    return token.kind in {"word", "identifier"}


def _is_keyword(token: _SqlToken, value: str) -> bool:
    return token.kind == "word" and token.value == value


def _scan_sql(sql: str) -> tuple[list[_SqlToken] | None, str | None]:
    """Tokenize structural SQL while keeping quoted literal contents opaque."""
    tokens: list[_SqlToken] = []
    depth = 0
    index = 0

    while index < len(sql):
        char = sql[index]
        if char.isspace():
            index += 1
            continue

        if sql.startswith("--", index) or sql.startswith("/*", index):
            return None, "不允许 SQL 注释"

        if char == "'":
            start = index
            index += 1
            while index < len(sql):
                if sql[index] == "'":
                    if index + 1 < len(sql) and sql[index + 1] == "'":
                        index += 2
                        continue
                    index += 1
                    break
                if sql[index] == "\\" and index + 1 < len(sql):
                    index += 2
                    continue
                index += 1
            else:
                return None, "字符串字面量未闭合"
            tokens.append(_SqlToken("string", "", start, index, depth))
            continue

        if char == '"':
            start = index
            index += 1
            value_parts: list[str] = []
            while index < len(sql):
                if sql[index] == '"':
                    if index + 1 < len(sql) and sql[index + 1] == '"':
                        value_parts.append('"')
                        index += 2
                        continue
                    index += 1
                    break
                value_parts.append(sql[index])
                index += 1
            else:
                return None, "标识符引号未闭合"
            tokens.append(
                _SqlToken(
                    "identifier",
                    "".join(value_parts),
                    start,
                    index,
                    depth,
                )
            )
            continue

        if char == "$":
            dollar_match = _DOLLAR_QUOTE.match(sql, index)
            if dollar_match is not None:
                delimiter = dollar_match.group(0)
                close_at = sql.find(delimiter, dollar_match.end())
                if close_at < 0:
                    return None, "美元引号字符串未闭合"
                end = close_at + len(delimiter)
                tokens.append(_SqlToken("string", "", index, end, depth))
                index = end
                continue
            if index + 1 < len(sql) and sql[index + 1].isdigit():
                start = index
                index += 2
                while index < len(sql) and sql[index].isdigit():
                    index += 1
                tokens.append(
                    _SqlToken("parameter", sql[start:index], start, index, depth)
                )
                continue

        if char.isalpha() or char == "_":
            start = index
            index += 1
            while index < len(sql) and (
                sql[index].isalnum() or sql[index] in {"_", "$"}
            ):
                index += 1
            tokens.append(
                _SqlToken("word", sql[start:index].lower(), start, index, depth)
            )
            continue

        if char.isdigit():
            start = index
            index += 1
            while index < len(sql) and sql[index].isdigit():
                index += 1
            if (
                index + 1 < len(sql)
                and sql[index] == "."
                and sql[index + 1].isdigit()
            ):
                index += 1
                while index < len(sql) and sql[index].isdigit():
                    index += 1
            tokens.append(
                _SqlToken("number", sql[start:index], start, index, depth)
            )
            continue

        if char == "(":
            tokens.append(_SqlToken("symbol", char, index, index + 1, depth))
            depth += 1
            index += 1
            continue

        if char == ")":
            if depth == 0:
                return None, "SQL 括号不匹配"
            depth -= 1
            tokens.append(_SqlToken("symbol", char, index, index + 1, depth))
            index += 1
            continue

        tokens.append(_SqlToken("symbol", char, index, index + 1, depth))
        index += 1

    if depth != 0:
        return None, "SQL 括号不匹配"
    return tokens, None


def _prepare_statement(
    sql: str,
) -> tuple[str | None, list[_SqlToken] | None, str | None]:
    statement = sql.strip()
    if not statement:
        return None, None, "SQL 不能为空"

    tokens, error = _scan_sql(statement)
    if error is not None or tokens is None:
        return None, None, error

    semicolons = [
        (index, token)
        for index, token in enumerate(tokens)
        if token.kind == "symbol" and token.value == ";"
    ]
    if semicolons:
        if len(semicolons) != 1 or semicolons[0][0] != len(tokens) - 1:
            return None, None, "只允许单条 SELECT 查询"
        token_index, semicolon = semicolons[0]
        statement = statement[:semicolon.start].rstrip()
        tokens = tokens[:token_index]

    if not tokens:
        return None, None, "SQL 不能为空"
    return statement, tokens, None


def _has_unicode_escaped_identifier(tokens: list[_SqlToken]) -> bool:
    for index in range(len(tokens) - 2):
        prefix, ampersand, identifier = tokens[index:index + 3]
        if (
            _is_keyword(prefix, "u")
            and ampersand.kind == "symbol"
            and ampersand.value == "&"
            and identifier.kind == "identifier"
            and prefix.depth == ampersand.depth == identifier.depth
        ):
            return True
    return False


def _has_disallowed_function_call(tokens: list[_SqlToken]) -> bool:
    for index, token in enumerate(tokens[:-1]):
        open_parenthesis = tokens[index + 1]
        if (
            not _is_name(token)
            or open_parenthesis.kind != "symbol"
            or open_parenthesis.value != "("
        ):
            continue
        if token.kind == "word" and token.value in _SQL_PAREN_FORMS:
            continue

        schema: str | None = None
        if (
            index >= 2
            and tokens[index - 1].kind == "symbol"
            and tokens[index - 1].value == "."
            and _is_name(tokens[index - 2])
        ):
            schema = tokens[index - 2].value
            if (
                index >= 4
                and tokens[index - 3].kind == "symbol"
                and tokens[index - 3].value == "."
            ):
                return True

        if schema not in {None, "pg_catalog"}:
            return True
        if token.kind == "identifier" and schema is None:
            return True
        if token.value not in _READ_ONLY_FUNCTIONS:
            return True
    return False


def _has_locking_clause(tokens: list[_SqlToken]) -> bool:
    for index, token in enumerate(tokens):
        if not _is_keyword(token, "for"):
            continue
        clause_words: list[str] = []
        for candidate in tokens[index + 1:index + 4]:
            if candidate.depth != token.depth or candidate.kind != "word":
                break
            clause_words.append(candidate.value)
        for locking_clause in (
            ("update",),
            ("no", "key", "update"),
            ("share",),
            ("key", "share"),
        ):
            if tuple(clause_words[:len(locking_clause)]) == locking_clause:
                return True
    return False


def _relation_after(
    tokens: list[_SqlToken],
    start_index: int,
    depth: int,
) -> tuple[str | None, str | None]:
    index = start_index
    if index < len(tokens) and _is_keyword(tokens[index], "only"):
        index += 1
    if index >= len(tokens) or tokens[index].depth != depth:
        return None, None
    if not _is_name(tokens[index]):
        return None, None

    table_name = tokens[index].value
    index += 1
    if (
        index + 1 < len(tokens)
        and tokens[index].depth == depth
        and tokens[index].kind == "symbol"
        and tokens[index].value == "."
        and tokens[index + 1].depth == depth
        and _is_name(tokens[index + 1])
    ):
        table_name = tokens[index + 1].value
        index += 2

    alias: str | None = None
    if index < len(tokens) and tokens[index].depth == depth:
        if _is_keyword(tokens[index], "as"):
            index += 1
            if (
                index < len(tokens)
                and tokens[index].depth == depth
                and _is_name(tokens[index])
            ):
                alias = tokens[index].value
        elif _is_name(tokens[index]) and (
            tokens[index].kind == "identifier"
            or tokens[index].value not in _RELATION_ALIAS_STOP_WORDS
        ):
            alias = tokens[index].value
    return table_name, alias


def _patient_row_references(tokens: list[_SqlToken]) -> set[str]:
    references: set[str] = set()
    active_from_depths: set[int] = set()

    for index, token in enumerate(tokens):
        if _is_keyword(token, "from"):
            active_from_depths.add(token.depth)
            table_name, alias = _relation_after(tokens, index + 1, token.depth)
        elif _is_keyword(token, "join"):
            table_name, alias = _relation_after(tokens, index + 1, token.depth)
        elif (
            token.kind == "symbol"
            and token.value == ","
            and token.depth in active_from_depths
        ):
            table_name, alias = _relation_after(tokens, index + 1, token.depth)
        else:
            if (
                token.depth in active_from_depths
                and token.kind == "word"
                and token.value in _CLAUSE_TERMINATORS
            ):
                active_from_depths.discard(token.depth)
            continue

        if table_name == "patients":
            references.add("patients")
            if alias is not None:
                references.add(alias)

    return references


def _matching_parenthesis(tokens: list[_SqlToken], open_index: int) -> int | None:
    open_depth = tokens[open_index].depth
    for index in range(open_index + 1, len(tokens)):
        token = tokens[index]
        if token.kind == "symbol" and token.value == ")" and token.depth == open_depth:
            return index
    return None


def _contains_patient_row_reference(
    tokens: list[_SqlToken],
    row_references: set[str],
) -> bool:
    for index, token in enumerate(tokens):
        if not _is_name(token) or token.value not in row_references:
            continue
        if (
            index + 1 < len(tokens)
            and tokens[index + 1].kind == "symbol"
            and tokens[index + 1].value == "."
        ):
            if (
                index + 2 < len(tokens)
                and tokens[index + 2].kind == "symbol"
                and tokens[index + 2].value == "*"
            ):
                return True
            continue
        return True
    return False


def _select_ranges(tokens: list[_SqlToken]) -> list[tuple[int, int, int]]:
    ranges: list[tuple[int, int, int]] = []
    for index, token in enumerate(tokens):
        if not _is_keyword(token, "select"):
            continue
        end = len(tokens)
        for candidate_index in range(index + 1, len(tokens)):
            candidate = tokens[candidate_index]
            if candidate.depth != token.depth:
                continue
            if _is_keyword(candidate, "from") or (
                candidate.kind == "word"
                and candidate.value in {"except", "intersect", "union"}
            ):
                end = candidate_index
                break
        ranges.append((index + 1, end, token.depth))
    return ranges


def _has_patient_full_row_projection(
    tokens: list[_SqlToken],
    row_references: set[str],
) -> bool:
    for start, end, select_depth in _select_ranges(tokens):
        projection = tokens[start:end]

        for index, token in enumerate(projection):
            if (
                token.kind == "symbol"
                and token.value == "*"
                and token.depth == select_depth
            ):
                return True
            if (
                index + 2 < len(projection)
                and _is_name(token)
                and token.value in row_references
                and projection[index + 1].kind == "symbol"
                and projection[index + 1].value == "."
                and projection[index + 2].kind == "symbol"
                and projection[index + 2].value == "*"
            ):
                return True

        expressions: list[list[_SqlToken]] = []
        expression_start = 0
        for index, token in enumerate(projection):
            if (
                token.kind == "symbol"
                and token.value == ","
                and token.depth == select_depth
            ):
                expressions.append(projection[expression_start:index])
                expression_start = index + 1
        expressions.append(projection[expression_start:])

        for expression in expressions:
            core = [token for token in expression if token.value]
            while core and core[0].kind == "word" and core[0].value in {
                "all",
                "distinct",
            }:
                core = core[1:]
            if _contains_patient_row_reference(core, row_references):
                return True

    for index, token in enumerate(tokens):
        if not _is_name(token) or token.value not in _PATIENT_ROW_FUNCTIONS:
            continue
        if (
            index + 1 >= len(tokens)
            or tokens[index + 1].kind != "symbol"
            or tokens[index + 1].value != "("
        ):
            continue
        close_index = _matching_parenthesis(tokens, index + 1)
        if close_index is None:
            return True
        if _contains_patient_row_reference(
            tokens[index + 2:close_index],
            row_references,
        ):
            return True
    return False


def _touches_patient_pii_tokens(tokens: list[_SqlToken]) -> bool:
    row_references = _patient_row_references(tokens)
    if not row_references:
        return False
    if any(
        _is_name(token) and token.value in _SENSITIVE_COLUMNS
        for token in tokens
    ):
        return True
    return _has_patient_full_row_projection(tokens, row_references)


def _validate_top_level_limit(
    statement: str,
    tokens: list[_SqlToken],
) -> tuple[bool, str]:
    if any(_is_keyword(token, "fetch") and token.depth == 0 for token in tokens):
        return False, "不支持 FETCH 限制形式"

    limit_indexes = [
        index
        for index, token in enumerate(tokens)
        if _is_keyword(token, "limit") and token.depth == 0
    ]
    if len(limit_indexes) > 1:
        return False, "顶层 LIMIT 只能出现一次"

    if limit_indexes:
        limit_index = limit_indexes[0]
        value_index = limit_index + 1
        if value_index >= len(tokens):
            return False, "顶层 LIMIT 必须是数字字面量"
        value_token = tokens[value_index]
        if (
            value_token.depth != 0
            or value_token.kind != "number"
            or not value_token.value.isdigit()
        ):
            return False, "顶层 LIMIT 必须是数字字面量"
        if int(value_token.value) > 100:
            return False, "顶层 LIMIT 不能超过 100"

        for token in tokens[value_index + 1:]:
            if token.depth != 0:
                continue
            if token.kind == "word" and token.value in {"for", "offset"}:
                break
            return False, "不支持 LIMIT 表达式"
        return True, statement

    insert_at = len(statement)
    for token in tokens:
        if token.depth == 0 and token.kind == "word" and token.value in {
            "for",
            "offset",
        }:
            insert_at = token.start
            break
    if insert_at == len(statement):
        return True, f"{statement} LIMIT 100"
    return True, (
        f"{statement[:insert_at].rstrip()} LIMIT 100 "
        f"{statement[insert_at:].lstrip()}"
    )

def _touches_patient_pii(sql: str) -> bool:
    """Compatibility helper for callers that only need the PII decision."""
    _statement, tokens, error = _prepare_statement(sql)
    return error is not None or tokens is None or _touches_patient_pii_tokens(tokens)


def _validate_sql(sql: str) -> tuple[bool, str]:
    statement, tokens, error = _prepare_statement(sql)
    if error is not None or statement is None or tokens is None:
        return False, error or "SQL 结构无效"
    if not _is_keyword(tokens[0], "select"):
        return False, "只允许 SELECT 查询"
    if _has_unicode_escaped_identifier(tokens):
        return False, "不支持 Unicode 转义标识符"
    if _has_locking_clause(tokens):
        return False, "不允许 SELECT 行锁定子句"
    if any(
        token.kind == "word" and token.value in _FORBIDDEN_KEYWORDS
        for token in tokens
    ):
        return False, "查询包含禁止的操作"
    if _has_disallowed_function_call(tokens):
        return False, "查询包含未允许的函数"
    if _touches_patient_pii_tokens(tokens):
        return False, "查询涉及患者敏感或复合行数据"
    return _validate_top_level_limit(statement, tokens)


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
            return _SQL_POLICY_REJECTED_MESSAGE, None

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
    role: str = "patient",
) -> ToolPayload:
    if role not in OPERATION_ROLES:
        return ToolPayload(
            content="当前角色无权执行运营数据查询。",
            evidence=[],
            safety_code="ROLE_ACCESS_DENIED",
        )
    data, executed_sql = await _search_sql_raw_with_sql(question, llm, db)
    if isinstance(data, str):
        if data == _SQL_POLICY_REJECTED_MESSAGE:
            safety_code = SQL_POLICY_REJECTED
        elif "超时" in data:
            safety_code = "SQL_TIMEOUT"
        elif "失败" in data:
            safety_code = "SQL_EXECUTION_FAILED"
        else:
            safety_code = "SQL_NO_EVIDENCE"
        return ToolPayload(
            content=data,
            evidence=[],
            safety_code=safety_code,
        )

    evidence = sql_rows_to_packets(
        data,
        tool_name="nl2sql_query",
        role=role,
        allowed_roles=OPERATION_ROLES,
    )
    if not evidence:
        return ToolPayload(
            content="未查询到相关数据。",
            evidence=[],
            safety_code="SQL_NO_EVIDENCE",
        )

    result_str = json.dumps(data, ensure_ascii=False, indent=2, default=str)
    # 增强生成回答
    prompt = SQL_QA_PROMPT.format(
        question=question, sql=executed_sql or "", result=result_str,
    )
    response = await llm.ainvoke([SystemMessage(content=prompt)])
    return ToolPayload(content=response.content, evidence=evidence)


async def search_sql(
    question: str,
    llm: BaseChatModel,
    db: AsyncSession,
    role: str = "patient",
) -> str:
    """兼容旧调用方：只返回 NL2SQL 的用户可见字符串。"""
    payload = await search_sql_with_evidence(question, llm, db, role=role)
    return str(payload.content)
