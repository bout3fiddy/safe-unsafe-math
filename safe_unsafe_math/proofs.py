from pathlib import Path

from vyper.compiler.input_bundle import FileInput
from vyper.compiler.phases import CompilerData
from vyper.compiler.settings import OptimizationLevel, Settings, anchor_settings

from safe_unsafe_math.model import CompilerProofs, SAFE_OPS
from safe_unsafe_math.syntax import COMPILER_INVARIANT_RE, canonical_expression_text


def collect_compiler_proofs(source: Path, lines: list[str]) -> CompilerProofs:
    compiler_source = "".join(line_for_compiler(line) for line in lines)
    settings = Settings(optimize=OptimizationLevel.O3, experimental_codegen=True)
    file_input = FileInput(
        contents=compiler_source,
        source_id=0,
        path=source,
        resolved_path=source.resolve(),
    )
    compiler_data = CompilerData(file_input, settings=settings)

    with anchor_settings(settings):
        venom_runtime = compiler_data.venom_runtime

    safe_operations: set[tuple[str, str]] = set()
    for instruction in getattr(venom_runtime, "eliminated_asserts", []):
        if instruction.error_msg not in SAFE_OPS:
            continue
        ast_source = instruction.ast_source
        expression = getattr(ast_source, "node_source_code", None)
        if expression is not None:
            safe_operations.add((canonical_expression_text(expression), instruction.error_msg))

    return CompilerProofs(frozenset(safe_operations))


def line_for_compiler(line: str) -> str:
    match = COMPILER_INVARIANT_RE.match(line)
    if match is None:
        return line
    indent, expression, newline = match.groups()
    return f'{indent}assert {expression.strip()}, "venom-assume"{newline}'
