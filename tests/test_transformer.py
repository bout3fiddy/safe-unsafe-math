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
        self.assertIn("# expr", transformed)
        self.assertIn("# (a * b)", transformed)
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


if __name__ == "__main__":
    unittest.main()
