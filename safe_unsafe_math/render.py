import ast
import textwrap

from safe_unsafe_math.model import MathBlock, ProofContext, UINT256_MAX, ValueRange
from safe_unsafe_math.ranges import range_bound_from_compare
from safe_unsafe_math.syntax import compare_op_text, op_precedence, op_text


BLOCK_LINE = "# --------------------------------------------------"
MAX_EXPR_COMMENT_WIDTH = 88
MAX_MATH_COMMENT_WIDTH = 96
MAX_MATH_COMMENT_HEIGHT = 18


def render_call(name: str, args: list[str], indent: str) -> str:
    inline = f"{name}({', '.join(args)})"
    if "\n" not in inline and len(inline) <= 72:
        return inline

    child_indent = indent + " " * 4
    lines = [f"{name}("]
    for arg in args:
        arg_lines = arg.splitlines()
        lines.append(f"{child_indent}{arg_lines[0]}")
        lines.extend(arg_lines[1:])
        lines[-1] = f"{lines[-1]},"
    lines.append(f"{indent})")
    return "\n".join(lines)


def render_source_expr(node: ast.AST) -> str:
    if isinstance(node, ast.BinOp):
        left = render_source_expr(node.left)
        right = render_source_expr(node.right)
        if isinstance(node.op, ast.Pow):
            return f"({left}**{right})"
        return f"({left} {op_text(node.op)} {right})"
    if isinstance(node, ast.Call):
        args = ", ".join(render_source_expr(arg) for arg in node.args)
        return f"{ast.unparse(node.func)}({args})"
    return ast.unparse(node)


def render_safe_binop(node: ast.BinOp, left: str, right: str, indent: str) -> str:
    operator = op_text(node.op)
    inline = f"{left}{operator}{right}" if operator == "**" else f"{left} {operator} {right}"
    if "\n" not in inline and len(inline) <= 72:
        return f"({inline})"

    child_indent = indent + " " * 4
    lines = ["("]
    lines.extend(f"{child_indent}{line}" for line in expression_text_lines(left))
    right_lines = expression_text_lines(right)
    if right_lines:
        separator = operator if operator == "**" else f"{operator} "
        lines.append(f"{child_indent}{separator}{right_lines[0]}")
        lines.extend(f"{child_indent}{line}" for line in right_lines[1:])
    lines.append(f"{indent})")
    return "\n".join(lines)


def expression_text_lines(expression: str) -> list[str]:
    return [line.strip() for line in textwrap.dedent(expression).strip().splitlines()]


def comment_block(indent: str, title: str, main_lines: list[str]) -> list[str]:
    lines = [f"{indent}{BLOCK_LINE}\n", f"{indent}# {title}\n"]
    lines.extend(f"{indent}# {line}\n" for line in main_lines)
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
    return [f"{indent}# expr:\n"] + [f"{indent}#     {line}\n" for line in expression_lines]


def math_comment_lines(indent: str, node: ast.AST) -> list[str]:
    if not contains_floor_div(node):
        return []

    block = render_math_block(node)
    if block.height > MAX_MATH_COMMENT_HEIGHT or block.width > MAX_MATH_COMMENT_WIDTH:
        return []
    return [f"{indent}# math:\n"] + [f"{indent}# {line.rstrip()}\n" for line in block.lines]


def contains_floor_div(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.BinOp)
        and isinstance(node.op, ast.FloorDiv)
        or any(contains_floor_div(child) for child in ast.iter_child_nodes(node))
    )


def render_math_block(node: ast.AST, parent_precedence: int = 0) -> MathBlock:
    if not isinstance(node, ast.BinOp):
        return MathBlock([render_math_inline(node)], 0)

    precedence = op_precedence(node.op)
    if precedence < parent_precedence:
        return MathBlock([render_math_inline(node, parent_precedence)], 0)
    if isinstance(node.op, ast.FloorDiv):
        numerator = render_math_block(node.left, precedence)
        denominator = render_math_block(node.right, precedence + 1)
        width = max(numerator.width, denominator.width)
        numerator_lines = align_math_lines(numerator, width)
        return MathBlock(
            numerator_lines + ["-" * width] + align_math_lines(denominator, width),
            len(numerator_lines),
        )

    right_precedence = precedence + (1 if isinstance(node.op, (ast.Sub, ast.FloorDiv)) else 0)
    left = render_math_block(node.left, precedence)
    right = render_math_block(node.right, right_precedence)
    if left.height == 1 and right.height == 1:
        return MathBlock([render_math_inline(node, parent_precedence)], 0)
    return join_math_blocks(left, f" {op_text(node.op)} ", right)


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
        separator = operator if index == anchor else " " * len(operator)
        left_text = math_line_at(left, left_index)
        right_text = math_line_at(right, right_index)
        lines.append(f"{left_text}{separator}{right_text}")

    return MathBlock([line.rstrip() for line in lines], anchor)


def math_line_at(block: MathBlock, index: int) -> str:
    if 0 <= index < block.height:
        return block.lines[index].ljust(block.width)
    return " " * block.width


def render_math_inline(node: ast.AST, parent_precedence: int = 0) -> str:
    if isinstance(node, ast.BinOp):
        precedence = op_precedence(node.op)
        left = render_math_inline(node.left, precedence)
        right_precedence = precedence + (1 if isinstance(node.op, (ast.Sub, ast.FloorDiv)) else 0)
        right = render_math_inline(node.right, right_precedence)
        operator = op_text(node.op)
        text = f"{left}**{right}" if operator == "**" else f"{left} {operator} {right}"
        return f"({text})" if precedence < parent_precedence else text
    if isinstance(node, ast.Call):
        args = ", ".join(render_math_inline(arg) for arg in node.args)
        return f"{ast.unparse(node.func)}({args})"
    return ast.unparse(node)


def derived_fact_comment(
    indent: str,
    node: ast.AST,
    expression: str,
    context: ProofContext,
) -> list[str]:
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
        op = compare_op_text(node.ops[0])
        if op is not None:
            bound = range_bound_from_compare(context, node.left, op, node.comparators[0])
            if bound is not None:
                name, value_range = bound
                return [f"{indent}# derived range: {name} {format_value_range(value_range)}\n"]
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
        prefix = "" if magnitude == 1 else f"{format_small_int(magnitude)} * "
        return f"{sign}{prefix}10**{exponent}"
    return f"{sign}{format_small_int(magnitude * 10**exponent)}"


def format_near_power_of_ten(value: int) -> str | None:
    for exponent in range(len(str(value)) - 1, 3, -1):
        base = 10**exponent
        if value <= base or value - base >= base:
            continue
        remainder = value - base
        formatted = format_int(remainder)
        if "**" in formatted or len(formatted) < len(str(remainder)) or remainder in (1, 2, 3):
            return f"10**{exponent} + {formatted}"
    return None


def format_small_int(value: int) -> str:
    return f"{value:_}"


def format_statement(indent: str, prefix: str, expression: str) -> list[str]:
    expression_lines = expression.splitlines()
    lines = [f"{indent}{prefix}{expression_lines[0]}\n"]
    lines.extend(f"{line}\n" for line in expression_lines[1:])
    lines.append("\n")
    return lines
