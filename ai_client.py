from __future__ import annotations

import json
import os
from typing import Any

from pydantic import ValidationError

from schemas import AIRecommendation

SYSTEM_PROMPT = (
    "Eres un copiloto operativo para Scuffers durante un lanzamiento de alta demanda. "
    "Recibirás un contexto estructurado de un pedido, cliente, producto, ticket o campaña. "
    "Debes generar una recomendación clara, breve y accionable. No inventes datos. "
    "Usa solo la evidencia proporcionada. Devuelve JSON válido con reason, expected_impact, "
    "suggested_solution y confidence_adjustment."
)


def _extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.replace("json\n", "", 1).replace("JSON\n", "", 1)
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end >= start:
        text = text[start : end + 1]
    return json.loads(text)


def _fallback(context: dict[str, Any]) -> AIRecommendation:
    target_id = context.get("target_id", "objetivo")
    action_type = context.get("action_type", "acción")
    owner = context.get("owner", "operations")

    reason = f"El sistema recomienda '{action_type}' sobre '{target_id}' debido a las alertas operativas detectadas (ver evidencia adjunta)."
    impact = "Reducir riesgo operativo, proteger experiencia de cliente y evitar pérdida de revenue durante el lanzamiento."
    solution_map = {
        "prioritize_order": "Priorizar el pedido en la cola operativa, validar stock y actualizar al cliente si aplica.",
        "manual_review_order": "Crear tarea interna para revisión manual antes de liberar el pedido.",
        "contact_customer": "Preparar una actualización proactiva, clara y personalizada para el cliente.",
        "prioritize_support_ticket": "Escalar el ticket en la cola de soporte y responder con contexto del pedido.",
        "pause_campaign": "Pausar temporalmente la campaña hasta confirmar disponibilidad y capacidad logística.",
        "limit_campaign": "Reducir intensidad o presupuesto de campaña mientras se protege inventario.",
        "review_campaign": "Revisar performance y stock antes de mantener el empuje comercial.",
        "protect_inventory": "Bloquear o reservar unidades para pedidos prioritarios y monitorizar sell-through.",
        "reserve_stock_for_vip": "Validar reserva de stock para cliente prioritario con revisión humana.",
        "hold_commercial_push": "Preparar recomendación de pausa comercial no ejecutiva para revisión.",
        "monitor_sku": "Crear alerta interna de monitorización para el SKU.",
        "fix_data_quality_issue": "Marcar incidencia de calidad de datos y solicitar corrección de la fuente.",
    }
    suggested = solution_map.get(action_type, f"Asignar a {owner} para revisión y ejecución controlada.")
    return AIRecommendation(reason=reason, expected_impact=impact, suggested_solution=suggested, confidence_adjustment=0.0)


def generate_ai_recommendation(context: dict[str, Any]) -> dict[str, Any]:
    """Generate wording with Anthropic/OpenAI when configured; otherwise deterministic templates."""
    if context.get("force_fallback") or not (os.getenv("ANTHROPIC_API_KEY") or os.getenv("OPENAI_API_KEY")):
        return _fallback(context).model_dump()

    payload = json.dumps(context, ensure_ascii=False, default=str)
    prompt = f"Contexto estructurado:\n{payload}\n\nDevuelve solo JSON válido."

    try:
        if os.getenv("ANTHROPIC_API_KEY"):
            import anthropic  # type: ignore

            client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
            model = os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-latest")
            response = client.messages.create(
                model=model,
                max_tokens=500,
                temperature=0.2,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": prompt}],
            )
            text = "".join(block.text for block in response.content if getattr(block, "type", "") == "text")
        else:
            from openai import OpenAI  # type: ignore

            client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
            model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
            response = client.chat.completions.create(
                model=model,
                temperature=0.2,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                response_format={"type": "json_object"},
            )
            text = response.choices[0].message.content or "{}"

        rec = AIRecommendation.model_validate(_extract_json(text))
        return rec.model_dump()
    except (Exception, ValidationError):
        return _fallback(context).model_dump()
