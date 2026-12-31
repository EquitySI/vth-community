"""The answer of one turn of Qwen Code, without the errors that the program first sends as text."""

from __future__ import annotations

from collections.abc import Iterator

from vector_trading.services.chat.harness_contract import Text

#: How the text begins that Qwen Code sends in place of an answer when the service refused the turn.
ERROR = "[API Error:"


def is_error(text: str) -> bool:
    return text.lstrip().startswith(ERROR)


class Reply:
    """A block of text that starts with `[API Error:` waits, with all that follows it, until the
    `result` of the turn says whether it was an error. The start may come in pieces, so a block is
    shown as soon as it can no longer be one."""

    def __init__(self) -> None:
        self.text = ""
        #: The text that waits for the end of the turn.
        self.held = ""
        #: The start of the current block, while it may still become an error.
        self.rest = ""
        self._open = True

    def say(self, text: str) -> Iterator[Text]:
        if text:
            self.text += text
            yield Text(text)

    def block(self) -> Iterator[Text]:
        """A new block of text begins."""
        rest, self.rest, self._open = self.rest, "", True
        if self.held:
            self.held += rest
        else:
            yield from self.say(rest)

    def piece(self, text: str) -> Iterator[Text]:
        """The next piece of the current block."""
        if self.held:
            self.held += text
        elif not self._open:
            yield from self.say(text)
        else:
            self.rest += text
            if is_error(self.rest):
                self.held, self.rest, self._open = self.rest, "", False
            elif not ERROR.startswith(self.rest.lstrip()):
                rest, self.rest, self._open = self.rest, "", False
                yield from self.say(rest)

    def retry(self) -> None:
        """Qwen Code tries again: what waits belongs to the attempt that failed."""
        self.held, self.rest, self._open = "", "", True

    def done(self) -> Iterator[Text]:
        """The turn ended well: what waits was an answer after all."""
        held, self.held = self.held, ""
        yield from self.say(held)
        yield from self.block()
