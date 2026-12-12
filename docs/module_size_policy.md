# Module Size Policy

Nebula keeps hand-maintained source modules at or below 400 logical source lines. The hard gate is:

```bash
python3 -W error scripts/check_module_size.py
```

The CMake test suite and both contract and release workflows run this command. A failure is a
release-quality failure, not a warning.

## What is counted

The checker owns a closed list of source roots and file kinds. It covers production, experimental,
tooling, benchmark, example, test, CMake, shell, and workflow sources. In a Git checkout, a
recognized source file outside those roots is rejected, so a new top-level source area requires an
explicit review of the coverage contract. A source snapshot without Git metadata scans those same
explicit roots without depending on repository history.

- Python uses the standard `tokenize` module. Blank lines and comment tokens do not count; lines in
  a multi-line string do count because the string is source data.
- C, C++, Objective-C, Nebula, Rust, Swift, and TypeScript use a string-aware lexical scan. Blank
  lines plus `//` and `/* ... */` comment-only lines do not count. C++ raw strings, Rust raw/hash
  strings, Swift triple strings, TypeScript template literals, and Nebula multi-line strings retain
  every source-data line even when it begins with a comment marker.
- CMake, shell, PowerShell, Ruby, and workflow YAML use a quote-aware hash-comment scan.
- Hand-written TOML, including executable `tests/cases/**/case.toml` orchestration, uses a dedicated
  scanner for `#` comments and basic/literal three-quote strings. JSON and lockfiles remain data,
  not source modules, and are outside this gate.
- In a Git checkout, tracked files and unignored new files are scanned. Ignored build products are
  not source candidates; a force-added tracked file remains covered.

Only two precise upstream vendor trees, the upstream Limine protocol header, and the generated CA
bundle header are excluded. Their paths and reasons are fixed in the checker and must exactly match
the policy, so policy data alone cannot widen the exclusion surface.

## Legacy debt is a ratchet

An unlisted file above 400 logical lines fails. `scripts/module_size_policy.json` records every
historical over-limit file and its current count, sorted by path. For a listed file:

- any growth fails;
- a reduction that remains above 400 fails until its recorded maximum is lowered to the new count;
- reaching 400 or fewer fails until the obsolete legacy entry is removed;
- duplicate, missing, out-of-scope, excluded, or already-small legacy entries fail.

This exact-count rule prevents a reduced file from growing back to an older allowance.

## Refactor and refresh

Split a large module by cohesive ownership: domain types, policy, orchestration, I/O adapters, and
tests should have clear dependency directions and independently meaningful contracts. Do not slice
one responsibility into mutually dependent numbered fragments or move logic into an unscanned file.

After an intentional responsibility split, print the canonical inventory:

```bash
python3 scripts/check_module_size.py --print-current-policy
```

Review the diff, update `scripts/module_size_policy.json`, then run the unit tests and the hard gate.
The print command does not modify the repository and must not be used to accept unrelated growth.

Logical line count is only a maintainability signal. It does not prove runtime performance,
latency, throughput, memory use, or responsiveness. Performance claims require representative
profiling or target-specific measurements; module boundaries should follow responsibilities rather
than speculative performance assumptions.
