# src/agents/workers/drug_agent.py

DRUG_AGENT_DISABLED_ERROR = (
    "Drug Agent 尚未接入受控证据路径，model-only 模式已禁用。"
)


def create_drug_agent():
    raise RuntimeError(DRUG_AGENT_DISABLED_ERROR)


def get_drug_agent():
    raise RuntimeError(DRUG_AGENT_DISABLED_ERROR)
