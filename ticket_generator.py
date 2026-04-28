from __future__ import annotations

from typing import Any

from schemas import Action, HumanAgentTicket
from utils import priority_to_sla, pydantic_dump


def _target_type(action_type: str) -> str:
    if "campaign" in action_type or action_type in {"hold_commercial_push"}:
        return "campaign"
    if "inventory" in action_type or action_type in {"monitor_sku", "protect_inventory"}:
        return "sku"
    if "support" in action_type:
        return "support_ticket"
    if "customer" in action_type:
        return "customer"
    if "data_quality" in action_type or action_type == "fix_data_quality_issue":
        return "data_quality"
    return "order"


def create_human_agent_tickets(actions: list[Action]) -> list[HumanAgentTicket]:
    tickets: list[HumanAgentTicket] = []
    counter = 1
    for action in actions:
        data = pydantic_dump(action)
        if data.get("decision_mode") != "HUMAN_AGENT_TICKET":
            continue
        priority = data.get("priority", "medium")
        summary = data.get("reason", data.get("title", "Revisión requerida"))
        suggested = data.get("suggested_solution") or _default_solution(data)
        tickets.append(
            HumanAgentTicket(
                ticket_id=f"AI-TCK-{counter:04d}",
                priority=priority,
                owner=data.get("owner", "operations"),
                target_type=_target_type(data.get("action_type", "")),
                target_id=data.get("target_id", "unknown"),
                summary=summary[:280],
                suggested_solution=suggested,
                evidence=data.get("evidence", []),
                related_action_rank=int(data.get("rank", counter)),
                confidence=float(data.get("confidence", 0.75)),
                sla_minutes=priority_to_sla(priority),
            )
        )
        counter += 1
    return tickets


def _default_solution(action: dict[str, Any]) -> str:
    action_type = action.get("action_type", "")
    mapping = {
        "prioritize_order": "Revisar manualmente el pedido, validar stock y priorizar fulfillment si procede.",
        "manual_review_order": "Asignar a operaciones para decidir liberación, bloqueo o corrección del pedido.",
        "contact_customer": "Contactar al cliente con una actualización personalizada y una solución concreta.",
        "prioritize_support_ticket": "Asignar a soporte senior y responder con contexto de pedido, stock y SLA.",
        "pause_campaign": "Revisar campaña con marketing, pausar si el stock no cubre la demanda prevista.",
        "limit_campaign": "Reducir intensidad o presupuesto hasta confirmar stock y capacidad logística.",
        "review_campaign": "Evaluar campaña, stock y presión de demanda antes de continuar.",
        "protect_inventory": "Reservar unidades para pedidos prioritarios y bloquear acciones comerciales no críticas.",
        "reserve_stock_for_vip": "Validar reserva de stock para el cliente VIP y coordinar con operaciones.",
        "hold_commercial_push": "Revisar el empuje comercial antes de ejecutar nuevas acciones.",
        "monitor_sku": "Crear alerta de monitorización y revisar evolución de demanda cada ciclo.",
        "fix_data_quality_issue": "Corregir la fuente de datos y relanzar el control tower.",
    }
    return mapping.get(action_type, "Revisar el caso y ejecutar la acción recomendada con control humano.")
