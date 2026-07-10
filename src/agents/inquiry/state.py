# src/agents/inquiry/state.py

from __future__ import annotations
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator
from langgraph.graph.message import add_messages
from langchain_core.messages import BaseMessage
# from langgraph.graph import START,END

# ── 阶段枚举：驱动 LangGraph 路由逻辑 ──────────────────────────────────
class InquiryPhase(str, Enum):
    CLARIFY            = "CLARIFY"            # 用户描述模糊，引导澄清
    GRAPH_QUERY        = "GRAPH_QUERY"        # 有明确症状，查询 Neo4j
    SYMPTOM_CONFIRM    = "SYMPTOM_CONFIRM"    # 追问候选症状
    COMPLICATION_CHECK = "COMPLICATION_CHECK" # 追问并发症症状
    CONCLUDE           = "CONCLUDE"           # 输出诊断结论
    HANDOFF            = "HANDOFF"            # 移交 Inquiry Worker Agent
    END                = "__end__"                # 流程结束


# ── 候选疾病 ────────────────────────────────────────────────────────────
class CandidateDisease(BaseModel):
    name: str
    confidence: float = 0.0           # 最终置信度（加权后）
    base_confidence: float = 0.0      # 基础置信度 = 命中症状数 / 总症状数
    matched_symptoms: list[str] = Field(default_factory=list)
    all_symptoms: list[str] = Field(default_factory=list)
    department: str = ""
    checks: list[str] = Field(default_factory=list)
    complications: list[str] = Field(default_factory=list)  # ACOMPANY_WITH 关系


class LongTermMemory(BaseModel):
    """结构化长期记忆；兼容 Redis 旧状态中的裸字符串。"""

    content: str = Field(min_length=1)
    timestamp: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    confidence: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        allow_inf_nan=False,
    )
    source: str = "legacy"
    memory_type: Literal["episodic", "semantic"] = "semantic"

    @model_validator(mode="before")
    @classmethod
    def normalize_legacy_value(cls, value: Any) -> Any:
        if isinstance(value, str):
            return {
                "content": value,
                "source": "legacy",
                "memory_type": "semantic",
            }
        if isinstance(value, dict) and "memory_type" not in value:
            normalized = dict(value)
            normalized["memory_type"] = (
                "episodic" if normalized.get("source") == "inquiry" else "semantic"
            )
            return normalized
        return value


# ── 患者上下文（从外部系统加载） ─────────────────────────────────────────
class PatientContext(BaseModel):
    patient_id: str | None = None
    age: int | None = None
    gender: str | None = None                 # "男" / "女"
    allergy_history: list[str] = Field(default_factory=list)
    medical_history: list[str] = Field(default_factory=list)     # 既往病史
    long_term_memories: list[LongTermMemory] = Field(default_factory=list)

    @field_validator("patient_id", mode="before")
    @classmethod
    def normalize_legacy_patient_id(cls, value: Any) -> Any:
        return str(value) if isinstance(value, int) and not isinstance(value, bool) else value


# ── 移交数据包（传给 Inquiry Worker Agent） ──────────────────────────────
class InquiryHandoffPayload(BaseModel):
    patient_id: str | None = None
    patient_context: dict = Field(default_factory=dict)
    confirmed_symptoms: list[str] = Field(default_factory=list)
    denied_symptoms: list[str] = Field(default_factory=list)
    unmatched_symptoms: list[str] = Field(default_factory=list)
    primary_disease: str = ""
    primary_confidence: float = 0.0
    suspected_diseases: list[str] = Field(default_factory=list)
    department: str = ""
    recommended_checks: list[str] = Field(default_factory=list)
    total_rounds: int = 0
    session_id: str = ""

    @field_validator("patient_id", mode="before")
    @classmethod
    def normalize_legacy_patient_id(cls, value: Any) -> Any:
        return str(value) if isinstance(value, int) and not isinstance(value, bool) else value


# ── 主状态对象：在 LangGraph 节点间流转的"黑板" ──────────────────────────
class InquiryState(BaseModel):
    # 对话消息历史（add_messages 注解让 LangGraph 自动追加而非覆盖）
    messages: Annotated[list[BaseMessage], add_messages] = Field(default_factory=list)

    # 流程控制
    phase: InquiryPhase = InquiryPhase.CLARIFY
    round: int = 0                    # 当前轮次（1~10）
    session_id: str = ""

    # 症状追踪
    confirmed_symptoms: list[str] = Field(default_factory=list) # 确认症状
    denied_symptoms: list[str] = Field(default_factory=list)  # 否认症状
    unmatched_symptoms: list[str] = Field(default_factory=list)  # 图谱外症状
    asked_symptoms: list[str] = Field(default_factory=list)      # 已问过，不重复

    # 诊断推理
    candidate_diseases: list[CandidateDisease] = Field(default_factory=list)

    # 患者上下文
    patient_context: PatientContext = Field(default_factory=PatientContext)

    # 结论
    handoff_payload: InquiryHandoffPayload | None = None
    force_conclude: bool = False      # True = 达到 10 轮强制结束

    # 节点间临时传递数据
    pending_ask_symptoms: list[str] = Field(default_factory=list)  # 本轮准备追问的症状
