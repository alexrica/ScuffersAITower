from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any, Iterable

import numpy as np
import pandas as pd


def canonicalize_sku(value: Any) -> str:
    """Normalize noisy SKU values while preserving unknowns as empty strings."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    return str(value).strip().upper().replace("_", "-")


def clean_text(value: Any, default: str = "") -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return default
    return str(value).strip()


def normalize_key(value: Any, default: str = "") -> str:
    return clean_text(value, default=default).strip().lower()


def parse_money(value: Any) -> float | np.nan:
    """Parse numbers like 34.9, '€34,9', '1.234,56 €', nulls."""
    if value is None:
        return np.nan
    if isinstance(value, (int, float, np.integer, np.floating)):
        try:
            return float(value)
        except Exception:
            return np.nan

    text = str(value).strip()
    if text == "" or text.lower() in {"nan", "none", "null", "na", "n/a"}:
        return np.nan

    text = text.replace("€", "").replace("$", "").replace("£", "").replace(" ", "")
    # If both comma and dot exist, assume European thousands/decimal if comma appears last.
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")

    text = re.sub(r"[^0-9.\-]", "", text)
    if text in {"", ".", "-", "-."}:
        return np.nan
    try:
        return float(text)
    except Exception:
        return np.nan


def to_numeric(series: pd.Series, default: float = 0.0) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").fillna(default)


def to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return False
    return str(value).strip().lower() in {"true", "1", "yes", "y", "si", "sí", "vip"}


def parse_datetime_series(series: pd.Series) -> pd.Series:
    if series.empty:
        return series
    return pd.to_datetime(series, errors="coerce", utc=True)


def days_until(series: pd.Series) -> pd.Series:
    dt = pd.to_datetime(series, errors="coerce", utc=True)
    now = pd.Timestamp.now(tz="UTC")
    return (dt - now).dt.total_seconds() / 86400


def clamp(value: Any, low: float = 0.0, high: float = 100.0) -> float:
    try:
        v = float(value)
    except Exception:
        v = low
    if math.isnan(v):
        v = low
    return max(low, min(high, v))


def safe_max(values: Iterable[Any], default: float = 0.0) -> float:
    vals = []
    for value in values:
        try:
            f = float(value)
            if not math.isnan(f):
                vals.append(f)
        except Exception:
            continue
    return max(vals) if vals else default


def risk_level(score: float) -> str:
    score = clamp(score)
    if score >= 85:
        return "critical"
    if score >= 70:
        return "high"
    if score >= 45:
        return "medium"
    return "low"


def priority_to_sla(priority: str) -> int:
    return {"critical": 15, "high": 30, "medium": 120, "low": 240}.get(priority, 240)


def format_evidence(label: str, value: Any) -> str:
    if isinstance(value, float):
        if math.isnan(value):
            value = "missing"
        else:
            value = round(value, 2)
    return f"{label}={value}"


def truthy_str(value: Any) -> str:
    return "true" if to_bool(value) else "false"


def contains_any(text: Any, keywords: list[str]) -> list[str]:
    body = clean_text(text).lower()
    return [kw for kw in keywords if kw.lower() in body]


def pydantic_dump(model: Any) -> dict:
    if hasattr(model, "model_dump"):
        return model.model_dump()
    return model.dict()
