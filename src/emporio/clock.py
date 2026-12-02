"""Store clock and opening hours (policy section 2)."""

from __future__ import annotations

import os
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Campo_Grande")
WEEKDAYS_PT = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
               "sexta-feira", "sábado", "domingo"]
# Fixed-date holidays: national, plus Mato Grosso do Sul's state day (Oct 11) and
# Campo Grande's anniversary (Aug 26). Movable ones (Carnaval, Sexta-feira Santa,
# Corpus Christi) are a known limitation (README).
FIXED_HOLIDAYS = {(1, 1), (4, 21), (5, 1), (8, 26), (9, 7), (10, 11), (10, 12), (11, 2),
                  (11, 15), (11, 20), (12, 25)}


def now() -> datetime:
    """Current store-local time. EMPORIO_NOW freezes it for reproducible demos."""
    frozen = os.getenv("EMPORIO_NOW")
    if frozen:
        dt = datetime.fromisoformat(frozen)
        return dt.astimezone(TZ) if dt.tzinfo else dt.replace(tzinfo=TZ)
    return datetime.now(TZ)


def hours_for(day: date) -> tuple[time, time] | None:
    if (day.month, day.day) in FIXED_HOLIDAYS or day.weekday() == 6:
        return None
    if day.weekday() == 5:
        return time(9), time(13)
    return time(9), time(18)


def store_status(at: datetime | None = None) -> dict:
    at = at or now()
    today = hours_for(at.date())
    is_open = bool(today and today[0] <= at.time() < today[1])
    out = {
        "now": f"{WEEKDAYS_PT[at.weekday()]}, {at:%d/%m/%Y %H:%M}",
        "open_now": is_open,
        "regular_hours": "seg a sex 09:00-18:00; sáb 09:00-13:00; domingos e feriados fechado",
    }
    if is_open:
        out["closes_at"] = today[1].strftime("%H:%M")
        return out
    # find next opening
    for delta in range(0, 8):
        day = at.date() + timedelta(days=delta)
        h = hours_for(day)
        if h and (delta > 0 or at.time() < h[0]):
            label = "hoje" if delta == 0 else "amanhã" if delta == 1 else WEEKDAYS_PT[day.weekday()]
            out["next_opening"] = f"{label} ({day:%d/%m}) às {h[0]:%H:%M}"
            break
    return out
