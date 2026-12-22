from datetime import UTC, date, datetime


def utc_now() -> datetime:
    """Persist UTC without tzinfo, as SQLite does not preserve timezone offsets."""
    return datetime.now(UTC).replace(tzinfo=None)


def utc_today() -> date:
    return utc_now().date()


def normalize_utc(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value
