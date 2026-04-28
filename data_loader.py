from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from utils import canonicalize_sku, clean_text, normalize_key, parse_datetime_series, parse_money, to_bool, to_numeric

CSV_SPECS: dict[str, list[str]] = {
    "orders.csv": [
        "order_id", "customer_id", "created_at", "order_status", "sku", "quantity",
        "order_value", "shipping_city", "shipping_country", "shipping_method", "customer_segment", "campaign_source",
    ],
    "order_items.csv": ["order_id", "sku", "product_name", "category", "size", "quantity", "unit_price"],
    "customers.csv": [
        "customer_id", "customer_segment", "customer_lifetime_value", "customer_orders_count",
        "customer_returns_count", "is_vip", "preferred_city", "email_opt_in",
    ],
    "inventory.csv": [
        "sku", "product_name", "category", "size", "unit_price", "warehouse_stock",
        "inventory_available_units", "inventory_reserved_units", "inventory_incoming_units",
        "inventory_incoming_eta", "sell_through_rate_last_hour", "product_page_views_last_hour",
        "conversion_rate_last_hour",
    ],
    "support_tickets.csv": [
        "ticket_id", "order_id", "customer_id", "created_at", "channel", "support_ticket_message",
        "support_ticket_urgency", "support_ticket_sentiment",
    ],
    "campaigns.csv": [
        "campaign_id", "campaign_source", "status", "target_sku", "target_city", "campaign_intensity",
        "budget_spent", "traffic_growth", "conversion_rate", "started_at",
    ],
}


@dataclass
class DataBundle:
    frames: dict[str, pd.DataFrame] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    quality: dict[str, Any] = field(default_factory=dict)

    def __getitem__(self, key: str) -> pd.DataFrame:
        return self.frames[key]


def _empty_df(filename: str) -> pd.DataFrame:
    return pd.DataFrame(columns=CSV_SPECS[filename])


def _read_csv_file(source: Any) -> pd.DataFrame:
    return pd.read_csv(source, dtype=str, keep_default_na=False, na_values=["", "NA", "N/A", "null", "None", "nan"])


def _ensure_columns(df: pd.DataFrame, filename: str, warnings: list[str]) -> pd.DataFrame:
    expected = CSV_SPECS[filename]
    for col in expected:
        if col not in df.columns:
            df[col] = pd.NA
            warnings.append(f"{filename}: falta columna '{col}', se rellena con nulos.")
    return df[expected + [c for c in df.columns if c not in expected]].copy()


def _sku_corrections(df: pd.DataFrame, col: str) -> tuple[pd.Series, int]:
    original = df[col].fillna("").astype(str)
    canonical = original.map(canonicalize_sku)
    corrections = ((original.str.strip() != "") & (original != canonical)).sum()
    return canonical, int(corrections)


def load_sources(uploaded_files: list[Any] | None = None, local_dir: str | Path = "data") -> DataBundle:
    """Load uploaded CSVs when present, otherwise local /data or project root files."""
    uploaded_files = uploaded_files or []
    uploaded_map = {Path(file.name).name: file for file in uploaded_files if getattr(file, "name", None)}
    warnings: list[str] = []
    frames: dict[str, pd.DataFrame] = {}
    base_candidates = [Path(local_dir), Path(".")]

    for filename in CSV_SPECS:
        source = None
        source_label = None
        if filename in uploaded_map:
            source = uploaded_map[filename]
            source_label = f"upload:{filename}"
        else:
            for base in base_candidates:
                candidate = base / filename
                if candidate.exists():
                    source = candidate
                    source_label = str(candidate)
                    break

        if source is None:
            warnings.append(f"{filename}: no encontrado. La app seguirá con una tabla vacía.")
            df = _empty_df(filename)
        else:
            try:
                df = _read_csv_file(source)
            except Exception as exc:
                warnings.append(f"{filename}: error al cargar desde {source_label}: {exc}. Se usa tabla vacía.")
                df = _empty_df(filename)

        frames[filename.replace(".csv", "")] = _ensure_columns(df, filename, warnings)

    quality: dict[str, Any] = {"skus_corrected": 0}
    bundle = DataBundle(frames=frames, warnings=warnings, quality=quality)
    normalize_bundle(bundle)
    return bundle


def normalize_bundle(bundle: DataBundle) -> None:
    frames = bundle.frames
    warnings = bundle.warnings
    total_sku_corrections = 0

    orders = frames["orders"].copy()
    if not orders.empty:
        orders["order_id"] = orders["order_id"].map(clean_text)
        orders["customer_id"] = orders["customer_id"].map(clean_text)
        orders["sku_original"] = orders["sku"]
        orders["sku"], n = _sku_corrections(orders, "sku")
        total_sku_corrections += n
        orders["created_at"] = parse_datetime_series(orders["created_at"])
        orders["order_status"] = orders["order_status"].map(normalize_key)
        orders["shipping_method"] = orders["shipping_method"].map(normalize_key)
        orders["customer_segment"] = orders["customer_segment"].map(normalize_key)
        orders["campaign_source"] = orders["campaign_source"].map(clean_text)
        orders["quantity"] = to_numeric(orders["quantity"], 1)
        orders["order_value_raw"] = orders["order_value"]
        orders["order_value"] = orders["order_value"].map(parse_money)
    frames["orders"] = orders

    items = frames["order_items"].copy()
    if not items.empty:
        items["order_id"] = items["order_id"].map(clean_text)
        items["sku_original"] = items["sku"]
        items["sku"], n = _sku_corrections(items, "sku")
        total_sku_corrections += n
        items["quantity"] = to_numeric(items["quantity"], 1)
        items["unit_price"] = items["unit_price"].map(parse_money)
        items["product_name"] = items["product_name"].map(clean_text)
        items["category"] = items["category"].map(normalize_key)
        items["size"] = items["size"].map(clean_text)
    frames["order_items"] = items

    customers = frames["customers"].copy()
    if not customers.empty:
        customers["customer_id"] = customers["customer_id"].map(clean_text)
        customers["customer_segment"] = customers["customer_segment"].map(normalize_key)
        customers["customer_lifetime_value"] = customers["customer_lifetime_value"].map(parse_money).fillna(0)
        customers["customer_orders_count"] = to_numeric(customers["customer_orders_count"], 0)
        customers["customer_returns_count"] = to_numeric(customers["customer_returns_count"], 0)
        customers["is_vip"] = customers["is_vip"].map(to_bool)
        customers["email_opt_in"] = customers["email_opt_in"].map(to_bool)
        customers["preferred_city"] = customers["preferred_city"].map(clean_text)
    frames["customers"] = customers

    inventory = frames["inventory"].copy()
    if not inventory.empty:
        inventory["sku_original"] = inventory["sku"]
        inventory["sku"], n = _sku_corrections(inventory, "sku")
        total_sku_corrections += n
        inventory["product_name"] = inventory["product_name"].map(clean_text)
        inventory["category"] = inventory["category"].map(normalize_key)
        inventory["size"] = inventory["size"].map(clean_text)
        for col in [
            "unit_price", "warehouse_stock", "inventory_available_units", "inventory_reserved_units",
            "inventory_incoming_units", "sell_through_rate_last_hour", "product_page_views_last_hour",
            "conversion_rate_last_hour",
        ]:
            inventory[col] = inventory[col].map(parse_money).fillna(0)
        inventory["inventory_incoming_eta"] = parse_datetime_series(inventory["inventory_incoming_eta"])
        inventory["demand_pressure"] = inventory["product_page_views_last_hour"] * inventory["conversion_rate_last_hour"]
    frames["inventory"] = inventory

    tickets = frames["support_tickets"].copy()
    if not tickets.empty:
        tickets["ticket_id"] = tickets["ticket_id"].map(clean_text)
        tickets["order_id"] = tickets["order_id"].map(clean_text)
        tickets["customer_id"] = tickets["customer_id"].map(clean_text)
        tickets["created_at"] = parse_datetime_series(tickets["created_at"])
        tickets["channel"] = tickets["channel"].map(normalize_key)
        tickets["support_ticket_message"] = tickets["support_ticket_message"].map(clean_text)
        tickets["support_ticket_urgency"] = tickets["support_ticket_urgency"].map(normalize_key)
        tickets["support_ticket_sentiment"] = tickets["support_ticket_sentiment"].map(normalize_key)
    frames["support_tickets"] = tickets

    campaigns = frames["campaigns"].copy()
    if not campaigns.empty:
        campaigns["campaign_id"] = campaigns["campaign_id"].map(clean_text)
        campaigns["campaign_source"] = campaigns["campaign_source"].map(clean_text)
        campaigns["status"] = campaigns["status"].map(normalize_key)
        campaigns["target_sku_original"] = campaigns["target_sku"]
        campaigns["target_sku"], n = _sku_corrections(campaigns, "target_sku")
        total_sku_corrections += n
        campaigns["target_city"] = campaigns["target_city"].map(clean_text)
        campaigns["campaign_intensity"] = campaigns["campaign_intensity"].map(normalize_key)
        for col in ["budget_spent", "traffic_growth", "conversion_rate"]:
            campaigns[col] = campaigns[col].map(parse_money).fillna(0)
        campaigns["started_at"] = parse_datetime_series(campaigns["started_at"])
    frames["campaigns"] = campaigns

    bundle.quality["skus_corrected"] = total_sku_corrections
    bundle.quality["order_value_nulls"] = int(frames["orders"]["order_value"].isna().sum()) if "order_value" in frames["orders"] else 0
    bundle.quality["empty_inventory_etas"] = int(frames["inventory"]["inventory_incoming_eta"].isna().sum()) if "inventory_incoming_eta" in frames["inventory"] else 0


def _build_ticket_features(tickets: pd.DataFrame) -> pd.DataFrame:
    if tickets.empty:
        return pd.DataFrame(columns=[
            "order_id", "ticket_id", "has_ticket", "support_ticket_urgency", "support_ticket_sentiment", "support_ticket_message",
        ])

    urgency_rank = {"urgent": 4, "high": 3, "medium": 2, "low": 1, "": 0}
    sentiment_rank = {"negative": 3, "neutral": 2, "positive": 1, "": 0}
    tmp = tickets.copy()
    tmp["urgency_rank"] = tmp["support_ticket_urgency"].map(urgency_rank).fillna(0)
    tmp["sentiment_rank"] = tmp["support_ticket_sentiment"].map(sentiment_rank).fillna(0)
    tmp = tmp.sort_values(["order_id", "urgency_rank", "sentiment_rank", "created_at"], ascending=[True, False, False, False])
    by_order = tmp.drop_duplicates("order_id", keep="first")
    by_order["has_ticket"] = True
    return by_order[["order_id", "ticket_id", "has_ticket", "support_ticket_urgency", "support_ticket_sentiment", "support_ticket_message", "channel"]]


def _build_campaign_features(campaigns: pd.DataFrame) -> pd.DataFrame:
    if campaigns.empty:
        return pd.DataFrame(columns=[
            "sku", "campaign_id", "campaign_source_active", "campaign_active", "campaign_intensity",
            "budget_spent", "traffic_growth", "campaign_conversion_rate", "target_city",
        ])
    intensity_rank = {"very_high": 4, "high": 3, "medium": 2, "low": 1, "": 0}
    tmp = campaigns.copy()
    tmp["campaign_active"] = tmp["status"].eq("active")
    tmp["intensity_rank"] = tmp["campaign_intensity"].map(intensity_rank).fillna(0)
    tmp = tmp.sort_values(["target_sku", "campaign_active", "intensity_rank", "budget_spent", "traffic_growth"], ascending=[True, False, False, False, False])
    tmp = tmp.drop_duplicates("target_sku", keep="first")
    tmp = tmp.rename(columns={"target_sku": "sku", "campaign_source": "campaign_source_active", "conversion_rate": "campaign_conversion_rate"})
    return tmp[[
        "sku", "campaign_id", "campaign_source_active", "campaign_active", "campaign_intensity",
        "budget_spent", "traffic_growth", "campaign_conversion_rate", "target_city",
    ]]


def build_operational_table(bundle: DataBundle) -> pd.DataFrame:
    orders = bundle.frames["orders"].copy()
    items = bundle.frames["order_items"].copy()
    customers = bundle.frames["customers"].copy()
    inventory = bundle.frames["inventory"].copy()
    tickets = bundle.frames["support_tickets"].copy()
    campaigns = bundle.frames["campaigns"].copy()

    if orders.empty:
        return pd.DataFrame()

    # Order line grain: prefer item rows when they exist, otherwise use order-level SKU.
    if not items.empty:
        order_cols_to_drop = [c for c in ["sku", "quantity", "sku_original"] if c in orders.columns]
        base = orders.drop(columns=order_cols_to_drop, errors="ignore").merge(items, on="order_id", how="left", suffixes=("", "_item"))
        if "sku" not in base.columns:
            base["sku"] = ""
        if "sku" in orders.columns:
            order_sku_map = orders.set_index("order_id")["sku"].to_dict()
            missing_sku = base["sku"].isna() | base["sku"].astype(str).str.len().eq(0)
            base.loc[missing_sku, "sku"] = base.loc[missing_sku, "order_id"].map(order_sku_map).fillna("")
        if "quantity" not in base or base["quantity"].isna().all():
            base["quantity"] = 1
    else:
        base = orders.copy()
        base["product_name"] = ""
        base["category"] = ""
        base["size"] = ""
        base["unit_price"] = base["order_value"] / base["quantity"].replace(0, 1)

    if not customers.empty:
        base = base.merge(customers, on="customer_id", how="left", suffixes=("", "_customer"))
        # Prefer customer master segment when order segment is missing.
        if "customer_segment_customer" in base.columns:
            base["customer_segment"] = base["customer_segment"].where(base["customer_segment"].astype(str).str.len() > 0, base["customer_segment_customer"])
    else:
        base["is_vip"] = False
        base["customer_lifetime_value"] = 0
        base["email_opt_in"] = False

    inv_cols = [
        "sku", "product_name", "category", "size", "unit_price", "warehouse_stock", "inventory_available_units",
        "inventory_reserved_units", "inventory_incoming_units", "inventory_incoming_eta", "sell_through_rate_last_hour",
        "product_page_views_last_hour", "conversion_rate_last_hour", "demand_pressure",
    ]
    if not inventory.empty:
        inv = inventory[inv_cols].drop_duplicates("sku")
        base = base.merge(inv, on="sku", how="left", suffixes=("", "_inventory"))
    else:
        for col in inv_cols:
            if col != "sku" and col not in base.columns:
                base[col] = pd.NA

    ticket_features = _build_ticket_features(tickets)
    if not ticket_features.empty:
        base = base.merge(ticket_features, on="order_id", how="left")
    else:
        base["has_ticket"] = False
    base["has_ticket"] = base["has_ticket"].fillna(False).astype(bool)

    campaign_features = _build_campaign_features(campaigns)
    if not campaign_features.empty:
        base = base.merge(campaign_features, on="sku", how="left")
    else:
        base["campaign_active"] = False
    base["campaign_active"] = base["campaign_active"].fillna(False).astype(bool)

    numeric_defaults = {
        "quantity": 1,
        "order_value": 0,
        "customer_lifetime_value": 0,
        "inventory_available_units": 9999,
        "inventory_reserved_units": 0,
        "inventory_incoming_units": 0,
        "sell_through_rate_last_hour": 0,
        "product_page_views_last_hour": 0,
        "conversion_rate_last_hour": 0,
        "demand_pressure": 0,
        "traffic_growth": 0,
        "campaign_conversion_rate": 0,
        "budget_spent": 0,
    }
    for col, default in numeric_defaults.items():
        if col not in base.columns:
            base[col] = default
        base[col] = pd.to_numeric(base[col], errors="coerce")
        if col != "order_value":
            base[col] = base[col].fillna(default)

    for col in ["is_vip", "email_opt_in", "campaign_active", "has_ticket"]:
        if col not in base.columns:
            base[col] = False
        base[col] = base[col].fillna(False).astype(bool)

    for col in ["support_ticket_urgency", "support_ticket_sentiment", "support_ticket_message", "campaign_intensity", "order_status", "shipping_method", "customer_segment"]:
        if col not in base.columns:
            base[col] = ""
        base[col] = base[col].fillna("").astype(str)

    base["inventory_match"] = base["inventory_available_units"].notna() & base["sku"].astype(str).str.len().gt(0)
    # In case stock defaults masked missing inventory, use actual merge marker by product inventory columns.
    if "product_name_inventory" in base.columns:
        base["inventory_match"] = base["product_name_inventory"].notna()
    else:
        inv_skus = set(inventory["sku"].dropna().astype(str)) if not inventory.empty else set()
        base["inventory_match"] = base["sku"].isin(inv_skus)

    bundle.quality["skus_not_found"] = int((~base["inventory_match"] & base["sku"].astype(str).str.len().gt(0)).sum())
    return base


def data_health(bundle: DataBundle, operational: pd.DataFrame | None = None) -> dict[str, Any]:
    frames = bundle.frames
    campaigns = frames["campaigns"]
    inventory = frames["inventory"]
    operational = operational if operational is not None else pd.DataFrame()
    return {
        "orders": int(frames["orders"]["order_id"].nunique()) if not frames["orders"].empty else 0,
        "customers": int(frames["customers"]["customer_id"].nunique()) if not frames["customers"].empty else 0,
        "skus": int(inventory["sku"].nunique()) if not inventory.empty else int(operational["sku"].nunique()) if not operational.empty and "sku" in operational else 0,
        "support_tickets": int(frames["support_tickets"]["ticket_id"].nunique()) if not frames["support_tickets"].empty else 0,
        "active_campaigns": int(campaigns["status"].eq("active").sum()) if not campaigns.empty else 0,
        "order_value_nulls": int(bundle.quality.get("order_value_nulls", 0)),
        "skus_corrected": int(bundle.quality.get("skus_corrected", 0)),
        "skus_not_found": int(bundle.quality.get("skus_not_found", 0)),
        "empty_inventory_etas": int(bundle.quality.get("empty_inventory_etas", 0)),
        "warnings": bundle.warnings,
    }
