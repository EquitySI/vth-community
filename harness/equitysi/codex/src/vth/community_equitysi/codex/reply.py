"""The answer of one turn of codex: its messages, each after a blank line."""

from __future__ import annotations

from collections.abc import Iterator

from vector_trading.services.chat.harness_contract import Text


class Reply:
    """A message may come in pieces, as one finished item, or both. A finished item is compared only
    with the pieces of the same item, so nothing is shown twice, and a later message is never taken
    for a repeat of an earlier one."""

    def __init__(self) -> None:
        self.text = ""
        #: The pieces of a message that is not finished, by the id of its item; "" without one.
        self._open: dict[str, str] = {}
        self._finished: set[str] = set()

    def _say(self, text: str) -> Text:
        self.text += text
        return Text(text)

    def _next(self, text: str) -> Text:
        """The start of a message."""
        return self._say(f"\n\n{text}" if self.text else text)

    def piece(self, text: str, item: str = "") -> Text:
        """The next piece of a message."""
        before = self._open.get(item, "")
        self._open[item] = before + text
        return self._say(text) if before else self._next(text)

    def whole(self, text: str, item: str = "") -> Iterator[Text]:
        """The whole text of a message: what was not shown of it yet."""
        if not text or (item and item in self._finished):
            return
        own = ""
        if item:
            self._finished.add(item)
            own = self._open.pop(item, "")
        shown = own or self._open.pop("", "")
        if shown and text.startswith(shown):
            if len(text) > len(shown):
                yield self._say(text[len(shown) :])
        elif not own and text.strip() != shown.strip():
            # Nothing was shown of it, or pieces without an id that were another message.
            yield self._next(text)
