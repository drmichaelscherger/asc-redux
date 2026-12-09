"""Recursive-descent parser for ASC v0.2."""

from collections.abc import Callable
from typing import Literal, cast

import ast_nodes as ast
from tokenizer import Token, tokenize


ExpressionParser = Callable[[list[Token], int], tuple[ast.Expression, int]]
TopLevelParser = Callable[[list[Token], int], tuple[ast.TopLevelUnit, int]]

_DECLARATION_STARTS = ("DEFINT", "DEFREAL", "DEFLOG", "DEFSTR", "SCALAR", "PARALLEL", "ASSOCIATE")
_PRIMITIVE_TYPES = ("int", "real", "string", "logical")
_COMPARISONS = ("LT", "GT", "LE", "GE", "EQ", "NE")
_LOGICAL_OPERATORS = ("LOGICAL_AND", "LOGICAL_OR", "LOGICAL_XOR")
_LOGICAL_SPELLINGS = ("<", ">", "<=", ">=", "==", "!=", "&&", "||", "^^")


def _kind(tokens: list[Token], index: int) -> str | None:
    return tokens[index].kind if index < len(tokens) else None


def _expected(tokens: list[Token], index: int, description: str) -> SyntaxError:
    location = f"at index {tokens[index].pos}" if index < len(tokens) else "at end of input"
    return SyntaxError(f"Expected {description} {location}")


def _expect(tokens: list[Token], index: int, kind: str) -> int:
    if _kind(tokens, index) != kind:
        punctuation = {"LPAREN": "(", "RPAREN": ")", "LBRACKET": "[", "RBRACKET": "]",
                       "SEMICOLON": ";", "COMMA": ",", "ASSIGN": "=", "DOLLAR": "$"}
        description = "an identifier" if kind == "IDENT" else repr(punctuation.get(kind, kind.lower()))
        raise _expected(tokens, index, description)
    return index + 1


def _identifier(tokens: list[Token], index: int) -> tuple[str, int]:
    end = _expect(tokens, index, "IDENT")
    return str(tokens[index].value), end


def _operator_chain(
    tokens: list[Token], index: int, operand: ExpressionParser, kinds: tuple[str, ...]
) -> tuple[ast.Expression, int]:
    left, index = operand(tokens, index)
    while _kind(tokens, index) in kinds:
        token = tokens[index]
        right, index = operand(tokens, index + 1)
        if token.kind in _LOGICAL_OPERATORS:
            if not (_can_be_logical(left) and _can_be_logical(right)):
                raise SyntaxError(f"Expected logical operands at index {token.pos}")
        elif _is_logical_expression(left) or _is_logical_expression(right):
            raise SyntaxError(f"Expected value operands at index {token.pos}")
        left = ast.Binary(str(token.value), left, right)
    return left, index


def _is_logical_expression(expression: ast.Expression) -> bool:
    return (
        isinstance(expression, ast.Unary) and expression.op == "!"
        or isinstance(expression, ast.Binary) and expression.op in _LOGICAL_SPELLINGS
    )


def _can_be_logical(expression: ast.Expression) -> bool:
    return isinstance(
        expression, (ast.Name, ast.FunctionCall, ast.Subscript, ast.ParallelField)
    ) or _is_logical_expression(expression)


def _expression_list(
    tokens: list[Token], index: int, parse_item: ExpressionParser
) -> tuple[tuple[ast.Expression, ...], int]:
    item, index = parse_item(tokens, index)
    items = [item]
    while _kind(tokens, index) == "COMMA":
        item, index = parse_item(tokens, index + 1)
        items.append(item)
    return tuple(items), index


# Compilation units and routines


def parse_top_level_unit(tokens: list[Token], index: int) -> tuple[ast.TopLevelUnit, int]:
    kind = _kind(tokens, index)
    if kind == "PROCEDURE":
        return parse_procedure_declaration(tokens, index)
    if kind == "FUNCTION":
        return parse_function_declaration(tokens, index)
    raise _expected(tokens, index, "a top-level unit")


def parse_compilation_unit(
    source: str | bytes, parse_top_level_unit: TopLevelParser = parse_top_level_unit
) -> ast.CompilationUnit:
    """Parse one source file, optionally using a custom top-level parser."""
    tokens = tokenize(source)
    units: list[ast.TopLevelUnit] = []
    has_main = False
    index = 0
    while index < len(tokens):
        if tokens[index].kind not in ("PROCEDURE", "FUNCTION"):
            raise _expected(tokens, index, "a top-level unit")
        unit, next_index = parse_top_level_unit(tokens, index)
        if not index < next_index <= len(tokens):
            raise RuntimeError("Top-level unit parser returned an invalid token index")
        if isinstance(unit, ast.MainProgram):
            if has_main:
                raise SyntaxError(f"Duplicate entry procedure at index {tokens[index].pos}")
            has_main = True
        units.append(unit)
        index = next_index
    if not has_main:
        raise SyntaxError("Expected exactly one 'procedure main()'")
    return ast.CompilationUnit(tuple(units))


def parse_procedure_declaration(
    tokens: list[Token], index: int
) -> tuple[ast.ProcedureDeclaration | ast.MainProgram, int]:
    index = _expect(tokens, index, "PROCEDURE")
    is_entry = _kind(tokens, index) == "MAIN"
    if is_entry:
        name = "main"
        parameters = ()
        index = _expect(tokens, _expect(tokens, index + 1, "LPAREN"), "RPAREN")
    else:
        name, index = _identifier(tokens, index)
        parameters, index = parse_parameter_list(tokens, index)
    declarations, index = parse_declaration_section(tokens, index)
    body, index = parse_statement_block(tokens, index, "ENDPROCEDURE")
    index = _expect(tokens, index, "SEMICOLON")
    if is_entry:
        return ast.MainProgram(name, declarations, body), index
    return ast.ProcedureDeclaration(name, parameters, declarations, body), index


def parse_function_declaration(
    tokens: list[Token], index: int
) -> tuple[ast.FunctionDeclaration, int]:
    name, index = _identifier(tokens, _expect(tokens, index, "FUNCTION"))
    parameters, index = parse_parameter_list(tokens, index)
    return_type, index = parse_scalar_return_type(tokens, _expect(tokens, index, "RETURNS"))
    declarations, index = parse_declaration_section(tokens, index)
    body, index = parse_statement_block(tokens, index, "ENDFUNCTION")
    return ast.FunctionDeclaration(name, parameters, return_type, declarations, body), _expect(tokens, index, "SEMICOLON")


def parse_scalar_return_type(tokens: list[Token], index: int) -> tuple[str, int]:
    return parse_primitive_data_type(tokens, _expect(tokens, index, "SCALAR"))


def parse_program(source: str) -> tuple[list[tuple[str, ast.Expression]], ast.Expression]:
    """Parse the original prototype's let declarations and final expression."""
    tokens = tokenize(source)
    declarations = []
    index = 0
    while _kind(tokens, index) == "IDENT" and tokens[index].value == "let":
        name, index = _identifier(tokens, index + 1)
        initializer, index = parse_additive_expression(tokens, _expect(tokens, index, "ASSIGN"))
        declarations.append((name, _prototype_expression(initializer)))
        index = _expect(tokens, index, "SEMICOLON")
    expression, index = parse_additive_expression(tokens, index)
    if index != len(tokens):
        raise SyntaxError(f"Unexpected token at index {tokens[index].pos}")
    return declarations, _prototype_expression(expression)


# Declarations


def parse_declaration_section(tokens: list[Token], index: int) -> tuple[tuple[ast.Declaration, ...], int]:
    declarations = []
    while _kind(tokens, index) in _DECLARATION_STARTS:
        declaration, index = parse_declaration(tokens, index)
        declarations.append(declaration)
    return tuple(declarations), index


def parse_declaration(tokens: list[Token], index: int) -> tuple[ast.Declaration, int]:
    kind = _kind(tokens, index)
    if kind in ("SCALAR", "PARALLEL"):
        return parse_variable_declaration(tokens, index)
    if kind == "ASSOCIATE":
        return parse_association_declaration(tokens, index)
    return parse_constant_definition(tokens, index)


def parse_primitive_data_type(tokens: list[Token], index: int) -> tuple[str, int]:
    if _kind(tokens, index) == "IDENT" and tokens[index].value in _PRIMITIVE_TYPES:
        return str(tokens[index].value), index + 1
    raise _expected(tokens, index, "a primitive data type")


def parse_data_type(tokens: list[Token], index: int) -> tuple[str, int]:
    if _kind(tokens, index) == "INDEX":
        return "index", index + 1
    return parse_primitive_data_type(tokens, index)


def parse_scalar_dimensions(tokens: list[Token], index: int) -> tuple[tuple[ast.Expression, ...], int]:
    dimensions, index = _expression_list(tokens, _expect(tokens, index, "LBRACKET"), parse_dimension_expression)
    return dimensions, _expect(tokens, index, "RBRACKET")


def parse_parallel_dimensions(tokens: list[Token], index: int) -> tuple[tuple[ast.Expression, ...], int]:
    index = _expect(tokens, _expect(tokens, index, "LBRACKET"), "DOLLAR")
    dimensions: tuple[ast.Expression, ...] = ()
    if _kind(tokens, index) == "COMMA":
        dimensions, index = _expression_list(tokens, index + 1, parse_dimension_expression)
    return dimensions, _expect(tokens, index, "RBRACKET")


def _variable_spec(
    tokens: list[Token], index: int, mode: ast.Mode
) -> tuple[str, str, tuple[ast.Expression, ...], int]:
    index = _expect(tokens, index, mode.upper())
    parse_type = parse_data_type if mode == "parallel" else parse_primitive_data_type
    type_name, index = parse_type(tokens, index)
    name, index = _identifier(tokens, index)
    dimensions: tuple[ast.Expression, ...] = ()
    if mode == "parallel":
        dimensions, index = parse_parallel_dimensions(tokens, index)
    elif _kind(tokens, index) == "LBRACKET":
        dimensions, index = parse_scalar_dimensions(tokens, index)
    return name, type_name, dimensions, index


def parse_scalar_declaration(tokens: list[Token], index: int) -> tuple[ast.VariableDeclaration, int]:
    name, type_name, dimensions, index = _variable_spec(tokens, index, "scalar")
    return ast.VariableDeclaration(name, type_name, "scalar", dimensions), _expect(tokens, index, "SEMICOLON")


def parse_parallel_declaration(tokens: list[Token], index: int) -> tuple[ast.VariableDeclaration, int]:
    name, type_name, dimensions, index = _variable_spec(tokens, index, "parallel")
    return ast.VariableDeclaration(name, type_name, "parallel", dimensions), _expect(tokens, index, "SEMICOLON")


def parse_variable_declaration(tokens: list[Token], index: int) -> tuple[ast.VariableDeclaration, int]:
    if _kind(tokens, index) == "PARALLEL":
        return parse_parallel_declaration(tokens, index)
    return parse_scalar_declaration(tokens, index)


def _parse_parameter(tokens: list[Token], index: int, mode: ast.Mode) -> tuple[ast.Parameter, int]:
    by_reference = _kind(tokens, index) == "VAR"
    name, type_name, dimensions, index = _variable_spec(tokens, index + int(by_reference), mode)
    return ast.Parameter(name, type_name, mode, dimensions, by_reference), index


def parse_scalar_parameter(tokens: list[Token], index: int) -> tuple[ast.Parameter, int]:
    return _parse_parameter(tokens, index, "scalar")


def parse_parallel_parameter(tokens: list[Token], index: int) -> tuple[ast.Parameter, int]:
    return _parse_parameter(tokens, index, "parallel")


def parse_parameter(tokens: list[Token], index: int) -> tuple[ast.Parameter, int]:
    mode_index = index + int(_kind(tokens, index) == "VAR")
    if _kind(tokens, mode_index) == "PARALLEL":
        return parse_parallel_parameter(tokens, index)
    return parse_scalar_parameter(tokens, index)


def parse_parameter_list(tokens: list[Token], index: int) -> tuple[tuple[ast.Parameter, ...], int]:
    index = _expect(tokens, index, "LPAREN")
    parameters = []
    if _kind(tokens, index) != "RPAREN":
        parameter, index = parse_parameter(tokens, index)
        parameters.append(parameter)
        while _kind(tokens, index) == "COMMA":
            parameter, index = parse_parameter(tokens, index + 1)
            parameters.append(parameter)
    return tuple(parameters), _expect(tokens, index, "RPAREN")


def _constant_definition(
    tokens: list[Token], index: int, keyword: str,
    type_name: Literal["int", "real", "logical", "string"], parse_value: ExpressionParser
) -> tuple[ast.ConstantDeclaration, int]:
    index = _expect(tokens, _expect(tokens, index, keyword), "LPAREN")
    name, index = _identifier(tokens, index)
    expression, index = parse_value(tokens, _expect(tokens, index, "COMMA"))
    index = _expect(tokens, index, "RPAREN")
    return ast.ConstantDeclaration(name, type_name, expression), _expect(tokens, index, "SEMICOLON")


def _numeric_definition_value(
    tokens: list[Token], index: int, parse_literal: ExpressionParser
) -> tuple[ast.Expression, int]:
    if _kind(tokens, index) != "IDENT":
        return parse_literal(tokens, index)
    name, index = parse_constant_reference(tokens, index)
    if _kind(tokens, index) not in ("PLUS", "MINUS"):
        raise _expected(tokens, index, "'+' or '-'")
    operator = str(tokens[index].value)
    literal, index = parse_literal(tokens, index + 1)
    return ast.Binary(operator, name, literal), index


def parse_integer_definition_value(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return _numeric_definition_value(tokens, index, parse_integer_constant)


def parse_real_definition_value(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return _numeric_definition_value(tokens, index, parse_real_constant)


def parse_integer_constant_definition(tokens: list[Token], index: int) -> tuple[ast.ConstantDeclaration, int]:
    return _constant_definition(tokens, index, "DEFINT", "int", parse_integer_definition_value)


def parse_real_constant_definition(tokens: list[Token], index: int) -> tuple[ast.ConstantDeclaration, int]:
    return _constant_definition(tokens, index, "DEFREAL", "real", parse_real_definition_value)


def parse_logical_constant_definition(tokens: list[Token], index: int) -> tuple[ast.ConstantDeclaration, int]:
    return _constant_definition(tokens, index, "DEFLOG", "logical", parse_boolean_constant)


def parse_string_constant_definition(tokens: list[Token], index: int) -> tuple[ast.ConstantDeclaration, int]:
    return _constant_definition(tokens, index, "DEFSTR", "string", parse_string_constant)


def parse_constant_definition(tokens: list[Token], index: int) -> tuple[ast.ConstantDeclaration, int]:
    parsers = {
        "DEFINT": parse_integer_constant_definition,
        "DEFREAL": parse_real_constant_definition,
        "DEFLOG": parse_logical_constant_definition,
        "DEFSTR": parse_string_constant_definition
    }
    parser = parsers.get(_kind(tokens, index) or "")
    if parser is None:
        raise _expected(tokens, index, "a declaration")
    return parser(tokens, index)


def parse_parallel_field_reference(tokens: list[Token], index: int) -> tuple[ast.ParallelField, int]:
    name, index = _identifier(tokens, index)
    dimensions, index = parse_parallel_dimensions(tokens, index)
    return ast.ParallelField(name, dimensions), index


def parse_association_declaration(tokens: list[Token], index: int) -> tuple[ast.AssociationDeclaration, int]:
    field, index = parse_parallel_field_reference(tokens, _expect(tokens, index, "ASSOCIATE"))
    fields = [field]
    while _kind(tokens, index) == "COMMA":
        field, index = parse_parallel_field_reference(tokens, index + 1)
        fields.append(field)
    name, index = _identifier(tokens, _expect(tokens, index, "WITH"))
    return ast.AssociationDeclaration(name, tuple(fields)), _expect(tokens, index, "SEMICOLON")


# Statements


def _statements_until(
    tokens: list[Token], index: int, stops: tuple[str, ...]
) -> tuple[ast.StatementBlock, int]:
    statements = []
    while _kind(tokens, index) not in stops:
        if index >= len(tokens):
            raise _expected(tokens, index, " or ".join(repr(stop.lower()) for stop in stops))
        statement, index = parse_statement(tokens, index)
        statements.append(statement)
    return tuple(statements), index


def parse_statement_block(tokens: list[Token], index: int, terminator: str) -> tuple[ast.StatementBlock, int]:
    body, index = _statements_until(tokens, index, (terminator,))
    return body, index + 1


def parse_statement(tokens: list[Token], index: int) -> tuple[ast.Statement, int]:
    parsers = {
        "ALLOCATE": parse_allocate_block, "IF": parse_if_statement, "ANY": parse_any_statement,
        "FOR": parse_loop_statement, "WHILE": parse_loop_statement, "LOOP": parse_loop_statement,
        "GET": parse_get_statement, "NEXT": parse_next_statement, "SETSCOPE": parse_setscope_statement
    }
    return parsers.get(_kind(tokens, index) or "", parse_simple_statement)(tokens, index)


def parse_simple_statement(tokens: list[Token], index: int) -> tuple[ast.Statement, int]:
    kind = _kind(tokens, index)
    if kind == "MAIN" and _kind(tokens, index + 1) == "LPAREN":
        raise SyntaxError(f"The entry procedure cannot be called at index {tokens[index].pos}")
    if kind == "RELEASE":
        return parse_release_statement(tokens, index)
    if kind == "RETURN":
        return parse_return_statement(tokens, index)
    if kind == "IDENT":
        if _kind(tokens, index + 1) == "LPAREN":
            return parse_procedure_call_statement(tokens, index)
        return parse_assignment_statement(tokens, index)
    raise _expected(tokens, index, "a statement")


def parse_assignment_statement(tokens: list[Token], index: int) -> tuple[ast.Assignment, int]:
    target, index = parse_assignment_target(tokens, index)
    value, index = parse_expression(tokens, _expect(tokens, index, "ASSIGN"))
    return ast.Assignment(target.name if isinstance(target, ast.Name) else target, value), _expect(tokens, index, "SEMICOLON")


def parse_assignment(tokens: list[Token], index: int) -> tuple[ast.Assignment, int]:
    return parse_assignment_statement(tokens, index)


def parse_procedure_call_statement(tokens: list[Token], index: int) -> tuple[ast.ProcedureCall, int]:
    name, index = _identifier(tokens, index)
    arguments, index = parse_argument_list(tokens, index)
    return ast.ProcedureCall(name, arguments), _expect(tokens, index, "SEMICOLON")


def parse_return_statement(tokens: list[Token], index: int) -> tuple[ast.Return, int]:
    index = _expect(tokens, index, "RETURN")
    expression = None
    if _kind(tokens, index) != "SEMICOLON":
        expression, index = parse_expression(tokens, index)
    return ast.Return(expression), _expect(tokens, index, "SEMICOLON")


def parse_release_statement(tokens: list[Token], index: int) -> tuple[ast.Release, int]:
    condition, index = parse_conditional_expression(tokens, _expect(tokens, index, "RELEASE"))
    association, index = _identifier(tokens, _expect(tokens, index, "FROM"))
    return ast.Release(condition, association), _expect(tokens, index, "SEMICOLON")


def _index_header(tokens: list[Token], index: int, kind: str) -> tuple[str, int]:
    name, index = _identifier(tokens, _expect(tokens, index, kind))
    return name, _expect(tokens, index, "IN")


def parse_allocate_block(tokens: list[Token], index: int) -> tuple[ast.Allocate, int]:
    name, index = _index_header(tokens, index, "ALLOCATE")
    association, index = _identifier(tokens, index)
    body, index = parse_statement_block(tokens, _expect(tokens, index, "SEMICOLON"), "ENDALLOCATE")
    return ast.Allocate(name, association, body), _expect(tokens, index, "SEMICOLON")


def parse_if_statement(tokens: list[Token], index: int) -> tuple[ast.If, int]:
    condition, index = parse_conditional_expression(tokens, _expect(tokens, index, "IF"))
    index = _expect(tokens, index, "THEN")
    body, index = _statements_until(tokens, index, ("ELSE", "ELSENANY", "ENDIF"))
    alternative = None
    kind = _kind(tokens, index)
    if kind in ("ELSE", "ELSENANY"):
        alternate_body, index = _statements_until(tokens, index + 1, ("ENDIF",))
        alternative = ast.Else(alternate_body) if kind == "ELSE" else ast.ElseNany(alternate_body)
    index = _expect(tokens, index, "ENDIF")
    return ast.If(condition, body, alternative), _expect(tokens, index, "SEMICOLON")


def _body_with_elsenany(
    tokens: list[Token], index: int, end: str
) -> tuple[ast.StatementBlock, ast.ElseNany | None, int]:
    body, index = _statements_until(tokens, index, ("ELSENANY", end))
    alternative = None
    if _kind(tokens, index) == "ELSENANY":
        alternate_body, index = _statements_until(tokens, index + 1, (end,))
        alternative = ast.ElseNany(alternate_body)
    return body, alternative, _expect(tokens, index + 1, "SEMICOLON")


def parse_any_statement(tokens: list[Token], index: int) -> tuple[ast.Any, int]:
    condition, index = parse_conditional_expression(tokens, _expect(tokens, index, "ANY"))
    body, alternative, index = _body_with_elsenany(tokens, index, "ENDANY")
    return ast.Any(condition, body, alternative), index


def parse_loop_statement(tokens: list[Token], index: int) -> tuple[ast.Statement, int]:
    kind = _kind(tokens, index)
    if kind == "LOOP":
        return parse_loop_until_statement(tokens, index)
    if kind == "FOR":
        if _kind(tokens, index + 2) == "IN":
            return parse_parallel_for_statement(tokens, index)
        return parse_scalar_for_statement(tokens, index)
    if kind == "WHILE":
        if _kind(tokens, index + 1) == "LPAREN":
            return parse_scalar_while_statement(tokens, index)
        return parse_parallel_while_statement(tokens, index)
    raise _expected(tokens, index, "a loop statement")


def parse_until_clause(tokens: list[Token], index: int) -> tuple[ast.Expression, bool, int]:
    index = _expect(tokens, index, "UNTIL")
    until_nany = _kind(tokens, index) == "NANY"
    condition, index = parse_expression(tokens, index + int(until_nany))
    return condition, until_nany, index


def parse_loop_until_statement(tokens: list[Token], index: int) -> tuple[ast.LoopUntil, int]:
    body, index = _statements_until(tokens, _expect(tokens, index, "LOOP"), ("UNTIL",))
    condition, until_nany, index = parse_until_clause(tokens, index)
    index = _expect(tokens, index, "ENDLOOP")
    return ast.LoopUntil(body, condition, until_nany), _expect(tokens, index, "SEMICOLON")


def parse_scalar_for_statement(tokens: list[Token], index: int) -> tuple[ast.ScalarFor, int]:
    control, index = parse_scalar_variable(tokens, _expect(tokens, index, "FOR"))
    start, index = parse_expression(tokens, _expect(tokens, index, "ASSIGN"))
    if _kind(tokens, index) not in ("TO", "DOWNTO"):
        raise _expected(tokens, index, "'to' or 'downto'")
    direction = cast(Literal["to", "downto"], tokens[index].value)
    stop, index = parse_expression(tokens, index + 1)
    body, index = parse_statement_block(tokens, _expect(tokens, index, "DO"), "ENDFOR")
    return ast.ScalarFor(control, start, stop, direction, body), _expect(tokens, index, "SEMICOLON")


def parse_scalar_while_statement(tokens: list[Token], index: int) -> tuple[ast.ScalarWhile, int]:
    index = _expect(tokens, _expect(tokens, index, "WHILE"), "LPAREN")
    condition, index = parse_conditional_expression(tokens, index)
    index = _expect(tokens, index, "RPAREN")
    body, index = parse_statement_block(tokens, _expect(tokens, index, "DO"), "ENDWHILE")
    return ast.ScalarWhile(condition, body), _expect(tokens, index, "SEMICOLON")


def parse_parallel_for_statement(tokens: list[Token], index: int) -> tuple[ast.ParallelFor, int]:
    name, index = _index_header(tokens, index, "FOR")
    condition, index = parse_conditional_expression(tokens, index)
    body, alternative, index = _body_with_elsenany(tokens, _expect(tokens, index, "DO"), "ENDFOR")
    return ast.ParallelFor(name, condition, body, alternative), index


def parse_parallel_while_statement(tokens: list[Token], index: int) -> tuple[ast.ParallelWhile, int]:
    name, index = _index_header(tokens, index, "WHILE")
    condition, index = parse_conditional_expression(tokens, index)
    body, index = parse_statement_block(tokens, _expect(tokens, index, "DO"), "ENDWHILE")
    return ast.ParallelWhile(name, condition, body), _expect(tokens, index, "SEMICOLON")


def parse_get_statement(tokens: list[Token], index: int) -> tuple[ast.Get, int]:
    name, index = _index_header(tokens, index, "GET")
    condition, index = parse_conditional_expression(tokens, index)
    body, alternative, index = _body_with_elsenany(tokens, index, "ENDGET")
    return ast.Get(name, condition, body, alternative), index


def parse_next_statement(tokens: list[Token], index: int) -> tuple[ast.Next, int]:
    name, index = _index_header(tokens, index, "NEXT")
    field, index = parse_parallel_variable(tokens, index)
    body, alternative, index = _body_with_elsenany(tokens, index, "ENDNEXT")
    return ast.Next(name, field, body, alternative), index


def parse_setscope_statement(tokens: list[Token], index: int) -> tuple[ast.SetScope, int]:
    condition, index = parse_conditional_expression(tokens, _expect(tokens, index, "SETSCOPE"))
    body, index = parse_statement_block(tokens, index, "ENDSETSCOPE")
    return ast.SetScope(condition, body), _expect(tokens, index, "SEMICOLON")


def parse_writeln(tokens: list[Token], index: int) -> tuple[ast.WriteLn, int]:
    """Parse the original standalone writeln demo."""
    if _kind(tokens, index) != "IDENT" or tokens[index].value != "writeln":
        raise _expected(tokens, index, "'writeln'")
    expression, index = parse_additive_expression(tokens, _expect(tokens, index + 1, "LPAREN"))
    index = _expect(tokens, index, "RPAREN")
    return ast.WriteLn(_prototype_expression(expression)), _expect(tokens, index, "SEMICOLON")


# Expressions


def _prototype_expression(expression: ast.Expression) -> ast.Expression:
    """Lower arithmetic signs to the original prototype emitter's Binary nodes."""
    if isinstance(expression, ast.Unary) and expression.op in ("+", "-"):
        operand = _prototype_expression(expression.operand)
        return ast.Binary("-", ast.Integer(0), operand) if expression.op == "-" else operand
    if isinstance(expression, ast.Binary):
        return ast.Binary(expression.op, _prototype_expression(expression.left),
                          _prototype_expression(expression.right))
    return expression


def parse_integer_constant(tokens: list[Token], index: int) -> tuple[ast.Integer, int]:
    negative = _kind(tokens, index) == "MINUS"
    if _kind(tokens, index) in ("PLUS", "MINUS"):
        index += 1
    end = _expect(tokens, index, "INT")
    value = int(tokens[index].value)
    if not negative and value >= 1 << 63:
        raise SyntaxError(f"Integer literal out of range at index {tokens[index].pos}")
    return ast.Integer(-value if negative else value), end


def parse_integer(tokens: list[Token], index: int) -> tuple[ast.Integer, int]:
    _expect(tokens, index, "INT")
    return parse_integer_constant(tokens, index)


def parse_real_constant(tokens: list[Token], index: int) -> tuple[ast.Real, int]:
    negative = _kind(tokens, index) == "MINUS"
    if _kind(tokens, index) in ("PLUS", "MINUS"):
        index += 1
    end = _expect(tokens, index, "REAL")
    value = float(tokens[index].value)
    return ast.Real(-value if negative else value), end


def parse_string_constant(tokens: list[Token], index: int) -> tuple[ast.String, int]:
    end = _expect(tokens, index, "STRING")
    return ast.String(str(tokens[index].value)), end


def parse_boolean_constant(tokens: list[Token], index: int) -> tuple[ast.Name, int]:
    if _kind(tokens, index) != "IDENT" or tokens[index].value not in ("true", "false"):
        raise _expected(tokens, index, "'true' or 'false'")
    return parse_constant_reference(tokens, index)


def parse_constant_reference(tokens: list[Token], index: int) -> tuple[ast.Name, int]:
    name, index = _identifier(tokens, index)
    return ast.Name(name), index


def parse_scalar_subscripts(tokens: list[Token], index: int) -> tuple[tuple[ast.Expression, ...], int]:
    entries, index = _expression_list(tokens, _expect(tokens, index, "LBRACKET"), parse_expression)
    return entries, _expect(tokens, index, "RBRACKET")


def parse_scalar_variable(tokens: list[Token], index: int) -> tuple[ast.Name | ast.Subscript, int]:
    name, index = _identifier(tokens, index)
    if _kind(tokens, index) == "LBRACKET":
        entries, index = parse_scalar_subscripts(tokens, index)
        return ast.Subscript(name, entries), index
    return ast.Name(name), index


def parse_parallel_variable(tokens: list[Token], index: int) -> tuple[ast.ParallelField, int]:
    name, index = _identifier(tokens, index)
    index = _expect(tokens, _expect(tokens, index, "LBRACKET"), "DOLLAR")
    entries: tuple[ast.Expression, ...] = ()
    if _kind(tokens, index) == "COMMA":
        entries, index = _expression_list(tokens, index + 1, parse_expression)
    return ast.ParallelField(name, entries), _expect(tokens, index, "RBRACKET")


def parse_parallel_element_reference(tokens: list[Token], index: int) -> tuple[ast.Subscript, int]:
    name, index = _identifier(tokens, index)
    index = _expect(tokens, index, "LBRACKET")
    row, index = parse_constant_reference(tokens, index)
    entries: tuple[ast.Expression, ...] = (row,)
    if _kind(tokens, index) == "COMMA":
        subscripts, index = _expression_list(tokens, index + 1, parse_expression)
        entries += subscripts
    return ast.Subscript(name, entries), _expect(tokens, index, "RBRACKET")


def parse_assignment_target(tokens: list[Token], index: int) -> tuple[ast.AssignmentTarget, int]:
    if _kind(tokens, index + 1) == "LBRACKET" and _kind(tokens, index + 2) == "DOLLAR":
        return parse_parallel_variable(tokens, index)
    # The index's type determines whether this is an ordinary subscript or a parallel projection.
    return parse_scalar_variable(tokens, index)


def parse_argument_list(tokens: list[Token], index: int) -> tuple[tuple[ast.Expression, ...], int]:
    index = _expect(tokens, index, "LPAREN")
    if _kind(tokens, index) == "RPAREN":
        return (), index + 1
    arguments, index = _expression_list(tokens, index, parse_expression)
    return arguments, _expect(tokens, index, "RPAREN")


def parse_function_call_expression(tokens: list[Token], index: int) -> tuple[ast.FunctionCall, int]:
    name, index = _identifier(tokens, index)
    arguments, index = parse_argument_list(tokens, index)
    return ast.FunctionCall(name, arguments), index


def parse_value_primary(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    kind = _kind(tokens, index)
    if kind == "INT":
        return parse_integer(tokens, index)
    if kind == "REAL":
        return parse_real_constant(tokens, index)
    if kind == "STRING":
        return parse_string_constant(tokens, index)
    if kind == "IDENT":
        if _kind(tokens, index + 1) == "LPAREN":
            return parse_function_call_expression(tokens, index)
        return parse_assignment_target(tokens, index)
    if kind == "LPAREN":
        expression, index = parse_expression(tokens, index + 1)
        return expression, _expect(tokens, index, "RPAREN")
    raise _expected(tokens, index, "an expression")


def _unary_value(
    tokens: list[Token], index: int, parse_primary: ExpressionParser, allow_real: bool
) -> tuple[ast.Expression, int]:
    operators = []
    while _kind(tokens, index) in ("PLUS", "MINUS", "BITWISE_NOT"):
        operators.append(str(tokens[index].value))
        index += 1

    # The sign nearest a literal participates in its range check and preserves negative zero.
    signed_index = index - 1 if operators and operators[-1] in ("+", "-") else index
    kind = _kind(tokens, index)
    if signed_index != index and (kind == "INT" or (allow_real and kind == "REAL")):
        parse_literal = parse_integer_constant if kind == "INT" else parse_real_constant
        expression, index = parse_literal(tokens, signed_index)
        operators.pop()
    else:
        expression, index = parse_primary(tokens, index)
    if operators and _is_logical_expression(expression):
        raise _expected(tokens, signed_index, "a value operand")
    for operator in reversed(operators):
        expression = ast.Unary(operator, expression)
    return expression, index


def parse_value_unary_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return _unary_value(tokens, index, parse_value_primary, True)


def parse_multiplicative_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return _operator_chain(tokens, index, parse_value_unary_expression, ("MUL", "DIV", "MOD"))


def parse_additive_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return _operator_chain(tokens, index, parse_multiplicative_expression, ("PLUS", "MINUS"))


def parse_bitwise_and_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return _operator_chain(tokens, index, parse_additive_expression, ("BITWISE_AND",))


def parse_bitwise_xor_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return _operator_chain(tokens, index, parse_bitwise_and_expression, ("BITWISE_XOR",))


def parse_bitwise_or_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return _operator_chain(tokens, index, parse_bitwise_xor_expression, ("BITWISE_OR",))


def parse_value_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return parse_bitwise_or_expression(tokens, index)


def _comparison_tail(tokens: list[Token], index: int, left: ast.Expression) -> tuple[ast.Binary, int]:
    if _kind(tokens, index) not in _COMPARISONS:
        raise _expected(tokens, index, "a comparison operator")
    operator = str(tokens[index].value)
    position = tokens[index].pos
    right, index = parse_value_expression(tokens, index + 1)
    if _is_logical_expression(left) or _is_logical_expression(right):
        raise SyntaxError(f"Expected comparison value operands at index {position}")
    return ast.Binary(operator, left, right), index


def parse_comparison_expression(tokens: list[Token], index: int) -> tuple[ast.Binary, int]:
    left, index = parse_value_expression(tokens, index)
    return _comparison_tail(tokens, index, left)


def parse_logical_primary(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    # Names, calls and parenthesized expressions can start either grammar branch.
    left, index = parse_value_expression(tokens, index)
    if _kind(tokens, index) in _COMPARISONS:
        return _comparison_tail(tokens, index, left)
    return left, index


def parse_logical_not_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    start = index
    while _kind(tokens, index) == "LOGICAL_NOT":
        index += 1
    count = index - start
    expression, index = parse_logical_primary(tokens, index)
    if count and not _can_be_logical(expression):
        raise _expected(tokens, start + count, "a logical operand")
    for _ in range(count):
        expression = ast.Unary("!", expression)
    return expression, index


def parse_logical_and_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return _operator_chain(tokens, index, parse_logical_not_expression, ("LOGICAL_AND",))


def parse_logical_xor_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return _operator_chain(tokens, index, parse_logical_and_expression, ("LOGICAL_XOR",))


def parse_logical_or_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return _operator_chain(tokens, index, parse_logical_xor_expression, ("LOGICAL_OR",))


def parse_conditional_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    expression, end = parse_logical_or_expression(tokens, index)
    if not _can_be_logical(expression):
        raise _expected(tokens, index, "a conditional expression")
    return expression, end


def parse_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return parse_logical_or_expression(tokens, index)


def parse_dimension_primary(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    kind = _kind(tokens, index)
    if kind == "IDENT":
        return parse_constant_reference(tokens, index)
    if kind == "LPAREN":
        expression, index = parse_dimension_expression(tokens, index + 1)
        return expression, _expect(tokens, index, "RPAREN")
    return parse_integer(tokens, index)


def parse_dimension_unary_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return _unary_value(tokens, index, parse_dimension_primary, False)


def parse_dimension_multiplicative_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return _operator_chain(tokens, index, parse_dimension_unary_expression, ("MUL", "DIV", "MOD"))


def parse_dimension_additive_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return _operator_chain(tokens, index, parse_dimension_multiplicative_expression, ("PLUS", "MINUS"))


def parse_dimension_bitwise_and_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return _operator_chain(tokens, index, parse_dimension_additive_expression, ("BITWISE_AND",))


def parse_dimension_bitwise_xor_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return _operator_chain(tokens, index, parse_dimension_bitwise_and_expression, ("BITWISE_XOR",))


def parse_dimension_expression(tokens: list[Token], index: int) -> tuple[ast.Expression, int]:
    return _operator_chain(tokens, index, parse_dimension_bitwise_xor_expression, ("BITWISE_OR",))
