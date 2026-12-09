"""Resolve names and check types and modes in an ASC compilation unit."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from math import isnan, prod
import operator

import ast_nodes as ast
from diagnostics import SourceError
from symbol_table import Symbol, SymbolTable


class SemanticError(SourceError):
    """A parsed program violates an ASC semantic rule."""


PRIMITIVES = {"int", "real", "logical", "string"}
NUMERIC = {"int", "real"}
MAXINT = (1 << 63) - 1


@dataclass(frozen=True)
class ValueType:
    name: str
    mode: ast.Mode = "scalar"
    dimensions: tuple[int, ...] = ()


@dataclass
class SemanticResult:
    """Information keyed by AST node identity, retained with the checked AST."""

    unit: ast.CompilationUnit
    expression_types: dict[int, ValueType] = field(default_factory=dict)
    bindings: dict[int, Symbol] = field(default_factory=dict)
    declarations: dict[int, Symbol] = field(default_factory=dict)
    storage_types: dict[int, ValueType] = field(default_factory=dict)
    expression_associations: dict[int, frozenset[int]] = field(default_factory=dict)
    field_associations: dict[int, int] = field(default_factory=dict)


@dataclass(frozen=True)
class ExpressionInfo:
    type: ValueType
    storage: Symbol | None = None
    associations: frozenset[int] = frozenset()


def analyze(unit: ast.CompilationUnit) -> SemanticResult:
    """Check a compilation unit using a fresh symbol table."""
    return SemanticAnalyzer(unit).analyze()


def require(condition: bool, message: str, node: ast.Node | None = None) -> None:
    if not condition:
        raise SemanticError(message, node.position if node is not None else None)


def compatible(actual: ValueType, expected: ValueType) -> bool:
    return actual == expected or (
        actual.name == "int" and expected.name == "real"
        and actual.mode == expected.mode and actual.dimensions == expected.dimensions
    )


class SemanticAnalyzer:
    def __init__(self, unit: ast.CompilationUnit) -> None:
        self.result = SemanticResult(unit)
        self.symbols = SymbolTable()
        self.types = self.result.storage_types
        self.user_constants: set[int] = set()
        self.signatures: dict[int, tuple[tuple[ValueType, bool], ...]] = {}
        self.associations: set[int] = set()
        self.membership = self.result.field_associations
        self.indices: dict[int, frozenset[int]] = {}
        self.reduction_indices: dict[int, frozenset[int]] = {}
        self.traversed: frozenset[int] = frozenset()
        self.loop_controls: frozenset[int] = frozenset()
        self.return_kind = "main"
        self.return_type = ""

    def analyze(self) -> SemanticResult:
        require(sum(isinstance(unit, ast.MainProgram) for unit in self.result.unit.units) == 1,
                "Expected exactly one 'procedure main()'")
        for unit in self.result.unit.units:
            self.top_level(unit)
        return self.result

    @contextmanager
    def scope(self):
        self.symbols.push_scope()
        try:
            yield
        finally:
            self.symbols.pop_scope()

    def declare(self, node: ast.TopLevelUnit | ast.Declaration | ast.Parameter, symbol: Symbol) -> None:
        try:
            self.symbols.declare(symbol)
        except SyntaxError as error:
            raise SemanticError(str(error), node.position) from error
        self.result.declarations[id(node)] = symbol

    def lookup(self, name: str, node=None) -> Symbol:
        symbol = self.symbols.lookup(name)
        if symbol is None:
            raise SemanticError(f"Unknown identifier '{name}'", node.position if node is not None else None)
        if node is not None:
            self.result.bindings[id(node)] = symbol
        return symbol

    def top_level(self, unit: ast.TopLevelUnit) -> None:
        if isinstance(unit, ast.MainProgram):
            kind, return_type = "main", ""
        elif isinstance(unit, ast.FunctionDeclaration):
            kind, return_type = "function", unit.return_type
            require(return_type in PRIMITIVES, f"Invalid return type '{return_type}'", unit)
        else:
            kind, return_type = "procedure", ""

        symbol = Symbol(unit.name, kind, return_type)
        if isinstance(unit, ast.MainProgram):
            self.result.declarations[id(unit)] = symbol
        else:
            self.declare(unit, symbol)
        self.return_kind, self.return_type = kind, return_type
        with self.scope():
            if not isinstance(unit, ast.MainProgram):
                signature = []
                for parameter in unit.parameters:
                    value_type = self.declare_variable(parameter)
                    signature.append((value_type, parameter.by_reference))
                self.signatures[id(symbol)] = tuple(signature)

            for declaration in unit.declarations:
                self.declaration(declaration)
            returns = self.block(unit.body)
            require(kind != "function" or returns,
                    f"Function '{unit.name}' can finish without returning a value", unit)

    def constant(
        self, node: ast.Expression, *, allow_predefined: bool = False
    ) -> int | float | bool | str:
        if isinstance(node, (ast.Integer, ast.Real, ast.String)):
            return node.value
        if isinstance(node, ast.Name):
            symbol = self.lookup(node.name, node)
            require(symbol.kind == "constant" and (
                allow_predefined or id(symbol) in self.user_constants),
                f"'{node.name}' must name an earlier constant definition", node)
            if symbol.value is None:
                raise SemanticError(f"'{node.name}' has no compile-time value", node.position)
            return symbol.value
        if isinstance(node, ast.Unary):
            operand = self.integer_constant(node.operand)
            operation = {"+": operator.pos, "-": operator.neg, "~": operator.invert}[node.op]
            return wrap_integer(operation(operand))
        if isinstance(node, ast.Binary):
            chain = []
            current = node
            while isinstance(current, ast.Binary):
                chain.append(current)
                current = current.left
            value = self.constant(current)
            for operation in reversed(chain):
                right = self.constant(operation.right)
                if type(value) not in (int, float) or type(right) not in (int, float):
                    raise SemanticError("Expected numeric constants", operation.position)
                value = constant_binary(operation.op, value, right, operation)
            return value
        raise SemanticError("Expected a compile-time constant expression", node.position)

    def integer_constant(self, node: ast.Expression) -> int:
        value = self.constant(node)
        if not isinstance(value, int) or isinstance(value, bool):
            raise SemanticError("Expected an integer constant", node.position)
        return value

    def declare_variable(self, node: ast.VariableDeclaration | ast.Parameter) -> ValueType:
        require(node.type_name in PRIMITIVES or node.type_name == "index" and node.mode == "parallel",
                f"Invalid {node.mode} type '{node.type_name}'", node)
        dimensions = []
        for dimension in node.dimensions:
            self.expect(self.expression(dimension), ValueType("int"), "Array dimension", dimension)
            size = self.integer_constant(dimension)
            require(size > 0, "Array dimensions must be positive", dimension)
            dimensions.append(size)
        element_bytes = {"logical": 1, "int": 8, "real": 8, "string": 1, "index": 1}
        require(prod(dimensions) * element_bytes[node.type_name] <= MAXINT,
                f"Array layout for '{node.name}' exceeds the supported size", node)
        symbol = Symbol(node.name, "variable", node.type_name, node.mode)
        self.declare(node, symbol)
        value_type = ValueType(node.type_name, node.mode, tuple(dimensions))
        self.types[id(symbol)] = value_type
        return value_type

    def declaration(self, node: ast.Declaration) -> None:
        if isinstance(node, ast.VariableDeclaration):
            self.declare_variable(node)
        elif isinstance(node, ast.ConstantDeclaration):
            self.expect(self.expression(node.expression), ValueType(node.type_name), "Constant definition", node.expression)
            value = self.constant(node.expression, allow_predefined=node.type_name == "logical")
            symbol = Symbol(node.name, "constant", node.type_name, "scalar", value)
            self.declare(node, symbol)
            self.user_constants.add(id(symbol))
        else:
            association = self.lookup(node.name, node)
            require(self.types.get(id(association)) == ValueType("logical", "parallel"),
                    f"Association '{node.name}' must name a parallel logical field", node)
            key = id(association)
            require(key not in self.associations, f"Duplicate association '{node.name}'", node)
            self.associations.add(key)
            for field in node.fields:
                member = self.lookup(field.name, field)
                require(id(member) not in self.membership,
                        f"Field '{member.name}' already belongs to an association", field)
                declared = self.types.get(id(member))
                require(declared is not None and declared.mode == "parallel"
                        and declared.name in PRIMITIVES,
                        f"Association item '{field.name}' must be a parallel data field", field)
                sizes = []
                for dimension in field.indices:
                    self.expect(self.expression(dimension), ValueType("int"), "Association dimension", dimension)
                    sizes.append(self.integer_constant(dimension))
                require(tuple(sizes) == declared.dimensions,
                        f"Association item '{field.name}' must match its declared dimensions", field)
                self.membership[id(member)] = key

    def association(self, name: str, node=None) -> int:
        symbol = self.lookup(name, node)
        require(id(symbol) in self.associations, f"'{name}' does not name an association", node)
        return id(symbol)

    def storage_associations(self, symbol: Symbol) -> frozenset[int]:
        key = id(symbol)
        if key in self.membership:
            return frozenset({self.membership[key]})
        if key in self.associations:
            return frozenset({key})
        return frozenset()

    @staticmethod
    def expect(info: ExpressionInfo, expected: ValueType, context: str, node: ast.Node) -> None:
        require(info.type == expected, f"{context} expects {expected.mode} {expected.name}, got "
                f"{info.type.mode} {info.type.name} (dimensions {info.type.dimensions})", node)

    def reference(self, node: ast.AssignmentTarget) -> ExpressionInfo:
        symbol = self.lookup(node.name, node)
        if symbol.kind == "constant":
            require(isinstance(node, ast.Name), f"Constant '{node.name}' cannot be subscripted", node)
            return ExpressionInfo(ValueType(symbol.type_name))
        declared = self.types.get(id(symbol))
        if declared is None:
            raise SemanticError(f"'{node.name}' does not name a value", node.position)
        associations = self.storage_associations(symbol)
        mode = declared.mode
        indices = () if isinstance(node, ast.Name) else node.indices
        if isinstance(node, ast.ParallelField):
            require(mode == "parallel", f"'{node.name}' is not a parallel field", node)
        elif mode == "parallel":
            require(bool(indices) and isinstance(indices[0], ast.Name),
                    f"Parallel field '{node.name}' needs '$' or a selected index", node)
            selector = self.lookup(indices[0].name, indices[0])
            selected = self.indices.get(id(selector), self.reduction_indices.get(id(selector)))
            if selected is None:
                raise SemanticError(f"Index '{selector.name}' does not select an entry in this scope", indices[0].position)
            require(bool(associations) and associations <= selected,
                    f"Index '{selector.name}' cannot select field '{node.name}'", indices[0])
            self.result.expression_types[id(indices[0])] = ValueType("index", "parallel")
            indices = indices[1:]
            require(len(indices) == len(declared.dimensions),
                    f"Wrong number of subscripts for '{node.name}'", node)
            mode = "scalar"
            associations = frozenset()

        for index in indices:
            self.expect(self.expression(index), ValueType("int"), "Subscript", index)
        require(not indices or len(indices) == len(declared.dimensions),
                f"Wrong number of subscripts for '{node.name}'", node)
        dimensions = () if indices else declared.dimensions
        return ExpressionInfo(ValueType(declared.name, mode, dimensions), symbol, associations)

    def expression(self, node: ast.Expression) -> ExpressionInfo:
        if isinstance(node, ast.Integer):
            require(-MAXINT - 1 <= node.value <= MAXINT, "Integer literal out of range", node)
            info = ExpressionInfo(ValueType("int"))
        elif isinstance(node, ast.Real):
            info = ExpressionInfo(ValueType("real"))
        elif isinstance(node, ast.String):
            info = ExpressionInfo(ValueType("string"))
        elif isinstance(node, (ast.Name, ast.Subscript, ast.ParallelField)):
            info = self.reference(node)
        elif isinstance(node, ast.FunctionCall):
            info = self.call(node)
        elif isinstance(node, ast.Unary):
            operand = self.expression(node.operand)
            allowed = {"logical"} if node.op == "!" else {"int"} if node.op == "~" else NUMERIC
            require(operand.type.name in allowed and not operand.type.dimensions,
                    f"Invalid operand for '{node.op}'", node)
            info = ExpressionInfo(operand.type, associations=operand.associations)
        elif isinstance(node, ast.Binary):
            info = self.binary(node)
        else:
            raise SemanticError(f"Unsupported expression {type(node).__name__}", node.position)
        self.result.expression_types[id(node)] = info.type
        self.result.expression_associations[id(node)] = info.associations
        return info

    def binary(self, node: ast.Binary) -> ExpressionInfo:
        # The parser builds left-associated chains without recursion.
        # Walk their left spine iteratively so analysis accepts those same chains.
        chain = []
        current = node
        while isinstance(current, ast.Binary):
            chain.append(current)
            current = current.left
        left = self.expression(current)
        for operation in reversed(chain):
            right = self.expression(operation.right)
            left = self.binary_operator(operation.op, left, right, operation)
            self.result.expression_types[id(operation)] = left.type
        return left

    @staticmethod
    def binary_operator(op: str, left: ExpressionInfo, right: ExpressionInfo, node: ast.Binary) -> ExpressionInfo:
        types = {left.type.name, right.type.name}
        require(not left.type.dimensions and not right.type.dimensions,
                f"Operator '{op}' requires element values", node)
        if op in {"&&", "||", "^^"}:
            allowed, result = types == {"logical"}, "logical"
        elif op in {"%", "&", "^", "|"}:
            allowed, result = types == {"int"}, "int"
        elif op in {"==", "!=", "<", "<=", ">", ">="}:
            allowed = types <= NUMERIC or types == {"logical"} and op in {"==", "!="}
            result = "logical"
        else:
            allowed, result = types <= NUMERIC, "real" if "real" in types else "int"
        require(allowed, f"Invalid operands for '{op}'", node)
        mode = "parallel" if "parallel" in {left.type.mode, right.type.mode} else "scalar"
        return ExpressionInfo(ValueType(result, mode), associations=left.associations | right.associations)

    def writable(self, info: ExpressionInfo, node: ast.Node) -> Symbol:
        if info.storage is None:
            raise SemanticError("Expected an assignable variable", node.position)
        require(id(info.storage) not in self.associations,
                f"Association occupancy '{info.storage.name}' is read-only", node)
        require(id(info.storage) not in self.loop_controls,
                f"Cannot modify scalar for control '{info.storage.name}' inside its loop", node)
        return info.storage

    def condition(self, node: ast.Expression, mode: ast.Mode | None = None) -> ExpressionInfo:
        info = self.expression(node)
        self.expect(info, ValueType("logical", mode or info.type.mode), "Condition", node)
        return info

    def call(self, node: ast.FunctionCall | ast.ProcedureCall) -> ExpressionInfo:
        symbol = self.lookup(node.name, node)
        expected_kind = "function" if isinstance(node, ast.FunctionCall) else "procedure"
        require(symbol.kind == expected_kind, f"'{node.name}' is not a {expected_kind}", node)
        signature = self.signatures.get(id(symbol))
        if signature is None:
            return self.builtin(node)
        require(len(node.arguments) == len(signature), f"Wrong number of arguments for '{node.name}'", node)
        references = set()
        for argument, (expected, by_reference) in zip(node.arguments, signature):
            actual = self.expression(argument)
            if by_reference:
                self.expect(actual, expected, f"var parameter of '{node.name}'", argument)
                storage = self.writable(actual, argument)
                require(id(storage) not in references, f"Aliased var arguments to '{node.name}'", argument)
                references.add(id(storage))
            else:
                require(compatible(actual.type, expected),
                        f"Incompatible argument type, mode or dimensions for '{node.name}'", argument)
        return ExpressionInfo(ValueType(symbol.type_name))

    def builtin(self, node: ast.FunctionCall | ast.ProcedureCall) -> ExpressionInfo:
        name, arguments = node.name, node.arguments
        if name in {"open", "close", "read", "readln", "write", "writeln"}:
            return self.stream_call(name, arguments, node)
        if name in {"eof", "eoln"}:
            require(not arguments, f"'{name}' takes no arguments", node)
            return ExpressionInfo(ValueType("logical"))

        arity = 2 if name in {"nthval", "nthdex"} else 1
        require(len(arguments) == arity, f"'{name}' expects {arity} argument(s)", node)
        operand = self.expression(arguments[0])
        value_type = operand.type
        require(not value_type.dimensions, f"'{name}' expects element values", arguments[0])
        if name == "count":
            self.expect(operand, ValueType("logical", "parallel"), "'count'", arguments[0])
            return ExpressionInfo(ValueType("int"))
        if name in {"minval", "maxval", "nthval", "mindex", "maxdex", "nthdex"}:
            require(value_type.mode == "parallel" and value_type.name in {"int", "real", "string"},
                    f"'{name}' expects a parallel int, real, or string", arguments[0])
            if arity == 2:
                self.expect(self.expression(arguments[1]), ValueType("int"), f"Position for '{name}'", arguments[1])
            if name in {"mindex", "maxdex", "nthdex"}:
                return ExpressionInfo(ValueType("index", "parallel"), associations=operand.associations)
            return ExpressionInfo(ValueType(value_type.name))

        expected, result = {
            "abs": (value_type.name, value_type.name),
            "chr": ("int", "string"), "odd": ("int", "logical"), "ord": ("string", "int"),
            "pred": ("string", "string"), "succ": ("string", "string"),
            "round": ("real", "int"), "trunc": ("real", "int"),
            "arctan": ("real", "real"), "cos": ("real", "real"), "exp": ("real", "real"),
            "ln": ("real", "real"), "sin": ("real", "real"), "sqrt": ("real", "real"),
        }[name]
        require((name != "abs" or value_type.name in NUMERIC)
                and compatible(value_type, ValueType(expected, value_type.mode)),
                f"Invalid argument type for '{name}'", arguments[0])
        return ExpressionInfo(ValueType(result, value_type.mode), associations=operand.associations)

    def stream_call(self, name: str, arguments: tuple[ast.Expression, ...],
                    node: ast.FunctionCall | ast.ProcedureCall) -> ExpressionInfo:
        minimum = {"open": 3, "read": 2, "readln": 2}.get(name, 1)
        require(len(arguments) >= minimum and (name not in {"open", "close"} or len(arguments) == minimum),
                f"Wrong number of arguments for '{name}'", node)
        handle = self.expression(arguments[0])
        self.expect(handle, ValueType("int"), f"Handle for '{name}'", arguments[0])
        result = ExpressionInfo(ValueType("logical"))
        if name == "open":
            self.writable(handle, arguments[0])
            for argument in arguments[1:]:
                self.expect(self.expression(argument), ValueType("string"), "'open'", argument)
            return result

        data = arguments[1:]
        if name in {"read", "write"} and data and isinstance(data[0], ast.Name):
            association = self.symbols.lookup(data[0].name)
            if association is not None and id(association) in self.associations:
                self.collective_transfer(name, id(association), data)
                return result
        for argument in data:
            info = self.expression(argument)
            require(info.type.mode == "scalar" and info.type.name in PRIMITIVES
                    and not info.type.dimensions, f"'{name}' expects scalar data arguments", argument)
            if name in {"read", "readln"}:
                self.writable(info, argument)
        return result

    def collective_transfer(self, name: str, association: int, data: tuple[ast.Expression, ...]) -> None:
        self.lookup(data[0].name, data[0])
        require(len(data) > 1, f"Collective '{name}' requires at least one field", data[0])
        if name == "read":
            self.check_structural_change(association, data[0])
        for argument in data[1:]:
            require(isinstance(argument, ast.ParallelField),
                    f"Collective '{name}' expects association fields", argument)
            info = self.expression(argument)
            require(info.associations == {association} and info.storage is not None
                    and self.membership.get(id(info.storage)) == association and not info.type.dimensions,
                    f"'{argument.name}' must select an element of a member field", argument)
            if name == "read":
                self.writable(info, argument)

    def block(self, statements: ast.StatementBlock) -> bool:
        returns = False
        for statement in statements:
            returns = self.statement(statement) or returns
        return returns

    def statement(self, node: ast.Statement) -> bool:
        if isinstance(node, ast.Assignment):
            target = (ast.Name(node.name, position=node.position) if isinstance(node.name, str)
                      else node.name)
            destination = self.expression(target)
            storage = self.writable(destination, target)
            if isinstance(node.name, str):
                self.result.bindings.pop(id(target))
                self.result.expression_types.pop(id(target))
                self.result.bindings[id(node)] = storage
            source = self.expression(node.expression)
            value = source.type
            expected = destination.type
            if expected.mode == "parallel" and expected.name in {"int", "real", "string"}:
                value = ValueType(value.name, "parallel", value.dimensions)
            require(compatible(value, expected) and not expected.dimensions,
                    f"Incompatible assignment to '{target.name}'", node.expression)
            if expected == ValueType("index", "parallel"):
                key = id(storage)
                require(key not in self.indices, f"Cannot overwrite bound index '{target.name}'", target)
                require(isinstance(node.expression, ast.FunctionCall) and len(source.associations) == 1,
                        "Index assignment requires a reduction over one association", node.expression)
                previous = self.reduction_indices.setdefault(key, source.associations)
                require(previous == source.associations,
                        f"Index '{target.name}' cannot change its association", target)
        elif isinstance(node, ast.ProcedureCall):
            self.call(node)
        elif isinstance(node, ast.Return):
            if self.return_kind == "function":
                require(node.expression is not None, "A function must return a value", node)
                require(compatible(self.expression(node.expression).type, ValueType(self.return_type)),
                        "Incompatible function return value", node.expression)
            else:
                require(node.expression is None, "A procedure cannot return a value", node.expression)
            return True
        elif isinstance(node, ast.If):
            condition = self.condition(node.condition)
            require(condition.type.mode == "parallel" or not isinstance(node.alternative, ast.ElseNany),
                    "Scalar if cannot have an elsenany branch", node)
            then_returns = self.block(node.then_body)
            else_returns = self.block(node.alternative.body) if node.alternative else False
            return then_returns and else_returns and (
                condition.type.mode == "scalar" or isinstance(node.alternative, ast.ElseNany)
            )
        elif isinstance(node, ast.Any):
            self.condition(node.condition, "parallel")
            body_returns = self.block(node.body)
            alternative_returns = self.block(node.else_nany.body) if node.else_nany else False
            return body_returns and alternative_returns
        elif isinstance(node, ast.LoopUntil):
            returns = self.block(node.body)
            self.condition(node.condition, "parallel" if node.until_nany else None)
            return returns
        elif isinstance(node, (ast.ScalarWhile, ast.SetScope)):
            self.condition(node.condition, "scalar" if isinstance(node, ast.ScalarWhile) else "parallel")
            self.block(node.body)
        elif isinstance(node, ast.ScalarFor):
            control = self.expression(node.control)
            self.expect(control, ValueType("int"), "Scalar for control", node.control)
            storage = self.writable(control, node.control)
            self.expect(self.expression(node.start), ValueType("int"), "Scalar for initial bound", node.start)
            self.expect(self.expression(node.stop), ValueType("int"), "Scalar for final bound", node.stop)
            previous = self.loop_controls
            self.loop_controls |= {id(storage)}
            try:
                self.block(node.body)
            finally:
                self.loop_controls = previous
        elif isinstance(node, ast.Release):
            association = self.association(node.association, node)
            self.condition(node.condition, "parallel")
            self.check_structural_change(association, node)
        elif isinstance(node, ast.Allocate):
            association = self.association(node.association, node)
            self.check_structural_change(association, node)
            return self.indexed_block(node, frozenset({association}), protects_associations=False)
        elif isinstance(node, (ast.ParallelFor, ast.ParallelWhile, ast.Get, ast.Next)):
            if isinstance(node, ast.Next):
                selection = self.expression(node.field)
                require(selection.type.mode == "parallel" and not selection.type.dimensions,
                        "Next requires a parallel element field", node.field)
            else:
                selection = self.condition(node.condition, "parallel")
            body_returns = self.indexed_block(node, selection.associations, protects_associations=True)
            if isinstance(node, (ast.ParallelFor, ast.Get, ast.Next)) and node.else_nany:
                alternative_returns = self.block(node.else_nany.body)
                return body_returns and alternative_returns
        else:
            raise SemanticError(f"Unsupported statement {type(node).__name__}", node.position)
        return False

    def check_structural_change(self, association: int, node: ast.Node) -> None:
        require(association not in self.traversed, "Cannot modify an association during responder traversal", node)

    def indexed_block(
        self, node: ast.Allocate | ast.ParallelFor | ast.ParallelWhile | ast.Get | ast.Next,
        associations: frozenset[int], *, protects_associations: bool
    ) -> bool:
        selector = self.lookup(node.index_name, node)
        require(self.types.get(id(selector)) == ValueType("index", "parallel"),
                f"'{node.index_name}' must be a declared parallel index", node)
        key = id(selector)
        previous_indices, previous_traversed = self.indices, self.traversed
        self.indices = {**self.indices, key: associations}
        if protects_associations:
            self.traversed |= associations
        try:
            return self.block(node.body)
        finally:
            self.indices, self.traversed = previous_indices, previous_traversed


def constant_binary(op: str, left: int | float, right: int | float,
                    node: ast.Binary | None = None) -> int | float:
    if isinstance(left, float) or isinstance(right, float):
        result = {"+": operator.add, "-": operator.sub}[op](left, right)
        return float("nan") if isnan(result) else result
    if op in {"/", "%"}:
        require(right != 0, "Division or remainder by zero in a constant expression", node)
        quotient = abs(left) // abs(right)
        if (left < 0) != (right < 0):
            quotient = -quotient
        return wrap_integer(quotient if op == "/" else left - quotient * right)
    operation = {"+": operator.add, "-": operator.sub, "*": operator.mul,
                 "&": operator.and_, "^": operator.xor, "|": operator.or_}[op]
    return wrap_integer(operation(left, right))


def wrap_integer(value: int) -> int:
    return ((value + MAXINT + 1) % (1 << 64)) - MAXINT - 1
