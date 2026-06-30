N_COINS: constant(uint256) = 2
A_MULTIPLIER: constant(uint256) = 10000


@external
@view
def get_p(xp: uint256[N_COINS], D: uint256, A_gamma: uint256[N_COINS]) -> uint256:
    x0: uint256 = xp[0]
    x1: uint256 = xp[1]
    A: uint256 = A_gamma[0]
    gamma: uint256 = A_gamma[1]

    # --------------------------------------------------
    # invariants
    # x0 > 0
    # x0 <= 10**18
    # x1 > 0
    # x1 <= 10**18
    # D >= 10**18
    # D <= 10**24
    # A <= 10**12
    # gamma <= 10**12
    # --------------------------------------------------

    # expr: (((4 * x0 * x1) // D) * 10**36) // D
    K0: uint256 = unsafe_div(
        unsafe_mul(unsafe_div(unsafe_mul(unsafe_mul(4, x0), x1), D), (10**36)),
        D,
    )

    # expr: gamma + 10**18
    gamma_plus_one: uint256 = unsafe_add(gamma, (10**18))

    # expr: K0 ** 2
    K0_squared: uint256 = pow_mod256(K0, 2)

    # expr: (((2 * K0_squared) // 10**36) * K0) // 10**36
    GK0_term_1: uint256 = unsafe_div(
        unsafe_mul(unsafe_div(unsafe_mul(2, K0_squared), (10**36)), K0),
        (10**36),
    )

    # expr: gamma_plus_one ** 2
    GK0_term_2: uint256 = pow_mod256(gamma_plus_one, 2)

    # expr: ((K0_squared // 10**36) * (2 * gamma + 3 * 10**18)) // 10**18
    GK0_term_3: uint256 = unsafe_div(
        unsafe_mul(
            unsafe_div(K0_squared, (10**36)),
            unsafe_add(unsafe_mul(2, gamma), (3 * (10**18))),
        ),
        (10**18),
    )

    # expr: GK0_term_1 + GK0_term_2
    GK0_terms: uint256 = unsafe_add(GK0_term_1, GK0_term_2)

    # --------------------------------------------------
    # invariants
    # GK0_terms >= GK0_term_3
    # --------------------------------------------------
    # expr: GK0_terms - GK0_term_3
    GK0: uint256 = unsafe_sub(GK0_terms, GK0_term_3)

    # expr: (A * gamma ** 2) // A_MULTIPLIER
    NNAG2: uint256 = unsafe_div(unsafe_mul(A, pow_mod256(gamma, 2)), A_MULTIPLIER)

    # expr: GK0 + (((NNAG2 * x0) // D) * K0) // 10**36
    denominator: uint256 = unsafe_add(
        GK0,
        unsafe_div(
            unsafe_mul(unsafe_div(unsafe_mul(NNAG2, x0), D), K0),
            (10**36),
        ),
    )

    # expr: GK0 + (((NNAG2 * x1) // D) * K0) // 10**36
    numerator_term: uint256 = unsafe_add(
        GK0,
        unsafe_div(
            unsafe_mul(unsafe_div(unsafe_mul(NNAG2, x1), D), K0),
            (10**36),
        ),
    )

    # --------------------------------------------------
    # invariants
    # denominator > 0
    # --------------------------------------------------
    # expr: (x0 * numerator_term // x1 * 10**18) // denominator
    return unsafe_div(
        unsafe_mul(unsafe_div(unsafe_mul(x0, numerator_term), x1), (10**18)),
        denominator,
    )
