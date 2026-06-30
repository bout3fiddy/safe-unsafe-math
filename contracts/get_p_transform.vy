N_COINS: constant(uint256) = 2
A_MULTIPLIER: constant(uint256) = 10000


@external
@view
def get_p(xp: uint256[N_COINS], D: uint256, A_gamma: uint256[N_COINS]) -> uint256:
    assert D > 10**17 - 1 and D < 10**15 * 10**18 + 1, "unsafe D values"

    gamma: uint256 = A_gamma[1]

    # @unsafe-math require xp[0] > 0
    # @unsafe-math require xp[0] <= 10**18
    # @unsafe-math require xp[1] > 0
    # @unsafe-math require xp[1] <= 10**18
    # @unsafe-math require D >= xp[0] + xp[1]
    # @unsafe-math require D >= 10**18
    # @unsafe-math require D <= 10**24
    # @unsafe-math require A_gamma[0] <= 10**12
    # @unsafe-math require gamma > 0
    # @unsafe-math require gamma <= 10**12

    K0: uint256 = (((4 * xp[0] * xp[1]) // D) * 10**36) // D

    gamma_plus_one: uint256 = gamma + 10**18
    K0_squared: uint256 = K0 * K0
    GK0: uint256 = (
        (((2 * K0_squared) // 10**36) * K0) // 10**36
        + gamma_plus_one * gamma_plus_one
        - (((K0_squared // 10**36) * (2 * gamma + 3 * 10**18)) // 10**18)
    )

    NNAG2: uint256 = (A_gamma[0] * gamma * gamma) // A_MULTIPLIER

    denominator: uint256 = GK0 + (((NNAG2 * xp[0]) // D) * K0) // 10**36
    numerator_term: uint256 = GK0 + (((NNAG2 * xp[1]) // D) * K0) // 10**36

    return (xp[0] * numerator_term // xp[1] * 10**18) // denominator
