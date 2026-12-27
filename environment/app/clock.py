# SPDX-License-Identifier: MIT
"""Deterministic monotonic VirtualClock immune to host wall-clock spoofing."""

from __future__ import annotations

import os
import threading
from datetime import UTC, datetime, timedelta

DEFAULT_CLOCK_ISO = "2026-05-01T00:00:00+00:00"


def _parse_utc(iso_str: str) -> datetime:
    cleaned = iso_str.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class VirtualClock:
    """Thread-safe monotonic logical clock for deterministic domain timestamps."""

    def __init__(self, initial_iso: str | None = None) -> None:
        raw = initial_iso or os.environ.get("FRAUD_CLOCK_ISO", DEFAULT_CLOCK_ISO)
        self._current: datetime = _parse_utc(raw)
        self._lock = threading.Lock()

    def now(self) -> datetime:
        with self._lock:
            return self._current

    def iso(self) -> str:
        return self.now().isoformat()

    def advance(self, seconds: int = 1) -> datetime:
        if seconds < 0:
            raise ValueError("VirtualClock cannot advance backward")
        with self._lock:
            self._current = self._current + timedelta(seconds=seconds)
            return self._current

    def set(self, iso_str: str) -> datetime:
        target = _parse_utc(iso_str)
        with self._lock:
            if target < self._current:
                raise ValueError(
                    f"VirtualClock cannot rewind from {self._current.isoformat()} to "
                    f"{target.isoformat()}"
                )
            self._current = target
            return self._current


_GLOBAL_CLOCK = VirtualClock()


def get_clock() -> VirtualClock:
    return _GLOBAL_CLOCK


def reset_global_clock(initial_iso: str | None = None) -> VirtualClock:
    global _GLOBAL_CLOCK
    _GLOBAL_CLOCK = VirtualClock(initial_iso)
    return _GLOBAL_CLOCK
