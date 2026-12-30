"""A Textual app that reads its keys from the session's pipe.

A mixin, so that this module does not import Textual.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from functualize.ui._session.key_reader import KeyReader

__all__ = ["PipedApp"]

_MARKER: Final = b"\x1b[24;2~"
_MARKER_KEY: Final = "shift+f12"


class PipedApp:
    """Mix into an ``App``, before it.

    Input is held from the start and before each question. What the app gets then
    is old and is dropped. A marker is sent through the pipe behind it: when the
    marker comes out, nothing old is left.
    """

    def __init__(
        self, *args: Any, keys: KeyReader | None = None, **kwargs: Any
    ) -> None:
        super().__init__(*args, **kwargs)
        self._keys = keys
        self._holding = keys is not None
        self._marker_sent = False
        self._dropped = False

    def _build_driver(self, *args: Any, **kwargs: Any) -> Any:
        """Textual has no public way to say where input comes from.

        ``App.driver_class`` is ignored for inline apps. If a new version changes
        this method, ``test_nothing_else_reads_the_terminal`` fails.
        """
        driver = super()._build_driver(*args, **kwargs)  # type: ignore[misc]
        if self._keys is not None and hasattr(driver, "fileno"):
            driver.fileno = self._keys.new_pipe()
        return driver

    def hold_input(self) -> None:
        """Take no input until :meth:`release_input`."""
        if self._keys is not None:
            self._holding = True
            self._marker_sent = False
            self._keys.begin_gap()

    def release_input(self) -> None:
        """Take input again, once everything old has come out of the pipe."""
        if self._keys is not None and self._holding and not self._marker_sent:
            self._marker_sent = True
            self._keys.send(_MARKER)

    async def on_event(self, event: Any) -> None:
        """Drop old keys and pastes before any widget or binding sees them."""
        if self._holding and not getattr(event, "is_forwarded", True):
            from textual import events

            if isinstance(event, events.Key):
                if self._marker_sent and event.key == _MARKER_KEY:
                    self._holding = False
                    dropped, self._dropped = self._dropped, False
                    assert self._keys is not None
                    self._keys.screen_ready(dropped=dropped)
                else:
                    self._dropped = True
                return
            if isinstance(event, events.Paste):
                self._dropped = True
                return
            if isinstance(event, (events.MouseDown, events.MouseUp)):
                return
        await super().on_event(event)  # type: ignore[misc]
