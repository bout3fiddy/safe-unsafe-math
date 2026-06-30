# Safe/Unsafe Math Venom Notes

This repo is a small working note around two related ideas:

- `venom-assume`: a vendored Vyper experiment where source comments provide proof facts for Venom range analysis, so the compiler can remove checks it proves unnecessary.
- `safe-unsafe-math`: an experimental Vyper source formatter that reads user invariants, proves local arithmetic ranges, and writes an auditor-readable unsafe-math version of the function.

Run the formatter:

```sh
safe-unsafe-math contracts/get_p_transform.vy
```

It reads `# @unsafe-math require ...` comments from `contracts/get_p_transform.vy` and writes `contracts/get_p_transform.unsafe.vy`. The generated file keeps the source facts and proof output as comments:

- `# invariants`: facts supplied by the source contract.
- `# derived range`: ranges inferred from those facts.
- `# expr`: the original readable expression.
- `# math`: optional ASCII fraction layout for dense division-heavy expressions.

The contract set is intentionally small: the Venom-assume example, the safe formatter input, the generated unsafe formatter output, and the handwritten unsafe baseline.
