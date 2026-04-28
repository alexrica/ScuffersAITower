from __future__ import annotations

from typing import Any

from schemas import DecisionMode
from utils import clamp

AI_ALLOWED_TYPES = {
    "monitor_sku",
    "fix_data_quality_issue",
    "hold_commercial_push",
    "manual_review_order",
    "contact_customer",
    "prioritize_support_ticket",
}
HUMAN_ALWAYS_TYPES = {"pause_campaign", "limit_campaign", "reserve_stock_for_vip"}


def classify_decision(action: dict[str, Any]) -> tuple[DecisionMode, str, bool]:
    """Classify whether an action can stay in the AI lane or needs a human agent ticket."""
    action_type = action.get("action_type", "")
    confidence = clamp(action.get("confidence", 0), 0, 1)
    signals = action.get("signals", {}) or {}

    human_reasons: list[str] = []
    if bool(signals.get("is_vip")):
        human_reasons.append("cliente VIP")
    if bool(signals.get("high_ltv")):
        human_reasons.append("alto LTV")
    if str(signals.get("support_ticket_urgency", "")).lower() in {"urgent", "high"}:
        human_reasons.append("ticket urgente/high")
    if str(signals.get("support_ticket_sentiment", "")).lower() == "negative":
        human_reasons.append("sentimiento negativo")
    if str(signals.get("campaign_intensity", "")).lower() in {"high", "very_high"}:
        human_reasons.append("campaña high/very_high")
    stock = signals.get("stock_available")
    if stock is not None:
        try:
            if float(stock) <= 5:
                human_reasons.append("stock crítico <= 5")
        except Exception:
            pass
    if str(signals.get("order_status", "")).lower() == "payment_review":
        human_reasons.append("payment_review")
    if bool(signals.get("high_order_value")):
        human_reasons.append("valor de pedido alto")
    if bool(signals.get("critical_missing_data")):
        human_reasons.append("datos críticos faltantes o contradictorios")
    if action_type in HUMAN_ALWAYS_TYPES:
        human_reasons.append(f"acción sensible: {action_type}")
    if confidence < 0.75:
        human_reasons.append("confidence < 0.75")

    revenue_or_reputation = bool(signals.get("revenue_or_reputation_sensitive"))
    if revenue_or_reputation and action_type not in {"monitor_sku", "fix_data_quality_issue"}:
        human_reasons.append("impacto potencial en revenue, reputación o CX")

    if human_reasons:
        return "HUMAN_AGENT_TICKET", "Derivado a humano por: " + "; ".join(dict.fromkeys(human_reasons)), False

    if action_type in AI_ALLOWED_TYPES and confidence >= 0.75:
        if action_type == "contact_customer" and (signals.get("is_vip") or signals.get("high_ltv")):
            return "HUMAN_AGENT_TICKET", "Contacto a cliente sensible requiere revisión humana.", False
        if action_type == "prioritize_support_ticket" and (signals.get("is_vip") or signals.get("high_ltv")):
            return "HUMAN_AGENT_TICKET", "Ticket de cliente importante requiere agente humano.", False
        return "AI_AUTOMATED", "Bajo riesgo, suficiente confianza y acción permitida para preparación automática.", True

    return "HUMAN_AGENT_TICKET", "No cumple criterios de automatización segura.", False
