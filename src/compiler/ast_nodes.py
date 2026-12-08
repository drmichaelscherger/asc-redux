"""Source-level AST for ASC v0.1, organized by Appendix C of the specification."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


Mode = Literal["scalar", "parallel"]


# Expressions (Appendix C.1 and C.5)


@dataclass
class Integer:
    value: int


@dataclass
class Real:
    value: float


@dataclass
class String:
    value: str


@dataclass
class Name:
    name: str


@dataclass
class Unary:
    op: str
    operand: Expression


@dataclass
class Binary:
    op: str
    left: Expression
    right: Expression


@dataclass
class Subscript:
    """An ordinary subscript or a parallel element selected by an index variable."""

    name: str
    indices: tuple[Expression, ...]


@dataclass
class ParallelField:
    """A whole parallel field, with optional subscripts after the dollar marker."""

    name: str
    indices: tuple[Expression, ...] = ()


@dataclass
class FunctionCall:
    name: str
    arguments: tuple[Expression, ...] = ()


Expression = Integer | Real | String | Name | Unary | Binary | Subscript | ParallelField | FunctionCall
AssignmentTarget = Name | Subscript | ParallelField


# Declarations (Appendix C.2–C.4 and C.12)


@dataclass
class ConstantDeclaration:
    name: str
    type_name: Literal["int", "real", "logical", "string"]
    expression: Expression


@dataclass
class VariableDeclaration:
    name: str
    type_name: str
    mode: Mode
    dimensions: tuple[Expression, ...] = ()


@dataclass
class AssociationDeclaration:
    name: str
    fields: tuple[ParallelField, ...]


@dataclass
class Parameter:
    name: str
    type_name: str
    mode: Mode
    dimensions: tuple[Expression, ...] = ()
    by_reference: bool = False


Declaration = ConstantDeclaration | VariableDeclaration | AssociationDeclaration


# Statements (Appendix C.5–C.11)


@dataclass
class Assignment:
    """An assignment. A plain name string supports the prototype constructor."""

    name: str | AssignmentTarget
    expression: Expression


@dataclass
class ProcedureCall:
    name: str
    arguments: tuple[Expression, ...] = ()


@dataclass
class Return:
    expression: Expression | None = None


@dataclass
class Release:
    condition: Expression
    association: str


@dataclass
class Allocate:
    index_name: str
    association: str
    body: StatementBlock


@dataclass
class If:
    """The condition's mode is resolved during semantic analysis."""

    condition: Expression
    then_body: StatementBlock
    alternative: Else | ElseNany | None = None


@dataclass
class Else:
    body: StatementBlock


@dataclass
class ElseNany:
    body: StatementBlock


@dataclass
class Any:
    condition: Expression
    body: StatementBlock
    else_nany: ElseNany | None = None


@dataclass
class LoopUntil:
    body: StatementBlock
    condition: Expression
    until_nany: bool = False


@dataclass
class ScalarFor:
    control: Name | Subscript
    start: Expression
    stop: Expression
    direction: Literal["to", "downto"]
    body: StatementBlock


@dataclass
class ScalarWhile:
    condition: Expression
    body: StatementBlock


@dataclass
class ParallelFor:
    index_name: str
    condition: Expression
    body: StatementBlock
    else_nany: ElseNany | None = None


@dataclass
class ParallelWhile:
    index_name: str
    condition: Expression
    body: StatementBlock


@dataclass
class Get:
    index_name: str
    condition: Expression
    body: StatementBlock
    else_nany: ElseNany | None = None


@dataclass
class Next:
    index_name: str
    field: ParallelField
    body: StatementBlock
    else_nany: ElseNany | None = None


@dataclass
class SetScope:
    condition: Expression
    body: StatementBlock


@dataclass
class WriteLn:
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
class MainProgram:
    name: str
    declarations: tuple[Declaration, ...]
    body: StatementBlock


@dataclass
class ProcedureDeclaration:
    name: str
    parameters: tuple[Parameter, ...]
    declarations: tuple[Declaration, ...]
    body: StatementBlock


@dataclass
class FunctionDeclaration:
    name: str
    parameters: tuple[Parameter, ...]
    return_type: str
    declarations: tuple[Declaration, ...]
    body: StatementBlock


TopLevelUnit = MainProgram | ProcedureDeclaration | FunctionDeclaration


@dataclass
class CompilationUnit:
    units: tuple[TopLevelUnit, ...]
