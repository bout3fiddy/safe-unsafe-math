import ast

from safe_unsafe_math.model import CompilerProofs, ProofContext, RewriteResult, SAFE_OPS, ValueRange
from safe_unsafe_math.ranges import range_of
from safe_unsafe_math.render import render_call, render_safe_binop, render_source_expr
from safe_unsafe_math.syntax import canonical_expr, constant_value, safe_error_for_op


def rewrite_expression(
    node: ast.AST,
    context: ProofContext,
    proofs: CompilerProofs,
    indent: str,
) -> RewriteResult:
    value_range = range_of(node, context)
    if isinstance(node, ast.BinOp):
        return rewrite_binop(node, context, proofs, indent, value_range)
    if isinstance(node, ast.Call):
        return rewrite_call(node, context, proofs, indent, value_range)
    return RewriteResult(ast.unparse(node), False, value_range)


def rewrite_call(
    node: ast.Call,
    context: ProofContext,
    proofs: CompilerProofs,
    indent: str,
    value_range: ValueRange | None,
) -> RewriteResult:
    child_indent = indent + " " * 4
    args = [rewrite_expression(arg, context, proofs, child_indent) for arg in node.args]
    if not any(arg.changed for arg in args):
        return RewriteResult(ast.unparse(node), False, value_range)
    return RewriteResult(
        render_call(ast.unparse(node.func), [arg.text for arg in args], indent),
        True,
        value_range,
    )


def rewrite_binop(
    node: ast.BinOp,
    context: ProofContext,
    proofs: CompilerProofs,
    indent: str,
    value_range: ValueRange | None,
) -> RewriteResult:
    if constant_value(node, context.constants) is not None:
        return RewriteResult(render_source_expr(node), False, value_range)

    child_indent = indent + " " * 4
    left = rewrite_expression(node.left, context, proofs, child_indent)
    right = rewrite_expression(node.right, context, proofs, child_indent)
    safe_op = safe_error_for_op(node.op)

    if safe_op is not None and (canonical_expr(node), safe_op) in proofs.safe_operations:
        return RewriteResult(
            render_call(SAFE_OPS[safe_op], [left.text, right.text], indent),
            True,
            value_range,
        )
    if not left.changed and not right.changed:
        return RewriteResult(render_source_expr(node), False, value_range)
    return RewriteResult(render_safe_binop(node, left.text, right.text, indent), True, value_range)
