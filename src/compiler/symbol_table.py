from dataclasses import dataclass


@dataclass(frozen=True)
class Symbol:
    """A source-level ASC binding."""

    name: str = ""
    kind: str = ""
    type_name: str = ""
    mode: str = ""
    value: int | float | bool | str | None = None


class SymbolTable:
    """Case-sensitive name resolution for one ASC compilation."""

    def __init__(self) -> None:
        self._scopes: list[dict[str, Symbol]] = [{}]
        self._predefined = {
            name: Symbol(name, "type", name)
            for name in ("int", "logical", "real", "string")
        }
        constants = (
            ("false", "logical", False),
            ("true", "logical", True),
            ("maxint", "int", (1 << 63) - 1),
            ("stdin", "int", 0),
            ("stdout", "int", 1),
            ("stderr", "int", 2),
        )
        for name, type_name, value in constants:
            self._predefined[name] = Symbol(name, "constant", type_name, "scalar", value)

        # Register routine names here. Call checking owns their signatures.
        routines = (
            "abs", "arctan", "chr", "close", "cos", "count", "eof", "eoln",
            "exp", "ln", "maxdex", "maxval", "mindex", "minval", "nthdex",
            "nthval", "odd", "open", "ord", "pred", "read", "readln", "round",
            "sin", "sqrt", "succ", "trunc", "write", "writeln",
        )
        for name in routines:
            self._predefined[name] = Symbol(name, "function")

    def declare(self, symbol: Symbol) -> None:
        """Declare a name in the current scope."""
        name = symbol.name
        current_scope = self._scopes[-1]
        if name in self._predefined:
            raise SyntaxError(f"Cannot redeclare predefined identifier '{name}'")
        if name in current_scope:
            raise SyntaxError(f"Duplicate declaration of '{name}'")
        current_scope[name] = symbol

    def lookup(self, name: str) -> Symbol | None:
        """Return the nearest visible binding, if present."""
        for scope in reversed(self._scopes):
            if name in scope:
                return scope[name]
        return self._predefined.get(name)

    def push_scope(self) -> None:
        """Enter a nested lexical scope."""
        self._scopes.append({})

    def pop_scope(self) -> None:
        """Leave a nested lexical scope."""
        if len(self._scopes) == 1:
            raise RuntimeError("Cannot pop the outermost scope")
        self._scopes.pop()
