"""Refusals. Both kinds say where in the SQL the problem is."""


class LineageError(Exception):
    def __init__(self, reason: str, line: int, column: int):
        super().__init__(f"line {line}, column {column}: {reason}")
        self.reason, self.line, self.column = reason, line, column

    def __reduce__(self):  # lets the error travel between processes
        return type(self), (self.reason, self.line, self.column)


class Unsupported(LineageError):
    """The SQL may be fine, but this engine does not handle it."""


class Unresolved(LineageError):
    """A name does not match anything, or matches more than one thing."""
