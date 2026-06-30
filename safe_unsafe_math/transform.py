from pathlib import Path

from safe_unsafe_math.model import ProofContext, TransformError, TransformState
from safe_unsafe_math.proofs import collect_compiler_proofs
from safe_unsafe_math.ranges import apply_invariant
from safe_unsafe_math.render import (
    comment_block,
    derived_fact_comment,
    expression_comment,
    format_statement,
)
from safe_unsafe_math.rewriter import rewrite_expression
from safe_unsafe_math.syntax import (
    INVARIANT_RE,
    bracket_delta,
    collect_constants,
    is_comment_or_blank,
    is_top_level_boundary,
    is_top_level_function,
    match_statement,
    parse_expression,
)


def transform_file(source: Path) -> str:
    if not source.exists():
        raise TransformError(f"{source}: file does not exist")

    lines = source.read_text(encoding="utf-8").splitlines(keepends=True)
    state = TransformState(
        lines=lines,
        constants=collect_constants(lines),
        proofs=collect_compiler_proofs(source, lines),
    )
    return transform_lines(state)


def transform_lines(state: TransformState) -> str:
    while state.index < len(state.lines):
        line = state.lines[state.index]

        if is_top_level_function(line):
            start_function(state)
            state.output.append(line)
            state.index += 1
            continue

        if state.in_function and is_top_level_boundary(line):
            end_function(state)
            continue

        if state.in_function:
            invariant_group = read_invariant_group(state)
            if invariant_group is not None:
                transform_invariants(state, *invariant_group)
                continue

        if state.in_function and state.active:
            if is_comment_or_blank(line):
                state.output.append(line)
                state.index += 1
            else:
                transform_statement(state)
            continue

        state.output.append(line)
        state.index += 1

    return "".join(state.output).rstrip() + "\n"


def start_function(state: TransformState) -> None:
    state.in_function = True
    state.active = False
    state.seen_invariants = False
    state.context = ProofContext(state.constants)


def end_function(state: TransformState) -> None:
    state.in_function = False
    state.active = False


def read_invariant_group(state: TransformState) -> tuple[list[str], str, int] | None:
    expressions: list[str] = []
    indent = ""
    line_no = state.index + 1

    while state.index < len(state.lines):
        match = INVARIANT_RE.match(state.lines[state.index].rstrip("\n"))
        if match is None:
            break
        indent = indent or match.group(1)
        expressions.append(match.group(2).strip())
        state.index += 1

    if not expressions:
        return None
    return expressions, indent, line_no


def transform_invariants(
    state: TransformState,
    expressions: list[str],
    indent: str,
    line_no: int,
) -> None:
    state.active = True
    if state.seen_invariants:
        for expression in expressions:
            node = parse_expression(expression, line_no)
            state.output.extend(derived_fact_comment(indent, node, expression, state.context))
            apply_invariant(state.context, node, expression, line_no)
        return

    state.seen_invariants = True
    state.output.extend(comment_block(indent, "invariants", expressions))
    for expression in expressions:
        apply_invariant(state.context, parse_expression(expression, line_no), expression, line_no)


def transform_statement(state: TransformState) -> None:
    start = state.index
    statement_lines = read_statement_lines(state)
    match = match_statement(statement_lines)
    if match is None:
        state.output.extend(statement_lines)
        return

    node = parse_expression(match.expression, start + 1)
    result = rewrite_expression(node, state.context, state.proofs, match.indent)

    if result.changed:
        range_name = match.target_name or "return"
        state.output.extend(
            expression_comment(
                match.indent,
                range_name,
                match.expression,
                match.expression_lines,
                node,
                result.value_range,
            )
        )
        state.output.extend(format_statement(match.indent, match.prefix, result.text))
        if state.index < len(state.lines) and not state.lines[state.index].strip():
            state.index += 1
    else:
        state.output.extend(statement_lines)

    if match.target_name is not None and result.value_range is not None:
        state.context.ranges[match.target_name] = result.value_range


def read_statement_lines(state: TransformState) -> list[str]:
    statement_lines: list[str] = []
    balance = 0

    while state.index < len(state.lines):
        line = state.lines[state.index]
        statement_lines.append(line)
        balance += bracket_delta(line)
        state.index += 1
        if balance <= 0:
            break

    return statement_lines
