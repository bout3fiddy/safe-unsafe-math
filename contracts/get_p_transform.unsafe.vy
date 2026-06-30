N_COINS: constant(uint256) = 2
A_MULTIPLIER: constant(uint256) = 10000


@external
@view
def get_p(xp: uint256[N_COINS], D: uint256, A_gamma: uint256[N_COINS]) -> uint256:
    assert D > 10**17 - 1 and D < 10**15 * 10**18 + 1, "unsafe D values"

    gamma: uint256 = A_gamma[1]

    # --------------------------------------------------
    # invariants
    # xp[0] > 0
    # xp[0] <= 10**18
    # xp[1] > 0
    # xp[1] <= 10**18
    # D >= xp[0] + xp[1]
    # D >= 10**18
    # D <= 10**24
    # A_gamma[0] <= 10**12
    # gamma > 0
    # gamma <= 10**12
    # --------------------------------------------------

    # derived range: K0 [0, 10**36]
    # expr: (((4 * xp[0] * xp[1]) // D) * 10**36) // D
    # math:
    # 4 * xp[0] * xp[1]
    # ----------------- * 10**36
    #         D
    # --------------------------
    #             D
    K0: uint256 = unsafe_div(
        unsafe_mul(
            unsafe_div(unsafe_mul(unsafe_mul(4, xp[0]), xp[1]), D),
            (10**36),
        ),
        D,
    )

    # derived range: gamma_plus_one [10**18 + 1, 10**18 + 10**12]
    # expr: gamma + 10**18
    gamma_plus_one: uint256 = unsafe_add(gamma, (10**18))

    # derived range: K0_squared [0, 10**72]
    # expr: K0 * K0
    K0_squared: uint256 = unsafe_mul(K0, K0)

    # derived range: GK0 [1, 3_000_002_000_001 * 10**24]
    # expr:
    #     (
    #         (((2 * K0_squared) // 10**36) * K0) // 10**36
    #         + gamma_plus_one * gamma_plus_one
    #         - (((K0_squared // 10**36) * (2 * gamma + 3 * 10**18)) // 10**18)
    #     )
    # math:
    # 2 * K0_squared                                          K0_squared
    # -------------- * K0                                     ---------- * (2 * gamma + 3 * 10**18)
    #     10**36                                                10**36
    # ------------------- + gamma_plus_one * gamma_plus_one - -------------------------------------
    #        10**36                                                           10**18
    GK0: uint256 = unsafe_sub(
        unsafe_add(
            unsafe_div(
                unsafe_mul(unsafe_div(unsafe_mul(2, K0_squared), (10**36)), K0),
                (10**36),
            ),
            unsafe_mul(gamma_plus_one, gamma_plus_one),
        ),
        unsafe_div(
            unsafe_mul(
                unsafe_div(K0_squared, (10**36)),
                unsafe_add(unsafe_mul(2, gamma), (3 * (10**18))),
            ),
            (10**18),
        ),
    )

    # derived range: NNAG2 [0, 10**32]
    # expr: (A_gamma[0] * gamma * gamma) // A_MULTIPLIER
    # math:
    # A_gamma[0] * gamma * gamma
    # --------------------------
    #        A_MULTIPLIER
    NNAG2: uint256 = unsafe_div(
        unsafe_mul(unsafe_mul(A_gamma[0], gamma), gamma),
        A_MULTIPLIER,
    )

    # derived range: denominator [1, 3_000_102_000_001 * 10**24]
    # expr: GK0 + (((NNAG2 * xp[0]) // D) * K0) // 10**36
    # math:
    #       NNAG2 * xp[0]
    #       ------------- * K0
    #             D
    # GK0 + ------------------
    #             10**36
    denominator: uint256 = unsafe_add(
        GK0,
        unsafe_div(
            unsafe_mul(unsafe_div(unsafe_mul(NNAG2, xp[0]), D), K0),
            (10**36),
        ),
    )

    # derived range: numerator_term [1, 3_000_102_000_001 * 10**24]
    # expr: GK0 + (((NNAG2 * xp[1]) // D) * K0) // 10**36
    # math:
    #       NNAG2 * xp[1]
    #       ------------- * K0
    #             D
    # GK0 + ------------------
    #             10**36
    numerator_term: uint256 = unsafe_add(
        GK0,
        unsafe_div(
            unsafe_mul(unsafe_div(unsafe_mul(NNAG2, xp[1]), D), K0),
            (10**36),
        ),
    )

    # derived range: return [0, 3_000_102_000_001 * 10**60]
    # expr: (xp[0] * numerator_term // xp[1] * 10**18) // denominator
    # math:
    # xp[0] * numerator_term
    # ---------------------- * 10**18
    #         xp[1]
    # -------------------------------
    #           denominator
    return unsafe_div(
        unsafe_mul(
            unsafe_div(unsafe_mul(xp[0], numerator_term), xp[1]),
            (10**18),
        ),
        denominator,
    )
