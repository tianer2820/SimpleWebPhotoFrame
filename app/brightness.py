"""Linux screen brightness control via brightnessctl and day/night scheduling."""

from __future__ import annotations

import asyncio
import logging
import subprocess
from datetime import datetime

from app.models import Settings
from app.state import StateStore

logger = logging.getLogger(__name__)


class BrightnessError(RuntimeError):
    """Raised when setting screen brightness via brightnessctl fails."""


def parse_hhmm(value: str) -> int:
    """Convert an HH:MM 24-hour time string into minutes since midnight."""
    parts = value.split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid time format: {value!r}")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"Time out of range: {value!r}")
    return hour * 60 + minute


def is_daytime(now: datetime, day_start: str, night_start: str) -> bool:
    """Return True if `now` falls in the configured daytime window."""
    day_min = parse_hhmm(day_start)
    night_min = parse_hhmm(night_start)
    now_min = now.hour * 60 + now.minute

    if day_min == night_min:
        return True
    if day_min < night_min:
        return day_min <= now_min < night_min
    return now_min >= day_min or now_min < night_min


def target_brightness_for_time(
    settings: Settings, now: datetime | None = None
) -> tuple[str, int]:
    """Return ('day' | 'night', target_percent) for the given time."""
    current = now if now is not None else datetime.now()
    if is_daytime(current, settings.day_start, settings.night_start):
        return "day", settings.day_brightness
    return "night", settings.night_brightness


def set_brightness(percent: int) -> None:
    """Set Linux backlight brightness (0-100%) using brightnessctl."""
    if not (0 <= percent <= 100):
        raise ValueError("Brightness percent must be between 0 and 100.")
    try:
        result = subprocess.run(
            ["brightnessctl", "set", f"{percent}%"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except FileNotFoundError as exc:
        raise BrightnessError(
            "brightnessctl command not found. Please install brightnessctl."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise BrightnessError("brightnessctl command timed out.") from exc

    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise BrightnessError(
            detail or f"brightnessctl failed with exit code {result.returncode}."
        )


class BrightnessScheduler:
    """Periodically applies day/night screen brightness from StateStore settings."""

    def __init__(self, state: StateStore) -> None:
        self._state = state
        self._last_applied: tuple[str, int] | None = None

    def apply_current(
        self, *, force: bool = False, now: datetime | None = None
    ) -> tuple[str, int] | None:
        """Apply the scheduled brightness if enabled and changed (or forced)."""
        settings = self._state.get_settings()
        if not settings.auto_brightness:
            self._last_applied = None
            return None

        target = target_brightness_for_time(settings, now=now)
        if not force and target == self._last_applied:
            return None

        set_brightness(target[1])
        self._last_applied = target
        return target

    async def run(self, interval_seconds: float = 30.0) -> None:
        """Background loop that checks the brightness schedule periodically."""
        while True:
            try:
                await asyncio.to_thread(self.apply_current)
            except BrightnessError as exc:
                logger.warning("Auto brightness update failed: %s", exc)
            await asyncio.sleep(interval_seconds)
