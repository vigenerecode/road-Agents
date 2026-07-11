from types import SimpleNamespace

import pytest


def test_get_llm_accepts_temperature_argument():
    from src.core.config import get_llm

    assert get_llm(temperature=0.1) == "deepseek-chat"


@pytest.mark.asyncio
async def test_search_sql_uses_executed_sql_when_generating_answer(monkeypatch):
    from src.agents.knowledge import nl2sql

    async def fake_generate_sql(question, llm, error_hint=""):
        return "SELECT name FROM diseases"

    class FakeMappings:
        def all(self):
            return [{"name": "急性胃肠炎"}]

    class FakeResult:
        def mappings(self):
            return FakeMappings()

    class FakeDb:
        async def execute(self, statement):
            self.statement = str(statement)
            return FakeResult()

    class FakeLlm:
        async def ainvoke(self, messages):
            self.prompt = messages[0].content
            return SimpleNamespace(content="查询结果：急性胃肠炎")

    fake_db = FakeDb()
    fake_llm = FakeLlm()
    monkeypatch.setattr(nl2sql, "_generate_sql", fake_generate_sql)

    answer = await nl2sql.search_sql(
        "有哪些疾病？", fake_llm, fake_db, role="operator"
    )

    assert answer == "查询结果：急性胃肠炎"
    assert "SELECT name FROM diseases LIMIT 100" in fake_llm.prompt
    assert "SELECT name FROM diseases LIMIT 100" in fake_db.statement


@pytest.mark.asyncio
async def test_review_prescription_returns_partial_report_when_one_check_fails(monkeypatch):
    from src.agents.knowledge import prescription_review

    async def fake_parse_prescription(question, llm):
        return {
            "drugs": [{"name": "布洛芬", "dosage": "一次一片"}],
            "patient_info": {"allergies": []},
        }

    async def failing_check_interaction(drug_names, neo4j_driver, llm):
        raise RuntimeError("graph unavailable")

    async def fake_check_allergy(drug_names, allergies, neo4j_driver, llm):
        return {
            "type": "allergy",
            "result": "未发现过敏冲突",
            "evidence_count": 0,
        }

    async def fake_check_duplicate(drug_list):
        return {
            "type": "duplicate",
            "result": "未发现重复用药",
            "evidence_count": 0,
        }

    async def fake_check_dosage(drug_name, dosage, embedding_model, vector_store):
        return {
            "type": "dosage",
            "result": "剂量待人工确认",
            "evidence_count": 1,
            "_evidence_hits": [{
                "id": "p0-dose-hit",
                "doc_name": "drug-instruction.pdf",
                "page_number": 1,
                "text": "布洛芬说明书剂量依据",
            }],
        }

    class FakeLlm:
        async def ainvoke(self, messages):
            self.prompt = messages[0].content
            return SimpleNamespace(content="处方审核报告")

    fake_llm = FakeLlm()
    monkeypatch.setattr(prescription_review, "_parse_prescription", fake_parse_prescription)
    monkeypatch.setattr(prescription_review, "_check_interaction", failing_check_interaction)
    monkeypatch.setattr(prescription_review, "_check_allergy", fake_check_allergy)
    monkeypatch.setattr(prescription_review, "_check_duplicate", fake_check_duplicate)
    monkeypatch.setattr(prescription_review, "_check_dosage", fake_check_dosage)

    report = await prescription_review.review_prescription(
        "帮我审核布洛芬，一次一片",
        fake_llm,
        embedding_model=None,
        vector_store=None,
        neo4j_driver=None,
        role="doctor",
    )

    assert report == "处方审核报告"
    assert "graph unavailable" not in fake_llm.prompt
    assert "RuntimeError" in fake_llm.prompt
    assert "该检查暂时失败，报告中需提示人工复核" in fake_llm.prompt
    assert "check_error" in fake_llm.prompt
