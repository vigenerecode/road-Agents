"""Pure adapters from raw knowledge sources to stable evidence packets."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from hashlib import sha256
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from src.agents.knowledge.critic_models import (
    EvidenceAccessContext,
    EvidencePacket,
    ToolPermission,
)
from src.agents.knowledge.tool_access import OPERATION_ROLES


_DOCUMENT_METADATA_KEYS = {
    "document_id": "document_id",
    "chunk_id": "chunk_id",
    "chunk_index": "chunk_index",
    "page_number": "page_number",
    "doc_type": "doc_type",
}
_DOCUMENT_IDENTITY_KEYS = (
    "document_id",
    "chunk_id",
    "id",
    "title",
    "doc_name",
    "source",
)
_SENSITIVE_SOURCE_TERM = re.compile(
    r"(?i)(?:token|password|passwd|secret|signature|credential|x-amz-[a-z0-9-]+)"
)
_USERINFO = re.compile(r"^[^/@\s:]+:[^/@\s]+@")


class _UnsupportedEvidenceValue(TypeError):
    pass


def _json_key(value: Any) -> str:
    safe = _json_safe(value)
    if safe is None:
        return "null"
    if isinstance(safe, bool):
        return "true" if safe else "false"
    if isinstance(safe, (int, float, str)):
        return str(safe)
    raise _UnsupportedEvidenceValue("JSON object keys must be scalar")


def _json_safe(value: Any) -> Any:
    """Return a deterministic, finite JSON-compatible representation."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if math.isfinite(value):
            return value
        if math.isnan(value):
            return "NaN"
        return "Infinity" if value > 0 else "-Infinity"
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Enum):
        return _json_safe(value.value)
    if isinstance(value, Mapping):
        items = [(_json_key(key), _json_safe(item)) for key, item in value.items()]
        return {key: item for key, item in sorted(items)}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, (set, frozenset)):
        items = [_json_safe(item) for item in value]
        return sorted(items, key=_canonical_json)

    if hasattr(value, "isoformat"):
        try:
            result = value.isoformat()
        except (TypeError, ValueError):
            pass
        else:
            if isinstance(result, str):
                return result
    raise _UnsupportedEvidenceValue(
        f"unsupported evidence value type: {type(value).__name__}"
    )


def _canonical_json(value: Any) -> str:
    return json.dumps(
        _json_safe(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _digest(value: Any) -> str:
    return sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _packet_ids(source_type: str, identity: Any) -> tuple[str, str, str]:
    digest = _digest({"source_type": source_type, "identity": identity})
    return (
        f"evidence-{digest}",
        f"source-{digest}",
        f"citation-{digest}",
    )


def _safe_basename(value: Any) -> str:
    if not isinstance(value, str):
        return "未知文档"
    raw = value.strip()
    text = raw.replace("\\", "/")
    if not text:
        return "未知文档"
    if "://" in text or text.startswith("//"):
        parsed = urlsplit(text)
        text = parsed.path
    else:
        text = text.split("?", 1)[0].split("#", 1)[0]
    text = text.rstrip("/")
    candidate = text.rsplit("/", 1)[-1]
    if (
        not candidate
        or _USERINFO.search(candidate)
        or _SENSITIVE_SOURCE_TERM.search(candidate)
    ):
        return "未知文档"
    return candidate


def _safe_metadata_value(value: Any) -> Any | None:
    try:
        safe = _json_safe(value)
    except _UnsupportedEvidenceValue:
        return None
    if isinstance(safe, str):
        lowered = safe.lower()
        if (
            "\\" in safe
            or "/" in safe
            or "://" in lowered
            or "?" in safe
            or "#" in safe
            or _USERINFO.search(safe)
            or _SENSITIVE_SOURCE_TERM.search(safe)
        ):
            return None
    return safe


def _document_metadata(hit: Mapping[str, Any]) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    for source_key, target_key in _DOCUMENT_METADATA_KEYS.items():
        if source_key not in hit:
            continue
        value = _safe_metadata_value(hit[source_key])
        if value is not None:
            metadata[target_key] = value
    if "chunk_id" not in metadata and "id" in hit:
        value = _safe_metadata_value(hit["id"])
        if value is not None:
            metadata["chunk_id"] = value
    return metadata


def document_source_label(hit: Mapping[str, Any]) -> str:
    name = _safe_basename(
        hit.get("title") or hit.get("doc_name") or hit.get("source") or ""
    )
    page = hit.get("page_number")
    safe_page = _safe_metadata_value(page)
    if (
        not isinstance(safe_page, (int, str))
        or isinstance(safe_page, bool)
    ):
        return name
    return f"{name}，第{safe_page}页" if safe_page != "" else name


def _document_identity(
    hit: Mapping[str, Any],
    *,
    label: str,
    metadata: Mapping[str, Any],
    text: str,
) -> Any:
    if hit.get("id") not in (None, ""):
        return {"chroma_id": _json_safe(hit["id"])}

    raw_sources = {
        key: _json_safe(hit[key])
        for key in _DOCUMENT_IDENTITY_KEYS
        if key in hit and hit[key] not in (None, "")
    }
    return {
        "raw_sources": raw_sources,
        "label": label,
        "metadata": metadata,
        "text": text,
    }


def _score(hit: Mapping[str, Any]) -> float | None:
    raw = hit.get("rerank_score", hit.get("score"))
    if raw is None or isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(value):
        return None
    return min(1.0, max(0.0, value))


def _claim_from_mapping(
    value: Mapping[str, Any],
) -> tuple[str | None, str | None]:
    """只接受原始结构显式提供的标量 claim，不从正文或模型回答推断。"""
    claim_key = value.get("claim_key")
    claim_value = value.get("claim_value")
    if not isinstance(claim_key, str) or not claim_key.strip():
        return None, None
    if not isinstance(claim_value, str) or not claim_value.strip():
        return None, None
    return claim_key.strip(), claim_value.strip()


def document_hits_to_packets(
    hits: list[dict],
    *,
    tool_name: str,
    role: str,
    permission: ToolPermission = "read",
    allowed_roles: tuple[str, ...] | None = None,
) -> list[EvidencePacket]:
    packets: list[EvidencePacket] = []
    seen: set[str] = set()
    for hit in hits:
        text = hit.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        try:
            metadata = _document_metadata(hit)
            label = document_source_label(hit)
            identity = _document_identity(
                hit,
                label=label,
                metadata=metadata,
                text=text,
            )
            evidence_id, source_id, citation_id = _packet_ids(
                "document", identity,
            )
        except _UnsupportedEvidenceValue:
            continue
        if evidence_id in seen:
            continue
        seen.add(evidence_id)
        claim_key, claim_value = _claim_from_mapping(hit)
        packets.append(EvidencePacket(
            evidence_id=evidence_id,
            source_id=source_id,
            citation_id=citation_id,
            tool_name=tool_name,
            source_type="document",
            source_label=label,
            content=text,
            score=_score(hit),
            access_context=EvidenceAccessContext(
                request_role=role,
                tool_permission=permission,
                allowed_roles=allowed_roles,
            ),
            metadata=metadata,
            claim_key=claim_key,
            claim_value=claim_value,
            generated_by_llm=False,
        ))
    return packets


def _records_to_packets(
    records: list[dict],
    *,
    tool_name: str,
    role: str,
    source_type: str,
    source_label: str,
    permission: ToolPermission,
    allowed_roles: tuple[str, ...] | None,
    preserve_llm_provenance: bool = False,
    accept_claims: bool = False,
) -> list[EvidencePacket]:
    packets: list[EvidencePacket] = []
    seen: set[str] = set()
    for record in records:
        generated_by_llm = (
            preserve_llm_provenance
            and record.get("_generated_by_llm") is True
        )
        raw_content = (
            {
                key: value
                for key, value in record.items()
                if key != "_generated_by_llm"
            }
            if preserve_llm_provenance
            else record
        )
        try:
            content = _json_safe(raw_content)
        except _UnsupportedEvidenceValue:
            continue
        if not isinstance(content, (dict, list)) or not content:
            continue
        packet_source_type = "generated" if generated_by_llm else source_type
        evidence_id, source_id, citation_id = _packet_ids(
            packet_source_type, content,
        )
        if evidence_id in seen:
            continue
        seen.add(evidence_id)
        claim_key, claim_value = (
            _claim_from_mapping(raw_content)
            if accept_claims
            else (None, None)
        )
        packets.append(EvidencePacket(
            evidence_id=evidence_id,
            source_id=source_id,
            citation_id=citation_id,
            tool_name=tool_name,
            source_type=packet_source_type,
            source_label=(
                "基于模型提取的规则结果"
                if generated_by_llm
                else source_label
            ),
            content=content,
            access_context=EvidenceAccessContext(
                request_role=role,
                tool_permission=permission,
                allowed_roles=allowed_roles,
            ),
            metadata={},
            claim_key=claim_key,
            claim_value=claim_value,
            generated_by_llm=generated_by_llm,
        ))
    return packets


def graph_records_to_packets(
    records: list[dict],
    *,
    tool_name: str,
    role: str,
    permission: ToolPermission = "read",
    allowed_roles: tuple[str, ...] | None = None,
) -> list[EvidencePacket]:
    return _records_to_packets(
        records,
        tool_name=tool_name,
        role=role,
        source_type="graph",
        source_label="知识图谱记录",
        permission=permission,
        allowed_roles=allowed_roles,
    )


def sql_rows_to_packets(
    rows: list[dict],
    *,
    tool_name: str,
    role: str,
    allowed_roles: tuple[str, ...] = OPERATION_ROLES,
) -> list[EvidencePacket]:
    return _records_to_packets(
        rows,
        tool_name=tool_name,
        role=role,
        source_type="sql",
        source_label="结构化查询结果",
        permission="read",
        allowed_roles=allowed_roles,
    )


def rule_findings_to_packets(
    findings: list[dict],
    *,
    tool_name: str,
    role: str,
    permission: ToolPermission = "high_risk",
    allowed_roles: tuple[str, ...] | None = None,
) -> list[EvidencePacket]:
    return _records_to_packets(
        findings,
        tool_name=tool_name,
        role=role,
        source_type="rule",
        source_label="确定性规则命中",
        permission=permission,
        allowed_roles=allowed_roles,
        preserve_llm_provenance=True,
        accept_claims=True,
    )


__all__ = [
    "document_source_label",
    "document_hits_to_packets",
    "graph_records_to_packets",
    "rule_findings_to_packets",
    "sql_rows_to_packets",
]
