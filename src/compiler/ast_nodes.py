"""Source-level AST for ASC v0.2, organized by Appendix C of the specification."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


Mode = Literal["scalar", "parallel"]


@dataclass
class Node:
    position: int | None = field(default=None, kw_only=True, compare=False, repr=False)


# Expressions (Appendix C.1 and C.5)


@dataclass
class Integer(Node):
    value: int


@dataclass
class Real(Node):
    value: float


@dataclass
class String(Node):
    value: str


@dataclass
class Name(Node):
    name: str


@dataclass
class Unary(Node):
    op: str
    operand: Expression


@dataclass
class Binary(Node):
    op: str
    left: Expression
    right: Expression


@dataclass
class Subscript(Node):
    """An ordinary subscript or a parallel element selected by an index variable."""

    name: str
    indices: tuple[Expression, ...]


@dataclass
class ParallelField(Node):
    """A whole parallel field, with optional subscripts after the dollar marker."""

    name: str
    indices: tuple[Expression, ...] = ()


@dataclass
class FunctionCall(Node):
    name: str
    arguments: tuple[Expression, ...] = ()


Expression = Integer | Real | String | Name | Unary | Binary | Subscript | ParallelField | FunctionCall
AssignmentTarget = Name | Subscript | ParallelField


# Declarations (Appendix C.2–C.4 and C.12)


@dataclass
class ConstantDeclaration(Node):
    name: str
    type_name: Literal["int", "real", "logical", "string"]
    expression: Expression


@dataclass
class VariableDeclaration(Node):
    name: str
    type_name: str
    mode: Mode
    dimensions: tuple[Expression, ...] = ()


@dataclass
class AssociationDeclaration(Node):
    name: str
    fields: tuple[ParallelField, ...]


@dataclass
class Parameter(Node):
    name: str
    type_name: str
    mode: Mode
    dimensions: tuple[Expression, ...] = ()
    by_reference: bool = False


Declaration = ConstantDeclaration | VariableDeclaration | AssociationDeclaration


# Statements (Appendix C.5–C.11)


@dataclass
class Assignment(Node):
    """An assignment. A plain name string supports the prototype constructor."""

    name: str | AssignmentTarget
    expression: Expression


@dataclass
class ProcedureCall(Node):
    name: str
    arguments: tuple[Expression, ...] = ()


@dataclass
class Return(Node):
    expression: Expression | None = None


@dataclass
class Release(Node):
    condition: Expression
    association: str


@dataclass
class Allocate(Node):
    index_name: str
    association: str
    body: StatementBlock


@dataclass
class If(Node):
    """The condition's mode is resolved during semantic analysis."""

    condition: Expression
    then_body: StatementBlock
    alternative: Else | ElseNany | None = None


@dataclass
class Else(Node):
    body: StatementBlock


@dataclass
class ElseNany(Node):
    body: StatementBlock


@dataclass
class Any(Node):
    condition: Expression
    body: StatementBlock
    else_nany: ElseNany | None = None


@dataclass
class LoopUntil(Node):
    body: StatementBlock
    condition: Expression
    until_nany: bool = False


@dataclass
class ScalarFor(Node):
    control: Name | Subscript
    start: Expression
    stop: Expression
    direction: Literal["to", "downto"]
    body: StatementBlock


@dataclass
class ScalarWhile(Node):
    condition: Expression
    body: StatementBlock


@dataclass
class ParallelFor(Node):
    index_name: str
    condition: Expression
    body: StatementBlock
    else_nany: ElseNany | None = None


@dataclass
class ParallelWhile(Node):
    index_name: str
    condition: Expression
    body: StatementBlock


@dataclass
class Get(Node):
    index_name: str
    condition: Expression
    body: StatementBlock
    else_nany: ElseNany | None = None


@dataclass
class Next(Node):
    index_name: str
    field: ParallelField
    body: StatementBlock
    else_nany: ElseNany | None = None


@dataclass
class SetScope(Node):
    condition: Expression
    body: StatementBlock


@dataclass
class WriteLn(Node):
    """Prototype shorthand. ASC output calls use FunctionCall."""

    expression: Expression


Statement = (
    Assignment | ProcedureCall | Return | Release | Allocate | If | Any
    | LoopUntil | ScalarFor | ScalarWhile | ParallelFor | ParallelWhile
    | Get | Next | SetScope
)
StatementBlock = tuple[Statement, ...]


# Compilation units (Appendix C.12)


@dataclass
class MainProgram(Node):
    name: str
    declarations: tuple[Declaration, ...]
    body: StatementBlock


@dataclass
class ProcedureDeclaration(Node):
    name: str
    parameters: tuple[Parameter, ...]
    declarations: tuple[Declaration, ...]
    body: StatementBlock


@dataclass
class FunctionDeclaration(Node):
    name: str
    parameters: tuple[Parameter, ...]
    return_type: str
    declarations: tuple[Declaration, ...]
    body: StatementBlock


TopLevelUnit = MainProgram | ProcedureDeclaration | FunctionDeclaration


@dataclass
class CompilationUnit(Node):
    units: tuple[TopLevelUnit, ...]
