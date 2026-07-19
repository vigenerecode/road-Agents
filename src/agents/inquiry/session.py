from __future__ import annotations

from pydantic import ValidationError

from src.agents.inquiry.state import InquiryPhase, InquiryState
from src.core.error_response import ApiError, INTERNAL_ERROR_MESSAGE


INQUIRY_TTL_SECONDS = 3600
HANDOFF_SEPARATOR = "\n\n---\n"


def make_inquiry_keys(
    *,
    user_id: str | None = None,
    session_id: str | None = None,
    thread_id: str | None = None,
) -> tuple[str, str]:
    if thread_id is None:
        if user_id is None or session_id is None:
            raise ValueError("user_id/session_id or thread_id is required")
        thread_id = f"{user_id}:{session_id}"
    return f"inquiry_active:{thread_id}", f"inquiry_state:{thread_id}"


def is_terminal_phase(phase: InquiryPhase | str) -> bool:
    return phase in (InquiryPhase.END, InquiryPhase.HANDOFF)


def should_execute_handoff(phase: InquiryPhase | str) -> bool:
    return phase == InquiryPhase.HANDOFF


def combine_handoff_reply(reply: str, handoff_reply: str) -> str:
    return f"{reply}{HANDOFF_SEPARATOR}{handoff_reply}"


async def clear_inquiry_session(redis, *, active_key: str, state_key: str) -> None:
    await redis.delete(active_key, state_key)


async def load_inquiry_state(redis, *, active_key: str, state_key: str) -> InquiryState | None:
    raw = await redis.get(state_key)
    if raw is None:
        return None
    try:
        return InquiryState.model_validate_json(raw)
    except (TypeError, ValueError, ValidationError):
        await clear_inquiry_session(redis, active_key=active_key, state_key=state_key)
        raise ApiError(
            status_code=500,
            code="CHAT_INTERNAL_ERROR",
            message=INTERNAL_ERROR_MESSAGE,
        ) from None


async def persist_inquiry_state(
    redis,
    *,
    active_key: str,
    state_key: str,
    state: InquiryState,
) -> None:
    pipeline = redis.pipeline(transaction=True)
    pipeline.set(
        state_key,
        state.model_dump_json(),
        ex=INQUIRY_TTL_SECONDS,
    )
    pipeline.set(active_key, "1", ex=INQUIRY_TTL_SECONDS)
    await pipeline.execute()
