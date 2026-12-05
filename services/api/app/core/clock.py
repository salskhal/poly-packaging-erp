"""Injectable clock. Business dates use the configured business timezone
(Asia/Dubai, documented assumption); stored timestamps are UTC timestamptz."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Protocol
from zoneinfo import ZoneInfo


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class FixedClock:
    """Deterministic clock for tests (e.g. pinned to the assessment date)."""

    def __init__(self, at: datetime) -> None:
        if at.tzinfo is None:
            raise ValueError("FixedClock requires a timezone-aware datetime")
        self._at = at

    def now(self) -> datetime:
        return self._at

    def advance(self, **kwargs: float) -> None:
        from datetime import timedelta

        self._at = self._at + timedelta(**kwargs)


def business_today(clock: Clock, tz: ZoneInfo) -> date:
    return clock.now().astimezone(tz).date()


_clock: Clock = SystemClock()


def get_clock() -> Clock:
    """FastAPI dependency; tests override it via app.dependency_overrides."""
    return _clock
