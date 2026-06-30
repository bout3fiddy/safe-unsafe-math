import ast
import re

from safe_unsafe_math.model import StatementMatch, TransformError


INVARIANT_RE = re.compile(r"^(\s*)#\s*@unsafe-math\s+require\s+(.+?)\s*$")
COMPILER_INVARIANT_RE = re.compile(r"^(\s*)#\s*@unsafe-math\s+require\s+(.+?)(\r?\n?)$")
DEF_RE = re.compile(r"^def\s+\w+\s*\(")
CONSTANT_RE = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*constant\([^)]*\)\s*=\s*(.+?)\s*$"
)
ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*\s*:\s*[^=]+?=\s*)(.+)$")
RETURN_RE = re.compile(r"^(return\s+)(.+)$")

OP_INFO = (
    (ast.Add, "+", "safeadd", 2),
    (ast.Sub, "-", "safesub", 2),
    (ast.Mult, "*", "safemul", 3),
    (ast.FloorDiv, "//", "safediv", 3),
    (ast.Pow, "**", "safepow", 4),
)


def parse_expression(expression: str, line_no: int) -> ast.AST:
    try:
        return ast.parse(expression, mode="eval").body
    except SyntaxError as exc:
        raise TransformError(f"line {line_no}: cannot parse expression: {expression}") from exc


def canonical_expression_text(expression: str) -> str:
    return canonical_expr(ast.parse(expression.strip(), mode="eval").body)


def collect_constants(lines: list[str]) -> dict[str, int]:
    constants: dict[str, int] = {}
    for line in lines:
        match = CONSTANT_RE.match(line.strip())
        if match is None:
            continue
        name, expression = match.groups()
        value = constant_value(parse_expression(expression, 1), constants)
        if value is not None:
            constants[name] = value
    return constants


def match_statement(lines: list[str]) -> StatementMatch | None:
    first_line = lines[0]
    indent = first_line[: len(first_line) - len(first_line.lstrip())]
    statement = " ".join(part for part in (line.strip() for line in lines) if part)

    for pattern, marker, target_from_prefix in (
        (ASSIGN_RE, "=", True),
        (RETURN_RE, "return", False),
    ):
        match = pattern.match(statement)
        if match is None:
            continue
        prefix, expression = match.groups()
        target = prefix.split(":", 1)[0].strip() if target_from_prefix else None
        return StatementMatch(
            indent,
            prefix,
            expression,
            source_expr_lines(lines, indent, marker),
            target,
        )
    return None


def source_expr_lines(lines: list[str], indent: str, marker: str) -> list[str]:
    first = lines[0].rstrip("\n")
    if marker == "=":
        first_expression = first[first.find("=") + 1 :].strip()
    else:
        first_expression = first.lstrip()[len(marker) :].strip()

    if len(lines) == 1:
        return [first_expression]

    expression_lines = [first_expression] if first_expression else []
    for line in lines[1:]:
        text = line.rstrip("\n")
        if text.startswith(indent):
            expression_lines.append(text[len(indent) :].rstrip())
        else:
            expression_lines.append(text.lstrip())
    return expression_lines


def bracket_delta(line: str) -> int:
    code = line.split("#", 1)[0]
    return sum(code.count(char) for char in "([{") - sum(code.count(char) for char in ")]}")


def constant_value(node: ast.AST, constants: dict[str, int]) -> int | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return node.value
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        value = constant_value(node.operand, constants)
        return None if value is None else -value
    if not isinstance(node, ast.BinOp):
        return None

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
    if isinstance(node.op, ast.FloorDiv) and right != 0:
        return left // right
    if isinstance(node.op, ast.Pow) and right >= 0:
        return pow(left, right)
    return None


def canonical_expr(node: ast.AST) -> str:
    return ast.dump(node, include_attributes=False)


def range_key(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Subscript):
        return canonical_expr(node)
    return None


def compare_op_text(op: ast.cmpop) -> str | None:
    for kind, text in (
        (ast.Lt, "<"),
        (ast.LtE, "<="),
        (ast.Gt, ">"),
        (ast.GtE, ">="),
        (ast.Eq, "=="),
    ):
        if isinstance(op, kind):
            return text
    return None


def reverse_compare(op: str) -> str:
    return {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "==": "=="}[op]


def op_text(op: ast.operator) -> str:
    return next((text for kind, text, _, _ in OP_INFO if isinstance(op, kind)), ast.unparse(op))


def op_precedence(op: ast.operator) -> int:
    return next((value for kind, _, _, value in OP_INFO if isinstance(op, kind)), 1)


def safe_error_for_op(op: ast.operator) -> str | None:
    return next((error_msg for kind, _, error_msg, _ in OP_INFO if isinstance(op, kind)), None)


def is_top_level_function(line: str) -> bool:
    return DEF_RE.match(line.strip()) is not None and line[:1] not in (" ", "\t")


def is_top_level_boundary(line: str) -> bool:
    return bool(line.strip()) and line[:1] not in (" ", "\t")


def is_comment_or_blank(line: str) -> bool:
    stripped = line.strip()
    return not stripped or stripped.startswith("#")
