"""Source locations for ASC compiler diagnostics."""

from pathlib import Path
import re


class SourceError(SyntaxError):
    """An error in ASC source, optionally at a decoded character offset."""

    def __init__(self, message: str, position: int | None = None) -> None:
        super().__init__(message)
        self.position = position


def format_error(path: Path, source: bytes, error: SourceError) -> str:
    text = source.decode("utf-8", errors="replace")
    position = len(text) if error.position is None else error.position
    line = 1
    start = 0
    end = len(text)
    for newline in re.finditer(r"\r\n|\r|\n", text):
        if newline.end() > position:
            end = newline.start()
            break
        start = newline.end()
        line += 1
    column = position - start + 1
    excerpt = text[start:end].expandtabs(8)
    indent = len(text[start:position].expandtabs(8))
    return f"{path}:{line}:{column}: error: {error}\n{excerpt}\n{' ' * indent}^"
