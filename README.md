# Safe/Unsafe Math Venom Experiments

This folder is a small lab for checking how current Vyper Venom handles readable checked math compared with `unsafe_*` math.

Current upstream facts checked on 2026-06-29:

- `vyperlang/vyper#4790` merged on 2026-01-28 and added flow-sensitive `VariableRangeAnalysis` plus `AssertEliminationPass`.
- `vyperlang/vyper#4826` merged on 2026-03-21 and added range-analysis based elimination for provably safe add/sub overflow checks.
- The local harness uses latest `vyperlang/vyper@master`, so reruns may include later Venom changes too. The exact commit is written into `artifacts/latest/summary.json`.

## Run

```sh
scripts/bootstrap-vyper.sh
scripts/run_experiments.py
```

The vendored Vyper checkout under `.deps/vyper` stays ignored. Local compiler changes are tracked as `patches/vyper-venom-assume-arithmetic.patch`, and `scripts/bootstrap-vyper.sh` applies that patch after cloning/updating Vyper.

The runner compiles both examples with Venom at `-O 2` and `-O 3`, writes bytecode/opcode/IR artifacts under `artifacts/latest/`, and prints a compact size/check summary.
By default it also prints final runtime IR lines containing `assert`, `revert`, `iszero`, `lt`, or `gt`; use `scripts/run_experiments.py --print-full-ir` to dump the full final runtime IR to the terminal.

## Transform

```sh
safe-unsafe-math contracts/get_p_transform.vy
```

The transformer looks for `# @unsafe-math require ...` comments inside functions, uses those invariants as compile-time proof inputs, and writes a sibling `.unsafe.vy` file. Generated files keep plain `# invariants` and `# expr` comment blocks for auditors; they do not contain reusable transformer directives.

## Contracts

- `contracts/get_p_safe.vy` contains `get_p_safe`.
- `contracts/get_p_safe_asserted.vy` contains `get_p_safe_asserted`, which adds conservative top-of-function bounds before the checked formula.
- `contracts/get_p_safe_assumed.vy` contains `get_p_safe_assumed`, which uses local `# pragma venom-assume ...` comments consumed by the vendored compiler fork.
- `contracts/get_p_unsafe.vy` contains `get_p_unsafe`.
- `contracts/get_p_transform.vy` is the safe, readable source-to-source transformer input.
- `contracts/get_p_transform.unsafe.vy` is generated from `contracts/get_p_transform.vy`.

The current Venom `O3` pipeline contains the assert and add/sub overflow eliminators. `O2` is included as a control.
