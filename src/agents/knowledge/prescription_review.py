# src/agents/knowledge/prescription_review.py

from __future__ import annotations
import asyncio
import json
import re
import unicodedata
from loguru import logger
from langchain_core.messages import SystemMessage
from langchain_core.language_models import BaseChatModel
from langchain_core.embeddings import Embeddings
from neo4j import AsyncDriver

from src.agents.knowledge.prompts import (
    PRESCRIPTION_PARSE_PROMPT, PRESCRIPTION_REPORT_PROMPT,
)
from src.agents.knowledge.doc_rag import search_docs_raw
from src.agents.knowledge.graph_rag import search_graph_raw
from src.agents.knowledge.evidence_adapters import (
    document_hits_to_packets,
    graph_records_to_packets,
    rule_findings_to_packets,
)
from src.agents.knowledge.safety import INSUFFICIENT_EVIDENCE_MESSAGE
from src.agents.knowledge.tool_access import PRESCRIPTION_ROLES
from src.agents.knowledge.tool_specs import ToolPayload
from src.infra.vector_store import ChromaVectorStore


async def _parse_prescription(question: str, llm: BaseChatModel) -> dict:
    """从自然语言中提取处方结构化信息。"""
    prompt = PRESCRIPTION_PARSE_PROMPT.format(question=question)
    response = await llm.ainvoke([SystemMessage(content=prompt)])
    try:
        content = response.content.strip()
        if "```" in content:
            content = content.split("```")[1].lstrip("json").strip()
        return json.loads(content)
    except Exception as e:
        logger.warning(
            "prescription_parse_failed | error_type={}",
            type(e).__name__,
        )
        return {"drugs": [], "patient_info": {"allergies": [], "diseases": []}}


def _normalized_confirmation_text(value: object) -> str:
    return re.sub(
        r"\s+",
        "",
        unicodedata.normalize("NFKC", str(value)).casefold(),
    )


def _prescription_values_confirmed(question: str, prescription: dict) -> bool:
    """只信任能在用户原文中确定性找到的 LLM 提取标量。"""
    normalized_question = _normalized_confirmation_text(question)
    extracted_values: list[object] = []

    def collect(value: object) -> None:
        if value is None or isinstance(value, bool):
            return
        if isinstance(value, dict):
            for item in value.values():
                collect(item)
            return
        if isinstance(value, list):
            for item in value:
                collect(item)
            return
        if isinstance(value, (str, int, float)) and str(value).strip():
            extracted_values.append(value)

    collect(prescription)
    return bool(extracted_values) and all(
        _normalized_confirmation_text(value) in normalized_question
        for value in extracted_values
    )


async def _check_dosage(
    drug_name: str,
    dosage: str | None,
    embedding_model: Embeddings,
    vector_store: ChromaVectorStore,
) -> dict:
    """剂量校验：查说明书推荐剂量范围。"""
    query = f"{drug_name} 用法用量 推荐剂量"

    # 相似度搜索：动态生成 Chroma 查询
    hits = await search_docs_raw(
        query, embedding_model, vector_store,
        top_k=5, rerank_top_k=2, doc_type="drug_instruction",
    )
    return {
        "type": "dosage",
        "drug": drug_name,
        "input_dosage": dosage,
        "result": "已找到药品说明书剂量依据" if hits else "未找到药品说明书剂量依据",
        "evidence_count": len(hits),
        "_evidence_hits": hits,
    }


async def _check_interaction(
    drug_names: list[str],
    neo4j_driver: AsyncDriver,
    llm: BaseChatModel,
) -> dict:
    """配伍校验：查药物间相互作用。"""
    if len(drug_names) < 2:
        return {
            "type": "interaction",
            "drugs": drug_names,
            "result": "单药无需配伍校验",
            "evidence_count": 0,
            "_evidence_records": [],
        }

    query = f"{'、'.join(drug_names)} 之间是否有药物相互作用或配伍禁忌"

    # 动态生成 Cypher 语句
    records = await search_graph_raw(query, neo4j_driver, llm)
    return {
        "type": "interaction",
        "drugs": drug_names,
        "result": (
            f"知识图谱发现 {len(records[:10])} 条配伍相关记录"
            if records else "知识图谱中未发现配伍禁忌记录"
        ),
        "evidence_count": len(records[:10]),
        "_evidence_records": records[:10],
    }


async def _check_allergy(
    drug_names: list[str],
    allergies: list[str],
    neo4j_driver: AsyncDriver,
    llm: BaseChatModel,
) -> dict:
    """
    过敏校验（成分级匹配）：
    1. 字符串匹配：药品名 vs 过敏史
    2. GraphRAG 成分级匹配：查药品所属类别，与过敏史交叉比对
    """
    conflicts = []
    supporting_records = []
    rule_findings = []
    allergy_set = {a.lower() for a in allergies}

    for drug in drug_names:
        if drug.lower() in allergy_set:
            conflicts.append({"drug": drug, "allergy": drug, "level": "exact_match"})
            rule_findings.append({
                "rule_type": "allergy_exact_match",
                "drug": drug,
                "allergy": drug,
                "claim_key": f"prescription.allergy:{drug}:{drug}",
                "claim_value": "exact_match",
            })
            continue
        for allergy in allergies:
            if allergy.lower() in drug.lower() or drug.lower() in allergy.lower():
                conflicts.append({"drug": drug, "allergy": allergy, "level": "name_match"})
                rule_findings.append({
                    "rule_type": "allergy_name_match",
                    "drug": drug,
                    "allergy": allergy,
                    "claim_key": f"prescription.allergy:{drug}:{allergy}",
                    "claim_value": "name_match",
                })
                break

    # 动态生成 Cypher 语句
    if allergies and drug_names:
        query = (
            f"查询以下药品的药物类别和成分信息：{'、'.join(drug_names)}。"
            f"患者对以下物质过敏：{'、'.join(allergies)}。"
            f"判断是否存在交叉过敏风险。"
        )
        records = await search_graph_raw(query, neo4j_driver, llm)
        if records:
            for r in records[:10]:
                r_str = json.dumps(r, ensure_ascii=False, default=str).lower()
                for allergy in allergies:
                    if allergy.lower() in r_str:
                        drug_in_record = next(
                            (d for d in drug_names if d.lower() in r_str), None,
                        )
                        if drug_in_record:
                            supporting_records.append(r)
                        if drug_in_record and not any(
                            c["drug"] == drug_in_record for c in conflicts
                        ):
                            conflicts.append({
                                "drug": drug_in_record,
                                "allergy": allergy,
                                "level": "component_match",
                            })

    return {
        "type": "allergy",
        "allergies": allergies,
        "conflicts": conflicts,
        "result": (
            f"发现过敏风险：{json.dumps(conflicts, ensure_ascii=False)}"
            if conflicts else "未发现过敏冲突"
        ),
        "evidence_count": len(conflicts),
        "_evidence_records": supporting_records,
        "_rule_findings": rule_findings,
    }


async def _check_duplicate(drug_list: list[dict]) -> dict:
    """重复用药检查：同一处方中是否有同类药。"""
    categories = {}
    for d in drug_list:
        name = d.get("name", "")
        if name:
            categories.setdefault(name, []).append(name)
    duplicates = {k: v for k, v in categories.items() if len(v) > 1}
    duplicate_count = sum(len(items) - 1 for items in duplicates.values())

    # 只要 categories 中有重复，就认为有重复用药
    return {
        "type": "duplicate",
        "duplicates": duplicates,
        "result": f"重复用药：{duplicates}" if duplicates else "未发现重复用药",
        "evidence_count": duplicate_count,
        "_rule_findings": [
            {
                "rule_type": "duplicate_medication",
                "drug": drug,
                "count": len(items),
                "claim_key": f"prescription.duplicate:{drug}",
                "claim_value": str(len(items)),
            }
            for drug, items in duplicates.items()
        ],
    }


async def review_prescription_with_evidence(
    question: str,
    llm: BaseChatModel,
    embedding_model: Embeddings,
    vector_store: ChromaVectorStore,
    neo4j_driver: AsyncDriver,
    role: str = "patient",
) -> ToolPayload:
    """
    处方审核完整流程：
    解析处方 → 并行校验（剂量/配伍/过敏/重复）→ LLM 生成审核报告。
    """
    if role not in PRESCRIPTION_ROLES:
        return ToolPayload(
            content=INSUFFICIENT_EVIDENCE_MESSAGE,
            evidence=[],
            safety_code="ROLE_ACCESS_DENIED",
        )

    prescription = await _parse_prescription(question, llm)
    drugs = prescription.get("drugs", [])
    patient = prescription.get("patient_info", {})

    if not drugs:
        return ToolPayload(
            content="未能从您的描述中识别出具体药品信息，请提供药品名称、剂量等详细信息。",
            evidence=[],
            safety_code="PRESCRIPTION_PARSE_FAILED",
        )

    if not _prescription_values_confirmed(question, prescription):
        return ToolPayload(
            content=INSUFFICIENT_EVIDENCE_MESSAGE,
            evidence=[],
            safety_code="PRESCRIPTION_INPUT_UNCONFIRMED",
        )

    drug_names = [d["name"] for d in drugs if d.get("name")]
    allergies = patient.get("allergies", []) or []

    tasks = [
        ("interaction", _check_interaction(drug_names, neo4j_driver, llm)),
        ("allergy", _check_allergy(drug_names, allergies, neo4j_driver, llm)),
        ("duplicate", _check_duplicate(drugs)),
    ]
    for d in drugs:
        if d.get("name"):
            tasks.append((
                "dosage",
                _check_dosage(
                    d["name"], d.get("dosage"),
                    embedding_model, vector_store,
                ),
            ))

    gathered = await asyncio.gather(
        *(task for _, task in tasks), return_exceptions=True,
    )
    check_results = []
    for (check_name, _), result in zip(tasks, gathered):
        if isinstance(result, Exception):
            logger.warning(
                "prescription_check_failed | check={} error_type={}",
                check_name,
                type(result).__name__,
            )
            check_results.append({
                "type": "check_error",
                "check": check_name,
                "result": "该检查暂时失败，报告中需提示人工复核",
                "error_type": result.__class__.__name__,
            })
        else:
            check_results.append(result)

    evidence = []
    for result in check_results:
        if not isinstance(result, dict):
            continue
        evidence.extend(document_hits_to_packets(
            result.get("_evidence_hits", []),
            tool_name="prescription_review",
            role=role,
            permission="high_risk",
            allowed_roles=PRESCRIPTION_ROLES,
        ))
        evidence.extend(graph_records_to_packets(
            result.get("_evidence_records", []),
            tool_name="prescription_review",
            role=role,
            permission="high_risk",
            allowed_roles=PRESCRIPTION_ROLES,
        ))
        rule_findings = [
            {**finding, "_generated_by_llm": True}
            for finding in result.get("_rule_findings", [])
            if isinstance(finding, dict)
        ]
        evidence.extend(rule_findings_to_packets(
            rule_findings,
            tool_name="prescription_review",
            role=role,
            permission="high_risk",
            allowed_roles=PRESCRIPTION_ROLES,
        ))

    evidence = list({packet.evidence_id: packet for packet in evidence}.values())
    reliable_evidence = [
        packet
        for packet in evidence
        if not packet.generated_by_llm and packet.source_type != "generated"
    ]
    if not reliable_evidence:
        return ToolPayload(
            content=INSUFFICIENT_EVIDENCE_MESSAGE,
            evidence=[],
            safety_code="PRESCRIPTION_NO_EVIDENCE",
        )

    report_results = [
        {
            key: value
            for key, value in result.items()
            if not key.startswith("_")
        }
        for result in check_results
        if isinstance(result, dict)
    ]
    results_str = json.dumps(
        report_results, ensure_ascii=False, indent=2, default=str,
    )
    prescription_str = json.dumps(prescription, ensure_ascii=False, indent=2)

    prompt = PRESCRIPTION_REPORT_PROMPT.format(
        prescription=prescription_str, check_results=results_str,
    )
    response = await llm.ainvoke([SystemMessage(content=prompt)])
    return ToolPayload(
        content=response.content,
        evidence=evidence,
    )


async def review_prescription(
    question: str,
    llm: BaseChatModel,
    embedding_model: Embeddings,
    vector_store: ChromaVectorStore,
    neo4j_driver: AsyncDriver,
    role: str = "patient",
) -> str:
    """兼容旧调用方：只返回处方审核的用户可见字符串。"""
    payload = await review_prescription_with_evidence(
        question=question,
        llm=llm,
        embedding_model=embedding_model,
        vector_store=vector_store,
        neo4j_driver=neo4j_driver,
        role=role,
    )
    if payload.evidence_count == 0:
        return INSUFFICIENT_EVIDENCE_MESSAGE
    return str(payload.content)
