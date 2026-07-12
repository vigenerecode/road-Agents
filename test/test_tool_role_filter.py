# test/test_tool_role_filter.py
"""工具级角色鉴权测试：对应 code-review Important #2。

原问题：permission 字段只控制重试，不做访问控制。role="patient" 时
ReAct 仍会把 nl2sql_query（运营/收入数据）和 prescription_review 暴露给模型。

修复目标：build_tool_registry 按 role 过滤可注册工具——
- patient：只能访问文档/图谱/融合检索（面向患者的知识问答）
- doctor/pharmacist：可访问处方审核
- operator/admin：可访问 nl2sql 运营数据查询
"""

from typing import get_type_hints
from unittest.mock import MagicMock

from src.agents.knowledge.tool_specs import ToolPayload, ToolSpec
from src.agents.knowledge.tools import KnowledgeDeps
from src.agents.knowledge.tool_registry_factory import build_tool_registry


def _make_deps(role: str) -> KnowledgeDeps:
    return KnowledgeDeps(
        llm=MagicMock(),
        embedding_model=MagicMock(),
        vector_store=MagicMock(),
        neo4j_driver=MagicMock(),
        db_session=MagicMock(),
        user_id="u1",
        role=role,
    )


def test_patient_cannot_see_nl2sql():
    """患者角色不应看到运营数据查询工具。"""
    registry = build_tool_registry(_make_deps("patient"))
    assert registry.has("nl2sql_query") is False


def test_patient_cannot_see_prescription():
    """患者角色不应看到处方审核工具。"""
    registry = build_tool_registry(_make_deps("patient"))
    assert registry.has("prescription_review") is False


def test_patient_can_see_doc_and_graph():
    """患者角色仍可用文档/图谱/融合检索。"""
    registry = build_tool_registry(_make_deps("patient"))
    assert registry.has("doc_rag_search") is True
    assert registry.has("graph_rag_search") is True
    assert registry.has("multi_channel_search") is True


def test_doctor_can_see_prescription():
    """医生角色可用处方审核。"""
    registry = build_tool_registry(_make_deps("doctor"))
    assert registry.has("prescription_review") is True


def test_operator_can_see_nl2sql():
    """运营角色可用运营数据查询。"""
    registry = build_tool_registry(_make_deps("operator"))
    assert registry.has("nl2sql_query") is True


def test_admin_sees_all():
    """管理员可见全部工具。"""
    registry = build_tool_registry(_make_deps("admin"))
    assert registry.has("nl2sql_query") is True
    assert registry.has("prescription_review") is True
    assert registry.has("doc_rag_search") is True


async def test_factory_passes_real_request_role_to_registry_dispatch():
    called = False

    async def doctor_only(_arguments):
        nonlocal called
        called = True
        return "ok"

    registry = build_tool_registry(_make_deps("doctor"))
    registry.register(ToolSpec(
        name="doctor_only_test",
        description="test",
        handler=doctor_only,
        input_schema={
            "type": "object",
            "properties": {"question": {"type": "string"}},
            "required": ["question"],
        },
        permission="read",
        allowed_roles=("doctor",),
    ))

    result = await registry.dispatch("doctor_only_test", {"question": "q"})

    assert result.ok is True
    assert called is True


def test_evidence_handlers_declare_tool_payload_return_type():
    registry = build_tool_registry(_make_deps("admin"))

    for spec in registry.list_specs():
        assert get_type_hints(spec.handler)["return"] is ToolPayload
