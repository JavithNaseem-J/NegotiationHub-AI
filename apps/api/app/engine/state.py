"""LangGraph state definitions for parallel multi-vendor procurement negotiations."""

from __future__ import annotations

from typing import Literal, NotRequired, TypedDict

BuyerDecisionAction = Literal["APPROVE_RECOMMENDED", "SWITCH_AND_APPROVE", "REJECT_ALL"]


class ProcurementGraphState(TypedDict):
    """Top-level LangGraph checkpointed state keyed by rfq_id."""

    rfq_id: str
    thread_id: NotRequired[str]
    human_only: NotRequired[bool]
