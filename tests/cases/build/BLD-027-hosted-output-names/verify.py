from __future__ import annotations

import os
import subprocess
from pathlib import Path

root = Path("work/output names").resolve()
(root / "src").mkdir(parents=True)
# Windows has both a path and a component bound. Leave room in the source
# path but exercise the extra directories used by the transaction and linker.
length = 255 if os.name != "nt" else min(255, 222 - len(str(root)))
if length < 12:
    raise SystemExit(f"test sandbox leaves too little room for source files: {root}")
source = "x" * (length - 2) + ".c"
(root / source).write_text("int long_source_answer(void) { return 42; }\n", encoding="utf-8")
(root / "bridge.cpp").write_text(
    '#include <cstdint>\nextern "C" int long_source_answer(void);\n'
    "std::int64_t host_answer() { return long_source_answer(); }\n",
    encoding="utf-8",
)
(root / "src/main.nb").write_text(
    'module main\nextern fn host_answer() -> Int\nfn main() -> Void {\n'
    '  expect_eq(host_answer(), 42)\n  print("native-answer-ok")\n}\n',
    encoding="utf-8",
)
(root / "nebula.toml").write_text(
    'schema_version = 1\n[package]\nname = "output-names"\nversion = "0.1.0"\n'
    'entry = "src/main.nb"\nsrc_dir = "src"\n'
    f'[native]\nc_sources = ["{source}"]\ncxx_sources = ["bridge.cpp"]\n',
    encoding="utf-8",
)

binary = os.environ["NEBULA_BINARY"]
entry = root / "native-check"
sibling = entry.with_suffix(".exe")
sibling.write_bytes(b"unchanged")
subprocess.run([binary, "build", root, "-o", entry], check=True, timeout=180)
if not entry.is_file() or not entry.with_suffix(".nebmeta").is_file():
    raise SystemExit("extensionless artifact or its metadata was not published")
run = subprocess.run(
    [binary, "run", root, "--no-build", "-o", entry],
    check=False,
    capture_output=True,
    text=True,
    timeout=60,
)
if run.returncode or run.stdout.strip() != "native-answer-ok":
    raise SystemExit(f"wrong executable selected: {run.returncode}, {run.stdout!r}, {run.stderr!r}")
if sibling.read_bytes() != b"unchanged":
    raise SystemExit("building an extensionless artifact overwrote the .exe sibling")
for directory in (root, Path("generated_cpp")):
    for child in directory.iterdir():
        if child.name.startswith((".nebula-txn-", ".nebula-obj-", ".nebula-exec-")):
            raise SystemExit(f"hosted transaction left a private output behind: {child}")
print("hosted output names verified")
