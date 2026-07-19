from langgraph.graph import END

from src.agents.inquiry.graph import (
    InquiryDeps,
    build_inquiry_graph,
    route_after_ask,
    route_after_conclude,
    route_after_emergency,
    route_after_extract,
    route_after_neo4j,
    route_after_parse,
    route_dispatcher,
)
from src.agents.inquiry.state import InquiryPhase, InquiryState


def _make_state(
    *,
    round: int = 0,
    phase: InquiryPhase = InquiryPhase.CLARIFY,
    pending_ask_symptoms: list[str] | None = None,
) -> InquiryState:
    return InquiryState(
        round=round,
        phase=phase,
        pending_ask_symptoms=pending_ask_symptoms or [],
    )


def test_route_dispatcher_round_zero_goes_to_load_context() -> None:
    assert route_dispatcher(_make_state(round=0)) == "load_context"


def test_route_dispatcher_round_positive_with_pending_symptoms_goes_to_parse_answer() -> None:
    assert route_dispatcher(
        _make_state(round=1, pending_ask_symptoms=["头痛"])
    ) == "parse_answer"


def test_route_dispatcher_round_positive_with_empty_pending_symptoms_goes_to_extract_symptoms() -> None:
    assert route_dispatcher(_make_state(round=1)) == "extract_symptoms"


def test_route_after_emergency_ends_when_phase_is_end() -> None:
    assert route_after_emergency(_make_state(phase=InquiryPhase.END)) == END


def test_route_after_emergency_continues_to_extract_symptoms_otherwise() -> None:
    assert route_after_emergency(_make_state()) == "extract_symptoms"


def test_route_after_extract_branches_to_query_when_phase_is_graph_query() -> None:
    assert route_after_extract(_make_state(phase=InquiryPhase.GRAPH_QUERY)) == "query_neo4j"


def test_route_after_extract_branches_to_clarify_otherwise() -> None:
    assert route_after_extract(_make_state()) == "clarify"


def test_route_after_neo4j_branches_to_conclude_when_phase_is_conclude() -> None:
    assert route_after_neo4j(_make_state(phase=InquiryPhase.CONCLUDE)) == "conclude"


def test_route_after_neo4j_branches_to_ask_symptoms_otherwise() -> None:
    assert route_after_neo4j(_make_state()) == "ask_symptoms"


def test_route_after_ask_branches_to_conclude_when_phase_is_conclude() -> None:
    assert route_after_ask(_make_state(phase=InquiryPhase.CONCLUDE)) == "conclude"


def test_route_after_ask_ends_when_phase_is_not_conclude() -> None:
    assert route_after_ask(_make_state()) == END


def test_route_after_parse_always_goes_to_query_neo4j() -> None:
    assert route_after_parse(_make_state()) == "query_neo4j"


def test_route_after_conclude_branches_to_save_record_when_phase_is_not_end() -> None:
    assert route_after_conclude(_make_state()) == "save_record"


def test_route_after_conclude_ends_when_phase_is_end() -> None:
    assert route_after_conclude(_make_state(phase=InquiryPhase.END)) == END


def test_inquiry_graph_contract_is_stable() -> None:
    compiled = build_inquiry_graph(InquiryDeps(None, None, None, None, None, None))
    graph = compiled.get_graph()

    assert compiled.checkpointer is None
    assert set(graph.nodes) == {
        "__start__",
        "__end__",
        "dispatcher",
        "load_context",
        "check_emergency",
        "extract_symptoms",
        "clarify",
        "query_neo4j",
        "ask_symptoms",
        "parse_answer",
        "conclude",
        "save_record",
    }
    assert {
        (edge.source, edge.target)
        for edge in graph.edges
    } == {
        ("__start__", "dispatcher"),
        ("dispatcher", "load_context"),
        ("dispatcher", "parse_answer"),
        ("dispatcher", "extract_symptoms"),
        ("load_context", "check_emergency"),
        ("check_emergency", "__end__"),
        ("check_emergency", "extract_symptoms"),
        ("extract_symptoms", "query_neo4j"),
        ("extract_symptoms", "clarify"),
        ("clarify", "__end__"),
        ("query_neo4j", "conclude"),
        ("query_neo4j", "ask_symptoms"),
        ("ask_symptoms", "conclude"),
        ("ask_symptoms", "__end__"),
        ("parse_answer", "query_neo4j"),
        ("conclude", "save_record"),
        ("conclude", "__end__"),
        ("save_record", "__end__"),
    }

