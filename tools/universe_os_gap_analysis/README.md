# Universe OS Gap Analysis Tool

This package is an independent, read-only repository assessment tool. It does not import Nebula compiler, runtime, kernel, driver, or product modules.

Run the configuration-only skeleton from the repository root:

```bash
python3 -m tools.universe_os_gap_analysis \
  --repo-root . \
  --output-dir assessments/universe-os \
  --dry-run
```

Network access and external command execution are disabled by default. The tool
may read the selected repository and writes only to the explicit assessment
output directory or the documented repository-local default below.

For UTF-8 Python files up to 2 MiB, the inventory uses the running interpreter's
parser to locate named classes and functions, including methods and nested or
asynchronous definitions. It does not execute the code. Use a Python version
that understands the source syntax. A parse failure stops discovery with
`INV-PYTHON-PARSE` and the relative path. Larger files retain their content
hash and file location, with symbol extraction marked as skipped.

Generate the durable assessment with the repository-local, untracked default
output directory:

```bash
python3 -m tools.universe_os_gap_analysis.generate --repo-root .
```

When `--output-dir` is omitted, the resolved repository root is joined with
`.universe-os-assessment`. This live output is separate from the tracked
`tools/universe_os_gap_analysis/artifacts` snapshot, which is never overwritten
by the default command. An explicit `--output-dir` continues to select the exact
caller-provided location. Refreshing the tracked snapshot is a separate,
reviewed repository-maintenance operation; the normal generator does not weaken
the tracked-content exclusion rule to perform it.

`validate_final_report(directory)` checks all seven manifest entries, uses the
local schema, and reconstructs the recorded model to compare the graph,
Markdown, JSON tables and CSV cells. These checks establish consistency within
a snapshot. They cannot authenticate its publisher or establish that historical
evidence still satisfies current rules. Run the generator above on a clean
checkout to assess the current revision under the current rules.

The final artifact profile permits at most 16 MiB per artifact and 32 MiB for
the complete set. The publish gate and final validator share those limits, so an
oversized generation is rejected before commit rather than published into a set
that its validator cannot consume. POSIX validation pins the artifact directory
and reads regular files through no-follow, nonblocking descriptors with identity
checks. The portable fallback remains bounded and detects path drift, but native
Windows reparse-point handle parity is still an explicit platform hardening gap.
