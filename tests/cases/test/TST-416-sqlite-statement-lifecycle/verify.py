"""Compile an application against the local SQLite package and exercise two real connections."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

repo = Path(os.environ["NEBULA_REPO_ROOT"])
binary = os.environ["NEBULA_BINARY"]
app = Path("work/sqlite-lifecycle")
(app / "src").mkdir(parents=True)
shutil.copyfile(Path(__file__).with_name("main.nb"), app / "src/main.nb")
package = repo / "official/nebula-db-sqlite"
(app / "nebula.toml").write_text(
    f'''schema_version = 1

[package]
name = "sqlite-lifecycle"
version = "0.1.0"
entry = "src/main.nb"
src_dir = "src"

[dependencies]
db_sqlite = {{ path = {json.dumps(package.as_posix(), ensure_ascii=False)} }}
''',
    encoding="utf-8",
)
for command in (
    ["fetch", str(app)],
    ["check", str(app), "--profile", "deep", "--warnings-as-errors"],
    ["run", str(app)],
):
    subprocess.run(
        [binary, *command], stdin=subprocess.DEVNULL, check=True, timeout=180
    )
