N_COINS: constant(uint256) = 2
A_MULTIPLIER: constant(uint256) = 10000


@external
@view
def get_p(xp: uint256[N_COINS], D: uint256, A_gamma: uint256[N_COINS]) -> uint256:
    x0: uint256 = xp[0]
    x1: uint256 = xp[1]
    A: uint256 = A_gamma[0]
    gamma: uint256 = A_gamma[1]

    # @unsafe-math require x0 > 0
    # @unsafe-math require x0 <= 10**18
    # @unsafe-math require x1 > 0
    # @unsafe-math require x1 <= 10**18
    # @unsafe-math require D >= 10**18
    # @unsafe-math require D <= 10**24
    # @unsafe-math require A <= 10**12
    # @unsafe-math require gamma <= 10**12

    K0: uint256 = (((4 * x0 * x1) // D) * 10**36) // D

    gamma_plus_one: uint256 = gamma + 10**18
    K0_squared: uint256 = K0 ** 2
    GK0_term_1: uint256 = (((2 * K0_squared) // 10**36) * K0) // 10**36
    GK0_term_2: uint256 = gamma_plus_one ** 2
    GK0_term_3: uint256 = ((K0_squared // 10**36) * (2 * gamma + 3 * 10**18)) // 10**18
    GK0_terms: uint256 = GK0_term_1 + GK0_term_2

    # @unsafe-math require GK0_terms >= GK0_term_3
    GK0: uint256 = GK0_terms - GK0_term_3

    NNAG2: uint256 = (A * gamma ** 2) // A_MULTIPLIER

    denominator: uint256 = GK0 + (((NNAG2 * x0) // D) * K0) // 10**36
    numerator_term: uint256 = GK0 + (((NNAG2 * x1) // D) * K0) // 10**36

    # @unsafe-math require denominator > 0
    return (x0 * numerator_term // x1 * 10**18) // denominator
