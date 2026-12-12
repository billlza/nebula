# Contributing

Nebula values small, explicit, high-signal changes.

For the full engineering rulebook, use `docs/engineering_playbook.md`. The rules below are the
short-form contribution summary.

Guidelines:

- Start with the documented scope and non-goals before proposing expansion.
- Prefer focused patches with tests over broad speculative refactors.
- Keep language/runtime changes aligned with the public narrative and compatibility docs.
- For official packages, document guarantees and non-goals alongside the code.
- If `git status` noise comes from generated local output, prefer ignoring those artifact paths over
  moving or hiding unrelated in-progress local work.

Suggested flow:

1. Run the build from repo root with CMake.
2. Run targeted contract tests for the area you touched.
3. Update docs and examples when the user-facing shape changed.
4. Keep release/readiness impact visible in the PR description.

## Module size policy

See `docs/module_size_policy.md` for the authoritative counting and legacy-debt contract. Run
`python3 scripts/check_module_size.py` before review. The checker covers production, tooling,
benchmark, example, test, CMake, and workflow sources under its closed source-root list. It counts
Python with the standard tokenizer, C-family and Nebula sources with string-aware comment handling,
and shell/CMake/workflow sources with hash-comment handling. Blank and comment-only lines do not
count.

New source files may contain at most 400 logical source lines. Historical files above that limit are
listed, by path, in `scripts/module_size_policy.json`. Their recorded count is a ratchet: growth
fails, and a reduction requires lowering the recorded maximum. Remove the entry once a file reaches
400 lines. To review the current canonical inventory after deliberate refactoring, run:

```bash
python3 scripts/check_module_size.py --print-current-policy
```

The four exclusions are exact upstream or generated assets whose source ownership lives outside the
hand-maintained module. Adding another exclusion requires changing the checker, not only its policy
data, so scope cannot be silently weakened.

Logical line count is a maintainability signal, not evidence of runtime performance, latency,
throughput, or memory use. When a module grows, split it along cohesive responsibilities and stable
dependency boundaries. Do not mechanically divide one responsibility into mutually dependent file
fragments merely to satisfy the number; use profiling and target-specific measurements for
performance claims.
