N_COINS: constant(uint256) = 2
A_MULTIPLIER: constant(uint256) = 10000


@external
@view
def get_p_unsafe(xp: uint256[N_COINS], D: uint256, A_gamma: uint256[N_COINS]) -> uint256:
    assert D > 10**17 - 1 and D < 10**15 * 10**18 + 1, "unsafe D values"

    K0: uint256 = unsafe_div(
        unsafe_div(4 * xp[0] * xp[1], D) * 10**36,
        D
    )

    GK0: uint256 = (
        unsafe_div(unsafe_div(2 * K0 * K0, 10**36) * K0, 10**36)
        + pow_mod256(unsafe_add(A_gamma[1], 10**18), 2)
        - unsafe_div(
            unsafe_div(pow_mod256(K0, 2), 10**36)
            * unsafe_add(unsafe_mul(2, A_gamma[1]), 3 * 10**18),
            10**18
        )
    )

    NNAG2: uint256 = unsafe_div(
        unsafe_mul(A_gamma[0], pow_mod256(A_gamma[1], 2)),
        A_MULTIPLIER
    )

    denominator: uint256 = (
        GK0 + unsafe_div(unsafe_div(NNAG2 * xp[0], D) * K0, 10**36)
    )

    return unsafe_div(
        xp[0]
        * (GK0 + unsafe_div(unsafe_div(NNAG2 * xp[1], D) * K0, 10**36))
        // xp[1]
        * 10**18,
        denominator
    )

