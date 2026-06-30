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
        self.assertIn("# derived range: c [0, 10**36]", transformed)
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

        self.assertIn("# derived range: return [0, 10**24]", transformed)
        self.assertIn("pow_mod256(a, 2)", transformed)

    def test_keeps_single_line_expr_and_adds_fraction_math_layout(self) -> None:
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
            "    # derived range: result [0, 10**54]\n"
            "    # expr: (a * b // d * 10**18) // b\n"
            "    # math:\n"
            "    # a * b\n"
            "    # ----- * 10**18\n"
            "    #   d\n"
            "    # --------------\n"
            "    #       b\n"
            "    result: uint256 = (((unsafe_mul(a, b) // d) * (10**18)) // b)\n",
            transformed,
        )
        self.assertNotIn("unsafe_div", transformed)

    def test_aligns_addition_with_outer_fraction_bar(self) -> None:
        source = """\
@external
@pure
def f(base: uint256, a: uint256, b: uint256, c: uint256, d: uint256) -> uint256:
    # @unsafe-math require base <= 10**18
    # @unsafe-math require a <= 10**18
    # @unsafe-math require b > 0
    # @unsafe-math require c <= 10**18
    # @unsafe-math require d > 0
    return base + (((a // b) * c) // d)
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "probe.vy"
            path.write_text(source, encoding="utf-8")

            transformed = transform_file(path)

        self.assertIn("# invariants", transformed)
        self.assertNotIn("unsafe_", transformed)

    def test_later_require_comments_are_derived_facts(self) -> None:
        source = """\
@external
@pure
def f(a: uint256, b: uint256) -> uint256:
    # @unsafe-math require a <= 10**18
    # @unsafe-math require b <= 10**18
    c: uint256 = a * b
    # @unsafe-math require c > 0
    return c
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "probe.vy"
            path.write_text(source, encoding="utf-8")

            transformed = transform_file(path)

        self.assertEqual(transformed.count("# invariants"), 1)
        self.assertIn("# derived range: c [1, 10**36]", transformed)

    def test_derives_gk0_subtraction_range_without_extra_invariant(self) -> None:
        source = """\
N_COINS: constant(uint256) = 2

@external
@view
def f(xp: uint256[N_COINS], D: uint256, A_gamma: uint256[N_COINS]) -> uint256:
    x0: uint256 = xp[0]
    x1: uint256 = xp[1]
    A: uint256 = A_gamma[0]
    gamma: uint256 = A_gamma[1]

    # @unsafe-math require x0 > 0
    # @unsafe-math require x0 <= 10**18
    # @unsafe-math require x1 > 0
    # @unsafe-math require x1 <= 10**18
    # @unsafe-math require D >= x0 + x1
    # @unsafe-math require D >= 10**18
    # @unsafe-math require D <= 10**24
    # @unsafe-math require A <= 10**12
    # @unsafe-math require gamma > 0
    # @unsafe-math require gamma <= 10**12

    K0: uint256 = (((4 * x0 * x1) // D) * 10**36) // D
    gamma_plus_one: uint256 = gamma + 10**18
    K0_squared: uint256 = K0 * K0
    GK0: uint256 = (
        (((2 * K0_squared) // 10**36) * K0) // 10**36
        + gamma_plus_one * gamma_plus_one
        - (((K0_squared // 10**36) * (2 * gamma + 3 * 10**18)) // 10**18)
    )
    return GK0
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "probe.vy"
            path.write_text(source, encoding="utf-8")

            transformed = transform_file(path)

        self.assertEqual(transformed.count("# invariants"), 1)
        self.assertIn("# derived range: K0 [0, 4 * 10**36]", transformed)
        self.assertIn(
            "    # expr:\n"
            "    #     (\n"
            "    #         (((2 * K0_squared) // 10**36) * K0) // 10**36\n",
            transformed,
        )
        self.assertIn(
            "    # -------------- * K0                                     ---------- * "
            "(2 * gamma + 3 * 10**18)\n",
            transformed,
        )
        self.assertIn("unsafe_mul(gamma_plus_one, gamma_plus_one)", transformed)
        self.assertIn("unsafe_add((2 * gamma), (3 * (10**18)))", transformed)
        self.assertNotIn("unsafe_sub", transformed)
        self.assertNotIn("@unsafe-math require", transformed)


if __name__ == "__main__":
    unittest.main()
