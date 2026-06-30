import ast
from dataclasses import replace

from safe_unsafe_math.model import (
    ProofContext,
    TransformError,
    UINT256_MAX,
    ValueRange,
)
from safe_unsafe_math.syntax import (
    canonical_expr,
    compare_op_text,
    constant_value,
    range_key,
    reverse_compare,
)


def apply_invariant(
    context: ProofContext,
    node: ast.AST,
    expression: str,
    line_no: int,
) -> None:
    if not isinstance(node, ast.Compare) or len(node.ops) != 1 or len(node.comparators) != 1:
        raise TransformError(f"line {line_no}: invariant must be a single comparison: {expression}")

    op = compare_op_text(node.ops[0])
    if op is None:
        raise TransformError(f"line {line_no}: unsupported invariant comparison: {expression}")

    context.relations.append((canonical_expr(node.left), op, canonical_expr(node.comparators[0])))
    bound = range_bound_from_compare(context, node.left, op, node.comparators[0])
    if bound is not None:
        name, value_range = bound
        context.ranges[name] = value_range


def range_bound_from_compare(
    context: ProofContext,
    left: ast.AST,
    op: str,
    right: ast.AST,
) -> tuple[str, ValueRange] | None:
    left_key = range_key(left)
    right_key = range_key(right)
    left_value = constant_value(left, context.constants)
    right_value = constant_value(right, context.constants)

    if left_key is not None and right_value is not None:
        current = context.ranges.get(left_key, ValueRange(0, UINT256_MAX))
        return left_key, apply_named_bound(current, op, right_value)
    if right_key is not None and left_value is not None:
        current = context.ranges.get(right_key, ValueRange(0, UINT256_MAX))
        return right_key, apply_named_bound(current, reverse_compare(op), left_value)
    return None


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


def range_of(node: ast.AST, context: ProofContext) -> ValueRange | None:
    value = constant_value(node, context.constants)
    if value is not None:
        return ValueRange(value, value)

    key = range_key(node)
    if key is not None:
        return context.ranges.get(key)
    if not isinstance(node, ast.BinOp):
        return None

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
    if isinstance(node.op, ast.FloorDiv) and right.lo > 0:
        return ValueRange(left.lo // right.hi, left.hi // right.lo)
    if isinstance(node.op, ast.Pow):
        return ValueRange(pow(left.lo, right.lo), pow(left.hi, right.hi))
    return None


def knows_relation(context: ProofContext, left: ast.AST, needed_op: str, right: ast.AST) -> bool:
    left_key = canonical_expr(left)
    right_key = canonical_expr(right)
    for fact_left, fact_op, fact_right in context.relations:
        if (
            fact_left == left_key
            and fact_right == right_key
            and relation_implies(fact_op, needed_op)
        ):
            return True
        if (
            fact_left == right_key
            and fact_right == left_key
            and relation_implies(reverse_compare(fact_op), needed_op)
        ):
            return True
    return False


def relation_implies(actual: str, needed: str) -> bool:
    return (
        actual == needed
        or actual == ">" and needed == ">="
        or actual == "<" and needed == "<="
        or actual == "==" and needed in ("<=", ">=")
    )
