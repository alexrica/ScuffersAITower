from __future__ import annotations

import math
from typing import Any

import pandas as pd

from ai_client import generate_ai_recommendation
from decision_classifier import classify_decision
from schemas import Action
from scoring import aggregate_campaign_risk, aggregate_sku_risk, priority_score_from_breakdown, score_breakdown
from utils import clamp, format_evidence, pydantic_dump, risk_level

HIGH_LTV_THRESHOLD = 300.0
HIGH_ORDER_VALUE_THRESHOLD = 120.0


def _safe_str(value: Any, default: str = "unknown") -> str:
    if value is None:
        return default
    try:
        if isinstance(value, float) and math.isnan(value):
            return default
    except Exception:
        pass
    value = str(value).strip()
    return value if value else default


def _confidence_from_row(row: pd.Series, base: float = 0.86) -> float:
    penalties = 0.0
    if not bool(row.get("inventory_match", True)):
        penalties += 0.12
    if pd.isna(row.get("order_value", None)):
        penalties += 0.07
    if _safe_str(row.get("customer_id", ""), "") == "":
        penalties += 0.08
    if _safe_str(row.get("sku", ""), "") == "":
        penalties += 0.12
    return round(clamp(base - penalties, 0.45, 0.95), 2)


def _signals_from_row(row: pd.Series) -> dict[str, Any]:
    return {
        "is_vip": bool(row.get("is_vip", False)),
        "high_ltv": float(row.get("customer_lifetime_value", 0) or 0) >= HIGH_LTV_THRESHOLD,
        "support_ticket_urgency": _safe_str(row.get("support_ticket_urgency", ""), ""),
        "support_ticket_sentiment": _safe_str(row.get("support_ticket_sentiment", ""), ""),
        "campaign_intensity": _safe_str(row.get("campaign_intensity", ""), ""),
        "stock_available": float(row.get("inventory_available_units", 9999) or 9999),
        "order_status": _safe_str(row.get("order_status", ""), ""),
        "high_order_value": float(row.get("order_value", 0) or 0) >= HIGH_ORDER_VALUE_THRESHOLD,
        "critical_missing_data": (not bool(row.get("inventory_match", True))) or pd.isna(row.get("order_value", None)),
        "revenue_or_reputation_sensitive": bool(row.get("is_vip", False)) or float(row.get("order_value", 0) or 0) >= HIGH_ORDER_VALUE_THRESHOLD or bool(row.get("has_ticket", False)),
    }


def _evidence_from_row(row: pd.Series, include: list[str] | None = None) -> list[str]:
    evidence = []
    fields = include or [
        "is_vip", "customer_lifetime_value", "support_ticket_urgency", "support_ticket_sentiment",
        "inventory_available_units", "campaign_intensity", "order_status", "shipping_method", "order_value",
    ]
    for field in fields:
        if field in row.index:
            value = row.get(field)
            if pd.notna(value) and str(value) != "":
                evidence.append(format_evidence(field, value))
    if not bool(row.get("inventory_match", True)):
        evidence.append("sku_not_found_in_inventory=true")
    if pd.isna(row.get("order_value", None)):
        evidence.append("order_value=missing")
    if row.get("support_keyword_hits", ""):
        evidence.append(f"support_keywords={row.get('support_keyword_hits')}")
    if row.get("campaign_active", False):
        evidence.append("campaign_active=true")
    return list(dict.fromkeys(evidence))[:9]


def _base_action(
    *,
    action_type: str,
    target_id: str,
    title: str,
    owner: str,
    row: pd.Series | None = None,
    breakdown: dict[str, float] | None = None,
    risk_score_name: str = "global_risk_score",
    evidence: list[str] | None = None,
    confidence: float | None = None,
    related_ids: list[str] | None = None,
    use_ai: bool = False,
    extra_signals: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if row is not None and breakdown is None:
        breakdown = score_breakdown(row, risk_score_name)
    breakdown = breakdown or {"risk_score": 45, "urgency_score": 0, "business_impact_score": 0, "customer_importance_score": 0, "campaign_or_inventory_pressure_score": 0}
    priority_score = priority_score_from_breakdown(breakdown)
    confidence = _confidence_from_row(row) if confidence is None and row is not None else (confidence if confidence is not None else 0.82)
    evidence = evidence or (_evidence_from_row(row) if row is not None else [])

    signals = _signals_from_row(row) if row is not None else {}
    if extra_signals:
        signals.update(extra_signals)

    context = {
        "action_type": action_type,
        "target_id": target_id,
        "owner": owner,
        "priority_score": priority_score,
        "score_breakdown": breakdown,
        "evidence": evidence,
        "signals": signals,
    }
    ai_rec = generate_ai_recommendation(context) if use_ai else generate_ai_recommendation({**context, "force_fallback": True})
    reason = ai_rec.get("reason") or f"{title} (revisar evidencia adjunta para más contexto)."
    expected_impact = ai_rec.get("expected_impact") or "Reducir riesgo operativo y proteger experiencia de cliente."
    suggested_solution = ai_rec.get("suggested_solution") or "Revisar y ejecutar con el owner asignado."
    conf_adj = float(ai_rec.get("confidence_adjustment", 0) or 0)
    confidence = round(clamp(confidence + conf_adj, 0.45, 0.95), 2)

    draft = {
        "rank": 0,
        "action_type": action_type,
        "target_id": target_id,
        "title": title,
        "reason": reason,
        "expected_impact": expected_impact,
        "confidence": confidence,
        "owner": owner,
        "automation_possible": False,
        "decision_mode": "HUMAN_AGENT_TICKET",
        "priority_score": priority_score,
        "evidence": evidence,
        "score_breakdown": breakdown,
        "priority": risk_level(priority_score),
        "related_ids": related_ids or [],
        "suggested_solution": suggested_solution,
        "signals": signals,
    }
    mode, rationale, automation_possible = classify_decision(draft)
    draft["decision_mode"] = mode
    draft["decision_rationale"] = rationale
    draft["automation_possible"] = automation_possible
    return draft


def _order_level(scored_ops: pd.DataFrame) -> pd.DataFrame:
    if scored_ops.empty:
        return scored_ops
    sort_cols = ["order_id", "global_risk_score", "order_risk_score", "support_priority_score"]
    return scored_ops.sort_values(sort_cols, ascending=[True, False, False, False]).drop_duplicates("order_id", keep="first")


def generate_actions(scored_ops: pd.DataFrame, campaigns: pd.DataFrame, use_ai: bool = False) -> list[Action]:
    candidates: list[dict[str, Any]] = []
    if scored_ops.empty:
        return []

    orders = _order_level(scored_ops)

    # High operational risk orders.
    high_orders = orders[(orders["order_risk_score"] >= 68) | (orders["order_status"].eq("payment_review"))].copy()
    for _, row in high_orders.sort_values("order_risk_score", ascending=False).head(12).iterrows():
        if row.get("order_status") == "payment_review":
            action_type = "manual_review_order"
            title = f"Revisar manualmente el pedido {row['order_id']}"
        elif row.get("shipping_method") == "express" and bool(row.get("has_ticket", False)) and float(row.get("inventory_available_units", 9999)) <= 10:
            action_type = "prioritize_order"
            title = f"Priorizar fulfillment del pedido {row['order_id']}"
        else:
            action_type = "prioritize_order"
            title = f"Priorizar revisión operativa del pedido {row['order_id']}"
        candidates.append(_base_action(
            action_type=action_type,
            target_id=_safe_str(row.get("order_id")),
            title=title,
            owner="operations",
            row=row,
            risk_score_name="order_risk_score",
            use_ai=use_ai,
        ))

    # Customer experience proactive contacts.
    cx = orders[(orders["customer_experience_risk_score"] >= 65) & (orders["email_opt_in"].fillna(False))].copy()
    for _, row in cx.sort_values("customer_experience_risk_score", ascending=False).head(8).iterrows():
        candidates.append(_base_action(
            action_type="contact_customer",
            target_id=_safe_str(row.get("customer_id")),
            title=f"Contactar proactivamente al cliente {row.get('customer_id')}",
            owner="support",
            row=row,
            risk_score_name="customer_experience_risk_score",
            use_ai=use_ai,
        ))

    # Support priority queue.
    support = orders[(orders["has_ticket"].fillna(False)) & (orders["support_priority_score"] >= 55)].copy()
    for _, row in support.sort_values("support_priority_score", ascending=False).head(10).iterrows():
        candidates.append(_base_action(
            action_type="prioritize_support_ticket",
            target_id=_safe_str(row.get("ticket_id")),
            title=f"Priorizar ticket {row.get('ticket_id')} en soporte",
            owner="support",
            row=row,
            risk_score_name="support_priority_score",
            use_ai=use_ai,
        ))

    # Inventory risk, grouped by SKU.
    sku_risk = aggregate_sku_risk(scored_ops)
    for _, sku in sku_risk.head(12).iterrows():
        if float(sku.get("inventory_risk_score", 0)) < 45 and float(sku.get("available_units", 9999)) > 10:
            continue
        action_type = "protect_inventory" if sku.get("recommended_action") in {"protect_inventory", "pause_or_limit_campaign"} else "monitor_sku"
        breakdown = {
            "risk_score": float(sku.get("inventory_risk_score", 0)),
            "urgency_score": 80 if float(sku.get("available_units", 9999)) <= 5 else 45,
            "business_impact_score": min(100, float(sku.get("affected_orders", 0)) * 15 + float(sku.get("vip_orders", 0)) * 25),
            "customer_importance_score": min(100, float(sku.get("vip_orders", 0)) * 30),
            "campaign_or_inventory_pressure_score": float(sku.get("campaign_or_inventory_pressure_score", 0)),
        }
        evidence = [
            format_evidence("sku", sku.get("sku")),
            format_evidence("available_units", sku.get("available_units")),
            format_evidence("reserved_units", sku.get("reserved_units")),
            format_evidence("demand_pressure", sku.get("demand_pressure")),
            format_evidence("sell_through_rate_last_hour", sku.get("sell_through_rate_last_hour")),
            format_evidence("campaign_intensity", sku.get("campaign_intensity")),
            format_evidence("affected_orders", sku.get("affected_orders")),
        ]
        candidates.append(_base_action(
            action_type=action_type,
            target_id=_safe_str(sku.get("sku")),
            title=(f"Proteger inventario del SKU {sku.get('sku')}" if action_type == "protect_inventory" else f"Monitorizar SKU {sku.get('sku')}"),
            owner="inventory",
            breakdown=breakdown,
            evidence=evidence,
            confidence=0.84 if action_type == "protect_inventory" else 0.88,
            related_ids=[],
            use_ai=use_ai,
            extra_signals={
                "stock_available": float(sku.get("available_units", 9999)),
                "campaign_intensity": _safe_str(sku.get("campaign_intensity", ""), ""),
                "critical_missing_data": False,
                "revenue_or_reputation_sensitive": float(sku.get("affected_orders", 0)) > 0,
            },
        ))

    # Campaign risks, grouped by campaign.
    campaign_risk = aggregate_campaign_risk(scored_ops, campaigns)
    for _, campaign in campaign_risk.head(10).iterrows():
        if _safe_str(campaign.get("status", ""), "") != "active":
            continue
        available = float(campaign.get("available_units", 9999) or 9999)
        intensity = _safe_str(campaign.get("campaign_intensity", ""), "")
        incoming = float(campaign.get("incoming_units", 0) or 0)
        score = float(campaign.get("campaign_risk_score", 0) or 0)
        if intensity in {"high", "very_high"} and available <= 5:
            action_type = "pause_campaign" if incoming <= 0 or available <= 2 else "limit_campaign"
        elif available <= 10 and intensity == "medium":
            action_type = "review_campaign"
        elif available <= 10:
            action_type = "hold_commercial_push"
        elif score < 50:
            continue
        else:
            action_type = "review_campaign"

        breakdown = {
            "risk_score": score,
            "urgency_score": 90 if available <= 5 else 55,
            "business_impact_score": min(100, float(campaign.get("budget_spent", 0) or 0) / 10),
            "customer_importance_score": min(100, float(campaign.get("vip_orders", 0) or 0) * 30),
            "campaign_or_inventory_pressure_score": min(100, score + (20 if available <= 5 else 0)),
        }
        evidence = [
            format_evidence("campaign_id", campaign.get("campaign_id")),
            format_evidence("status", campaign.get("status")),
            format_evidence("campaign_intensity", intensity),
            format_evidence("target_sku", campaign.get("target_sku")),
            format_evidence("available_units", available),
            format_evidence("incoming_units", incoming),
            format_evidence("traffic_growth", campaign.get("traffic_growth")),
            format_evidence("affected_orders", campaign.get("affected_orders")),
        ]
        owner = "marketing" if action_type in {"pause_campaign", "limit_campaign", "review_campaign", "hold_commercial_push"} else "operations"
        candidates.append(_base_action(
            action_type=action_type,
            target_id=_safe_str(campaign.get("campaign_id")),
            title=f"{_campaign_title(action_type)} {campaign.get('campaign_id')}",
            owner=owner,
            breakdown=breakdown,
            evidence=evidence,
            confidence=0.84,
            use_ai=use_ai,
            extra_signals={
                "campaign_intensity": intensity,
                "stock_available": available,
                "critical_missing_data": False,
                "revenue_or_reputation_sensitive": True,
            },
        ))

    # Reserve stock for VIP when stock is scarce.
    vip_stock = orders[(orders["is_vip"].fillna(False)) & (orders["inventory_available_units"] <= 5)].copy()
    for _, row in vip_stock.sort_values(["customer_lifetime_value", "order_risk_score"], ascending=False).head(6).iterrows():
        candidates.append(_base_action(
            action_type="reserve_stock_for_vip",
            target_id=_safe_str(row.get("order_id")),
            title=f"Evaluar reserva de stock para VIP en pedido {row.get('order_id')}",
            owner="operations",
            row=row,
            risk_score_name="order_risk_score",
            use_ai=use_ai,
        ))

    # Data quality issues.
    missing_value = orders[orders["order_value"].isna()].head(5)
    for _, row in missing_value.iterrows():
        candidates.append(_base_action(
            action_type="fix_data_quality_issue",
            target_id=_safe_str(row.get("order_id")),
            title=f"Corregir order_value del pedido {row.get('order_id')}",
            owner="data_quality",
            row=row,
            risk_score_name="order_risk_score",
            evidence=_evidence_from_row(row) + ["field=order_value", "issue=null_or_unparseable"],
            confidence=0.78,
            use_ai=use_ai,
        ))

    sku_missing = orders[(~orders["inventory_match"].fillna(False)) & orders["sku"].astype(str).str.len().gt(0)].head(5)
    for _, row in sku_missing.iterrows():
        candidates.append(_base_action(
            action_type="fix_data_quality_issue",
            target_id=_safe_str(row.get("sku")),
            title=f"Resolver SKU no encontrado {row.get('sku')}",
            owner="data_quality",
            row=row,
            risk_score_name="order_risk_score",
            evidence=_evidence_from_row(row) + ["issue=sku_not_found_after_canonicalization"],
            confidence=0.74,
            use_ai=use_ai,
        ))

    ranked = rank_actions(candidates)
    return [Action.model_validate(action) for action in ranked]


def _campaign_title(action_type: str) -> str:
    return {
        "pause_campaign": "Pausar campaña",
        "limit_campaign": "Limitar campaña",
        "review_campaign": "Revisar campaña",
        "hold_commercial_push": "Congelar empuje comercial",
    }.get(action_type, "Revisar campaña")


def rank_actions(actions: list[dict[str, Any]], max_actions: int = 10) -> list[dict[str, Any]]:
    deduped: dict[tuple[str, str], dict[str, Any]] = {}
    for action in actions:
        key = _dedupe_key(action)
        existing = deduped.get(key)
        if existing is None or action.get("priority_score", 0) > existing.get("priority_score", 0):
            deduped[key] = action

    # Prefer root-cause campaign / inventory actions over many repeated order actions.
    sorted_actions = sorted(
        deduped.values(),
        key=lambda a: (
            float(a.get("priority_score", 0)),
            1 if a.get("decision_mode") == "HUMAN_AGENT_TICKET" else 0,
            float(a.get("confidence", 0)),
        ),
        reverse=True,
    )

    selected: list[dict[str, Any]] = []
    root_causes: set[str] = set()
    for action in sorted_actions:
        root = _root_cause_key(action)
        if root and root in root_causes and action.get("action_type") in {"prioritize_order", "manual_review_order", "contact_customer"}:
            continue
        selected.append(action)
        if root and action.get("action_type") in {"pause_campaign", "limit_campaign", "review_campaign", "protect_inventory"}:
            root_causes.add(root)
        if len(selected) >= max_actions:
            break

    for idx, action in enumerate(selected, start=1):
        action["rank"] = idx
        action["priority"] = risk_level(action.get("priority_score", 0))
    return selected


def _dedupe_key(action: dict[str, Any]) -> tuple[str, str]:
    action_type = action.get("action_type", "")
    target_id = action.get("target_id", "")
    # One action per target root for campaigns/SKUs/data quality.
    if action_type in {"pause_campaign", "limit_campaign", "review_campaign", "hold_commercial_push"}:
        return ("campaign", target_id)
    if action_type in {"protect_inventory", "monitor_sku"}:
        return ("sku", target_id)
    return (action_type, target_id)


def _root_cause_key(action: dict[str, Any]) -> str:
    for ev in action.get("evidence", []):
        if ev.startswith("sku="):
            return ev
        if ev.startswith("target_sku="):
            return ev.replace("target_sku=", "sku=")
    return ""
