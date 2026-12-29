"""Diary days are civil-day labels, not 24-hour durations (including on DST days)."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

START = "03:00"


def checked_zone(name: str) -> str:
    if not name or len(name) > 100:
        raise ValueError("Некорректный часовой пояс устройства")
    try:
        ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError) as err:
        raise ValueError("Некорректный часовой пояс устройства") from err
    return name


def diary_date(civil: date, clock: str | None) -> date:
    return civil - timedelta(days=1) if clock is not None and clock < START else civil


def actual_date(diary: date, clock: str | None) -> date:
    return diary + timedelta(days=1) if clock is not None and clock < START else diary


def local_day(moment: datetime) -> date:
    return diary_date(moment.date(), moment.strftime("%H:%M"))


def minute_in_zone(instant: datetime, zone: str) -> datetime:
    return instant.astimezone(ZoneInfo(checked_zone(zone))).replace(second=0, microsecond=0)


def verify_occurrence(
    day: date, calendar_day: date | None, clock: str | None, zone: str, instant: datetime | None
):
    if calendar_day is not None:
        # Without a known clock, preserve a deliberately recorded civil date (e.g. after clearing time).
        allowed = {day, actual_date(day, clock or "00:00")} if not clock else {actual_date(day, clock)}
        if calendar_day not in allowed:
            raise ValueError("Фактическая дата не соответствует дню дневника")
    if calendar_day and clock:
        wall = datetime.fromisoformat(calendar_day.isoformat() + "T" + clock)
        tz = ZoneInfo(checked_zone(zone))
        if not any(
            wall.replace(tzinfo=tz, fold=fold).astimezone(UTC).astimezone(tz).replace(tzinfo=None) == wall
            for fold in (0, 1)
        ):
            raise ValueError("Такого местного времени не было при переводе часов")
    if instant is not None:
        stamped = minute_in_zone(instant, zone)
        if not clock or stamped.date() != calendar_day or stamped.strftime("%H:%M") != clock:
            raise ValueError("Время не соответствует дате или часовому поясу записи")


def bridge_dates(entry, fallback_zone):
    """Old bridge consumers interpret 'day' as the true local calendar date."""
    zone = entry.get("timezone") or fallback_zone
    civil = entry.get("calendar_day") or entry["day"]  # unmodified v1 rows keep original date
    out = {"day": civil, "timezone": zone, "local_time": entry.get("local_time")}
    if entry.get("calendar_day"):
        out["diary_day"] = entry["day"]
    if stamp := entry.get("occurred_at"):
        local = minute_in_zone(datetime.fromisoformat(stamp), zone)
        out["occurred_at"] = local.astimezone(UTC).isoformat(timespec="minutes")
        # A v1 Android client uses LocalDateTime.atZone(), which selects the earlier
        # of two repeated wall times. Supply the actual fixed offset only for the
        # other occurrence, and keep the IANA provenance alongside it.
        if local.fold and local.utcoffset() != local.replace(fold=0).utcoffset():
            offset = local.strftime("%z")
            out.update(timezone=offset[:3] + ":" + offset[3:], recorded_timezone=zone)
    return out
