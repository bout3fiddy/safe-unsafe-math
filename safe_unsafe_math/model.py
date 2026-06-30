import ast
from dataclasses import dataclass, field


UINT256_MAX = 2**256 - 1

SAFE_OPS = {
    "safeadd": "unsafe_add",
    "safesub": "unsafe_sub",
    "safemul": "unsafe_mul",
    "safediv": "unsafe_div",
    "safepow": "pow_mod256",
}


class TransformError(Exception):
    pass


@dataclass(frozen=True)
class ValueRange:
    lo: int
    hi: int


@dataclass
class ProofContext:
    constants: dict[str, int]
    ranges: dict[str, ValueRange] = field(default_factory=dict)
    relations: list[tuple[str, str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class RewriteResult:
    text: str
    changed: bool
    value_range: ValueRange | None


@dataclass(frozen=True)
class CompilerProofs:
    safe_operations: frozenset[tuple[str, str]]


@dataclass(frozen=True)
class StatementMatch:
    indent: str
    prefix: str
    expression: str
    expression_lines: list[str]
    target_name: str | None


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


@dataclass
class TransformState:
    lines: list[str]
    constants: dict[str, int]
    proofs: CompilerProofs
    index: int = 0
    in_function: bool = False
    active: bool = False
    seen_invariants: bool = False
    output: list[str] = field(default_factory=list)
    context: ProofContext = field(init=False)

    def __post_init__(self) -> None:
        self.context = ProofContext(self.constants)
