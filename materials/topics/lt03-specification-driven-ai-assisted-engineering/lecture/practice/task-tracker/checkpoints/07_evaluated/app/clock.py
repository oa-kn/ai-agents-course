"""Поточна дата — окрема залежність. Модель її не знає; тести й eval її фіксують."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

TIMEZONE = ZoneInfo("Europe/Kyiv")


def get_today() -> date:
    return datetime.now(TIMEZONE).date()
