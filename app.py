from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
from dotenv import load_dotenv

from action_engine import generate_actions
from data_loader import CSV_SPECS, build_operational_table, data_health, load_sources
from scoring import add_scores, aggregate_sku_risk
from ticket_generator import create_human_agent_tickets
from utils import pydantic_dump, risk_level

load_dotenv()

st.set_page_config(
    page_title="Scuffers AI Ops Control Tower",
    page_icon="🧠",
    layout="wide",
)

PRIORITY_COLORS = {
    "critical": "#E03131",
    "high": "#F08C00",
    "medium": "#F2C94C",
    "low": "#4DABF7",
}


def inject_css() -> None:
    st.markdown(
        """
        <style>
        .main .block-container {padding-top: 2rem;}
        .metric-card {border:1px solid #ececec;border-radius:16px;padding:14px;background:#fff;box-shadow:0 2px 8px rgba(0,0,0,.04)}
        .badge {display:inline-block;padding:4px 9px;border-radius:999px;color:white;font-size:12px;font-weight:700;margin-right:5px;}
        .badge-ai {background:#2F9E44;}
        .badge-human {background:#6741D9;}
        .small-muted {font-size:13px;color:#666;}
        .action-card {border:1px solid #e8e8e8;border-radius:18px;padding:16px;margin:10px 0;background:#fff;box-shadow:0 2px 10px rgba(0,0,0,.04)}
        </style>
        """,
        unsafe_allow_html=True,
    )


def priority_badge(priority: str) -> str:
    color = PRIORITY_COLORS.get(priority, "#868E96")
    return f"<span class='badge' style='background:{color}'>{priority.upper()}</span>"


def decision_badge(mode: str) -> str:
    css = "badge-ai" if mode == "AI_AUTOMATED" else "badge-human"
    return f"<span class='badge {css}'>{mode}</span>"


def local_data_status() -> list[str]:
    found = []
    for filename in CSV_SPECS:
        if Path("data", filename).exists() or Path(filename).exists():
            found.append(filename)
    return found


def load_and_process(uploaded_files: list, use_ai: bool):
    bundle = load_sources(uploaded_files=uploaded_files, local_dir="data")
    ops = build_operational_table(bundle)
    scored = add_scores(ops) if not ops.empty else pd.DataFrame()
    health = data_health(bundle, scored)
    actions = generate_actions(scored, bundle.frames["campaigns"], use_ai=use_ai) if not scored.empty else []
    tickets = create_human_agent_tickets(actions)
    sku_risk = aggregate_sku_risk(scored) if not scored.empty else pd.DataFrame()
    support_queue = build_support_queue(scored)
    return bundle, scored, health, actions, tickets, sku_risk, support_queue


def build_support_queue(scored: pd.DataFrame) -> pd.DataFrame:
    if scored.empty or "has_ticket" not in scored:
        return pd.DataFrame()
    cols = [
        "ticket_id", "order_id", "customer_id", "support_priority_score", "support_ticket_urgency",
        "support_ticket_sentiment", "support_ticket_message", "is_vip", "customer_lifetime_value",
        "shipping_method", "inventory_available_units", "support_keyword_hits",
    ]
    available_cols = [c for c in cols if c in scored.columns]
    out = scored[scored["has_ticket"].fillna(False)][available_cols].copy()
    if out.empty:
        return out
    out = out.sort_values("support_priority_score", ascending=False).drop_duplicates("ticket_id")
    return out


def render_evidence_visually(evidence: list[str]) -> None:
    if not evidence:
        st.caption("Sin evidencia específica.")
        return
    html = "<div style='margin-bottom: 10px;'>"
    for ev in evidence:
        if "=" in ev:
            k, v = ev.split("=", 1)
            color = "#f1f3f5"
            text_color = "#495057"
            icon = ""
            
            if k == "is_vip" and v.lower() in ("true", "1"):
                color = "#ffd43b"
                text_color = "#000"
                icon = "⭐ "
                v = ""
                k = "VIP Customer"
            elif "risk" in k or v.lower() in ("high", "critical", "urgent"):
                color = "#ffe3e3"
                text_color = "#c92a2a"
            elif k == "inventory_available_units" and v.isdigit() and int(v) <= 10:
                color = "#ffe3e3"
                text_color = "#c92a2a"
                icon = "⚠️ "
            
            display_k = k.replace("_", " ").title()
            if v:
                html += f"<span style='display:inline-block; background:{color}; color:{text_color}; padding:4px 10px; border-radius:12px; font-size:12px; margin:3px 3px 3px 0; border: 1px solid #dee2e6;'>{icon}<b>{display_k}</b>: {v}</span>"
            else:
                html += f"<span style='display:inline-block; background:{color}; color:{text_color}; padding:4px 10px; border-radius:12px; font-size:12px; margin:3px 3px 3px 0; border: 1px solid #dee2e6;'>{icon}<b>{display_k}</b></span>"
        else:
            html += f"<span style='display:inline-block; background:#f1f3f5; color:#495057; padding:4px 10px; border-radius:12px; font-size:12px; margin:3px 3px 3px 0; border: 1px solid #dee2e6;'>{ev}</span>"
    html += "</div>"
    st.markdown(html, unsafe_allow_html=True)


def render_score_breakdown(breakdown: dict) -> None:
    if not breakdown:
        return
    st.markdown("<div style='display:flex; flex-wrap:wrap; gap:10px; margin-bottom:15px;'>", unsafe_allow_html=True)
    html = ""
    for k, v in breakdown.items():
        name = k.replace("_score", "").replace("_", " ").title()
        html += f"<div style='background:#f8f9fa; border:1px solid #e9ecef; border-radius:8px; padding:10px; min-width:120px; text-align:center;'><div style='font-size:11px; color:#868e96; text-transform:uppercase; font-weight:bold; margin-bottom:4px;'>{name}</div><div style='font-size:18px; font-weight:bold; color:#343a40;'>{v:.1f}</div></div>"
    html += "</div>"
    st.markdown(html, unsafe_allow_html=True)


def render_data_health(health: dict) -> None:
    st.subheader("A) Data Health")
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Pedidos", health["orders"])
    c2.metric("Clientes", health["customers"])
    c3.metric("SKUs", health["skus"])
    c4.metric("Tickets", health["support_tickets"])
    c5.metric("Campañas activas", health["active_campaigns"])

    q1, q2, q3, q4 = st.columns(4)
    q1.metric("order_value nulos", health["order_value_nulls"])
    q2.metric("SKUs corregidos", health["skus_corrected"])
    q3.metric("SKUs no encontrados", health["skus_not_found"])
    q4.metric("ETAs vacías", health["empty_inventory_etas"])

    if health.get("warnings"):
        with st.expander("Avisos de calidad de datos", expanded=False):
            for warning in health["warnings"]:
                st.warning(warning)


def render_executive_summary(actions, tickets, sku_risk: pd.DataFrame) -> None:
    st.subheader("B) Executive Summary")
    action_dicts = [pydantic_dump(a) for a in actions]
    critical = sum(1 for a in action_dicts if a.get("priority") == "critical")
    ai_actions = sum(1 for a in action_dicts if a.get("decision_mode") == "AI_AUTOMATED")
    campaign_reviews = sum(1 for a in action_dicts if "campaign" in a.get("action_type", "") or a.get("action_type") in {"hold_commercial_push"})
    vip_affected = sum(1 for a in action_dicts if a.get("signals", {}).get("is_vip"))
    skus_at_risk = int((sku_risk["risk_level"].isin(["critical", "high"])).sum()) if not sku_risk.empty and "risk_level" in sku_risk else 0

    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("Acciones críticas", critical)
    c2.metric("Tickets humanos", len(tickets))
    c3.metric("AI automatizables", ai_actions)
    c4.metric("SKUs en riesgo", skus_at_risk)
    c5.metric("Campañas a revisar", campaign_reviews)
    c6.metric("VIP afectados", vip_affected)

    if action_dicts:
        chart_df = pd.DataFrame(action_dicts)
        chart_df["priority"] = chart_df["priority"].fillna(chart_df["priority_score"].map(risk_level))
        owner_summary = chart_df.groupby(["owner", "decision_mode"], as_index=False).size()
        fig = px.bar(owner_summary, x="owner", y="size", color="decision_mode", title="Carga de decisiones por owner")
        st.plotly_chart(fig, use_container_width=True)


def render_actions(actions) -> None:
    st.subheader("C) Top 10 Actions")
    if not actions:
        st.info("No se han generado acciones. Carga datos o revisa los avisos de Data Health.")
        return

    for action in actions:
        a = pydantic_dump(action)
        with st.container():
            st.markdown("<div class='action-card'>", unsafe_allow_html=True)
            left, right = st.columns([4, 1.4])
            with left:
                st.markdown(
                    f"### #{a['rank']} · {a['title']}<br>{priority_badge(a.get('priority', 'medium'))} {decision_badge(a['decision_mode'])}",
                    unsafe_allow_html=True,
                )
                st.markdown(f"**Tipo:** `{a['action_type']}` · **Target:** `{a['target_id']}` · **Owner:** `{a['owner']}`")
                st.write(a["reason"])
                st.caption(f"Impacto esperado: {a['expected_impact']}")
            with right:
                st.metric("Priority score", round(a["priority_score"], 1))
                st.metric("Confidence", f"{a['confidence']:.2f}")
            with st.expander("Explainability: score, evidencia y clasificación"):
                st.markdown("**Score breakdown**")
                render_score_breakdown(a.get("score_breakdown", {}))
                st.markdown("**Evidencia usada**")
                render_evidence_visually(a.get("evidence", []))
                st.markdown("**Decisión IA vs Humano**")
                st.info(a.get("decision_rationale", "Sin justificación disponible."))
            st.markdown("</div>", unsafe_allow_html=True)


def render_human_tickets(tickets) -> None:
    st.subheader("D) Human Agent Tickets")
    if not tickets:
        st.success("No hay tickets humanos necesarios con los criterios actuales.")
        return
    for ticket in tickets:
        t = pydantic_dump(ticket)
        key = f"assigned_{t['ticket_id']}"
        col1, col2 = st.columns([4, 1])
        with col1:
            st.markdown(f"#### {priority_badge(t['priority'])} {t['ticket_id']} · {t['owner']}", unsafe_allow_html=True)
            st.write(t["summary"])
            st.markdown(f"**Solución sugerida:** {t['suggested_solution']}")
            st.caption(f"Target: {t['target_type']} `{t['target_id']}` · SLA: {t['sla_minutes']} min · Acción rank #{t['related_action_rank']}")
            with st.expander("Evidencia del ticket"):
                render_evidence_visually(t.get("evidence", []))
        with col2:
            if st.button("Mark as assigned", key=key):
                st.session_state[key] = True
            status = "assigned" if st.session_state.get(key) else t.get("status", "new")
            st.metric("Estado", status)
        st.divider()


def render_ai_actions(actions) -> None:
    st.subheader("E) AI Actions Ready")
    ai_actions = [pydantic_dump(a) for a in actions if pydantic_dump(a).get("decision_mode") == "AI_AUTOMATED"]
    if not ai_actions:
        st.info("No hay acciones AI_AUTOMATED en esta ejecución.")
        return
    for a in ai_actions:
        key = f"sim_{a['rank']}_{a['target_id']}"
        col1, col2 = st.columns([4, 1.1])
        with col1:
            st.markdown(f"#### #{a['rank']} · {a['title']}")
            st.write(a["reason"])
            st.caption(f"Target `{a['target_id']}` · Owner `{a['owner']}` · Tipo `{a['action_type']}`")
        with col2:
            current = st.session_state.get(key, "ready")
            if st.button("Simulate execution", key=f"btn_{key}"):
                st.session_state[key] = "simulated_executed"
                current = "simulated_executed"
            st.metric("Estado", current)
        with st.expander("Log de ejecución simulado y Evidencia"):
            st.markdown("**Evidencia de la decisión**")
            render_evidence_visually(a.get("evidence", []))
            st.markdown("**Estado de Ejecución**")
            if st.session_state.get(key) == "simulated_executed":
                st.success(f"✅ Ejecución simulada completada para el target `{a['target_id']}` por `{a['owner']}` (Confianza: {a['confidence']})")
            else:
                st.info("⏳ Listo para ejecución. No se han realizado cambios externos.")
        st.divider()


def render_inventory_campaign(sku_risk: pd.DataFrame) -> None:
    st.subheader("F) Inventory & Campaign Risk")
    if sku_risk.empty:
        st.info("No hay datos suficientes de inventario/campañas.")
        return
    cols = [
        "sku", "product_name", "available_units", "reserved_units", "demand_pressure",
        "sell_through_rate_last_hour", "campaign_id", "campaign_intensity", "recommended_action",
        "inventory_risk_score", "risk_level",
    ]
    view = sku_risk[[c for c in cols if c in sku_risk.columns]].copy()
    st.dataframe(view, use_container_width=True, hide_index=True)
    fig = px.scatter(
        view,
        x="available_units",
        y="demand_pressure",
        size="inventory_risk_score" if "inventory_risk_score" in view else None,
        color="risk_level" if "risk_level" in view else None,
        hover_data=["sku", "campaign_intensity", "recommended_action"],
        title="Presión de demanda vs stock disponible",
    )
    st.plotly_chart(fig, use_container_width=True)


def render_support_queue(support_queue: pd.DataFrame) -> None:
    st.subheader("G) Support Priority Queue")
    if support_queue.empty:
        st.info("No hay tickets de soporte asociados a pedidos.")
        return
    st.dataframe(support_queue, use_container_width=True, hide_index=True)


def main() -> None:
    inject_css()
    st.title("Scuffers AI Ops Control Tower")
    st.caption("Top 10 operational decisions during a high-demand drop")

    with st.sidebar:
        st.header("Datos")
        local_found = local_data_status()
        if local_found:
            st.success(f"CSV locales encontrados: {len(local_found)}/{len(CSV_SPECS)}")
            with st.expander("Ver CSV locales"):
                st.write(local_found)
        else:
            st.info("No se han detectado CSV locales. Puedes subirlos aquí.")

        uploaded_files = st.file_uploader(
            "Sube CSVs opcionalmente",
            type=["csv"],
            accept_multiple_files=True,
            help="Si subes un CSV con el mismo nombre, reemplaza al local para esta ejecución.",
        )
        api_available = bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("OPENAI_API_KEY"))
        use_ai = st.toggle("Usar IA para redacción si hay API key", value=api_available, disabled=not api_available)
        if api_available:
            st.caption("API key detectada. Scoring y ranking siguen siendo deterministas.")
        else:
            st.caption("Sin API key: se usan reglas y plantillas deterministas.")

        run = st.button("Run Control Tower", type="primary", use_container_width=True)

    if not run and "last_result" not in st.session_state:
        st.info("Carga los CSV o usa los ficheros locales y pulsa **Run Control Tower**.")
        st.markdown("""
        **Qué hará la app:** cruzará pedidos, clientes, inventario, soporte y campañas; puntuará riesgos; deduplicará causas raíz; devolverá como máximo 10 acciones con clasificación AI vs agente humano.
        """)
        return

    if run or "last_result" not in st.session_state:
        with st.spinner("Calculando riesgos y acciones prioritarias..."):
            st.session_state["last_result"] = load_and_process(uploaded_files or [], use_ai=use_ai)

    bundle, scored, health, actions, tickets, sku_risk, support_queue = st.session_state["last_result"]

    render_data_health(health)
    render_executive_summary(actions, tickets, sku_risk)
    render_actions(actions)
    render_human_tickets(tickets)
    render_ai_actions(actions)
    render_inventory_campaign(sku_risk)
    render_support_queue(support_queue)

    with st.expander("Tabla operativa enriquecida"):
        if scored.empty:
            st.info("No hay tabla operativa disponible.")
        else:
            display_cols = [
                "order_id", "customer_id", "sku", "order_status", "shipping_method", "order_value", "is_vip",
                "customer_lifetime_value", "has_ticket", "support_ticket_urgency", "support_ticket_sentiment",
                "inventory_available_units", "demand_pressure", "campaign_active", "campaign_intensity",
                "order_risk_score", "customer_experience_risk_score", "inventory_risk_score", "campaign_risk_score",
                "support_priority_score",
            ]
            st.dataframe(scored[[c for c in display_cols if c in scored.columns]], use_container_width=True, hide_index=True)


if __name__ == "__main__":
    main()
