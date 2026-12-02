"""
Utilidades de fecha y hora para SeguCheck con zona horaria oficial de Argentina (UTC-3).
Argentina no utiliza horario de verano (DST), por lo que UTC-3 es constante todo el año
y no depende del paquete externo tzdata en Streamlit Cloud ni Windows.
"""
from datetime import datetime, date, timezone, timedelta
from typing import Any

ARG_TZ = timezone(timedelta(hours=-3))


def now_arg() -> datetime:
    """Devuelve la fecha y hora actual en Argentina (UTC-3)."""
    return datetime.now(ARG_TZ)


def today_arg() -> date:
    """Devuelve la fecha calendario actual en Argentina (UTC-3)."""
    return now_arg().date()


def format_date_dmy(val: Any, fallback: str = "-") -> str:
    """Formatea cualquier fecha (YYYY-MM-DD, ISO, date, datetime) a DD/MM/AAAA."""
    if val is None:
        return fallback
    if isinstance(val, datetime):
        dt = val.astimezone(ARG_TZ) if val.tzinfo else val
        return dt.strftime("%d/%m/%Y")
    if isinstance(val, date):
        return val.strftime("%d/%m/%Y")

    s = str(val).strip()
    if not s or s.lower() in ("none", "null", "-"):
        return fallback

    # Ya está en DD/MM/AAAA
    if len(s) >= 10 and s[2] == "/" and s[5] == "/":
        return s[:10]

    # ISO con fecha/hora o zona horaria (ej. Supabase created_at: 2026-12-02T00:52:10+00:00)
    if "T" in s or "+" in s or s.endswith("Z"):
        try:
            iso = s.replace("Z", "+00:00")
            dt = datetime.fromisoformat(iso)
            if dt.tzinfo is not None:
                dt = dt.astimezone(ARG_TZ)
            return dt.strftime("%d/%m/%Y")
        except Exception:
            pass

    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d/%m/%Y"):
        try:
            return datetime.strptime(s[:len(fmt) + 2].strip(), fmt).strftime("%d/%m/%Y")
        except Exception:
            continue

    # Fallback para YYYY-MM-DD al principio
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        try:
            return datetime.strptime(s[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
        except Exception:
            pass

    return s


def format_datetime_arg(val: Any, include_seconds: bool = False, fallback: str = "-") -> str:
    """
    Formatea una fecha/hora a formato argentino DD/MM/AAAA HH:MM (UTC-3).
    Si el valor viene en UTC (ej. Supabase `created_at` con `Z` o `+00:00`), lo convierte a UTC-3.
    """
    if val is None:
        return fallback
    fmt_out = "%d/%m/%Y %H:%M:%S" if include_seconds else "%d/%m/%Y %H:%M"

    if isinstance(val, datetime):
        dt = val.astimezone(ARG_TZ) if val.tzinfo else val
        return dt.strftime(fmt_out)
    if isinstance(val, date):
        return val.strftime("%d/%m/%Y")

    s = str(val).strip()
    if not s or s.lower() in ("none", "null", "-"):
        return fallback

    # ISO con zona horaria (Supabase created_at suele ser UTC)
    if "T" in s or s.endswith("Z") or ("+" in s[10:] if len(s) > 10 else False):
        try:
            iso = s.replace("Z", "+00:00")
            dt = datetime.fromisoformat(iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(ARG_TZ).strftime(fmt_out)
        except Exception:
            pass

    # Strings naive con fecha y hora
    for fmt_in in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime(s, fmt_in).strftime(fmt_out)
        except Exception:
            continue

    # Solo fecha
    return format_date_dmy(s, fallback=fallback)


def format_time_arg(val: Any, fallback: str = "") -> str:
    """Extrae solo la hora HH:MM en horario de Argentina (UTC-3) desde un timestamp ISO/UTC."""
    if not val:
        return fallback
    full = format_datetime_arg(val, include_seconds=False, fallback="")
    if " " in full:
        return full.split(" ", 1)[1]
    return fallback
