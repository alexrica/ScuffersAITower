from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, ConfigDict, field_validator

DecisionMode = Literal["AI_AUTOMATED", "HUMAN_AGENT_TICKET"]
Priority = Literal["critical", "high", "medium", "low"]
Owner = Literal["operations", "support", "marketing", "inventory", "data_quality"]
ActionType = Literal[
    "prioritize_order",
    "manual_review_order",
    "contact_customer",
    "prioritize_support_ticket",
    "pause_campaign",
    "limit_campaign",
    "review_campaign",
    "protect_inventory",
    "reserve_stock_for_vip",
    "hold_commercial_push",
    "monitor_sku",
    "fix_data_quality_issue",
]


class Action(BaseModel):
    model_config = ConfigDict(extra="allow")

    rank: int = 0
    action_type: ActionType
    target_id: str
    title: str
    reason: str
    expected_impact: str
    confidence: float = Field(ge=0, le=1)
    owner: Owner
    automation_possible: bool
    decision_mode: DecisionMode = "AI_AUTOMATED"
    priority_score: float = Field(ge=0, le=100)
    evidence: list[str] = Field(default_factory=list)
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    decision_rationale: str = ""
    priority: Priority = "medium"
    related_ids: list[str] = Field(default_factory=list)
    suggested_solution: str = ""

    @field_validator("target_id", mode="before")
    @classmethod
    def cast_target_id(cls, value: Any) -> str:
        return "unknown" if value is None else str(value)


class HumanAgentTicket(BaseModel):
    model_config = ConfigDict(extra="allow")

    ticket_id: str
    priority: Priority
    owner: Owner
    target_type: str
    target_id: str
    summary: str
    suggested_solution: str
    evidence: list[str]
    related_action_rank: int
    confidence: float = Field(ge=0, le=1)
    sla_minutes: int
    status: str = "new"


class AIRecommendation(BaseModel):
    reason: str
    expected_impact: str
    suggested_solution: str
    confidence_adjustment: float = Field(default=0.0, ge=-0.2, le=0.2)


class DataHealth(BaseModel):
    orders: int = 0
    customers: int = 0
    skus: int = 0
    support_tickets: int = 0
    active_campaigns: int = 0
    order_value_nulls: int = 0
    skus_corrected: int = 0
    skus_not_found: int = 0
    empty_inventory_etas: int = 0
    warnings: list[str] = Field(default_factory=list)
