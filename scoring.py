from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from utils import clamp, contains_any, days_until, risk_level

RISK_KEYWORDS = [
    "necesito",
    "urgente",
    "regalo",
    "antes del viernes",
    "no veo movimiento",
    "cambiar dirección",
    "express",
]

SEGMENT_PRIORITY = {"vip_customer", "loyal_customer", "at_risk_customer"}
INTENSITY_SCORE = {"very_high": 100, "high": 80, "medium": 50, "low": 20, "": 0}
URGENCY_SCORE = {"urgent": 100, "high": 80, "medium": 45, "low": 20, "": 0}
SENTIMENT_SCORE = {"negative": 100, "neutral": 35, "positive": 10, "": 0}


def _available_stock_score(avail: float, inventory_match: bool = True) -> float:
    if not inventory_match:
        return 80
    if avail <= 2:
        return 100
    if avail <= 5:
        return 90
    if avail <= 10:
        return 65
    if avail <= 20:
        return 35
    return 0


def _relative_score(series: pd.Series, high_quantile: float = 0.85, floor: float = 0.0) -> pd.Series:
    values = pd.to_numeric(series, errors="coerce").fillna(0)
    if values.empty or values.max() <= floor:
        return pd.Series(0, index=series.index, dtype=float)
    q = values.quantile(high_quantile)
    denom = max(float(q), float(values.max()), 1.0)
    return (values / denom * 100).clip(0, 100)


def add_scores(ops: pd.DataFrame) -> pd.DataFrame:
    if ops.empty:
        return ops
    df = ops.copy()

    order_value_score = _relative_score(df["order_value"].fillna(0), 0.85)
    ltv_score = _relative_score(df["customer_lifetime_value"].fillna(0), 0.85)
    demand_score = _relative_score(df["demand_pressure"].fillna(0), 0.85)
    page_view_score = _relative_score(df["product_page_views_last_hour"].fillna(0), 0.85)
    reserved_score = _relative_score(df["inventory_reserved_units"].fillna(0), 0.85)
    campaign_orders = df.groupby("campaign_source")["order_id"].transform("nunique") if "campaign_source" in df else pd.Series(0, index=df.index)
    campaign_order_score = _relative_score(campaign_orders, 0.85)

    stock_scores = [
        _available_stock_score(avail, match)
        for avail, match in zip(df["inventory_available_units"].fillna(9999), df["inventory_match"].fillna(False))
    ]
    df["stock_severity_score"] = pd.Series(stock_scores, index=df.index).astype(float)
    df["business_impact_score"] = (0.55 * order_value_score + 0.45 * ltv_score).clip(0, 100)
    df["customer_importance_score"] = (
        np.where(df["is_vip"].fillna(False), 100, 0)
        + np.where(df["customer_segment"].isin(SEGMENT_PRIORITY), 35, 0)
        + 0.45 * ltv_score
    ).clip(0, 100)
    df["urgency_score"] = (
        df["support_ticket_urgency"].map(URGENCY_SCORE).fillna(0)
        + np.where(df["shipping_method"].eq("express"), 30, 0)
        + np.where(df["order_status"].eq("payment_review"), 35, 0)
        + np.where(df["support_ticket_sentiment"].eq("negative"), 20, 0)
    ).clip(0, 100)
    df["campaign_or_inventory_pressure_score"] = (
        0.45 * df["stock_severity_score"]
        + 0.25 * demand_score
        + 0.15 * page_view_score
        + 0.15 * df["campaign_intensity"].map(INTENSITY_SCORE).fillna(0)
    ).clip(0, 100)

    df["order_risk_score"] = (
        np.where(df["order_status"].eq("payment_review"), 18, 0)
        + np.where(df["shipping_method"].eq("express"), 12, 0)
        + 0.23 * df["stock_severity_score"]
        + np.where(df["is_vip"].fillna(False), 14, 0)
        + 0.12 * ltv_score
        + np.where(df["has_ticket"].fillna(False), 10, 0)
        + df["support_ticket_urgency"].map({"urgent": 12, "high": 8, "medium": 4, "low": 1}).fillna(0)
        + np.where(df["support_ticket_sentiment"].eq("negative"), 10, 0)
        + np.where(df["campaign_active"].fillna(False), 7, 0)
        + np.where(df["quantity"].fillna(0) >= 3, 6, 0)
        + 0.08 * order_value_score
        + np.where(~df["inventory_match"].fillna(False), 12, 0)
        + np.where(df["order_value"].isna(), 7, 0)
    ).clip(0, 100)

    df["customer_experience_risk_score"] = (
        np.where(df["is_vip"].fillna(False), 25, 0)
        + np.where(df["customer_segment"].isin(SEGMENT_PRIORITY), 18, 0)
        + 0.18 * ltv_score
        + df["support_ticket_urgency"].map({"urgent": 18, "high": 12, "medium": 5, "low": 1}).fillna(0)
        + np.where(df["support_ticket_sentiment"].eq("negative"), 18, 0)
        + np.where(df["shipping_method"].eq("express"), 10, 0)
        + np.where(df["order_status"].isin(["payment_review", "processing"]), 8, 0)
        + np.where(df["email_opt_in"].fillna(False), 5, 0)
    ).clip(0, 100)

    df["inventory_risk_score"] = (
        0.34 * df["stock_severity_score"]
        + 0.16 * reserved_score
        + 20 * df["sell_through_rate_last_hour"].fillna(0).clip(0, 1)
        + 0.13 * page_view_score
        + 0.12 * demand_score
        + np.where(df["inventory_incoming_units"].fillna(0) <= 0, 10, 0)
        + np.where(df["inventory_incoming_eta"].isna(), 6, 0)
        + np.where(df["campaign_active"].fillna(False), 8, 0)
    ).clip(0, 100)

    df["campaign_risk_score"] = (
        0.20 * df["campaign_intensity"].map(INTENSITY_SCORE).fillna(0)
        + np.where(df["campaign_active"].fillna(False), 18, 0)
        + 0.16 * _relative_score(df["traffic_growth"].fillna(0), 0.85)
        + 0.13 * _relative_score(df["campaign_conversion_rate"].fillna(0), 0.85)
        + 0.18 * df["stock_severity_score"]
        + 15 * df["sell_through_rate_last_hour"].fillna(0).clip(0, 1)
        + np.where(df["inventory_incoming_units"].fillna(0) <= 0, 8, 0)
        + 0.07 * campaign_order_score
    ).clip(0, 100)

    keyword_hits = df["support_ticket_message"].fillna("").map(lambda text: contains_any(text, RISK_KEYWORDS))
    df["support_keyword_hits"] = keyword_hits.map(lambda hits: ", ".join(hits))
    df["support_priority_score"] = (
        df["support_ticket_urgency"].map(URGENCY_SCORE).fillna(0) * 0.30
        + df["support_ticket_sentiment"].map(SENTIMENT_SCORE).fillna(0) * 0.20
        + np.where(df["is_vip"].fillna(False), 18, 0)
        + 0.12 * ltv_score
        + np.where(df["shipping_method"].eq("express"), 9, 0)
        + 0.11 * df["stock_severity_score"]
        + keyword_hits.map(lambda hits: min(len(hits) * 5, 15))
    ).clip(0, 100)

    df["global_risk_score"] = df[[
        "order_risk_score", "customer_experience_risk_score", "inventory_risk_score", "campaign_risk_score", "support_priority_score",
    ]].max(axis=1)
    return df


def score_breakdown(row: pd.Series, risk_score_name: str = "global_risk_score") -> dict[str, float]:
    risk = clamp(row.get(risk_score_name, row.get("global_risk_score", 0)))
    return {
        "risk_score": round(risk, 2),
        "urgency_score": round(clamp(row.get("urgency_score", 0)), 2),
        "business_impact_score": round(clamp(row.get("business_impact_score", 0)), 2),
        "customer_importance_score": round(clamp(row.get("customer_importance_score", 0)), 2),
        "campaign_or_inventory_pressure_score": round(clamp(row.get("campaign_or_inventory_pressure_score", 0)), 2),
    }


def priority_score_from_breakdown(breakdown: dict[str, float]) -> float:
    score = (
        0.30 * breakdown.get("risk_score", 0)
        + 0.20 * breakdown.get("urgency_score", 0)
        + 0.20 * breakdown.get("business_impact_score", 0)
        + 0.15 * breakdown.get("customer_importance_score", 0)
        + 0.15 * breakdown.get("campaign_or_inventory_pressure_score", 0)
    )
    return round(clamp(score), 2)


def aggregate_sku_risk(scored_ops: pd.DataFrame) -> pd.DataFrame:
    if scored_ops.empty or "sku" not in scored_ops:
        return pd.DataFrame()
    group_cols = ["sku"]
    agg = scored_ops.groupby(group_cols, dropna=False).agg(
        product_name=("product_name_inventory", "first") if "product_name_inventory" in scored_ops.columns else ("product_name", "first"),
        available_units=("inventory_available_units", "min"),
        reserved_units=("inventory_reserved_units", "max"),
        incoming_units=("inventory_incoming_units", "max"),
        demand_pressure=("demand_pressure", "max"),
        sell_through_rate_last_hour=("sell_through_rate_last_hour", "max"),
        product_page_views_last_hour=("product_page_views_last_hour", "max"),
        conversion_rate_last_hour=("conversion_rate_last_hour", "max"),
        campaign_id=("campaign_id", "first"),
        campaign_intensity=("campaign_intensity", "first"),
        campaign_active=("campaign_active", "max"),
        inventory_risk_score=("inventory_risk_score", "max"),
        campaign_or_inventory_pressure_score=("campaign_or_inventory_pressure_score", "max"),
        affected_orders=("order_id", "nunique"),
        vip_orders=("is_vip", "sum"),
    ).reset_index()
    agg["recommended_action"] = agg.apply(_sku_recommended_action, axis=1)
    agg["risk_level"] = agg["inventory_risk_score"].map(risk_level)
    return agg.sort_values("inventory_risk_score", ascending=False)


def _sku_recommended_action(row: pd.Series) -> str:
    avail = row.get("available_units", 9999)
    pressure = row.get("demand_pressure", 0)
    sell = row.get("sell_through_rate_last_hour", 0)
    active = bool(row.get("campaign_active", False))
    intensity = str(row.get("campaign_intensity", ""))
    if avail <= 2 and pressure > 0:
        return "protect_inventory"
    if avail <= 5 and sell > 0.6:
        return "protect_inventory"
    if active and intensity in {"high", "very_high"} and avail <= 5:
        return "pause_or_limit_campaign"
    if avail <= 10:
        return "monitor_sku"
    return "monitor"


def aggregate_campaign_risk(scored_ops: pd.DataFrame, campaigns: pd.DataFrame) -> pd.DataFrame:
    if campaigns.empty:
        return pd.DataFrame()
    base = campaigns.copy()
    if scored_ops.empty:
        base["campaign_risk_score"] = 0
        return base
    by_sku_source = scored_ops.groupby(["campaign_id"], dropna=False).agg(
        target_sku=("sku", "first"),
        available_units=("inventory_available_units", "min"),
        sell_through_rate_last_hour=("sell_through_rate_last_hour", "max"),
        demand_pressure=("demand_pressure", "max"),
        incoming_units=("inventory_incoming_units", "max"),
        affected_orders=("order_id", "nunique"),
        campaign_risk_score=("campaign_risk_score", "max"),
        vip_orders=("is_vip", "sum"),
    ).reset_index()
    out = base.merge(by_sku_source, on="campaign_id", how="left", suffixes=("", "_ops"))
    out["campaign_risk_score"] = pd.to_numeric(out["campaign_risk_score"], errors="coerce").fillna(0)
    out["available_units"] = pd.to_numeric(out["available_units"], errors="coerce").fillna(9999)
    out["risk_level"] = out["campaign_risk_score"].map(risk_level)
    return out.sort_values("campaign_risk_score", ascending=False)
