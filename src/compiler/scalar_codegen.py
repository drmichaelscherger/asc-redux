"""Lower scalar numeric and logical programs to LLVM IR."""

from math import prod
import struct

import ast_nodes as ast
from diagnostics import SourceError
from semantic import SemanticResult, ValueType


LLVM_TYPES = {"int": "i64", "logical": "i1", "real": "double", "string": "ptr"}
INTEGER_OPS = {"+": "add", "-": "sub", "*": "mul", "&": "and", "^": "xor", "|": "or"}
REAL_OPS = {"+": "fadd", "-": "fsub", "*": "fmul"}
RELATIONS = {"==": "eq", "!=": "ne", "<": "slt", "<=": "sle", ">": "sgt", ">=": "sge"}
REAL_RELATIONS = {"==": "oeq", "!=": "une", "<": "olt", "<=": "ole", ">": "ogt", ">=": "oge"}
REAL_BUILTINS = {"sqrt": "llvm.sqrt.f64", "abs": "llvm.fabs.f64",
                 "sin": "sin", "cos": "cos", "exp": "exp", "ln": "log", "arctan": "atan"}
IO_TYPES = {"i64": 0, "double": 1, "i1": 2, "ptr": 3}


def real_literal(value: float) -> str:
    """Give LLVM the exact binary64 bits, including signed zero and infinity."""
    return "0x" + struct.pack(">d", value).hex().upper()


def llvm_type(value_type: ValueType, node: ast.Node) -> str:
    if value_type.mode == "scalar" and not value_type.dimensions and value_type.name in LLVM_TYPES:
        return LLVM_TYPES[value_type.name]
    raise SourceError(f"CPU scalar code generation does not support {value_type}", node.position)


class ScalarEmitter:
    def __init__(self, checked: SemanticResult) -> None:
        self.checked = checked
        self.referenced_storage = {id(symbol) for symbol in checked.bindings.values()}
        self.routines: dict[str, ast.FunctionDeclaration | ast.ProcedureDeclaration] = {}
        self.strings: list[str] = []
        self.lines: list[str] = []
        self.entry_allocations: list[str] = []
        self.slots: dict[str, tuple[str, str]] = {}
        self.array_dimensions: dict[str, tuple[int, ...]] = {}
        self.block = "entry"
        self.result_type = "i32"

    def emit(self) -> str:
        routines = []
        for unit in self.checked.unit.units:
            if isinstance(unit, (ast.FunctionDeclaration, ast.ProcedureDeclaration)):
                self.routines[unit.name] = unit
            routines.append(self.routine(unit))
        declarations = [
            "declare i64 @asc_scalar_div_i64(i64, i64)",
            "declare i64 @asc_scalar_rem_i64(i64, i64)",
            "declare double @asc_scalar_div_f64(double, double)",
            "declare i64 @asc_checked_subscript(i64, i64)",
            "declare i64 @asc_real_to_i64(double)",
            "declare ptr @asc_scalar_chr(i64)",
            "declare i64 @asc_scalar_ord(ptr)",
            "declare i32 @asc_stream_open(ptr, ptr, ptr)",
            "declare i32 @asc_stream_close(i64)",
            "declare i32 @asc_stream_inquiry(i32)",
            "declare i32 @asc_stream_write(i64, i32, i64, ptr)",
            "declare i32 @asc_stream_read(i64, i32, i64, ptr)",
            "declare double @llvm.roundeven.f64(double)",
            *(f"declare double @{name}(double)" for name in REAL_BUILTINS.values()),
            "declare i64 @llvm.abs.i64(i64, i1 immarg)",
            "declare void @llvm.memcpy.p0.p0.i64(ptr, ptr, i64, i1 immarg)",
        ]
        return "\n\n".join(["\n".join(declarations), *self.strings, *routines]) + "\n"

    def instruction(self, code: str) -> str:
        result = f"%t{len(self.lines)}"
        self.lines.append(f"  {result} = {code}")
        return result

    def start_block(self, label: str) -> None:
        self.block = label
        self.lines.append(f"{label}:")

    def slot(self, name: str, kind: str, dimensions: tuple[int, ...] = ()) -> str:
        allocation_type = kind
        if dimensions:
            self.array_dimensions[name] = dimensions
            allocation_type = f"[{prod(dimensions)} x {kind}]"
        address = self.instruction(f"alloca {allocation_type}")
        self.slots[name] = (kind, address)
        return address

    def address(self, target: str | ast.Name | ast.Subscript) -> tuple[str, str]:
        name = target if isinstance(target, str) else target.name
        kind, base = self.slots[name]
        if not isinstance(target, ast.Subscript):
            return kind, base

        dimensions = self.array_dimensions[name]
        offset = self.subscript_offset(target.indices, dimensions)
        return kind, self.instruction(f"getelementptr {kind}, ptr {base}, i64 {offset}")

    def subscript_offset(self, indices: tuple[ast.Expression, ...], dimensions: tuple[int, ...]) -> str:
        offset = "0"
        for index, length in zip(indices, dimensions):
            subscript = self.expression(index)
            checked = self.instruction(f"call i64 @asc_checked_subscript(i64 {subscript}, i64 {length})")
            if offset == "0":
                offset = checked
            else:
                row = self.instruction(f"mul i64 {offset}, {length}")
                offset = self.instruction(f"add i64 {row}, {checked}")
        return offset

    def routine(self, unit: ast.TopLevelUnit) -> str:
        self.lines = []
        self.entry_allocations = []
        self.slots = {}
        self.array_dimensions = {}
        if isinstance(unit, ast.MainProgram):
            self.result_type, name, parameters = "i32", "main", ()
        else:
            self.result_type = (
                llvm_type(ValueType(unit.return_type), unit) if isinstance(unit, ast.FunctionDeclaration) else "void"
            )
            name, parameters = f"asc.fn.{unit.name}", unit.parameters

        signature = []
        for index, parameter in enumerate(parameters):
            kind = self.parameter_kind(parameter)
            signature.append(f"{'ptr' if parameter.by_reference else kind} %arg{index}")
        linkage = "" if isinstance(unit, ast.MainProgram) else "internal "
        self.lines.append(f"define {linkage}{self.result_type} @{name}({', '.join(signature)}) {{")
        self.start_block("entry")
        self.start_routine(unit)
        for index, parameter in enumerate(parameters):
            argument = f"%arg{index}"
            self.bind_parameter(parameter, argument)
        for declaration in unit.declarations:
            if not isinstance(declaration, ast.VariableDeclaration):
                continue
            symbol = self.checked.declarations[id(declaration)]
            storage = self.checked.storage_types[id(symbol)]
            if storage.mode == "scalar" and id(symbol) not in self.referenced_storage:
                continue
            self.bind_storage(declaration, storage)

        if not self.statements(unit.body):
            self.finish_routine()
            terminator = {"i32": "ret i32 0", "void": "ret void"}.get(self.result_type, "unreachable")
            self.lines.append(f"  {terminator}")
        return "\n".join([*self.lines[:2], *self.entry_allocations, *self.lines[2:], "}"])

    def start_routine(self, unit: ast.TopLevelUnit) -> None:
        pass

    def finish_routine(self) -> None:
        pass

    def parameter_kind(self, parameter: ast.Parameter) -> str:
        if parameter.dimensions:
            return "ptr"
        return llvm_type(ValueType(parameter.type_name, parameter.mode), parameter)

    def parameter_dimensions(self, parameter: ast.Parameter) -> tuple[int, ...]:
        symbol = self.checked.declarations[id(parameter)]
        return self.checked.storage_types[id(symbol)].dimensions

    def bind_parameter(self, parameter: ast.Parameter, argument: str) -> None:
        dimensions = self.parameter_dimensions(parameter)
        kind = LLVM_TYPES[parameter.type_name]
        if dimensions:
            self.array_dimensions[parameter.name] = dimensions
        if parameter.by_reference or dimensions:
            self.slots[parameter.name] = (kind, argument)
        else:
            address = self.slot(parameter.name, kind)
            self.lines.append(f"  store {kind} {argument}, ptr {address}")

    def bind_storage(self, declaration: ast.VariableDeclaration, storage: ValueType) -> None:
        element_type = llvm_type(ValueType(storage.name, storage.mode), declaration)
        self.slot(declaration.name, element_type, storage.dimensions)

    def statements(self, statements: ast.StatementBlock) -> bool:
        """Emit a statement block and report whether its final block is terminated."""
        for statement in statements:
            match statement:
                case ast.Assignment((str() | ast.Name() | ast.Subscript()) as target, expression):
                    kind, address = self.address(target)
                    value = self.converted_expression(expression, kind)
                    self.lines.append(f"  store {kind} {value}, ptr {address}")
                case ast.ProcedureCall(name, arguments) if name in self.routines:
                    call = self.routine_call(name, arguments, "void")
                    self.lines.append(f"  {call}")
                case ast.Return(None):
                    terminator = "ret void" if self.result_type == "void" else "ret i32 0"
                    self.finish_routine()
                    self.lines.append(f"  {terminator}")
                    return True
                case ast.Return(expression):
                    value = self.converted_expression(expression, self.result_type)
                    self.finish_routine()
                    self.lines.append(f"  ret {self.result_type} {value}")
                    return True
                case ast.If(condition, then_body, alternative) if (
                    alternative is None or isinstance(alternative, ast.Else)
                ):
                    test = self.expression(condition)
                    number = len(self.lines)
                    yes, no, done = (f"if.{part}{number}" for part in ("yes", "no", "done"))
                    self.lines.append(f"  br i1 {test}, label %{yes}, label %{no}")
                    self.start_block(yes)
                    then_returns = self.statements(then_body)
                    if not then_returns:
                        self.lines.append(f"  br label %{done}")
                    self.start_block(no)
                    else_returns = alternative is not None and self.statements(alternative.body)
                    if not else_returns:
                        self.lines.append(f"  br label %{done}")
                    if then_returns and else_returns:
                        return True
                    self.start_block(done)
                case ast.ScalarFor() as loop:
                    self.scalar_for(loop)
                case ast.ScalarWhile(condition, body):
                    self.scalar_while(condition, body)
                case ast.LoopUntil(body, condition, False):
                    if self.scalar_until(body, condition):
                        return True
                case _:
                    raise SourceError(
                        f"CPU scalar code generation does not support {type(statement).__name__}",
                        statement.position,
                    )
        return False

    def scalar_for(self, loop: ast.ScalarFor) -> None:
        if not isinstance(loop.control, ast.Name):
            raise SourceError("CPU scalar for-loop control must be a plain variable", loop.control.position)
        start = self.expression(loop.start)
        stop = self.expression(loop.stop)
        _, address = self.slots[loop.control.name]
        comparison, step = ("sle", 1) if loop.direction == "to" else ("sge", -1)
        number = len(self.lines)
        first, body, advance, done = (
            f"for.{part}{number}" for part in ("first", "body", "advance", "done")
        )
        in_range = self.instruction(f"icmp {comparison} i64 {start}, {stop}")
        self.lines.append(f"  br i1 {in_range}, label %{first}, label %{done}")
        self.start_block(first)
        self.lines.append(f"  store i64 {start}, ptr {address}")
        self.lines.append(f"  br label %{body}")
        self.start_block(body)
        if not self.statements(loop.body):
            current = self.instruction(f"load i64, ptr {address}")
            # Exit at the inclusive bound before stepping, including at either integer limit.
            last = self.instruction(f"icmp eq i64 {current}, {stop}")
            self.lines.append(f"  br i1 {last}, label %{done}, label %{advance}")
            self.start_block(advance)
            next_value = self.instruction(f"add i64 {current}, {step}")
            self.lines.append(f"  store i64 {next_value}, ptr {address}")
            self.lines.append(f"  br label %{body}")
        self.start_block(done)

    def scalar_while(self, condition: ast.Expression, statements: ast.StatementBlock) -> None:
        number = len(self.lines)
        check, body, done = (f"while.{part}{number}" for part in ("check", "body", "done"))
        self.lines.append(f"  br label %{check}")
        self.start_block(check)
        test = self.expression(condition)
        self.lines.append(f"  br i1 {test}, label %{body}, label %{done}")
        self.start_block(body)
        if not self.statements(statements):
            self.lines.append(f"  br label %{check}")
        self.start_block(done)

    def scalar_until(self, statements: ast.StatementBlock, condition: ast.Expression) -> bool:
        number = len(self.lines)
        body, done = (f"until.{part}{number}" for part in ("body", "done"))
        self.lines.append(f"  br label %{body}")
        self.start_block(body)
        if self.statements(statements):
            return True
        test = self.expression(condition)
        self.lines.append(f"  br i1 {test}, label %{done}, label %{body}")
        self.start_block(done)
        return False

    def expression_kind(self, expression: ast.Expression) -> str:
        return llvm_type(self.checked.expression_types[id(expression)], expression)

    def converted_expression(self, expression: ast.Expression, kind: str) -> str:
        value = self.expression(expression)
        source_kind = self.expression_kind(expression)
        if kind == "double" and source_kind == "i64":
            return self.instruction(f"sitofp i64 {value} to double")
        return value

    def canonical_real(self, value: str) -> str:
        unordered = self.instruction(f"fcmp uno double {value}, {value}")
        return self.instruction(f"select i1 {unordered}, double 0x7FF8000000000000, double {value}")

    def expression(self, expression: ast.Expression) -> str:
        kind = self.expression_kind(expression)
        match expression:
            case ast.Integer(value):
                return str(value)
            case ast.Real(value):
                return real_literal(value)
            case ast.String(value):
                return self.string_literal(value)
            case ast.Name(name):
                symbol = self.checked.bindings[id(expression)]
                if symbol.kind == "constant":
                    if kind == "double":
                        return real_literal(symbol.value)
                    if kind == "ptr":
                        return self.string_literal(symbol.value)
                    return str(int(symbol.value))
                _, address = self.slots[name]
                return self.instruction(f"load {kind}, ptr {address}")
            case ast.Subscript():
                _, address = self.address(expression)
                return self.instruction(f"load {kind}, ptr {address}")
            case ast.Unary(op, operand):
                value = self.expression(operand)
                if op == "+":
                    return value
                if kind == "double":
                    return self.canonical_real(self.instruction(f"fneg double {value}"))
                code = {"-": f"sub i64 0, {value}", "~": f"xor i64 {value}, -1",
                        "!": f"xor i1 {value}, true"}
                return self.instruction(code[op])
            case ast.Binary("&&" | "||" as op, left, right):
                return self.short_circuit(op, left, right)
            case ast.Binary(op, left, right) if any(
                self.checked.expression_types[id(operand)].name == "real" for operand in (left, right)
            ):
                lhs = self.converted_expression(left, "double")
                rhs = self.converted_expression(right, "double")
                if op in REAL_RELATIONS:
                    return self.instruction(f"fcmp {REAL_RELATIONS[op]} double {lhs}, {rhs}")
                if op == "/":
                    return self.instruction(f"call double @asc_scalar_div_f64(double {lhs}, double {rhs})")
                return self.canonical_real(self.instruction(f"{REAL_OPS[op]} double {lhs}, {rhs}"))
            case ast.Binary(op, left, right):
                lhs = self.expression(left)
                rhs = self.expression(right)
                if op in RELATIONS:
                    operand_kind = self.expression_kind(left)
                    return self.instruction(f"icmp {RELATIONS[op]} {operand_kind} {lhs}, {rhs}")
                if op in {"/", "%"}:
                    name = "div" if op == "/" else "rem"
                    return self.instruction(f"call i64 @asc_scalar_{name}_i64(i64 {lhs}, i64 {rhs})")
                opcode = "xor" if op == "^^" else INTEGER_OPS[op]
                return self.instruction(f"{opcode} {kind} {lhs}, {rhs}")
            case ast.FunctionCall("open", (target, path, mode)):
                _, address = self.address(target)
                filename = self.expression(path)
                access = self.expression(mode)
                return self.io_status(f"@asc_stream_open(ptr {address}, ptr {filename}, ptr {access})")
            case ast.FunctionCall("close", (handle,)):
                stream = self.expression(handle)
                return self.io_status(f"@asc_stream_close(i64 {stream})")
            case ast.FunctionCall("eof" | "eoln" as name, ()):
                return self.io_status(f"@asc_stream_inquiry(i32 {int(name == 'eoln')})")
            case ast.FunctionCall("read" | "readln" | "write" | "writeln" as name, (handle, *data)):
                return self.stream_transfer(name, handle, data)
            case ast.FunctionCall(name, (value,)) if kind == "double" and name in REAL_BUILTINS:
                operand = self.converted_expression(value, "double")
                return self.canonical_real(self.instruction(f"call double @{REAL_BUILTINS[name]}(double {operand})"))
            case ast.FunctionCall("round" | "trunc" as name, (value,)):
                operand = self.converted_expression(value, "double")
                if name == "round":
                    operand = self.instruction(f"call double @llvm.roundeven.f64(double {operand})")
                return self.instruction(f"call i64 @asc_real_to_i64(double {operand})")
            case ast.FunctionCall("chr", (value,)):
                operand = self.expression(value)
                return self.instruction(f"call ptr @asc_scalar_chr(i64 {operand})")
            case ast.FunctionCall("abs", (value,)):
                operand = self.expression(value)
                return self.instruction(f"call i64 @llvm.abs.i64(i64 {operand}, i1 false)")
            case ast.FunctionCall("odd", (value,)):
                operand = self.expression(value)
                return self.instruction(f"trunc i64 {operand} to i1")
            case ast.FunctionCall("ord" | "pred" | "succ" as name, (value,)):
                operand = self.expression(value)
                code = self.instruction(f"call i64 @asc_scalar_ord(ptr {operand})")
                if name == "ord":
                    return code
                adjusted = self.instruction(f"add i64 {code}, {1 if name == 'succ' else -1}")
                return self.instruction(f"call ptr @asc_scalar_chr(i64 {adjusted})")
            case ast.FunctionCall(name, arguments) if name in self.routines:
                return self.instruction(self.routine_call(name, arguments, kind))
            case _:
                raise SourceError(
                    f"CPU scalar code generation does not support {type(expression).__name__}",
                    expression.position,
                )

    def routine_call(self, name: str, arguments: tuple[ast.Expression, ...], result_type: str) -> str:
        values = []
        for parameter, argument in zip(self.routines[name].parameters, arguments):
            values.append(self.call_argument(parameter, argument))
        return f"call {result_type} @asc.fn.{name}({', '.join(values)})"

    def call_argument(self, parameter: ast.Parameter, argument: ast.Expression) -> str:
        dimensions = self.parameter_dimensions(parameter)
        if parameter.by_reference or dimensions:
            if not isinstance(argument, (ast.Name, ast.Subscript)):
                raise SourceError("CPU scalar array and var arguments require addressable storage",
                                  argument.position)
            source_kind, address = self.address(argument)
            if not parameter.by_reference:
                # Capture the value before evaluating any later arguments.
                address = self.copy_array(source_kind, address, LLVM_TYPES[parameter.type_name], prod(dimensions))
            return f"ptr {address}"
        kind = self.parameter_kind(parameter)
        return f"{kind} {self.converted_expression(argument, kind)}"

    def copy_array(self, source_kind: str, source: str, kind: str, count: int) -> str:
        layout = f"[{count} x {kind}]"
        target = self.entry_slot(layout)
        if source_kind == kind:
            size = f"ptrtoint (ptr getelementptr ({layout}, ptr null, i64 1) to i64)"
            self.lines.append(
                f"  call void @llvm.memcpy.p0.p0.i64(ptr {target}, ptr {source}, i64 {size}, i1 false)"
            )
        else:
            def copy_element(index):
                source_element = self.instruction(f"getelementptr i64, ptr {source}, i64 {index}")
                value = self.instruction(f"load i64, ptr {source_element}")
                converted = self.instruction(f"sitofp i64 {value} to double")
                target_element = self.instruction(f"getelementptr double, ptr {target}, i64 {index}")
                self.lines.append(f"  store double {converted}, ptr {target_element}")

            self.each_array_element(count, copy_element)
        return target

    def each_array_element(self, count: int, body) -> None:
        cursor = self.entry_slot("i64")
        number = len(self.lines)
        loop, done = f"array.copy{number}", f"array.done{number}"
        self.lines.extend([f"  store i64 0, ptr {cursor}", f"  br label %{loop}"])
        self.start_block(loop)
        index = self.instruction(f"load i64, ptr {cursor}")
        body(index)
        next_index = self.instruction(f"add i64 {index}, 1")
        self.lines.append(f"  store i64 {next_index}, ptr {cursor}")
        more = self.instruction(f"icmp ult i64 {next_index}, {count}")
        self.lines.append(f"  br i1 {more}, label %{loop}, label %{done}")
        self.start_block(done)

    def io_status(self, call: str) -> str:
        status = self.instruction(f"call i32 {call}")
        return self.instruction(f"icmp ne i32 {status}, 0")

    def entry_slot(self, kind: str) -> str:
        address = f"%io{len(self.entry_allocations)}"
        self.entry_allocations.append(f"  {address} = alloca {kind}")
        return address

    def stream_transfer(self, name: str, handle: ast.Expression, data: list[ast.Expression]) -> str:
        stream = self.expression(handle)
        reading = name.startswith("read")
        operation = "read" if reading else "write"
        line = int(name.endswith("ln"))
        items = self.entry_slot(f"[{len(data)} x {{ i32, ptr }}]") if data else "null"
        for index, argument in enumerate(data):
            if reading:
                kind, address = self.address(argument)
            else:
                kind = llvm_type(self.checked.expression_types[id(argument)], argument)
                value = self.expression(argument)
                address = self.entry_slot(kind)
                self.lines.append(f"  store {kind} {value}, ptr {address}")
            self.store_io_item(items, index, kind, address)
        return self.io_status(f"@asc_stream_{operation}(i64 {stream}, i32 {line}, i64 {len(data)}, ptr {items})")

    def store_io_item(self, items: str, index: int, kind: str, address: str) -> None:
        item_kind = self.instruction(f"getelementptr {{ i32, ptr }}, ptr {items}, i64 {index}, i32 0")
        item_address = self.instruction(f"getelementptr {{ i32, ptr }}, ptr {items}, i64 {index}, i32 1")
        self.lines.append(f"  store i32 {IO_TYPES[kind]}, ptr {item_kind}")
        self.lines.append(f"  store ptr {address}, ptr {item_address}")

    def short_circuit(self, op: str, left: ast.Expression, right: ast.Expression) -> str:
        lhs = self.expression(left)
        lhs_block = self.block
        number = len(self.lines)
        rhs_label, merge = f"logic.rhs{number}", f"logic.end{number}"
        and_op = op == "&&"
        yes, no = (rhs_label, merge) if and_op else (merge, rhs_label)
        self.lines.append(f"  br i1 {lhs}, label %{yes}, label %{no}")
        self.start_block(rhs_label)
        rhs = self.expression(right)
        rhs_block = self.block
        self.lines.append(f"  br label %{merge}")
        self.start_block(merge)
        return self.instruction(f"phi i1 [ {int(not and_op)}, %{lhs_block} ], [ {rhs}, %{rhs_block} ]")

    def string_literal(self, value: str) -> str:
        data = value.encode("utf-8")
        encoded = "".join(f"\\{byte:02X}" for byte in data)
        name = f"@asc.string.{len(self.strings)}"
        layout = f"{{ i64, [{len(data)} x i8] }}"
        self.strings.append(
            f'{name} = private unnamed_addr constant {layout} '
            f'{{ i64 {len(data)}, [{len(data)} x i8] c"{encoded}" }}'
        )
        return name
