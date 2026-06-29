import argparse
import ast
import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path


UINT256_MAX = 2**256 - 1
BLOCK_LINE = "# --------------------------------------------------"
INVARIANT_RE = re.compile(r"^(\s*)#\s*@unsafe-math\s+require\s+(.+?)\s*$")
DEF_RE = re.compile(r"^def\s+\w+\s*\(")
CONSTANT_RE = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*constant\([^)]*\)\s*=\s*(.+?)\s*$"
)
ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*\s*:\s*[^=]+?=\s*)(.+)$")
RETURN_RE = re.compile(r"^(return\s+)(.+)$")


class TransformError(Exception):
    pass


@dataclass(frozen=True)
class ValueRange:
    lo: int
    hi: int


@dataclass(frozen=True)
class RelationFact:
    left: str
    op: str
    right: str


@dataclass
class ProofContext:
    constants: dict[str, int]
    ranges: dict[str, ValueRange]
    relations: list[RelationFact]


@dataclass
class RewriteResult:
    text: str
    changed: bool
    value_range: ValueRange | None


@dataclass
class StatementMatch:
    indent: str
    prefix: str
    expression: str
    target_name: str | None
    kind: str


def main() -> None:
    args = parse_args()
    source = args.source
    output = args.output or source.with_suffix(".unsafe.vy")
    try:
        transformed = transform_file(source)
    except TransformError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1) from exc

    output.write_text(transformed, encoding="utf-8")
    print(output)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="safe-unsafe-math",
        description="Generate a Vyper source file with proven safe math rewritten to unsafe math.",
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    return parser.parse_args()


def transform_file(source: Path) -> str:
    if not source.exists():
        raise TransformError(f"{source}: file does not exist")

    lines = source.read_text(encoding="utf-8").splitlines(keepends=True)
    constants = collect_constants(lines)
    transformer = SourceTransformer(lines, constants)
    return transformer.transform()


def collect_constants(lines: list[str]) -> dict[str, int]:
    constants: dict[str, int] = {}
    for line in lines:
        match = CONSTANT_RE.match(line.strip())
        if match is None:
            continue
        name, expression = match.groups()
        node = parse_expression(expression, 1)
        value = constant_value(node, constants)
        if value is not None:
            constants[name] = value
    return constants


class SourceTransformer:
    def __init__(self, lines: list[str], constants: dict[str, int]) -> None:
        self.lines = lines
        self.constants = constants
        self.index = 0
        self.in_function = False
        self.active = False
        self.context = ProofContext(constants=constants, ranges={}, relations=[])
        self.output: list[str] = []

    def transform(self) -> str:
        while self.index < len(self.lines):
            line = self.lines[self.index]

            if is_top_level_function(line):
                self.start_function()
                self.output.append(line)
                self.index += 1
                continue

            if self.in_function and is_top_level_boundary(line):
                self.end_function()
                continue

            if self.in_function:
                invariant_group = self.read_invariant_group()
                if invariant_group is not None:
                    self.active = True
                    expressions, indent, line_no = invariant_group
                    for expression in expressions:
                        self.apply_invariant(expression, line_no)
                    self.output.extend(comment_block(indent, "invariants", expressions))
                    continue

            if self.in_function and self.active:
                if is_comment_or_blank(line):
                    self.output.append(line)
                    self.index += 1
                    continue
                self.transform_statement()
                continue

            self.output.append(line)
            self.index += 1

        return "".join(self.output)

    def start_function(self) -> None:
        self.in_function = True
        self.active = False
        self.context = ProofContext(
            constants=self.constants,
            ranges={},
            relations=[],
        )

    def end_function(self) -> None:
        self.in_function = False
        self.active = False

    def read_invariant_group(self) -> tuple[list[str], str, int] | None:
        expressions: list[str] = []
        indent = ""
        line_no = self.index + 1

        while self.index < len(self.lines):
            match = INVARIANT_RE.match(self.lines[self.index].rstrip("\n"))
            if match is None:
                break
            if not expressions:
                indent = match.group(1)
            expressions.append(match.group(2).strip())
            self.index += 1

        if not expressions:
            return None
        return expressions, indent, line_no

    def apply_invariant(self, expression: str, line_no: int) -> None:
        node = parse_expression(expression, line_no)
        if not isinstance(node, ast.Compare) or len(node.ops) != 1 or len(node.comparators) != 1:
            raise TransformError(f"line {line_no}: invariant must be a single comparison: {expression}")

        left = node.left
        right = node.comparators[0]
        op = compare_op_text(node.ops[0])
        if op is None:
            raise TransformError(f"line {line_no}: unsupported invariant comparison: {expression}")

        self.context.relations.append(
            RelationFact(canonical_expr(left), op, canonical_expr(right))
        )
        self.apply_range_bound(left, op, right)

    def apply_range_bound(self, left: ast.AST, op: str, right: ast.AST) -> None:
        left_name = left.id if isinstance(left, ast.Name) else None
        right_name = right.id if isinstance(right, ast.Name) else None
        left_value = constant_value(left, self.constants)
        right_value = constant_value(right, self.constants)

        if left_name is not None and right_value is not None:
            self.context.ranges[left_name] = apply_named_bound(
                self.context.ranges.get(left_name, ValueRange(0, UINT256_MAX)),
                op,
                right_value,
            )
            return

        if right_name is not None and left_value is not None:
            self.context.ranges[right_name] = apply_named_bound(
                self.context.ranges.get(right_name, ValueRange(0, UINT256_MAX)),
                reverse_compare(op),
                left_value,
            )

    def transform_statement(self) -> None:
        start = self.index
        statement_lines = self.read_statement_lines()
        match = match_statement(statement_lines)
        if match is None:
            self.output.extend(statement_lines)
            return

        line_no = start + 1
        node = parse_expression(match.expression, line_no)
        expression_indent = match.indent
        expression_rewriter = ExpressionRewriter(self.context, line_no, match.expression)
        result = expression_rewriter.rewrite(node, expression_indent)

        if result.changed:
            source_expr = render_source_expr(node)
            math_lines = render_math_lines(node)
            self.output.extend(comment_block(match.indent, "expr", [source_expr], math_lines))
            self.output.extend(format_statement(match.indent, match.prefix, result.text))
        else:
            self.output.extend(statement_lines)

        if match.target_name is not None and result.value_range is not None:
            self.context.ranges[match.target_name] = result.value_range

    def read_statement_lines(self) -> list[str]:
        statement_lines: list[str] = []
        balance = 0
        started = False

        while self.index < len(self.lines):
            line = self.lines[self.index]
            statement_lines.append(line)
            balance += bracket_delta(line)
            self.index += 1
            started = True
            if started and balance <= 0:
                break

        return statement_lines


class ExpressionRewriter:
    def __init__(self, context: ProofContext, line_no: int, expression: str) -> None:
        self.context = context
        self.line_no = line_no
        self.expression = expression

    def rewrite(self, node: ast.AST, indent: str) -> RewriteResult:
        if isinstance(node, ast.BinOp):
            return self.rewrite_binop(node, indent)
        if isinstance(node, ast.UnaryOp):
            return RewriteResult(ast.unparse(node), False, range_of(node, self.context))
        if isinstance(node, ast.Call):
            return self.rewrite_call(node, indent)
        if isinstance(node, ast.Subscript | ast.Name | ast.Constant):
            return RewriteResult(ast.unparse(node), False, range_of(node, self.context))

        return RewriteResult(ast.unparse(node), False, range_of(node, self.context))

    def rewrite_call(self, node: ast.Call, indent: str) -> RewriteResult:
        changed = False
        rendered_args: list[str] = []
        child_indent = indent + " " * 4
        for arg in node.args:
            rewritten = self.rewrite(arg, child_indent)
            changed = changed or rewritten.changed
            rendered_args.append(rewritten.text)

        if not changed:
            return RewriteResult(ast.unparse(node), False, range_of(node, self.context))

        name = ast.unparse(node.func)
        return RewriteResult(render_call(name, rendered_args, indent), True, range_of(node, self.context))

    def rewrite_binop(self, node: ast.BinOp, indent: str) -> RewriteResult:
        if constant_value(node, self.context.constants) is not None:
            return RewriteResult(render_source_expr(node), False, range_of(node, self.context))

        child_indent = indent + " " * 4
        left = self.rewrite(node.left, child_indent)
        right = self.rewrite(node.right, child_indent)

        if isinstance(node.op, ast.Add):
            self.require_range(
                node,
                "addition",
                lambda lrange, rrange: lrange.hi + rrange.hi <= UINT256_MAX,
            )
            value_range = range_of(node, self.context)
            return RewriteResult(
                render_call("unsafe_add", [left.text, right.text], indent),
                True,
                value_range,
            )

        if isinstance(node.op, ast.Sub):
            if not self.prove_sub(node):
                self.raise_unproven("subtraction", node)
            value_range = range_of(node, self.context)
            return RewriteResult(
                render_call("unsafe_sub", [left.text, right.text], indent),
                True,
                value_range,
            )

        if isinstance(node.op, ast.Mult):
            self.require_range(
                node,
                "multiplication",
                lambda lrange, rrange: lrange.hi * rrange.hi <= UINT256_MAX,
            )
            value_range = range_of(node, self.context)
            return RewriteResult(
                render_call("unsafe_mul", [left.text, right.text], indent),
                True,
                value_range,
            )

        if isinstance(node.op, ast.FloorDiv):
            self.require_range(
                node,
                "division",
                lambda lrange, rrange: rrange.lo > 0,
            )
            value_range = range_of(node, self.context)
            return RewriteResult(
                render_call("unsafe_div", [left.text, right.text], indent),
                True,
                value_range,
            )

        if isinstance(node.op, ast.Pow):
            self.require_range(
                node,
                "exponentiation",
                lambda lrange, rrange: pow(lrange.hi, rrange.hi) <= UINT256_MAX,
            )
            value_range = range_of(node, self.context)
            return RewriteResult(
                render_call("pow_mod256", [left.text, right.text], indent),
                True,
                value_range,
            )

        self.raise_unproven(type(node.op).__name__, node)

    def require_range(self, node: ast.BinOp, label: str, predicate) -> None:
        left_range = range_of(node.left, self.context)
        right_range = range_of(node.right, self.context)
        if left_range is None or right_range is None or not predicate(left_range, right_range):
            self.raise_unproven(label, node)

    def prove_sub(self, node: ast.BinOp) -> bool:
        left_range = range_of(node.left, self.context)
        right_range = range_of(node.right, self.context)
        if left_range is not None and right_range is not None and left_range.lo >= right_range.hi:
            return True
        return knows_relation(self.context, node.left, ">=", node.right)

    def raise_unproven(self, label: str, node: ast.AST) -> None:
        rendered = render_source_expr(node)
        raise TransformError(
            f"line {self.line_no}: cannot prove safe {label}:\n"
            f"  expr: {rendered}\n"
            f"  source: {self.expression}"
        )


def is_top_level_function(line: str) -> bool:
    return DEF_RE.match(line.strip()) is not None and line[:1] not in (" ", "\t")


def is_top_level_boundary(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if line[:1] in (" ", "\t"):
        return False
    return True


def is_comment_or_blank(line: str) -> bool:
    stripped = line.strip()
    return not stripped or stripped.startswith("#")


def parse_expression(expression: str, line_no: int) -> ast.AST:
    try:
        return ast.parse(expression, mode="eval").body
    except SyntaxError as exc:
        raise TransformError(f"line {line_no}: cannot parse expression: {expression}") from exc


def match_statement(lines: list[str]) -> StatementMatch | None:
    first_line = lines[0]
    indent = first_line[: len(first_line) - len(first_line.lstrip())]
    stripped_parts = [line.strip() for line in lines]
    statement = " ".join(part for part in stripped_parts if part)

    assign_match = ASSIGN_RE.match(statement)
    if assign_match is not None:
        prefix, expression = assign_match.groups()
        target_name = prefix.split(":", 1)[0].strip()
        return StatementMatch(indent, prefix, expression, target_name, "assign")

    return_match = RETURN_RE.match(statement)
    if return_match is not None:
        prefix, expression = return_match.groups()
        return StatementMatch(indent, prefix, expression, None, "return")

    return None


def bracket_delta(line: str) -> int:
    code = line.split("#", 1)[0]
    opens = code.count("(") + code.count("[") + code.count("{")
    closes = code.count(")") + code.count("]") + code.count("}")
    return opens - closes


def apply_named_bound(current: ValueRange, op: str, bound: int) -> ValueRange:
    if op == "<":
        return replace(current, hi=min(current.hi, bound - 1))
    if op == "<=":
        return replace(current, hi=min(current.hi, bound))
    if op == ">":
        return replace(current, lo=max(current.lo, bound + 1))
    if op == ">=":
        return replace(current, lo=max(current.lo, bound))
    if op == "==":
        return ValueRange(bound, bound)
    return current


def compare_op_text(op: ast.cmpop) -> str | None:
    if isinstance(op, ast.Lt):
        return "<"
    if isinstance(op, ast.LtE):
        return "<="
    if isinstance(op, ast.Gt):
        return ">"
    if isinstance(op, ast.GtE):
        return ">="
    if isinstance(op, ast.Eq):
        return "=="
    return None


def reverse_compare(op: str) -> str:
    return {
        "<": ">",
        "<=": ">=",
        ">": "<",
        ">=": "<=",
        "==": "==",
    }[op]


def constant_value(node: ast.AST, constants: dict[str, int]) -> int | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return node.value
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        value = constant_value(node.operand, constants)
        return -value if value is not None else None
    if isinstance(node, ast.BinOp):
        left = constant_value(node.left, constants)
        right = constant_value(node.right, constants)
        if left is None or right is None:
            return None
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.FloorDiv):
            if right == 0:
                return None
            return left // right
        if isinstance(node.op, ast.Pow):
            if right < 0:
                return None
            return pow(left, right)
    return None


def range_of(node: ast.AST, context: ProofContext) -> ValueRange | None:
    value = constant_value(node, context.constants)
    if value is not None:
        return ValueRange(value, value)

    if isinstance(node, ast.Name):
        return context.ranges.get(node.id)

    if isinstance(node, ast.BinOp):
        left = range_of(node.left, context)
        right = range_of(node.right, context)
        if left is None or right is None:
            return None
        if isinstance(node.op, ast.Add):
            return ValueRange(left.lo + right.lo, left.hi + right.hi)
        if isinstance(node.op, ast.Sub):
            if left.lo >= right.hi or knows_relation(context, node.left, ">=", node.right):
                return ValueRange(max(0, left.lo - right.hi), max(0, left.hi - right.lo))
            return None
        if isinstance(node.op, ast.Mult):
            return ValueRange(left.lo * right.lo, left.hi * right.hi)
        if isinstance(node.op, ast.FloorDiv):
            if right.lo <= 0:
                return None
            return ValueRange(left.lo // right.hi, left.hi // right.lo)
        if isinstance(node.op, ast.Pow):
            return ValueRange(pow(left.lo, right.lo), pow(left.hi, right.hi))

    return None


def knows_relation(context: ProofContext, left: ast.AST, needed_op: str, right: ast.AST) -> bool:
    left_key = canonical_expr(left)
    right_key = canonical_expr(right)
    for fact in context.relations:
        if fact.left == left_key and fact.right == right_key:
            if relation_implies(fact.op, needed_op):
                return True
        if fact.left == right_key and fact.right == left_key:
            if relation_implies(reverse_compare(fact.op), needed_op):
                return True
    return False


def relation_implies(actual: str, needed: str) -> bool:
    if actual == needed:
        return True
    if actual == ">" and needed == ">=":
        return True
    if actual == "<" and needed == "<=":
        return True
    if actual == "==" and needed in ("<=", ">="):
        return True
    return False


def canonical_expr(node: ast.AST) -> str:
    return ast.dump(node, include_attributes=False)


def render_call(name: str, args: list[str], indent: str) -> str:
    inline = f"{name}({', '.join(args)})"
    if "\n" not in inline and len(inline) <= 72:
        return inline

    child_indent = indent + " " * 4
    lines = [f"{name}("]
    for arg in args:
        arg_lines = arg.splitlines()
        lines.append(f"{child_indent}{arg_lines[0]}")
        for line in arg_lines[1:]:
            lines.append(line)
        lines[-1] = f"{lines[-1]},"
    lines.append(f"{indent})")
    return "\n".join(lines)


def render_source_expr(node: ast.AST) -> str:
    if isinstance(node, ast.BinOp):
        left = render_source_expr(node.left)
        right = render_source_expr(node.right)
        if isinstance(node.op, ast.Pow):
            return f"({left}**{right})"
        return f"({left} {operator_text(node.op)} {right})"
    if isinstance(node, ast.UnaryOp):
        return ast.unparse(node)
    if isinstance(node, ast.Call):
        args = ", ".join(render_source_expr(arg) for arg in node.args)
        return f"{ast.unparse(node.func)}({args})"
    return ast.unparse(node)


def operator_text(op: ast.operator) -> str:
    if isinstance(op, ast.Add):
        return "+"
    if isinstance(op, ast.Sub):
        return "-"
    if isinstance(op, ast.Mult):
        return "*"
    if isinstance(op, ast.FloorDiv):
        return "//"
    if isinstance(op, ast.Pow):
        return "**"
    return ast.unparse(op)


@dataclass
class MathBox:
    lines: list[str]
    baseline: int

    @property
    def width(self) -> int:
        return max((len(line) for line in self.lines), default=0)


def render_math_lines(node: ast.AST) -> list[str]:
    if not should_render_math_box(node):
        return []
    box = render_math_box(node)
    return [line.rstrip() for line in box.lines]


def render_math_box(node: ast.AST) -> MathBox:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.FloorDiv):
        top = render_math_box(node.left)
        bottom = render_math_box(node.right)
        width = max(top.width, bottom.width, 8)
        lines = center_lines(top.lines, width)
        lines.append("-" * width)
        lines.extend(center_lines(bottom.lines, width))
        return MathBox(lines, len(top.lines))

    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        left = render_math_box(node.left)
        right = render_math_box(node.right)
        if contains_division(node.left):
            suffix = f" * {render_source_expr(node.right)}"
            lines = left.lines[:]
            lines[left.baseline] = lines[left.baseline] + suffix
            return MathBox(lines, left.baseline)
        if contains_division(node.right):
            prefix = f"{render_source_expr(node.left)} * "
            lines = right.lines[:]
            lines[right.baseline] = prefix + lines[right.baseline]
            return MathBox(lines, right.baseline)

    return MathBox([render_source_expr(node)], 0)


def center_lines(lines: list[str], width: int) -> list[str]:
    return [line.center(width).rstrip() for line in lines]


def contains_division(node: ast.AST) -> bool:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.FloorDiv):
        return True
    return any(contains_division(child) for child in ast.iter_child_nodes(node))


def should_render_math_box(node: ast.AST) -> bool:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.FloorDiv):
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        return contains_division(node.left) or contains_division(node.right)
    return False


def comment_block(
    indent: str,
    title: str,
    main_lines: list[str],
    extra_lines: list[str] | None = None,
) -> list[str]:
    lines = [f"{indent}{BLOCK_LINE}\n", f"{indent}# {title}\n"]
    for line in main_lines:
        lines.append(f"{indent}# {line}\n")
    if extra_lines:
        lines.append(f"{indent}#\n")
        for line in extra_lines:
            lines.append(f"{indent}# {line}\n")
    lines.append(f"{indent}{BLOCK_LINE}\n")
    return lines


def format_statement(indent: str, prefix: str, expression: str) -> list[str]:
    expression_lines = expression.splitlines()
    lines = [f"{indent}{prefix}{expression_lines[0]}\n"]
    for line in expression_lines[1:]:
        lines.append(f"{line}\n")
    return lines
