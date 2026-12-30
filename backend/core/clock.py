from datetime import UTC, date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

BUSINESS_TIMEZONE_NAME = "Asia/Shanghai"
try:
    BUSINESS_TZ = ZoneInfo(BUSINESS_TIMEZONE_NAME)
except ZoneInfoNotFoundError:
    BUSINESS_TZ = timezone(timedelta(hours=8), name=BUSINESS_TIMEZONE_NAME)


def utc_now() -> datetime:
    """Persist UTC without tzinfo, as SQLite does not preserve timezone offsets."""
    return datetime.now(UTC).replace(tzinfo=None)


def business_now() -> datetime:
    """Return the current aware datetime in Asia/Shanghai."""
    return datetime.now(BUSINESS_TZ)


def business_today() -> date:
    """Return the current calendar date in Asia/Shanghai."""
    return business_now().date()


def utc_today() -> date:
    return business_today()


def normalize_utc(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def utc_to_business_date(value: datetime) -> date:
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return aware.astimezone(BUSINESS_TZ).date()


def business_range_utc(start_day: date, end_day: date) -> tuple[datetime, datetime]:
    """Return inclusive [start_utc, end_utc] naive UTC bounds for Asia/Shanghai dates."""
    start_local = datetime.combine(start_day, time.min, tzinfo=BUSINESS_TZ)
    end_local = datetime.combine(end_day, time.max, tzinfo=BUSINESS_TZ)
    return (
        start_local.astimezone(UTC).replace(tzinfo=None),
        end_local.astimezone(UTC).replace(tzinfo=None),
    )


def business_month_start_utc(now: datetime | None = None) -> datetime:
    ref_day = utc_to_business_date(now) if now is not None else business_today()
    month_start = datetime(ref_day.year, ref_day.month, 1, tzinfo=BUSINESS_TZ)
    return month_start.astimezone(UTC).replace(tzinfo=None)
