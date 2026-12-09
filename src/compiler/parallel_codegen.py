"""Lower CPU associative operations using runtime fields and responder sets."""

from math import prod

import ast_nodes as ast
from diagnostics import SourceError
from scalar_codegen import IO_TYPES, LLVM_TYPES, ScalarEmitter
from semantic import SemanticResult, ValueType


RUNTIME = {
    "asc_start_cpu": ("ptr", ""),
    "asc_new_cpu_field": ("ptr", "ptr"),
    "asc_new_field_array": ("void", "ptr, ptr, i64"),
    "asc_finalize": ("void", "ptr"),
    "asc_field_checkpoint": ("ptr", "ptr"),
    "asc_restore_fields": ("void", "ptr, ptr"),
    "asc_mask_checkpoint": ("ptr", "ptr"),
    "asc_unwind_masks": ("void", "ptr, ptr"),
    "asc_new_association": ("i64", "ptr"),
    "asc_drop_association": ("void", "ptr, i64"),
    "asc_restore_responders": ("void", "ptr"),
    "asc_remove_responder": ("void", "ptr, i64"),
    "asc_allocate_association_row": ("i64", "ptr, i64"),
    "asc_release_responders": ("void", "ptr"),
    "asc_save_responders": ("void", "ptr"),
    "asc_restore_cpu_mask": ("void", "ptr"),
    "asc_complement_responders": ("void", "ptr"),
    "asc_save_nonresponders": ("void", "ptr"),
    "asc_compare_scalar_i64": ("void", "ptr, ptr, i64, i32"),
    "asc_assign_i64": ("void", "ptr, ptr, ptr"),
    "asc_broadcast_i64": ("void", "ptr, ptr, i64"),
    "asc_read_association_occupancy": ("void", "ptr, ptr, i64"),
    "asc_mask_association": ("void", "ptr, i64"),
    "asc_load_index_i64": ("i64", "ptr, ptr, i64"),
    "asc_store_index_i64": ("void", "ptr, ptr, i64, i64"),
    "asc_next_active": ("i64", "ptr, i64"),
    "asc_get_responder": ("i64", "ptr"),
    "asc_take_responder": ("i64", "ptr"),
    "asc_take_logical_responder": ("i64", "ptr, ptr"),
    "asc_cpu_element_address": ("ptr", "ptr, ptr, i64, i32"),
    "asc_count_responders": ("i64", "ptr"),
    "asc_any_responders": ("i32", "ptr"),
    "asc_parallel_string": ("ptr", "i64"),
    "asc_reduce_i64": ("i64", "ptr, ptr, i32, i64"),
    "asc_reduce_f64": ("double", "ptr, ptr, i32, i64"),
    "asc_reduce_string_pointer": ("ptr", "ptr, ptr, i32, i64"),
    "asc_reduce_index_i64": ("i64", "ptr, ptr, i32, i64"),
    "asc_reduce_index_f64": ("i64", "ptr, ptr, i32, i64"),
    "asc_reduce_index_pointer": ("i64", "ptr, ptr, i32, i64"),
    "asc_collective_read_association": ("i32", "ptr, i64, i64, ptr, i64"),
    "asc_collective_write_association": ("i32", "ptr, i64, i64, ptr, i64"),
}


class ParallelEmitter(ScalarEmitter):
    def __init__(self, checked: SemanticResult) -> None:
        super().__init__(checked)
        associations = [
            declaration
            for unit in checked.unit.units
            for declaration in unit.declarations
            if isinstance(declaration, ast.AssociationDeclaration)
        ]
        self.association_ids = {
            id(checked.bindings[id(declaration)]): number
            for number, declaration in enumerate(associations, 1)
        }
        self.fields: dict[str, tuple[str, str, tuple[int, ...]]] = {}
        self.indices: dict[str, str] = {}
        self.operands: dict[int, str] = {}
        self.prologue_fields: list[str] = []

    def emit(self) -> str:
        declarations = [f"declare {result} @{name}({args})" for name, (result, args) in RUNTIME.items()]
        context = "@asc.context = internal global ptr null"
        return "\n".join([context, *declarations, "", super().emit()])

    def runtime(self, name: str, *args: str) -> str:
        result, _ = RUNTIME[name]
        call = f"call {result} @{name}({', '.join(args)})"
        if result == "void":
            self.lines.append(f"  {call}")
            return ""
        return self.instruction(call)

    def context_call(self, name: str, *args: str) -> str:
        return self.runtime(name, "ptr %ctx", *args)

    def start_routine(self, unit: ast.TopLevelUnit) -> None:
        self.fields = {}
        self.occupancy_fields: dict[str, str] = {}
        self.associations: dict[str, str] = {}
        self.association_handles: dict[int, str] = {}
        self.indices = {}
        self.index_slots: dict[str, str] = {}
        self.operands = {}
        self.prologue_fields = []
        self.main = isinstance(unit, ast.MainProgram)
        if self.main:
            self.entry_allocations.extend([
                "  %ctx = call ptr @asc_start_cpu()",
                "  store ptr %ctx, ptr @asc.context",
            ])
        else:
            self.entry_allocations.extend([
                "  %ctx = load ptr, ptr @asc.context",
                "  %fields.base = call ptr @asc_field_checkpoint(ptr %ctx)",
                "  %masks.base = call ptr @asc_mask_checkpoint(ptr %ctx)",
            ])

        for declaration in unit.declarations:
            if isinstance(declaration, ast.AssociationDeclaration):
                key = id(self.checked.bindings[id(declaration)])
                handle = f"%association{self.association_ids[key]}"
                self.entry_allocations.append(f"  {handle} = call i64 @asc_new_association(ptr %ctx)")
                self.associations[declaration.name] = handle
                self.association_handles[key] = handle

    def finish_routine(self) -> None:
        if self.main:
            self.context_call("asc_finalize")
        else:
            for handle in self.associations.values():
                self.context_call("asc_drop_association", f"i64 {handle}")
            self.context_call("asc_unwind_masks", "ptr %masks.base")
            self.context_call("asc_restore_fields", "ptr %fields.base")

    def new_field(self) -> str:
        field = f"%field{len(self.prologue_fields)}"
        self.prologue_fields.append(field)
        self.entry_allocations.append(f"  {field} = call ptr @asc_new_cpu_field(ptr %ctx)")
        return field

    def parameter_kind(self, parameter: ast.Parameter) -> str:
        if parameter.mode == "parallel":
            return "ptr"
        return super().parameter_kind(parameter)

    def bind_parameter(self, parameter: ast.Parameter, argument: str) -> None:
        if parameter.mode != "parallel":
            super().bind_parameter(parameter, argument)
            return
        dimensions = self.parameter_dimensions(parameter)
        self.fields[parameter.name] = LLVM_TYPES[parameter.type_name], argument, dimensions

    def call_argument(self, parameter: ast.Parameter, argument: ast.Expression) -> str:
        if parameter.mode != "parallel":
            if (parameter.by_reference and isinstance(argument, ast.Subscript)
                    and argument.name in self.fields):
                kind, field = self.field_address(argument)
                row = self.index_row(argument.indices[0].name)
                address = self.context_call(
                    "asc_cpu_element_address", f"ptr {field}", f"i64 {row}", f"i32 {IO_TYPES[kind]}"
                )
                return f"ptr {address}"
            return super().call_argument(parameter, argument)
        actual = self.checked.expression_types[id(argument)]
        kind = LLVM_TYPES[parameter.type_name]
        if actual.dimensions:
            source_kind, source, dimensions = self.fields[argument.name]
            field = source
            if not parameter.by_reference:
                count = prod(dimensions)
                field = self.new_field_array(count)

                def copy_component(index):
                    src = self.field_component(source, index)
                    dst = self.field_component(field, index)
                    self.copy_field(src, source_kind, dst, kind)

                self.each_array_element(count, copy_component)
        elif parameter.by_reference:
            _, field = self.field_address(argument)
        else:
            source = self.parallel_expression(argument)
            field = self.new_field()
            self.copy_field(source, LLVM_TYPES[actual.name], field, kind)
        return f"ptr {field}"

    def new_field_array(self, count: int) -> str:
        field = self.entry_slot(f"[{count} x ptr]")
        self.entry_allocations.append(
            f"  call void @asc_new_field_array(ptr %ctx, ptr {field}, i64 {count})"
        )
        return field

    def bind_storage(self, declaration: ast.VariableDeclaration, storage: ValueType) -> None:
        if storage.mode == "scalar":
            super().bind_storage(declaration, storage)
        elif storage.name == "index":
            slot = self.entry_slot("i64")
            self.entry_allocations.append(f"  store i64 -1, ptr {slot}")
            self.index_slots[declaration.name] = slot
        elif id(self.checked.declarations[id(declaration)]) not in self.association_ids:
            kind = LLVM_TYPES[storage.name]
            if storage.dimensions:
                field = self.new_field_array(prod(storage.dimensions))
            else:
                field = self.new_field()
            self.fields[declaration.name] = kind, field, storage.dimensions

    def index_row(self, name: str) -> str:
        if name in self.indices:
            return self.indices[name]
        return self.instruction(f"load i64, ptr {self.index_slots[name]}")

    def field_address(self, reference: ast.ParallelField | ast.Subscript) -> tuple[str, str]:
        association = self.association_handles.get(id(self.checked.bindings[id(reference)]))
        if association is not None:
            if association not in self.occupancy_fields:
                self.occupancy_fields[association] = self.new_field()
            field = self.occupancy_fields[association]
            self.context_call("asc_read_association_occupancy", f"ptr {field}", f"i64 {association}")
            return "i1", field
        kind, field, dimensions = self.fields[reference.name]
        if dimensions:
            indices = reference.indices if isinstance(reference, ast.ParallelField) else reference.indices[1:]
            offset = self.subscript_offset(indices, dimensions)
            field = self.field_component(field, offset)
        return kind, field

    def field_component(self, field: str, index: str) -> str:
        address = self.instruction(f"getelementptr ptr, ptr {field}, i64 {index}")
        return self.instruction(f"load ptr, ptr {address}")

    def expression_kind(self, expression: ast.Expression) -> str:
        value = self.checked.expression_types[id(expression)]
        if value.mode == "parallel" and not value.dimensions:
            return LLVM_TYPES[value.name]
        return super().expression_kind(expression)

    def load_row(self, kind: str, field: str, row: str) -> str:
        bits = self.context_call("asc_load_index_i64", f"ptr {field}", f"i64 {row}")
        if kind == "double":
            return self.instruction(f"bitcast i64 {bits} to double")
        if kind == "i1":
            return self.instruction(f"trunc i64 {bits} to i1")
        if kind == "ptr":
            return self.runtime("asc_parallel_string", f"i64 {bits}")
        return bits

    def value_bits(self, kind: str, value: str) -> str:
        conversion = {"double": "bitcast", "i1": "zext", "ptr": "ptrtoint"}
        if kind in conversion:
            return self.instruction(f"{conversion[kind]} {kind} {value} to i64")
        return value

    def save_row(self, kind: str, field: str, row: str, value: str) -> None:
        bits = self.value_bits(kind, value)
        self.context_call("asc_store_index_i64", f"ptr {field}", f"i64 {row}", f"i64 {bits}")

    def each_row(self, body) -> None:
        cursor = self.entry_slot("i64")
        check, run, done = self.labels("rows", "check", "body", "done")
        self.lines.extend([f"  store i64 -1, ptr {cursor}", f"  br label %{check}"])
        self.start_block(check)
        previous = self.instruction(f"load i64, ptr {cursor}")
        row = self.context_call("asc_next_active", f"i64 {previous}")
        present = self.instruction(f"icmp sge i64 {row}, 0")
        self.branch(present, run, done)
        self.start_block(run)
        self.lines.append(f"  store i64 {row}, ptr {cursor}")
        if not body(row):
            self.jump(check)
        self.start_block(done)

    def labels(self, prefix: str, *parts: str) -> tuple[str, ...]:
        return tuple(f"{prefix}.{part}{len(self.lines)}" for part in parts)

    def branch(self, condition: str, yes: str, no: str) -> None:
        self.lines.append(f"  br i1 {condition}, label %{yes}, label %{no}")

    def jump(self, label: str) -> None:
        self.lines.append(f"  br label %{label}")

    def parallel(self, expression: ast.Expression) -> bool:
        return self.checked.expression_types[id(expression)].mode == "parallel"

    def convert_field(self, field: str, source_kind: str, kind: str) -> str:
        if source_kind == kind:
            return field
        target = self.new_field()
        self.copy_field(field, source_kind, target, kind)
        return target

    def copy_field(self, field: str, source_kind: str, target: str, kind: str) -> None:
        if source_kind == kind:
            self.context_call("asc_assign_i64", f"ptr {target}", f"ptr {field}")
            return

        def copy(row):
            value = self.load_row(source_kind, field, row)
            promoted = self.instruction(f"sitofp i64 {value} to double")
            self.save_row(kind, target, row, promoted)

        self.each_row(copy)

    def parallel_expression(self, expression: ast.Expression) -> str:
        match expression:
            case ast.ParallelField():
                return self.field_address(expression)[1]
            case ast.Binary("&&" | "||" as op, left, right):
                return self.masked_logical(op, left, right)
            case ast.Binary(_, left, right):
                children = (left, right)
            case ast.Unary(_, operand):
                children = (operand,)
            case ast.FunctionCall(_, args):
                children = args
            case _:
                raise SourceError(f"Unsupported parallel expression {type(expression).__name__}",
                                  expression.position)

        inputs = [
            (child, self.parallel(child),
             self.parallel_expression(child) if self.parallel(child) else self.expression(child))
            for child in children
        ]
        target = self.new_field()

        def map_element(row):
            for child, is_field, value in inputs:
                self.operands[id(child)] = (
                    self.load_row(self.expression_kind(child), value, row) if is_field else value
                )
            value = super(ParallelEmitter, self).expression(expression)
            for child, _, _ in inputs:
                del self.operands[id(child)]
            self.save_row(self.expression_kind(expression), target, row, value)

        self.each_row(map_element)
        return target

    def mask_field(self, field: str, expected: bool = True) -> None:
        self.context_call("asc_compare_scalar_i64", f"ptr {field}", f"i64 {int(expected)}", "i32 0")

    def mask_expression_association(self, expression: ast.Expression) -> None:
        associations = self.checked.expression_associations[id(expression)]
        if len(associations) == 1:
            association = self.association_handles[next(iter(associations))]
            self.context_call("asc_mask_association", f"i64 {association}")

    def mask_condition(self, expression: ast.Expression) -> None:
        self.mask_expression_association(expression)
        evaluate, done = self.labels("condition", "evaluate", "done")
        self.branch(self.any_responders(), evaluate, done)
        self.start_block(evaluate)
        self.mask_field(self.parallel_expression(expression))
        self.jump(done)
        self.start_block(done)

    def assign_field(self, target: ast.ParallelField, expression: ast.Expression) -> None:
        self.context_call("asc_save_responders")
        self.mask_expression_association(target)
        evaluate, done = self.labels("assign", "evaluate", "done")
        self.branch(self.any_responders(), evaluate, done)
        self.start_block(evaluate)
        kind, field = self.field_address(target)
        if self.parallel(expression):
            source = self.parallel_expression(expression)
            source = self.convert_field(source, self.expression_kind(expression), kind)
            self.context_call("asc_assign_i64", f"ptr {field}", f"ptr {source}")
        else:
            value = self.converted_expression(expression, kind)
            bits = self.value_bits(kind, value)
            self.context_call("asc_broadcast_i64", f"ptr {field}", f"i64 {bits}")
        self.jump(done)
        self.start_block(done)
        self.context_call("asc_restore_cpu_mask")

    def any_responders(self) -> str:
        count = self.context_call("asc_any_responders")
        return self.instruction(f"icmp ne i32 {count}, 0")

    def masked_logical(self, op: str, left: ast.Expression, right: ast.Expression) -> str:
        target = self.new_field()
        and_op = op == "&&"
        self.context_call("asc_save_responders")
        if self.parallel(left):
            lhs = self.parallel_expression(left)
            self.context_call("asc_assign_i64", f"ptr {target}", f"ptr {lhs}")
            self.mask_field(lhs, and_op)
            test = self.any_responders()
        else:
            lhs = self.expression(left)
            bits = self.value_bits("i1", lhs)
            self.context_call("asc_broadcast_i64", f"ptr {target}", f"i64 {bits}")
            test = lhs if and_op else self.instruction(f"xor i1 {lhs}, true")
            active = self.any_responders()
            test = self.instruction(f"and i1 {test}, {active}")
        rhs, done = self.labels("masked", "rhs", "done")
        self.branch(test, rhs, done)
        self.start_block(rhs)
        if self.parallel(right):
            value = self.parallel_expression(right)
            self.context_call("asc_assign_i64", f"ptr {target}", f"ptr {value}")
        else:
            value = self.value_bits("i1", self.expression(right))
            self.context_call("asc_broadcast_i64", f"ptr {target}", f"i64 {value}")
        self.jump(done)
        self.start_block(done)
        self.context_call("asc_restore_cpu_mask")
        return target

    def expression(self, expression: ast.Expression) -> str:
        if id(expression) in self.operands:
            return self.operands[id(expression)]
        match expression:
            case ast.FunctionCall("read" | "write" as name, (handle, ast.Name(association), *fields)) if (
                association in self.associations
            ):
                stream = self.expression(handle)
                items = self.entry_slot(f"[{len(fields)} x {{ i32, ptr }}]")
                for index, reference in enumerate(fields):
                    kind, field = self.field_address(reference)
                    self.store_io_item(items, index, kind, field)
                return self.io_status(
                    f"@asc_collective_{name}_association(ptr %ctx, i64 {stream}, i64 {len(fields)}, "
                    f"ptr {items}, i64 {self.associations[association]})"
                )
            case ast.Subscript(name, (ast.Name(selector), *rest)) if (
                name in self.fields or id(self.checked.bindings[id(expression)]) in self.association_ids
            ):
                kind, field = self.field_address(expression)
                return self.load_row(kind, field, self.index_row(selector))
            case ast.FunctionCall("count", (condition,)):
                self.context_call("asc_save_responders")
                self.mask_condition(condition)
                count = self.context_call("asc_count_responders")
                self.context_call("asc_restore_cpu_mask")
                return count
            case ast.FunctionCall(name, (operand, *rest)) if name in (
                "minval", "maxval", "nthval", "mindex", "maxdex", "nthdex"
            ):
                position = self.expression(rest[0]) if rest else "0"
                self.context_call("asc_save_responders")
                self.mask_expression_association(operand)
                field = self.parallel_expression(operand)
                kind = self.expression_kind(operand)
                operation = {"minval": 0, "mindex": 0, "maxval": 1, "maxdex": 1,
                             "nthval": 2, "nthdex": 2}[name]
                prefix = "asc_reduce_index" if name.endswith("dex") else "asc_reduce"
                suffix = {"ptr": "string_pointer", "double": "f64", "i64": "i64"}[kind]
                if kind == "ptr" and name.endswith("dex"):
                    suffix = "pointer"
                result = self.context_call(f"{prefix}_{suffix}", f"ptr {field}", f"i32 {operation}", f"i64 {position}")
                self.context_call("asc_restore_cpu_mask")
                return result
            case _:
                return super().expression(expression)

    def statements(self, statements: ast.StatementBlock) -> bool:
        for statement in statements:
            match statement:
                case ast.Allocate(index, association, body):
                    self.context_call("asc_save_responders")
                    row = self.context_call("asc_allocate_association_row", f"i64 {self.associations[association]}")
                    if self.indexed_body(index, row, body):
                        return True
                    self.context_call("asc_restore_cpu_mask")
                case ast.Release(condition, association):
                    self.context_call("asc_save_responders")
                    self.context_call("asc_mask_association", f"i64 {self.associations[association]}")
                    self.mask_condition(condition)
                    self.context_call("asc_release_responders")
                    self.context_call("asc_restore_cpu_mask")
                case ast.Assignment(ast.ParallelField(name, _), expression) if name in self.index_slots:
                    row = self.expression(expression)
                    self.lines.append(f"  store i64 {row}, ptr {self.index_slots[name]}")
                case ast.Assignment(ast.ParallelField() as target, expression):
                    self.assign_field(target, expression)
                case ast.Assignment(ast.Subscript(name, (ast.Name(selector), *rest)) as target, expression) if (
                    name in self.fields
                ):
                    kind, field = self.field_address(target)
                    value = self.converted_expression(expression, kind)
                    self.save_row(kind, field, self.index_row(selector), value)
                case ast.SetScope(condition, body):
                    self.context_call("asc_save_responders")
                    self.mask_condition(condition)
                    self.guarded_body(self.any_responders(), body)
                    self.context_call("asc_restore_cpu_mask")
                case ast.If(condition, body, ast.Else() as alternative) if self.parallel(condition):
                    self.context_call("asc_save_responders")
                    self.mask_condition(condition)
                    self.context_call("asc_save_nonresponders")
                    self.guarded_body(self.any_responders(), body)
                    self.context_call("asc_restore_cpu_mask")
                    self.guarded_body(self.any_responders(), alternative.body)
                    self.context_call("asc_restore_cpu_mask")
                case ast.If(condition, body, alternative) if self.parallel(condition):
                    self.existence(condition, body, alternative, narrow=True)
                case ast.Any(condition, body, alternative):
                    self.existence(condition, body, alternative, narrow=False)
                case ast.Get(index, condition, body, alternative):
                    self.context_call("asc_save_responders")
                    self.mask_condition(condition)
                    row = self.context_call("asc_get_responder")
                    self.context_call("asc_restore_cpu_mask")
                    self.selected_body(index, row, body, alternative)
                case ast.Next(index, field, body, alternative):
                    self.context_call("asc_save_responders")
                    self.context_call("asc_save_responders")
                    self.mask_expression_association(field)
                    if self.expression_kind(field) == "i1":
                        flags = self.parallel_expression(field)
                        row = self.context_call("asc_take_logical_responder", f"ptr {flags}")
                    else:
                        row = self.context_call("asc_take_responder")
                    self.context_call("asc_restore_responders")
                    self.context_call("asc_remove_responder", f"i64 {row}")
                    if self.selected_body(index, row, body, alternative):
                        return True
                    self.context_call("asc_restore_cpu_mask")
                case ast.ParallelFor(index, condition, body, alternative):
                    self.responder_for(index, condition, body, alternative)
                case ast.ParallelWhile(index, condition, body):
                    self.responder_while(index, condition, body)
                case ast.LoopUntil(body, condition, nany) if self.parallel(condition):
                    if self.responder_until(body, condition, nany):
                        return True
                case _:
                    if super().statements((statement,)):
                        return True
        return False

    def guarded_body(self, test: str, body: ast.StatementBlock) -> None:
        run, done = self.labels("guard", "body", "done")
        self.branch(test, run, done)
        self.start_block(run)
        if not self.statements(body):
            self.jump(done)
        self.start_block(done)

    def indexed_body(self, index: str, row: str, body: ast.StatementBlock) -> bool:
        previous = self.indices.get(index)
        self.indices[index] = row
        terminated = self.statements(body)
        if previous is None:
            del self.indices[index]
        else:
            self.indices[index] = previous
        return terminated

    def selected_body(self, index: str, row: str, body: ast.StatementBlock,
                      alternative: ast.ElseNany | None) -> bool:
        yes, no, done = self.labels("selected", "yes", "no", "done")
        test = self.instruction(f"icmp sge i64 {row}, 0")
        self.branch(test, yes, no)
        self.start_block(yes)
        yes_returns = self.indexed_body(index, row, body)
        if not yes_returns:
            self.jump(done)
        self.start_block(no)
        no_returns = alternative is not None and self.statements(alternative.body)
        if not no_returns:
            self.jump(done)
        if yes_returns and no_returns:
            return True
        self.start_block(done)
        return False

    def existence(self, condition: ast.Expression, body: ast.StatementBlock,
                  alternative: ast.ElseNany | None, *, narrow: bool) -> None:
        self.context_call("asc_save_responders")
        self.mask_condition(condition)
        test = self.any_responders()
        if not narrow:
            self.context_call("asc_restore_cpu_mask")
        yes, no, done = self.labels("exists", "yes", "no", "done")
        self.branch(test, yes, no)
        self.start_block(yes)
        if not self.statements(body):
            if narrow:
                self.context_call("asc_restore_cpu_mask")
            self.jump(done)
        self.start_block(no)
        if narrow:
            self.context_call("asc_restore_cpu_mask")
        if alternative is None or not self.statements(alternative.body):
            self.jump(done)
        self.start_block(done)

    def responder_for(self, index: str, condition: ast.Expression, body: ast.StatementBlock,
                      alternative: ast.ElseNany | None) -> None:
        snapshot = self.new_field()
        self.context_call("asc_broadcast_i64", f"ptr {snapshot}", "i64 0")
        self.context_call("asc_save_responders")
        self.mask_condition(condition)
        self.context_call("asc_broadcast_i64", f"ptr {snapshot}", "i64 1")
        nonempty = self.any_responders()
        self.context_call("asc_restore_cpu_mask")
        run, empty, done = self.labels("pfor", "run", "empty", "done")
        self.branch(nonempty, run, empty)
        self.start_block(run)

        def visit(row):
            execute, skip = self.labels("visit", "execute", "skip")
            self.branch(self.load_row("i1", snapshot, row), execute, skip)
            self.start_block(execute)
            if not self.indexed_body(index, row, body):
                self.jump(skip)
            self.start_block(skip)

        self.each_row(visit)
        self.jump(done)
        self.start_block(empty)
        if alternative is None or not self.statements(alternative.body):
            self.jump(done)
        self.start_block(done)

    def responder_while(self, index: str, condition: ast.Expression, body: ast.StatementBlock) -> None:
        check, run, done = self.labels("pwhile", "check", "body", "done")
        self.jump(check)
        self.start_block(check)
        self.context_call("asc_save_responders")
        self.mask_condition(condition)
        row = self.context_call("asc_get_responder")
        self.context_call("asc_restore_cpu_mask")
        self.branch(self.instruction(f"icmp sge i64 {row}, 0"), run, done)
        self.start_block(run)
        if not self.indexed_body(index, row, body):
            self.jump(check)
        self.start_block(done)

    def responder_until(self, body: ast.StatementBlock, condition: ast.Expression, nany: bool) -> bool:
        run, done = self.labels("puntil", "body", "done")
        self.jump(run)
        self.start_block(run)
        if self.statements(body):
            return True
        self.context_call("asc_save_responders")
        self.mask_condition(condition)
        test = self.any_responders()
        self.context_call("asc_restore_cpu_mask")
        yes, no = (run, done) if nany else (done, run)
        self.branch(test, yes, no)
        self.start_block(done)
        return False
