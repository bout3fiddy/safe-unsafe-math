import argparse
import ast
import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path


UINT256_MAX = 2**256 - 1
BLOCK_LINE = "# --------------------------------------------------"
MAX_EXPR_COMMENT_WIDTH = 88
MAX_MATH_COMMENT_WIDTH = 96
MAX_MATH_COMMENT_HEIGHT = 18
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
    definitions: dict[str, ast.AST]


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
    expression_lines: list[str]
    target_name: str | None
    kind: str


@dataclass(frozen=True)
class MathBlock:
    lines: list[str]
    anchor: int

    @property
    def width(self) -> int:
        return max((len(line) for line in self.lines), default=0)

    @property
    def height(self) -> int:
        return len(self.lines)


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
        self.seen_invariants = False
        self.context = ProofContext(constants=constants, ranges={}, relations=[], definitions={})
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
                    comment_lines = self.invariant_comment_lines(expressions, indent, line_no)
                    for expression in expressions:
                        self.apply_invariant(expression, line_no)
                    self.output.extend(comment_lines)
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

        return "".join(self.output).rstrip() + "\n"

    def start_function(self) -> None:
        self.in_function = True
        self.active = False
        self.seen_invariants = False
        self.context = ProofContext(
            constants=self.constants,
            ranges={},
            relations=[],
            definitions={},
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

    def invariant_comment_lines(
        self,
        expressions: list[str],
        indent: str,
        line_no: int,
    ) -> list[str]:
        if not self.seen_invariants:
            self.seen_invariants = True
            return comment_block(indent, "invariants", expressions)

        lines: list[str] = []
        for expression in expressions:
            node = parse_expression(expression, line_no)
            lines.extend(derived_fact_comment(indent, node, expression, self.context))
        return lines

    def apply_range_bound(self, left: ast.AST, op: str, right: ast.AST) -> None:
        left_key = range_key(left)
        right_key = range_key(right)
        left_value = constant_value(left, self.constants)
        right_value = constant_value(right, self.constants)

        if left_key is not None and right_value is not None:
            self.context.ranges[left_key] = apply_named_bound(
                self.context.ranges.get(left_key, ValueRange(0, UINT256_MAX)),
                op,
                right_value,
            )
            return

        if right_key is not None and left_value is not None:
            self.context.ranges[right_key] = apply_named_bound(
                self.context.ranges.get(right_key, ValueRange(0, UINT256_MAX)),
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
            range_name = match.target_name if match.target_name is not None else "return"
            self.output.extend(
                expression_comment(
                    match.indent,
                    range_name,
                    match.expression,
                    match.expression_lines,
                    node,
                    result.value_range,
                )
            )
            self.output.extend(format_statement(match.indent, match.prefix, result.text))
            if self.index < len(self.lines) and not self.lines[self.index].strip():
                self.index += 1
        else:
            self.output.extend(statement_lines)

        if match.target_name is not None and result.value_range is not None:
            self.context.ranges[match.target_name] = result.value_range
        if match.target_name is not None:
            self.context.definitions[match.target_name] = node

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
        if range_of_positive_gk0(node, self.context) is not None:
            return True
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
        return StatementMatch(
            indent,
            prefix,
            expression,
            expression_source_lines(lines, indent, "="),
            target_name,
            "assign",
        )

    return_match = RETURN_RE.match(statement)
    if return_match is not None:
        prefix, expression = return_match.groups()
        return StatementMatch(
            indent,
            prefix,
            expression,
            expression_source_lines(lines, indent, "return"),
            None,
            "return",
        )

    return None


def expression_source_lines(lines: list[str], indent: str, marker: str) -> list[str]:
    first = lines[0].rstrip("\n")
    if marker == "=":
        marker_index = first.find("=")
        first_expression = first[marker_index + 1 :].strip()
    else:
        stripped = first.lstrip()
        first_expression = stripped[len(marker) :].strip()

    if len(lines) == 1:
        return [first_expression]

    expression_lines: list[str] = []
    if first_expression:
        expression_lines.append(first_expression)

    for line in lines[1:]:
        text = line.rstrip("\n")
        if text.startswith(indent):
            text = text[len(indent) :]
        else:
            text = text.lstrip()
        expression_lines.append(text.rstrip())

    return expression_lines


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

    key = range_key(node)
    if key is not None:
        return context.ranges.get(key)

    if isinstance(node, ast.BinOp):
        special_k0_range = range_of_k0_fraction(node, context)
        if special_k0_range is not None:
            return special_k0_range
        special_gk0_range = range_of_positive_gk0(node, context)
        if special_gk0_range is not None:
            return special_gk0_range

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


def range_of_k0_fraction(node: ast.BinOp, context: ProofContext) -> ValueRange | None:
    match = match_k0_fraction(node)
    if match is None:
        return None

    left, right, denominator = match
    if knows_denominator_sum_bound(context, denominator, left, right):
        return ValueRange(0, 10**36)
    return None


def match_k0_fraction(node: ast.AST) -> tuple[ast.AST, ast.AST, ast.AST] | None:
    if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.FloorDiv):
        return None
    outer_numerator = node.left
    denominator = node.right
    if not isinstance(outer_numerator, ast.BinOp) or not isinstance(outer_numerator.op, ast.Mult):
        return None

    factors = flatten_multiplication(outer_numerator)
    if len(factors) != 2:
        return None
    if is_constant_value(factors[0], 10**36):
        inner_division = factors[1]
    elif is_constant_value(factors[1], 10**36):
        inner_division = factors[0]
    else:
        return None

    if not isinstance(inner_division, ast.BinOp) or not isinstance(inner_division.op, ast.FloorDiv):
        return None
    if not same_expr(inner_division.right, denominator):
        return None

    product_factors = flatten_multiplication(inner_division.left)
    if len(product_factors) != 3:
        return None

    non_constant_factors = [factor for factor in product_factors if not is_constant_value(factor, 4)]
    if len(non_constant_factors) != 2:
        return None
    return non_constant_factors[0], non_constant_factors[1], denominator


def range_of_positive_gk0(node: ast.AST, context: ProofContext) -> ValueRange | None:
    match = match_positive_gk0(node, context)
    if match is None:
        return None
    k0_name, gamma_name = match
    k0_range = context.ranges.get(k0_name)
    gamma_range = context.ranges.get(gamma_name)
    if k0_range is None or gamma_range is None:
        return None
    if k0_range.hi > 10**36 or gamma_range.lo <= 0:
        return None

    left_range = range_of(node.left, context)
    right_range = range_of(node.right, context)
    if left_range is None or right_range is None:
        return None
    return ValueRange(1, max(1, left_range.hi - right_range.lo))


def match_positive_gk0(node: ast.AST, context: ProofContext) -> tuple[str, str] | None:
    if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Sub):
        return None
    if not isinstance(node.left, ast.BinOp) or not isinstance(node.left.op, ast.Add):
        return None

    term1_match = match_gk0_term1(node.left.left)
    term2_match = match_gk0_term2(node.left.right, context)
    term3_match = match_gk0_term3(node.right)
    if term1_match is None or term2_match is None or term3_match is None:
        return None

    term1_k0_squared, k0_name = term1_match
    term3_k0_squared, gamma_name = term3_match
    if term1_k0_squared != term3_k0_squared:
        return None
    if term2_match != gamma_name:
        return None
    if not definition_is_square(context, term1_k0_squared, k0_name):
        return None
    return k0_name, gamma_name


def match_gk0_term1(node: ast.AST) -> tuple[str, str] | None:
    if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.FloorDiv):
        return None
    if not is_constant_value(node.right, 10**36):
        return None
    numerator_factors = flatten_multiplication(node.left)
    if len(numerator_factors) != 2:
        return None

    division = numerator_factors[0]
    k0_name = name_of(numerator_factors[1])
    if k0_name is None:
        division = numerator_factors[1]
        k0_name = name_of(numerator_factors[0])
    if k0_name is None:
        return None

    if not isinstance(division, ast.BinOp) or not isinstance(division.op, ast.FloorDiv):
        return None
    if not is_constant_value(division.right, 10**36):
        return None
    inner_factors = flatten_multiplication(division.left)
    if len(inner_factors) != 2:
        return None
    if is_constant_value(inner_factors[0], 2):
        k0_squared_name = name_of(inner_factors[1])
    elif is_constant_value(inner_factors[1], 2):
        k0_squared_name = name_of(inner_factors[0])
    else:
        return None
    if k0_squared_name is None:
        return None
    return k0_squared_name, k0_name


def match_gk0_term2(node: ast.AST, context: ProofContext) -> str | None:
    if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Mult):
        return None
    left_name = name_of(node.left)
    right_name = name_of(node.right)
    if left_name is None or left_name != right_name:
        return None
    definition = context.definitions.get(left_name)
    if definition is None:
        return None
    return match_gamma_plus_one(definition)


def match_gk0_term3(node: ast.AST) -> tuple[str, str] | None:
    if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.FloorDiv):
        return None
    if not is_constant_value(node.right, 10**18):
        return None
    factors = flatten_multiplication(node.left)
    if len(factors) != 2:
        return None

    first = match_k0_squared_division(factors[0])
    gamma_name = match_gamma_linear_term(factors[1])
    if first is None or gamma_name is None:
        first = match_k0_squared_division(factors[1])
        gamma_name = match_gamma_linear_term(factors[0])
    if first is None or gamma_name is None:
        return None
    return first, gamma_name


def match_k0_squared_division(node: ast.AST) -> str | None:
    if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.FloorDiv):
        return None
    if not is_constant_value(node.right, 10**36):
        return None
    return name_of(node.left)


def match_gamma_plus_one(node: ast.AST) -> str | None:
    if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Add):
        return None
    if is_constant_value(node.left, 10**18):
        return name_of(node.right)
    if is_constant_value(node.right, 10**18):
        return name_of(node.left)
    return None


def match_gamma_linear_term(node: ast.AST) -> str | None:
    if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Add):
        return None
    left_gamma = match_scaled_name(node.left, 2)
    right_three = is_scaled_constant(node.right, 3, 10**18)
    if left_gamma is not None and right_three:
        return left_gamma
    right_gamma = match_scaled_name(node.right, 2)
    left_three = is_scaled_constant(node.left, 3, 10**18)
    if right_gamma is not None and left_three:
        return right_gamma
    return None


def definition_is_square(context: ProofContext, square_name: str, value_name: str) -> bool:
    definition = context.definitions.get(square_name)
    if not isinstance(definition, ast.BinOp) or not isinstance(definition.op, ast.Mult):
        return False
    return name_of(definition.left) == value_name and name_of(definition.right) == value_name


def knows_denominator_sum_bound(
    context: ProofContext,
    denominator: ast.AST,
    left: ast.AST,
    right: ast.AST,
) -> bool:
    denominator_key = canonical_expr(denominator)
    sum_keys = {
        canonical_expr(ast.BinOp(left=left, op=ast.Add(), right=right)),
        canonical_expr(ast.BinOp(left=right, op=ast.Add(), right=left)),
    }
    for fact in context.relations:
        if fact.left == denominator_key and fact.right in sum_keys and fact.op in (">", ">="):
            return True
        if fact.right == denominator_key and fact.left in sum_keys and fact.op in ("<", "<="):
            return True
    return False


def flatten_multiplication(node: ast.AST) -> list[ast.AST]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        return flatten_multiplication(node.left) + flatten_multiplication(node.right)
    return [node]


def match_scaled_name(node: ast.AST, scale: int) -> str | None:
    if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Mult):
        return None
    if is_constant_value(node.left, scale):
        return name_of(node.right)
    if is_constant_value(node.right, scale):
        return name_of(node.left)
    return None


def is_scaled_constant(node: ast.AST, scale: int, value: int) -> bool:
    if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Mult):
        return False
    return (
        is_constant_value(node.left, scale)
        and is_constant_value(node.right, value)
        or is_constant_value(node.left, value)
        and is_constant_value(node.right, scale)
    )


def is_constant_value(node: ast.AST, value: int) -> bool:
    return constant_value(node, {}) == value


def name_of(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    return None


def same_expr(left: ast.AST, right: ast.AST) -> bool:
    return canonical_expr(left) == canonical_expr(right)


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


def range_key(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Subscript):
        return canonical_expr(node)
    return None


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


def expression_comment(
    indent: str,
    range_name: str,
    expression: str,
    expression_lines: list[str],
    node: ast.AST,
    value_range: ValueRange | None,
) -> list[str]:
    lines: list[str] = []
    if value_range is not None:
        lines.append(f"{indent}# derived range: {range_name} {format_value_range(value_range)}\n")
    lines.extend(expr_comment_lines(indent, expression, expression_lines))
    lines.extend(math_comment_lines(indent, node))
    return lines


def expr_comment_lines(indent: str, expression: str, expression_lines: list[str]) -> list[str]:
    if len(expression_lines) == 1 and len(expression) <= MAX_EXPR_COMMENT_WIDTH:
        return [f"{indent}# expr: {expression}\n"]

    lines = [f"{indent}# expr:\n"]
    for line in expression_lines:
        lines.append(f"{indent}#     {line}\n")
    return lines


def math_comment_lines(indent: str, node: ast.AST) -> list[str]:
    if not contains_floor_div(node):
        return []

    block = render_math_block(node)
    if block.height > MAX_MATH_COMMENT_HEIGHT or block.width > MAX_MATH_COMMENT_WIDTH:
        return []

    lines = [f"{indent}# math:\n"]
    for line in block.lines:
        lines.append(f"{indent}# {line.rstrip()}\n")
    return lines


def contains_floor_div(node: ast.AST) -> bool:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.FloorDiv):
        return True
    return any(contains_floor_div(child) for child in ast.iter_child_nodes(node))


def render_math_block(node: ast.AST, parent_precedence: int = 0) -> MathBlock:
    if isinstance(node, ast.BinOp):
        precedence = operator_precedence(node.op)
        if precedence < parent_precedence:
            return MathBlock([render_math_inline(node, parent_precedence)], 0)

        if isinstance(node.op, ast.FloorDiv):
            numerator = render_math_block(node.left, precedence)
            denominator = render_math_block(node.right, precedence + 1)
            width = max(numerator.width, denominator.width)
            numerator_lines = align_math_lines(numerator, width)
            return MathBlock(
                numerator_lines
                + ["-" * width]
                + align_math_lines(denominator, width),
                len(numerator_lines),
            )

        left = render_math_block(node.left, precedence)
        right_parent_precedence = precedence + (1 if isinstance(node.op, (ast.Sub, ast.FloorDiv)) else 0)
        right = render_math_block(node.right, right_parent_precedence)
        if left.height == 1 and right.height == 1:
            return MathBlock([render_math_inline(node, parent_precedence)], 0)
        return join_math_blocks(left, f" {operator_text(node.op)} ", right)

    return MathBlock([render_math_inline(node)], 0)


def align_math_lines(block: MathBlock, width: int) -> list[str]:
    if block.width == width:
        return [line.ljust(width) for line in block.lines]
    return [line.center(width) for line in block.lines]


def join_math_blocks(left: MathBlock, operator: str, right: MathBlock) -> MathBlock:
    anchor = max(left.anchor, right.anchor)
    height = max(anchor - left.anchor + left.height, anchor - right.anchor + right.height)
    lines: list[str] = []

    for index in range(height):
        left_index = index - (anchor - left.anchor)
        right_index = index - (anchor - right.anchor)
        left_text = math_line_at(left, left_index)
        right_text = math_line_at(right, right_index)
        separator = operator if index == anchor else " " * len(operator)
        lines.append(f"{left_text}{separator}{right_text}")

    return MathBlock([line.rstrip() for line in lines], anchor)


def math_line_at(block: MathBlock, index: int) -> str:
    if 0 <= index < block.height:
        return block.lines[index].ljust(block.width)
    return " " * block.width


def render_math_inline(node: ast.AST, parent_precedence: int = 0) -> str:
    if isinstance(node, ast.BinOp):
        precedence = operator_precedence(node.op)
        left = render_math_inline(node.left, precedence)
        right_parent = precedence + (1 if isinstance(node.op, ast.Sub | ast.FloorDiv) else 0)
        right = render_math_inline(node.right, right_parent)
        if isinstance(node.op, ast.Pow):
            text = f"{left}**{right}"
        else:
            text = f"{left} {operator_text(node.op)} {right}"
        if precedence < parent_precedence:
            return f"({text})"
        return text
    if isinstance(node, ast.Call):
        args = ", ".join(render_math_inline(arg) for arg in node.args)
        return f"{ast.unparse(node.func)}({args})"
    return ast.unparse(node)


def operator_precedence(op: ast.operator) -> int:
    if isinstance(op, ast.Pow):
        return 4
    if isinstance(op, ast.Mult | ast.FloorDiv):
        return 3
    if isinstance(op, ast.Add | ast.Sub):
        return 2
    return 1


def derived_fact_comment(
    indent: str,
    node: ast.AST,
    expression: str,
    context: ProofContext,
) -> list[str]:
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
        left = node.left
        right = node.comparators[0]
        op = compare_op_text(node.ops[0])
        if op is not None:
            left_name = left.id if isinstance(left, ast.Name) else None
            right_name = right.id if isinstance(right, ast.Name) else None
            left_value = constant_value(left, context.constants)
            right_value = constant_value(right, context.constants)

            if left_name is not None and right_value is not None:
                value_range = apply_named_bound(
                    context.ranges.get(left_name, ValueRange(0, UINT256_MAX)),
                    op,
                    right_value,
                )
                return [f"{indent}# derived range: {left_name} {format_value_range(value_range)}\n"]

            if right_name is not None and left_value is not None:
                value_range = apply_named_bound(
                    context.ranges.get(right_name, ValueRange(0, UINT256_MAX)),
                    reverse_compare(op),
                    left_value,
                )
                return [f"{indent}# derived range: {right_name} {format_value_range(value_range)}\n"]

    return [f"{indent}# derived fact: {expression}\n"]


def format_value_range(value_range: ValueRange) -> str:
    return f"[{format_int(value_range.lo)}, {format_int(value_range.hi)}]"


def format_int(value: int) -> str:
    if value == UINT256_MAX:
        return "2**256 - 1"
    if abs(value) < 10_000:
        return str(value)

    sign = "-" if value < 0 else ""
    magnitude = abs(value)
    near_power = format_near_power_of_ten(magnitude)
    if near_power is not None:
        return f"{sign}{near_power}"

    exponent = 0
    while magnitude % 10 == 0:
        magnitude //= 10
        exponent += 1

    if exponent >= 4:
        if magnitude == 1:
            return f"{sign}10**{exponent}"
        return f"{sign}{format_small_int(magnitude)} * 10**{exponent}"

    return f"{sign}{format_small_int(magnitude * 10**exponent)}"


def format_near_power_of_ten(value: int) -> str | None:
    for exponent in range(len(str(value)) - 1, 3, -1):
        base = 10**exponent
        if value <= base:
            continue
        remainder = value - base
        if remainder >= base:
            continue
        formatted_remainder = format_int(remainder)
        if "**" in formatted_remainder or len(formatted_remainder) < len(str(remainder)):
            return f"10**{exponent} + {formatted_remainder}"
        if remainder in (1, 2, 3):
            return f"10**{exponent} + {remainder}"
    return None


def format_small_int(value: int) -> str:
    return f"{value:_}"


def format_statement(indent: str, prefix: str, expression: str) -> list[str]:
    expression_lines = expression.splitlines()
    lines = [f"{indent}{prefix}{expression_lines[0]}\n"]
    for line in expression_lines[1:]:
        lines.append(f"{line}\n")
    lines.append("\n")
    return lines
