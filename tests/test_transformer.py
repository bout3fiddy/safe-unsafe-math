import tempfile
import unittest
from pathlib import Path

from safe_unsafe_math.cli import transform_file


class TransformerTest(unittest.TestCase):
    def test_rewrites_invariant_function(self) -> None:
        source = """\
@external
@pure
def f(a: uint256, b: uint256) -> uint256:
    # @unsafe-math require a <= 10**18
    # @unsafe-math require b <= 10**18
    c: uint256 = a * b
    return c
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "probe.vy"
            path.write_text(source, encoding="utf-8")

            transformed = transform_file(path)

        self.assertIn("# invariants", transformed)
        self.assertIn("# a <= 10**18", transformed)
        self.assertIn("# expr: a * b", transformed)
        self.assertIn("unsafe_mul(a, b)", transformed)
        self.assertNotIn("@unsafe-math require", transformed)

    def test_rewrites_proven_exponent(self) -> None:
        source = """\
@external
@pure
def f(a: uint256) -> uint256:
    # @unsafe-math require a <= 10**12
    return a ** 2
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "probe.vy"
            path.write_text(source, encoding="utf-8")

            transformed = transform_file(path)

        self.assertIn("pow_mod256(a, 2)", transformed)

    def test_keeps_expression_comment_single_line_for_fractions(self) -> None:
        source = """\
@external
@pure
def f(a: uint256, b: uint256, d: uint256) -> uint256:
    # @unsafe-math require a <= 10**18
    # @unsafe-math require b > 0
    # @unsafe-math require b <= 10**18
    # @unsafe-math require d > 0
    result: uint256 = (a * b // d * 10**18) // b
    return result
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "probe.vy"
            path.write_text(source, encoding="utf-8")

            transformed = transform_file(path)

        self.assertIn("# expr: (a * b // d * 10**18) // b", transformed)
        self.assertIn(
            "# expr: (a * b // d * 10**18) // b\n"
            "    result: uint256 = unsafe_div(",
            transformed,
        )
        self.assertIn("), b)\n\n    return result", transformed)


if __name__ == "__main__":
    unittest.main()
