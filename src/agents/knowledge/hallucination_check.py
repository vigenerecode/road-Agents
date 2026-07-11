# src/agents/knowledge/hallucination_check.py

from __future__ import annotations
import json
import math
from loguru import logger
from langchain_core.messages import SystemMessage
from langchain_core.language_models import BaseChatModel

from src.agents.knowledge.prompts import HALLUCINATION_CHECK_PROMPT


async def check_hallucination(
    question: str,
    evidence: str,
    answer: str,
    llm: BaseChatModel,
    threshold: float = 0.7,
) -> dict:
    """
    幻觉检测：校验回答是否基于检索结果。
    返回 {"is_grounded": bool, "unsupported_claims": [...], "confidence": float}
    如果 confidence < threshold，标记为不可信。
    """
    prompt = HALLUCINATION_CHECK_PROMPT.format(
        question=question, evidence=evidence, answer=answer,
    )
    try:
        response = await llm.ainvoke([SystemMessage(content=prompt)])
        content = response.content.strip()
        if "```" in content:
            content = content.split("```")[1].lstrip("json").strip()
        result = json.loads(content)
        if not isinstance(result, dict):
            raise ValueError("checker result must be an object")
        is_grounded = result.get("is_grounded")
        confidence_value = result.get("confidence")
        if type(is_grounded) is not bool:
            raise ValueError("is_grounded must be a boolean")
        if type(confidence_value) not in (int, float):
            raise ValueError("confidence must be numeric")
        confidence = float(confidence_value)
        if not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
            raise ValueError("confidence must be finite and between 0 and 1")
        if "unsupported_claims" not in result:
            raise ValueError("unsupported_claims is required")
        unsupported_claims = result["unsupported_claims"]
        if not isinstance(unsupported_claims, list) or not all(
            isinstance(claim, str) for claim in unsupported_claims
        ):
            raise ValueError("unsupported_claims must be a list of strings")
        return {
            "is_grounded": (
                is_grounded
                and not unsupported_claims
                and confidence >= threshold
            ),
            "unsupported_claims": unsupported_claims,
            "confidence": confidence,
        }
    except Exception as e:
        logger.warning(
            "hallucination_check_failed | error_type={}",
            type(e).__name__,
        )
        return {
            "is_grounded": False,
            "unsupported_claims": [],
            "confidence": 0.0,
            "error_code": "HALLUCINATION_CHECK_FAILED",
        }
