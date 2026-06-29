N_COINS: constant(uint256) = 2
A_MULTIPLIER: constant(uint256) = 10000


@external
@view
def get_p_safe_assumed(xp: uint256[N_COINS], D: uint256, A_gamma: uint256[N_COINS]) -> uint256:
    x0: uint256 = xp[0]
    x1: uint256 = xp[1]
    A: uint256 = A_gamma[0]
    gamma: uint256 = A_gamma[1]

    # pragma venom-assume x0 > 0
    # pragma venom-assume x0 <= 10**18
    # pragma venom-assume x1 > 0
    # pragma venom-assume x1 <= 10**18
    # pragma venom-assume D >= 10**18
    # pragma venom-assume D <= 10**24
    # pragma venom-assume A <= 10**12
    # pragma venom-assume gamma <= 10**12

    K0: uint256 = (((4 * x0 * x1) // D) * 10**36) // D

    gamma_plus_one: uint256 = gamma + 10**18
    K0_squared: uint256 = K0 * K0
    GK0: uint256 = (
        (((2 * K0_squared) // 10**36) * K0) // 10**36
        + gamma_plus_one * gamma_plus_one
        - (((K0_squared // 10**36) * (2 * gamma + 3 * 10**18)) // 10**18)
    )

    NNAG2: uint256 = (A * gamma * gamma) // A_MULTIPLIER

    denominator: uint256 = GK0 + (((NNAG2 * x0) // D) * K0) // 10**36
    numerator_term: uint256 = GK0 + (((NNAG2 * x1) // D) * K0) // 10**36

    return (x0 * numerator_term // x1 * 10**18) // denominator
