"""A cancellable transition deadline for one virtual device."""

from collections.abc import Callable
from datetime import datetime, timedelta

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_call_later


class TransitionDeadline:
    """Keep at most one pending transition; all operations run on the HA loop."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._cancel_timer: Callable[[], None] | None = None

    @callback
    def schedule(self, delay: timedelta, on_due: Callable[[], None]) -> None:
        """Replace the current deadline and invoke on_due once after the delay."""
        self.cancel()

        @callback
        def fire(_: datetime) -> None:
            self._cancel_timer = None
            on_due()

        self._cancel_timer = async_call_later(self._hass, delay, fire)

    @callback
    def cancel(self) -> None:
        """Discard the pending transition, if any."""
        if self._cancel_timer is not None:
            self._cancel_timer()
            self._cancel_timer = None
