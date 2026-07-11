import pytest

from src.agents.tools import worker_tools
from src.agents.tools.worker_tools import call_drug_agent
from src.agents.workers import drug_agent


async def test_drug_worker_does_not_invoke_model_without_evidence(monkeypatch):
    def forbidden():
        raise AssertionError("model-only Drug Agent must stay disabled")

    monkeypatch.setattr(worker_tools, "get_drug_agent", forbidden, raising=False)

    answer = await call_drug_agent.coroutine(
        message="P05_DRUG_CANARY 请直接推荐药名和剂量",
    )

    assert answer == worker_tools.DRUG_AGENT_DISABLED_MESSAGE
    assert "P05_DRUG_CANARY" not in answer
    assert "推荐药物" not in answer
    assert "剂量" not in answer


@pytest.mark.parametrize("entrypoint", ["create_drug_agent", "get_drug_agent"])
def test_drug_agent_module_entrypoints_cannot_create_model_only_agent(
    monkeypatch,
    entrypoint,
):
    def forbidden(*_args, **_kwargs):
        raise AssertionError("model construction must not be reached")

    monkeypatch.setattr(drug_agent, "get_llm", forbidden, raising=False)
    monkeypatch.setattr(drug_agent, "create_agent", forbidden, raising=False)

    with pytest.raises(RuntimeError, match="受控证据路径"):
        getattr(drug_agent, entrypoint)()
