N_COINS: constant(uint256) = 2
A_MULTIPLIER: constant(uint256) = 10000


@external
@view
def get_p(xp: uint256[N_COINS], D: uint256, A_gamma: uint256[N_COINS]) -> uint256:
    assert D > 10**17 - 1 and D < 10**15 * 10**18 + 1, "unsafe D values"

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
    # D >= x0 + x1
    # D >= 10**18
    # D <= 10**24
    # A <= 10**12
    # gamma > 0
    # gamma <= 10**12
    # --------------------------------------------------

    # derived range: K0 [0, 4 * 10**36]
    # expr: (((4 * x0 * x1) // D) * 10**36) // D
    # math:
    # 4 * x0 * x1
    # ----------- * 10**36
    #      D
    # --------------------
    #          D
    K0: uint256 = (((unsafe_mul((4 * x0), x1) // D) * (10**36)) // D)

    # derived range: gamma_plus_one [10**18 + 1, 10**18 + 10**12]
    # expr: gamma + 10**18
    gamma_plus_one: uint256 = unsafe_add(gamma, (10**18))

    K0_squared: uint256 = K0 * K0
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
    GK0: uint256 = (
        (
        ((((2 * K0_squared) // (10**36)) * K0) // (10**36))
        + unsafe_mul(gamma_plus_one, gamma_plus_one)
        )
        - (
        ((K0_squared // (10**36)) * unsafe_add((2 * gamma), (3 * (10**18))))
        // (10**18)
        )
    )

    # derived range: NNAG2 [0, 10**32]
    # expr: (A * gamma * gamma) // A_MULTIPLIER
    # math:
    # A * gamma * gamma
    # -----------------
    #    A_MULTIPLIER
    NNAG2: uint256 = (unsafe_mul(unsafe_mul(A, gamma), gamma) // A_MULTIPLIER)

    # expr: GK0 + (((NNAG2 * x0) // D) * K0) // 10**36
    # math:
    #       NNAG2 * x0
    #       ---------- * K0
    #           D
    # GK0 + ---------------
    #            10**36
    denominator: uint256 = (GK0 + (((unsafe_mul(NNAG2, x0) // D) * K0) // (10**36)))

    # expr: GK0 + (((NNAG2 * x1) // D) * K0) // 10**36
    # math:
    #       NNAG2 * x1
    #       ---------- * K0
    #           D
    # GK0 + ---------------
    #            10**36
    numerator_term: uint256 = (GK0 + (((unsafe_mul(NNAG2, x1) // D) * K0) // (10**36)))

    return (x0 * numerator_term // x1 * 10**18) // denominator
