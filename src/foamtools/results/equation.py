"""Equation goals (Flow Simulation's), worked out from the outputs: the SOLIDWORKS add-in's
Equation.cs in Python, so a report shows the same values as the add-in's goal table.

Numbers, output names, + - * / ^, parentheses, min(a, b, ...), max(...), abs(x), and
sum(...) whose arguments may be globs (sum(Q_lid_to_*) adds every output it matches). A
name with spaces (an earlier equation goal's) goes in braces: {Lid Q total}. A sign binds
looser than a power (-a^2 = -(a^2)); powers go right to left (2^3^2 = 2^9).
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from fnmatch import fnmatchcase

_NUMBER = re.compile(r"(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")
_NAME = re.compile(r"[*?]*[A-Za-z_][A-Za-z0-9_*?]*")


class EquationError(ValueError):
    pass


class _Parser:
    def __init__(self, text: str, lookup: Callable[[str], list[float]]):
        self.text, self.lookup, self.pos = text, lookup, 0

    def fail(self, why: str) -> EquationError:
        return EquationError(f'{why} at {self.pos + 1} in "{self.text}"')

    def space(self) -> None:
        while self.pos < len(self.text) and self.text[self.pos].isspace():
            self.pos += 1

    def eat(self, c: str) -> bool:
        self.space()
        if self.pos < len(self.text) and self.text[self.pos] == c:
            self.pos += 1
            return True
        return False

    def peek(self, c: str) -> bool:
        self.space()
        return self.pos < len(self.text) and self.text[self.pos] == c

    def sum(self) -> float:
        v = self.product()
        while True:
            if self.eat("+"):
                v += self.product()
            elif self.eat("-"):
                v -= self.product()
            else:
                return v

    def product(self) -> float:
        v = self.unary()
        while True:
            if self.eat("*"):
                v *= self.unary()
            elif self.eat("/"):
                d = self.unary()
                v = v / d if d != 0 else math.copysign(math.inf, v) if v else math.nan
            else:
                return v

    def unary(self) -> float:
        if self.eat("-"):
            return -self.unary()
        if self.eat("+"):
            return self.unary()
        return self.power()

    def power(self) -> float:
        v = self.primary()
        if self.eat("^"):
            try:
                return math.pow(v, self.unary())
            except (OverflowError, ValueError):
                return math.nan
        return v

    def primary(self) -> float:
        self.space()
        if self.pos >= len(self.text):
            raise self.fail("something missing")
        if self.eat("("):
            v = self.sum()
            if not self.eat(")"):
                raise self.fail("')' missing")
            return v
        c = self.text[self.pos]
        if c.isdigit() or c == ".":
            m = _NUMBER.match(self.text, self.pos)
            assert m is not None
            self.pos = m.end()
            return float(m.group(0))
        name = self.name()
        if name is None:
            raise self.fail(f"unexpected '{c}'")
        if self.eat("("):
            return self.function(name)
        return self.one(name)

    def name(self) -> str | None:
        self.space()
        if self.pos < len(self.text) and self.text[self.pos] == "{":
            end = self.text.find("}", self.pos)
            if end < 0:
                raise self.fail("'}' missing")
            n = self.text[self.pos + 1 : end].strip()
            self.pos = end + 1
            return n
        m = _NAME.match(self.text, self.pos)
        if not m:
            return None
        self.pos = m.end()
        return m.group(0)

    def one(self, name: str) -> float:
        values = self.lookup(name)
        if not values:
            raise self.fail(f"no output {name}")
        if len(values) > 1:
            raise self.fail(f"{name} matches {len(values)} outputs (sum(...) adds them)")
        return values[0]

    def function(self, name: str) -> float:
        f = name.lower()
        args: list[float] = []
        if not self.eat(")"):
            while True:
                start = self.pos
                done = False
                if f == "sum":
                    n = self.name()
                    if n is not None and (self.peek(",") or self.peek(")")):
                        values = self.lookup(n)
                        if not values:
                            raise self.fail(f"no output {n}")
                        args.extend(values)
                        done = True
                    else:
                        self.pos = start
                if not done:
                    args.append(self.sum())
                if not self.eat(","):
                    break
            if not self.eat(")"):
                raise self.fail("')' missing")
        if f == "sum":
            return sum(args)
        if f in ("min", "max"):
            if not args:
                raise self.fail(f"{f}() of nothing")
            return min(args) if f == "min" else max(args)
        if f == "abs":
            if len(args) != 1:
                raise self.fail("abs() takes one value")
            return abs(args[0])
        raise self.fail(f"no function {name} (sum, min, max, abs)")


def evaluate(expression: str, values: dict[str, float]) -> float:
    """The expression's value from ``values`` (by output name); EquationError says why
    there is none. A glob stands for every output it matches."""

    def lookup(name: str) -> list[float]:
        if name in values:
            return [values[name]]
        if "*" not in name and "?" not in name:
            return []
        return [v for n, v in values.items() if fnmatchcase(n, name)]

    p = _Parser(expression or "", lookup)
    v = p.sum()
    p.space()
    if p.pos < len(p.text):
        raise p.fail(f"unexpected '{p.text[p.pos]}'")
    if not math.isfinite(v):
        raise p.fail("not a finite number (a division by 0?)")
    return v
